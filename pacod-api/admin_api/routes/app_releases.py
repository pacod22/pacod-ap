"""Admin routes for the Android app's releases (APKs), store links and download name.

    GET    /api/v1/app-releases-admin                       releases + settings
    GET    /api/v1/app-releases-admin/settings              store links, APK switch, file name
    PATCH  /api/v1/app-releases-admin/settings
    POST   /api/v1/app-releases-admin/uploads               start a chunked upload
    GET    /api/v1/app-releases-admin/uploads/{uid}         bytes received (resume)
    PUT    /api/v1/app-releases-admin/uploads/{uid}?offset= append one raw chunk
    POST   /api/v1/app-releases-admin/uploads/{uid}/complete  validate → release
    DELETE /api/v1/app-releases-admin/uploads/{uid}         abort
    PATCH  /api/v1/app-releases-admin/{id}                  edit release notes
    POST   /api/v1/app-releases-admin/{id}/publish          make it the current build
    DELETE /api/v1/app-releases-admin/{id}                  delete (not the current one)
    GET    /api/v1/app-releases-admin/{id}/apk              download any build

Chunked because an APK (60–110 MB) cannot cross the SvelteKit proxy in one
request: adapter-node's ``BODY_SIZE_LIMIT`` is 50 MiB and Node allows a request
300 s. The path ends in ``-admin`` because the proxy routes by plain prefix and
``/api/v1/app-releases/…`` is the end-user download route on the chat api.

Versions are never typed: package, versionCode, versionName and minSdk are read
from the APK's manifest, and a build whose versionCode is not above every earlier
upload is refused — Android will not install it over a newer one anyway. When
``APP_RELEASE_PACKAGE_NAME`` is set, a build of another package is refused too.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy import update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.dependencies import require_admin
from app.app_releases import settings as app_settings
from app.app_releases import storage
from app.app_releases.apk_manifest import ApkError, read_apk_info
from app.app_releases.service import clean_notes, download_filename, notes_of
from app.core.config import get_settings
from app.core.db import get_db, session_scope
from app.core.db_models import AppRelease
from app.core.logging import get_logger
from app.guards.auth import AuthenticatedUser

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1/app-releases-admin", tags=["admin:app-releases"])

APK_MEDIA_TYPE = "application/vnd.android.package-archive"


class AppReleaseRead(BaseModel):
    id: int
    package_name: str
    version_name: str
    version_code: int
    min_sdk: int | None = None
    bytes: int
    sha256: str
    notes: dict[str, str]
    is_current: bool
    download_count: int
    uploaded_by: str | None = None
    published_at: datetime | None = None
    created_at: datetime


class MobileAppSettingsRead(BaseModel):
    play_store_url: str
    app_store_url: str
    apk_enabled: bool
    file_name: str


class MobileAppSettingsUpdate(BaseModel):
    play_store_url: str | None = None
    app_store_url: str | None = None
    apk_enabled: bool | None = None
    file_name: str | None = None


class AppReleaseList(BaseModel):
    releases: list[AppReleaseRead]
    settings: MobileAppSettingsRead
    # APP_RELEASE_PACKAGE_NAME: the package every upload must carry; "" = any.
    package_name: str
    max_mb: int


class UploadStarted(BaseModel):
    upload_id: str
    chunk_bytes: int
    max_bytes: int


class UploadProgress(BaseModel):
    received: int


class UploadComplete(BaseModel):
    expected_bytes: int = Field(ge=1)
    notes: dict[str, str] = Field(default_factory=dict)
    publish: bool = False


class AppReleaseUpdate(BaseModel):
    notes: dict[str, str]


def _read(row: AppRelease) -> AppReleaseRead:
    return AppReleaseRead(
        id=row.id,
        package_name=row.package_name,
        version_name=row.version_name,
        version_code=row.version_code,
        min_sdk=row.min_sdk,
        bytes=row.bytes,
        sha256=row.sha256,
        notes=notes_of(row),
        is_current=row.is_current,
        download_count=row.download_count,
        uploaded_by=row.uploaded_by,
        published_at=row.published_at,
        created_at=row.created_at,
    )


def _upload_error(e: storage.UploadError) -> HTTPException:
    return HTTPException(
        status_code=e.status, detail={"code": e.code, "message": e.message, **e.extra}
    )


def _notes_or_422(notes: dict[str, str]) -> dict[str, str]:
    try:
        return clean_notes(notes)
    except ValueError as e:
        raise HTTPException(
            status_code=422, detail={"code": "notes_too_long", "message": str(e)}
        ) from e


async def _get_or_404(db: AsyncSession, release_id: int) -> AppRelease:
    row = await db.get(AppRelease, release_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "release_not_found"})
    return row


async def _make_current(db: AsyncSession, release_id: int) -> None:
    """Two ordered statements: the partial unique index on ``is_current`` is not
    deferrable, so the old row must be cleared before the new one is set."""
    await db.execute(
        sa_update(AppRelease)
        .where(AppRelease.is_current.is_(True), AppRelease.id != release_id)
        .values(is_current=False)
    )
    await db.execute(
        sa_update(AppRelease)
        .where(AppRelease.id == release_id)
        .values(is_current=True, published_at=datetime.now(UTC))
    )


# --------------------------------------------------------------------------- #
# List + settings
# --------------------------------------------------------------------------- #
@router.get("", response_model=AppReleaseList)
async def list_releases(
    db: AsyncSession = Depends(get_db),
    _admin: AuthenticatedUser = Depends(require_admin),
):
    rows = (
        (await db.execute(select(AppRelease).order_by(AppRelease.version_code.desc())))
        .scalars()
        .all()
    )
    cfg = await app_settings.load(db)
    s = get_settings()
    return AppReleaseList(
        releases=[_read(r) for r in rows],
        settings=MobileAppSettingsRead(**cfg.as_dict()),
        package_name=s.app_release_package_name,
        max_mb=s.app_release_max_mb,
    )


@router.get("/settings", response_model=MobileAppSettingsRead)
async def read_settings(
    db: AsyncSession = Depends(get_db),
    _admin: AuthenticatedUser = Depends(require_admin),
):
    return MobileAppSettingsRead(**(await app_settings.load(db)).as_dict())


@router.patch("/settings", response_model=MobileAppSettingsRead)
async def update_settings(
    body: MobileAppSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    caller: AuthenticatedUser = Depends(require_admin),
):
    updates = body.model_dump(exclude_unset=True)
    for field in ("play_store_url", "app_store_url"):
        if updates.get(field) is not None:
            try:
                updates[field] = app_settings.validate_store_url(field, updates[field])
            except ValueError as e:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "invalid_store_url", "field": field, "message": str(e)},
                ) from e
    if updates.get("file_name") is not None:
        try:
            updates["file_name"] = app_settings.validate_file_name(updates["file_name"])
        except ValueError as e:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_file_name", "field": "file_name", "message": str(e)},
            ) from e
    if updates:
        await app_settings.save(db, updates, updated_by=(caller.email or caller.user_id)[:64])
        await db.commit()
        log.info(
            "admin_app_release_settings_updated", fields=sorted(updates), caller=caller.user_id
        )
    return MobileAppSettingsRead(**(await app_settings.load(db)).as_dict())


# --------------------------------------------------------------------------- #
# Chunked upload
# --------------------------------------------------------------------------- #
@router.post("/uploads", response_model=UploadStarted, status_code=201)
async def start_upload(caller: AuthenticatedUser = Depends(require_admin)):
    upload_id = uuid.uuid4().hex
    await asyncio.to_thread(storage.start_upload, upload_id)
    log.info("admin_app_release_upload_started", upload_id=upload_id, caller=caller.user_id)
    return UploadStarted(
        upload_id=upload_id, chunk_bytes=storage.CHUNK_BYTES, max_bytes=storage.max_bytes()
    )


@router.get("/uploads/{upload_id}", response_model=UploadProgress)
async def upload_progress(upload_id: str, _admin: AuthenticatedUser = Depends(require_admin)):
    try:
        return UploadProgress(received=storage.received_bytes(upload_id))
    except storage.UploadError as e:
        raise _upload_error(e) from e


@router.put("/uploads/{upload_id}", response_model=UploadProgress)
async def upload_chunk(
    upload_id: str,
    request: Request,
    offset: int = Query(..., ge=0),
    _admin: AuthenticatedUser = Depends(require_admin),
):
    # Read with a cap rather than request.body(): a client that ignores
    # chunk_bytes must not make the worker buffer an arbitrary body.
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > storage.MAX_CHUNK_BYTES:
        raise _upload_error(
            storage.UploadError(413, "chunk_too_large", "Chunk exceeds the maximum chunk size.")
        )
    buf = bytearray()
    async for part in request.stream():
        buf.extend(part)
        if len(buf) > storage.MAX_CHUNK_BYTES:
            raise _upload_error(
                storage.UploadError(413, "chunk_too_large", "Chunk exceeds the maximum chunk size.")
            )
    try:
        received = await asyncio.to_thread(storage.append_chunk, upload_id, offset, bytes(buf))
    except storage.UploadError as e:
        raise _upload_error(e) from e
    return UploadProgress(received=received)


@router.delete("/uploads/{upload_id}", status_code=204)
async def abort_upload(upload_id: str, caller: AuthenticatedUser = Depends(require_admin)):
    await asyncio.to_thread(storage.discard_upload, upload_id)
    log.info("admin_app_release_upload_aborted", upload_id=upload_id, caller=caller.user_id)
    return Response(status_code=204)


@router.post("/uploads/{upload_id}/complete", response_model=AppReleaseRead, status_code=201)
async def complete_upload(
    upload_id: str,
    body: UploadComplete,
    db: AsyncSession = Depends(get_db),
    caller: AuthenticatedUser = Depends(require_admin),
):
    """Validate the assembled file and turn it into a release.

    Order matters because the file move is not part of the transaction: check
    size → read the manifest + hash the ``.part`` → move it into ``releases/``
    → insert (and maybe publish) → commit; any failure after the move deletes
    the moved file. A file that is not an acceptable APK is discarded — the
    admin has to pick another one anyway.
    """
    notes = _notes_or_422(body.notes)
    try:
        received = storage.received_bytes(upload_id)
    except storage.UploadError as e:
        raise _upload_error(e) from e
    if received != body.expected_bytes:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "upload_incomplete",
                "message": "Not all bytes arrived yet.",
                "received": received,
            },
        )

    part = storage.part_path(upload_id)

    def reject(status: int, code: str, message: str, **extra) -> HTTPException:
        storage.discard_upload(upload_id)
        log.warning("admin_app_release_rejected", code=code, caller=caller.user_id, **extra)
        return HTTPException(status_code=status, detail={"code": code, "message": message, **extra})

    try:
        info = await asyncio.to_thread(read_apk_info, part)
    except ApkError as e:
        raise reject(422, "not_an_apk", str(e)) from e

    expected_pkg = get_settings().app_release_package_name
    if expected_pkg and info.package_name != expected_pkg:
        raise reject(
            422,
            "wrong_package",
            f"This APK is {info.package_name}, not {expected_pkg}.",
            package_name=info.package_name,
        )
    newest = (await db.execute(select(func.max(AppRelease.version_code)))).scalar_one_or_none()
    if newest is not None and info.version_code <= newest:
        raise reject(
            409,
            "version_not_newer",
            f"versionCode {info.version_code} is not above the newest upload ({newest}). "
            "Bump versionCode in the app's build.gradle.kts and rebuild.",
            version_code=info.version_code,
            newest=newest,
        )

    sha256 = await asyncio.to_thread(storage.sha256_of, part)
    relpath = storage.release_relpath(info.version_code, sha256)
    await asyncio.to_thread(storage.install, upload_id, relpath)
    try:
        row = AppRelease(
            package_name=info.package_name,
            version_name=info.version_name,
            version_code=info.version_code,
            min_sdk=info.min_sdk,
            file_path=relpath,
            bytes=received,
            sha256=sha256,
            notes_json=json.dumps(notes, ensure_ascii=False),
            uploaded_by=caller.email or caller.user_id,
        )
        db.add(row)
        await db.flush()
        if body.publish:
            await _make_current(db, row.id)
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        storage.delete_release_file(relpath)
        raise HTTPException(
            status_code=409,
            detail={
                "code": "version_conflict",
                "message": "Another upload or publish happened at the same time — reload.",
            },
        ) from e
    except Exception:
        await db.rollback()
        storage.delete_release_file(relpath)
        raise
    await db.refresh(row)
    log.info(
        "admin_app_release_created",
        release_id=row.id,
        version_code=row.version_code,
        version_name=row.version_name,
        bytes=row.bytes,
        published=body.publish,
        caller=caller.user_id,
    )
    return _read(row)


# --------------------------------------------------------------------------- #
# One release
# --------------------------------------------------------------------------- #
@router.patch("/{release_id}", response_model=AppReleaseRead)
async def update_release(
    release_id: int,
    body: AppReleaseUpdate,
    db: AsyncSession = Depends(get_db),
    caller: AuthenticatedUser = Depends(require_admin),
):
    row = await _get_or_404(db, release_id)
    row.notes_json = json.dumps(_notes_or_422(body.notes), ensure_ascii=False)
    await db.commit()
    await db.refresh(row)
    log.info("admin_app_release_updated", release_id=release_id, caller=caller.user_id)
    return _read(row)


@router.post("/{release_id}/publish", response_model=AppReleaseRead)
async def publish_release(
    release_id: int,
    db: AsyncSession = Depends(get_db),
    caller: AuthenticatedUser = Depends(require_admin),
):
    await _get_or_404(db, release_id)
    try:
        await _make_current(db, release_id)
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "version_conflict",
                "message": "Another publish happened at the same time — reload.",
            },
        ) from e
    row = await _get_or_404(db, release_id)
    await db.refresh(row)
    log.info("admin_app_release_published", release_id=release_id, caller=caller.user_id)
    return _read(row)


@router.delete("/{release_id}", status_code=204)
async def delete_release(
    release_id: int,
    db: AsyncSession = Depends(get_db),
    caller: AuthenticatedUser = Depends(require_admin),
):
    row = await _get_or_404(db, release_id)
    if row.is_current:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "release_is_current",
                "message": "Publish another build before deleting the current one.",
            },
        )
    relpath = row.file_path
    await db.delete(row)
    await db.commit()
    # Row first, file after commit: a storage fault never leaves an undeletable row.
    storage.delete_release_file(relpath)
    log.info("admin_app_release_deleted", release_id=release_id, caller=caller.user_id)
    return Response(status_code=204)


@router.get("/{release_id}/apk")
async def download_release(release_id: int, _admin: AuthenticatedUser = Depends(require_admin)):
    # Not counted — the counter is for testers. session_scope (not get_db) so
    # the connection is returned before the file streams.
    async with session_scope() as db:
        row = await _get_or_404(db, release_id)
        path = storage.absolute(row.file_path)
        filename = download_filename(row, (await app_settings.load(db)).file_name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "file_missing"})
    return FileResponse(
        path,
        media_type=APK_MEDIA_TYPE,
        filename=filename,
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, no-store"},
    )
