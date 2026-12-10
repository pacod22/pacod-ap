"""Android app releases: APK manifest reader, chunked upload storage, admin
routes (upload → validate → publish → delete, store links, file name) and the
"get the app" routes (public info, authenticated download, the counter).

The manifest fixture is a compiled ``AndroidManifest.xml`` that Android's own
``aapt2 link`` wrote from ``tests/fixtures/apk/AndroidManifest.xml`` (a neutral
example app; ``tests/fixtures/apk/build.sh`` rebuilds it). Its expected values
come from ``aapt2 dump badging``:

    package: name='org.example.app' versionCode='1' versionName='1.0'
    minSdkVersion:'35'

so the reader is checked against Android's own tool, not against an encoder
written alongside it.
"""

from __future__ import annotations

import hashlib
import io
import os
import struct
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from admin_api.dependencies import require_admin
from admin_api.routes import app_releases as admin_routes
from app.api import routes_app_releases as api_routes
from app.api.dependencies import require_auth
from app.app_releases import apk_manifest, storage
from app.app_releases import settings as app_settings
from app.app_releases.apk_manifest import ApkError, ApkInfo, parse_manifest, read_apk_info
from app.app_releases.service import download_filename
from app.core.config import get_settings
from app.core.db import get_db
from app.core.db_models import AppRelease, AppSetting, Base
from app.guards.auth import AuthenticatedUser

FIXTURE = Path(__file__).parent.parent / "fixtures" / "apk" / "AndroidManifest-example.bin"
PACKAGE = "org.example.app"

_ADMIN = AuthenticatedUser(user_id="admin1", email="admin@example.com", roles=("admin",))
_USER = AuthenticatedUser(user_id="u1", email="u1@example.com", roles=("user",))


