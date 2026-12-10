"""The "get the app" endpoints (the front end's public ``/app`` page).

    GET /api/v1/public/app-releases/current   NO AUTH — store links + current build
    GET /api/v1/app-releases/{id}/apk         signed-in users — the APK itself

The download is gated on a session (the SvelteKit proxy swaps the cookie for a
Bearer token), so the page can be public while the file is not. It is pinned to
a release id and served only while that release is current: a resume that
straddles a publish gets a 404 rather than the tail of a different file.

The admin side (upload/publish/delete) is admin-api's `/api/v1/app-releases-admin`
— note the suffix: the proxy routes by plain prefix, so the user routes here must
never share one with it.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import update as sa_update

from app.api.dependencies import require_auth
from app.app_releases import settings as app_settings
from app.app_releases import storage
from app.app_releases.service import current_release, download_filename, notes_of
from app.core.db import session_scope
from app.core.db_models import AppRelease
from app.core.logging import get_logger
from app.guards.auth import AuthenticatedUser

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1", tags=["app-releases"])

APK_MEDIA_TYPE = "application/vnd.android.package-archive"


class PublicAppRelease(BaseModel):
    id: int
    version_name: str
    version_code: int
    min_sdk: int | None = None
    bytes: int
    sha256: str
    notes: dict[str, str]
    released_at: datetime | None = None


class PublicAppInfo(BaseModel):
    apk_enabled: bool
    play_store_url: str
    app_store_url: str
    # Null when nothing is published OR the APK download is switched off.
    current: PublicAppRelease | None = None


@router.get("/public/app-releases/current", response_model=PublicAppInfo)
async def public_app_info():
    async with session_scope() as db:
        cfg = await app_settings.load(db)
        row = await current_release(db) if cfg.apk_enabled else None
    current = None
    if row is not None:
        current = PublicAppRelease(
            id=row.id,
            version_name=row.version_name,
            version_code=row.version_code,
            min_sdk=row.min_sdk,
            bytes=row.bytes,
            sha256=row.sha256,
            notes=notes_of(row),
            released_at=row.published_at or row.created_at,
        )
    return PublicAppInfo(
        apk_enabled=cfg.apk_enabled,
        play_store_url=cfg.play_store_url,
        app_store_url=cfg.app_store_url,
        current=current,
    )


def counts_as_download(request: Request) -> bool:
    """A fresh download, not a resume or a probe.

    Download managers resume with ``Range: bytes=N-`` and may probe with HEAD;
    counting those would inflate the figure the admin page shows. A request with
    no Range, or one starting at byte 0, is the start of a download.
    """
    if request.method != "GET":
        return False
    rng = request.headers.get("range", "").replace(" ", "").lower()
    return not rng or rng.startswith("bytes=0-")


@router.api_route("/app-releases/{release_id}/apk", methods=["GET", "HEAD"])
async def download_apk(
    release_id: int,
    request: Request,
    user: AuthenticatedUser = Depends(require_auth),
):
    # session_scope, not Depends(get_db): the session is closed before the file
    # streams, so a slow mobile download never pins a pooled DB connection.
    async with session_scope() as db:
        cfg = await app_settings.load(db)
        row = await db.get(AppRelease, release_id)
        if not cfg.apk_enabled or row is None or not row.is_current:
            raise HTTPException(status_code=404, detail={"code": "release_not_available"})
        path = storage.absolute(row.file_path)
        if not path.is_file():
            log.warning("app_release_file_missing", release_id=row.id, path=row.file_path)
            raise HTTPException(status_code=404, detail={"code": "release_not_available"})
        filename = download_filename(row, cfg.file_name)
        if counts_as_download(request):
            await db.execute(
                sa_update(AppRelease)
                .where(AppRelease.id == row.id)
                .values(download_count=AppRelease.download_count + 1)
            )
            log.info("app_release_download", release_id=row.id, user_id=user.user_id)
    return FileResponse(
        path,
        media_type=APK_MEDIA_TYPE,
        filename=filename,
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, no-store"},
    )