def _apk_bytes(manifest: bytes | None = None, *, dex: bool = True, pad: int = 0) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("AndroidManifest.xml", FIXTURE.read_bytes() if manifest is None else manifest)
        if dex:
            zf.writestr("classes.dex", b"dex\n035\x00")
        if pad:
            # Incompressible filler so the upload spans several chunks.
            zf.writestr("assets/pad.bin", os.urandom(pad), compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Manifest reader
# --------------------------------------------------------------------------- #
class TestManifestReader:
    def test_aapt2_manifest_matches_aapt2_badging(self):
        assert parse_manifest(FIXTURE.read_bytes()) == ApkInfo(
            package_name=PACKAGE, version_code=1, version_name="1.0", min_sdk=35
        )

    def test_read_apk_info_from_zip(self, tmp_path):
        apk = tmp_path / "a.apk"
        apk.write_bytes(_apk_bytes())
        assert read_apk_info(apk).package_name == PACKAGE

    @pytest.mark.parametrize(
        ("content", "message"),
        [
            (b"not a zip at all", "not a zip"),
            (_apk_bytes(dex=False), "classes.dex"),
        ],
    )
    def test_rejects_non_apks(self, tmp_path, content, message):
        apk = tmp_path / "a.apk"
        apk.write_bytes(content)
        with pytest.raises(ApkError, match=message):
            read_apk_info(apk)

    def test_rejects_zip_without_manifest(self, tmp_path):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("classes.dex", b"dex")
        apk = tmp_path / "a.apk"
        apk.write_bytes(buf.getvalue())
        with pytest.raises(ApkError, match="AndroidManifest.xml"):
            read_apk_info(apk)

    def test_text_manifest_is_not_compiled_xml(self):
        with pytest.raises(ApkError, match="compiled"):
            parse_manifest(b"<?xml version='1.0'?><manifest package='x'/>")

    def test_truncated_manifest_is_an_apk_error_not_a_crash(self):
        with pytest.raises(ApkError):
            data = FIXTURE.read_bytes()
            parse_manifest(data[: len(data) // 2])

    def test_utf8_string_pool(self):
        # aapt2 writes the manifest's pool as UTF-16 and UTF-8 pools elsewhere
        # (resources.arsc — checked against `aapt2 dump strings` by hand).
        strings = ["manifest", "Пример"]
        data = b""
        offsets = []
        for s in strings:
            raw = s.encode("utf-8")
            offsets.append(len(data))
            data += bytes([len(s), len(raw)]) + raw + b"\x00"
        header = 28
        strings_start = header + 4 * len(strings)
        chunk = struct.pack(
            "<HHIIIIII",
            0x0001,
            header,
            strings_start + len(data),
            len(strings),
            0,
            0x100,
            strings_start,
            0,
        )
        chunk += struct.pack(f"<{len(offsets)}I", *offsets) + data
        assert apk_manifest._string_pool(chunk, 0) == strings


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
@pytest.fixture
def releases_root(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "app_release_storage_dir", str(tmp_path))
    return tmp_path


class TestStorage:
    def test_offset_must_match_what_is_on_disk(self, releases_root):
        uid = "a" * 32
        storage.start_upload(uid)
        assert storage.append_chunk(uid, 0, b"abc") == 3
        with pytest.raises(storage.UploadError) as e:
            storage.append_chunk(uid, 0, b"abc")  # a retried chunk that already landed
        assert (e.value.status, e.value.extra) == (409, {"received": 3})
        assert storage.append_chunk(uid, 3, b"de") == 5

    def test_chunk_and_total_limits(self, releases_root, monkeypatch):
        uid = "b" * 32
        storage.start_upload(uid)
        with pytest.raises(storage.UploadError) as e:
            storage.append_chunk(uid, 0, b"x" * (storage.MAX_CHUNK_BYTES + 1))
        assert e.value.code == "chunk_too_large"
        monkeypatch.setattr(get_settings(), "app_release_max_mb", 1)
        storage.append_chunk(uid, 0, b"x" * (1024 * 1024))
        with pytest.raises(storage.UploadError) as e:
            storage.append_chunk(uid, 1024 * 1024, b"x")
        assert (e.value.status, e.value.code) == (413, "file_too_large")

    def test_upload_ids_are_validated(self, releases_root):
        for bad in ("../../etc/passwd", "A" * 32, ""):
            with pytest.raises(storage.UploadError):
                storage.part_path(bad)

    def test_release_path_cannot_escape_root(self, releases_root):
        with pytest.raises(ValueError):
            storage.absolute("../outside.apk")
        assert storage.absolute("releases/1-abc.apk").is_relative_to(releases_root.resolve())

    def test_sweep_removes_only_stale_parts(self, releases_root):
        old, new = "c" * 32, "d" * 32
        storage.start_upload(old)
        storage.start_upload(new)
        stale = time.time() - storage.STALE_UPLOAD_SECONDS - 60
        os.utime(storage.part_path(old), (stale, stale))
        assert storage.sweep_stale() == 1
        assert not storage.part_path(old).exists()
        assert storage.part_path(new).exists()


class TestStoreUrlValidation:
    def test_hosts_are_pinned(self):
        assert app_settings.validate_store_url("play_store_url", "") == ""
        ok = "https://play.google.com/store/apps/details?id=org.example.app"
        assert app_settings.validate_store_url("play_store_url", f"  {ok} ") == ok
        for bad in (
            "http://play.google.com/store",
            "https://play.google.com.evil.example/x",
            "https://apps.apple.com/app/id1",  # right store, wrong field
            "javascript:alert(1)",
        ):
            with pytest.raises(ValueError):
                app_settings.validate_store_url("play_store_url", bad)
        assert app_settings.validate_store_url("app_store_url", "https://apps.apple.com/app/id1")


# --------------------------------------------------------------------------- #
# Routes (in-memory SQLite, ASGI transport — same event loop as the test)
# --------------------------------------------------------------------------- #
@pytest.fixture
async def maker():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c, tables=[AppRelease.__table__, AppSetting.__table__]
            )
        )
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def scope(maker, monkeypatch):
    @asynccontextmanager
    async def _scope():
        async with maker() as db:
            yield db
            await db.commit()

    monkeypatch.setattr(admin_routes, "session_scope", _scope)
    monkeypatch.setattr(api_routes, "session_scope", _scope)
    return _scope


def _client(router, maker, *, user=None) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(router)

    async def _db():
        async with maker() as db:
            yield db
            await db.commit()

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[require_admin] = lambda: _ADMIN
    if user is not None:
        app.dependency_overrides[require_auth] = lambda: user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


@pytest.fixture
def admin(maker, scope, releases_root):
    return _client(admin_routes.router, maker)


@pytest.fixture
def api(maker, scope, releases_root):
    return _client(api_routes.router, maker, user=_USER)


ADMIN = "/api/v1/app-releases-admin"


async def _upload(admin, content: bytes, *, chunk: int = 4096, publish=True, notes=None):
    r = await admin.post(f"{ADMIN}/uploads")
    assert r.status_code == 201, r.text
    uid = r.json()["upload_id"]
    for offset in range(0, len(content), chunk):
        r = await admin.put(
            f"{ADMIN}/uploads/{uid}",
            params={"offset": offset},
            content=content[offset : offset + chunk],
            headers={"content-type": "application/octet-stream"},
        )
        assert r.status_code == 200, r.text
    r = await admin.post(
        f"{ADMIN}/uploads/{uid}/complete",
        json={"expected_bytes": len(content), "notes": notes or {}, "publish": publish},
    )
    return uid, r


def _fake_version(monkeypatch, code: int, name: str | None = None):
    monkeypatch.setattr(
        admin_routes,
        "read_apk_info",
        lambda _p: ApkInfo(PACKAGE, code, name or f"1.{code}", 35),
    )


class TestAdminUpload:
    async def test_chunked_upload_creates_and_publishes_a_release(
        self, admin, maker, releases_root
    ):
        apk = _apk_bytes(pad=20_000)
        _, r = await _upload(
            admin, apk, notes={"en": " First test build. ", "bg": "", "xx": "dropped"}
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["version_name"] == "1.0" and body["version_code"] == 1
        assert body["min_sdk"] == 35 and body["is_current"] is True
        assert body["sha256"] == hashlib.sha256(apk).hexdigest()
        assert body["bytes"] == len(apk)
        assert body["notes"] == {"en": "First test build."}
        async with maker() as db:
            row = (await db.execute(select(AppRelease))).scalar_one()
        assert (releases_root / row.file_path).read_bytes() == apk
        assert not list((releases_root / ".incoming").glob("*.part"))

        listing = (await admin.get(ADMIN)).json()
        assert [x["id"] for x in listing["releases"]] == [body["id"]]
        assert body["package_name"] == PACKAGE  # recorded as uploaded
        assert listing["package_name"] == ""  # APP_RELEASE_PACKAGE_NAME unset: any package
        assert listing["settings"]["apk_enabled"] is True
        assert listing["settings"]["file_name"] == "app-{version}.apk"

    async def test_incomplete_upload_is_kept_for_resume(self, admin, releases_root):
        apk = _apk_bytes()
        r = await admin.post(f"{ADMIN}/uploads")
        uid = r.json()["upload_id"]
        await admin.put(f"{ADMIN}/uploads/{uid}", params={"offset": 0}, content=apk[:100])
        r = await admin.post(f"{ADMIN}/uploads/{uid}/complete", json={"expected_bytes": len(apk)})
        assert r.status_code == 409
        assert r.json()["detail"] == {
            "code": "upload_incomplete",
            "message": "Not all bytes arrived yet.",
            "received": 100,
        }
        assert (await admin.get(f"{ADMIN}/uploads/{uid}")).json() == {"received": 100}

    async def test_resent_chunk_reports_real_offset(self, admin, releases_root):
        uid = (await admin.post(f"{ADMIN}/uploads")).json()["upload_id"]
        await admin.put(f"{ADMIN}/uploads/{uid}", params={"offset": 0}, content=b"abcd")
        r = await admin.put(f"{ADMIN}/uploads/{uid}", params={"offset": 0}, content=b"abcd")
        assert r.status_code == 409 and r.json()["detail"]["received"] == 4

    async def test_oversized_chunk_is_refused_before_buffering(self, admin, monkeypatch):
        monkeypatch.setattr(storage, "MAX_CHUNK_BYTES", 10)
        uid = (await admin.post(f"{ADMIN}/uploads")).json()["upload_id"]
        r = await admin.put(f"{ADMIN}/uploads/{uid}", params={"offset": 0}, content=b"x" * 11)
        assert r.status_code == 413

    async def test_non_apk_is_rejected_and_discarded(self, admin, releases_root):
        uid, r = await _upload(admin, b"PK-but-not-really" * 100)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "not_an_apk"
        assert not (releases_root / ".incoming" / f"{uid}.part").exists()

    async def test_wrong_package_is_rejected(self, admin, monkeypatch):
        monkeypatch.setattr(get_settings(), "app_release_package_name", "com.example.other")
        _, r = await _upload(admin, _apk_bytes())
        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "wrong_package"
        assert r.json()["detail"]["package_name"] == PACKAGE

    async def test_the_configured_package_is_accepted(self, admin, monkeypatch):
        monkeypatch.setattr(get_settings(), "app_release_package_name", PACKAGE)
        _, r = await _upload(admin, _apk_bytes())
        assert r.status_code == 201, r.text
        assert (await admin.get(ADMIN)).json()["package_name"] == PACKAGE

    async def test_version_code_must_increase(self, admin, monkeypatch):
        assert (await _upload(admin, _apk_bytes()))[1].status_code == 201
        # Same build again (versionCode 1) — the sister repo's real trap.
        _, r = await _upload(admin, _apk_bytes(pad=10))
        assert r.status_code == 409
        detail = r.json()["detail"]
        assert (detail["code"], detail["newest"]) == ("version_not_newer", 1)
        assert "Bump versionCode" in detail["message"]

    async def test_notes_too_long(self, admin):
        _, r = await _upload(admin, _apk_bytes(), notes={"en": "x" * 4001})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "notes_too_long"


class TestAdminLifecycle:
    async def test_publish_switches_current_and_delete_guards_it(
        self, admin, maker, releases_root, monkeypatch
    ):
        v1 = (await _upload(admin, _apk_bytes()))[1].json()
        _fake_version(monkeypatch, 2)
        v2 = (await _upload(admin, _apk_bytes(pad=10), publish=False))[1].json()
        assert v1["is_current"] and not v2["is_current"]

        r = await admin.post(f"{ADMIN}/{v2['id']}/publish")
        assert r.status_code == 200 and r.json()["is_current"] and r.json()["published_at"]
        async with maker() as db:
            current = (
                (await db.execute(select(AppRelease.id).where(AppRelease.is_current.is_(True))))
                .scalars()
                .all()
            )
        assert current == [v2["id"]]

        # Rollback to the older build is allowed (new installs only — the UI warns).
        assert (await admin.post(f"{ADMIN}/{v1['id']}/publish")).status_code == 200

        r = await admin.delete(f"{ADMIN}/{v1['id']}")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "release_is_current"

        async with maker() as db:
            v2_path = (await db.get(AppRelease, v2["id"])).file_path
        assert (releases_root / v2_path).exists()
        assert (await admin.delete(f"{ADMIN}/{v2['id']}")).status_code == 204
        assert not (releases_root / v2_path).exists()
        assert (await admin.delete(f"{ADMIN}/{v2['id']}")).status_code == 404

    async def test_edit_notes(self, admin):
        rel = (await _upload(admin, _apk_bytes()))[1].json()
        r = await admin.patch(f"{ADMIN}/{rel['id']}", json={"notes": {"de": "Hallo"}})
        assert r.status_code == 200 and r.json()["notes"] == {"de": "Hallo"}

    async def test_admin_download_any_build(self, admin):
        apk = _apk_bytes()
        rel = (await _upload(admin, apk, publish=False))[1].json()
        r = await admin.get(f"{ADMIN}/{rel['id']}/apk")
        assert r.status_code == 200 and r.content == apk
        assert r.headers["content-type"] == "application/vnd.android.package-archive"

    async def test_settings(self, admin):
        r = await admin.patch(
            f"{ADMIN}/settings", json={"play_store_url": "https://evil.example/app"}
        )
        assert r.status_code == 422 and r.json()["detail"]["field"] == "play_store_url"
        play = "https://play.google.com/store/apps/details?id=" + PACKAGE
        r = await admin.patch(
            f"{ADMIN}/settings", json={"play_store_url": play, "apk_enabled": False}
        )
        assert r.json() == {
            "play_store_url": play,
            "app_store_url": "",
            "apk_enabled": False,
            "file_name": "app-{version}.apk",
        }
        # A partial PATCH leaves the other fields alone; blank clears a link.
        r = await admin.patch(f"{ADMIN}/settings", json={"apk_enabled": True})
        assert r.json()["play_store_url"] == play
        r = await admin.patch(f"{ADMIN}/settings", json={"play_store_url": ""})
        assert r.json()["play_store_url"] == ""


class TestPrefixes:
    def test_admin_prefix_never_matches_the_user_routes(self):
        # The SvelteKit proxy routes by plain prefix (ADMIN_PATH_PREFIXES).
        assert admin_routes.router.prefix == "/api/v1/app-releases-admin"
        user_paths = [r.path for r in api_routes.router.routes]
        assert "/api/v1/app-releases/{release_id}/apk" in user_paths
        assert not any(p.startswith(admin_routes.router.prefix) for p in user_paths)


# --------------------------------------------------------------------------- #
# The "get the app" routes
# --------------------------------------------------------------------------- #
class TestPublicRoutes:
    async def test_info_without_a_release(self, api):
        r = await api.get("/api/v1/public/app-releases/current")
        assert r.json() == {
            "apk_enabled": True,
            "play_store_url": "",
            "app_store_url": "",
            "current": None,
        }

    async def test_info_and_download(self, api, admin, maker):
        apk = _apk_bytes(pad=5000)
        rel = (await _upload(admin, apk, notes={"en": "Hi"}))[1].json()
        info = (await api.get("/api/v1/public/app-releases/current")).json()["current"]
        assert info["id"] == rel["id"] and info["sha256"] == rel["sha256"]
        assert info["notes"] == {"en": "Hi"} and info["min_sdk"] == 35

        url = f"/api/v1/app-releases/{rel['id']}/apk"
        r = await api.get(url)
        assert r.status_code == 200 and r.content == apk
        assert r.headers["content-type"] == "application/vnd.android.package-archive"
        assert r.headers["content-disposition"] == 'attachment; filename="app-1.0.apk"'
        assert r.headers["content-length"] == str(len(apk))
        assert r.headers["cache-control"] == "private, no-store"

        r = await api.get(url, headers={"Range": "bytes=0-99"})
        assert r.status_code == 206 and r.content == apk[:100]
        r = await api.get(url, headers={"Range": "bytes=100-"})  # a resume
        assert r.status_code == 206 and r.content == apk[100:]
        assert (await api.head(url)).status_code == 200  # a probe

        async with maker() as db:
            assert (await db.get(AppRelease, rel["id"])).download_count == 2

    async def test_only_the_current_build_is_downloadable(self, api, admin, monkeypatch):
        v1 = (await _upload(admin, _apk_bytes()))[1].json()
        _fake_version(monkeypatch, 2)
        await _upload(admin, _apk_bytes(pad=10))  # publishes v2
        r = await api.get(f"/api/v1/app-releases/{v1['id']}/apk")
        assert r.status_code == 404
        assert (await api.get("/api/v1/app-releases/999/apk")).status_code == 404

    async def test_apk_switch_off_hides_the_build(self, api, admin):
        rel = (await _upload(admin, _apk_bytes()))[1].json()
        await admin.patch(f"{ADMIN}/settings", json={"apk_enabled": False})
        info = (await api.get("/api/v1/public/app-releases/current")).json()
        assert info["apk_enabled"] is False and info["current"] is None
        assert (await api.get(f"/api/v1/app-releases/{rel['id']}/apk")).status_code == 404

    async def test_download_requires_a_session(self, maker, scope, releases_root, monkeypatch):
        monkeypatch.setattr(get_settings(), "auth_allow_dev_tokens", False)
        async with _client(api_routes.router, maker) as anon:
            r = await anon.get("/api/v1/app-releases/1/apk")
        assert r.status_code == 401


# --------------------------------------------------------------------------- #
# The download's file name (mobile_app.file_name)
# --------------------------------------------------------------------------- #
class TestFileName:
    def test_pattern_validation(self):
        assert app_settings.validate_file_name("") == "app-{version}.apk"
        assert app_settings.validate_file_name(" reader-{version}.apk ") == "reader-{version}.apk"
        assert app_settings.validate_file_name("reader.apk") == "reader.apk"
        for bad in (
            "reader-{version}",  # not an .apk
            "../reader.apk",
            "a/b.apk",
            ".apk",
            "{version.__class__}.apk",  # only the one placeholder
            "reader {version}.apk",
        ):
            with pytest.raises(ValueError):
                app_settings.validate_file_name(bad)

    def test_download_filename_is_always_safe(self):
        row = AppRelease(version_name="1.2 beta/3", version_code=7)
        assert download_filename(row) == "app-1.2-beta-3.apk"
        assert download_filename(row, "reader-{version}.apk") == "reader-1.2-beta-3.apk"
        # A stored value that bypassed validation still yields a plain .apk name.
        assert download_filename(row, "../{version}") == "1.2-beta-3.apk"
        assert download_filename(row, "{version.__class__}") == "version.__class__.apk"
        assert download_filename(AppRelease(version_name="..", version_code=7)) == "app-7.apk"

    async def test_setting_names_the_download(self, api, admin):
        r = await admin.patch(f"{ADMIN}/settings", json={"file_name": "x/y.apk"})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_file_name"
        r = await admin.patch(f"{ADMIN}/settings", json={"file_name": "reader-{version}.apk"})
        assert r.status_code == 200 and r.json()["file_name"] == "reader-{version}.apk"

        rel = (await _upload(admin, _apk_bytes()))[1].json()
        expected = 'attachment; filename="reader-1.0.apk"'
        r = await api.get(f"/api/v1/app-releases/{rel['id']}/apk")
        assert r.headers["content-disposition"] == expected
        r = await admin.get(f"{ADMIN}/{rel['id']}/apk")
        assert r.headers["content-disposition"] == expected

        # Blank restores the default.
        r = await admin.patch(f"{ADMIN}/settings", json={"file_name": ""})
        assert r.json()["file_name"] == "app-{version}.apk"
