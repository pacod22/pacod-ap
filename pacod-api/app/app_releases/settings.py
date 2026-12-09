"""Store links, the APK switch and the download's file name, for the "get the
app" page (``/app``).

Four platform-wide ``app_settings`` rows under ``GLOBAL_PROFILE_ID``:

- ``mobile_app.play_store_url`` — Google Play listing (blank = not published)
- ``mobile_app.app_store_url``  — Apple App Store listing (blank = not published)
- ``mobile_app.apk_enabled``    — offer the direct APK download (default on)
- ``mobile_app.file_name``      — what a download is saved as; ``{version}`` is
  the build's versionName (default ``app-{version}.apk``)

Read straight from the DB on every call, no Redis cache: the page is low-traffic
and admin-api writes while api reads, so a cache would only add staleness.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.app_releases.service import DEFAULT_FILE_NAME
from app.core.db_models import GLOBAL_PROFILE_ID, AppSetting

PLAY_KEY = "mobile_app.play_store_url"
APP_STORE_KEY = "mobile_app.app_store_url"
APK_KEY = "mobile_app.apk_enabled"
FILE_NAME_KEY = "mobile_app.file_name"

_FIELD_TO_KEY = {
    "play_store_url": PLAY_KEY,
    "app_store_url": APP_STORE_KEY,
    "apk_enabled": APK_KEY,
    "file_name": FILE_NAME_KEY,
}

# A store link is shown to every visitor as "the official app" — accepting any
# URL would let one typo (or a compromised admin) send them anywhere.
_STORE_HOSTS = {
    "play_store_url": "play.google.com",
    "app_store_url": "apps.apple.com",
}

# Letters, digits, dot, dash, underscore and the one placeholder; ends in .apk.
_FILE_NAME = re.compile(r"^(?:[A-Za-z0-9._-]|\{version\}){1,100}\.apk$")


@dataclass(frozen=True)
class MobileAppSettings:
    play_store_url: str = ""
    app_store_url: str = ""
    apk_enabled: bool = True
    file_name: str = DEFAULT_FILE_NAME

    def as_dict(self) -> dict:
        return asdict(self)


def validate_store_url(field: str, value: str) -> str:
    """Normalise a store URL; blank clears it. Raises ``ValueError`` on a bad one."""
    value = (value or "").strip()
    if not value:
        return ""
    parts = urlsplit(value)
    host = _STORE_HOSTS[field]
    if parts.scheme != "https" or parts.hostname != host:
        raise ValueError(f"Must be an https://{host}/ link.")
    return value


def validate_file_name(value: str) -> str:
    """Normalise the download file name pattern; blank restores the default.
    Raises ``ValueError`` on a bad one."""
    value = (value or "").strip()
    if not value:
        return DEFAULT_FILE_NAME
    if not _FILE_NAME.match(value) or value.startswith("."):
        raise ValueError(
            "Use letters, digits, '.', '-', '_' and {version}, ending in .apk "
            "(for example app-{version}.apk)."
        )
    return value


def _insert(db: AsyncSession):
    """Postgres upsert in production; SQLite's (same API) in the unit tests."""
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    return sqlite_insert if dialect == "sqlite" else pg_insert


async def load(db: AsyncSession) -> MobileAppSettings:
    rows = (
        await db.execute(
            select(AppSetting.key, AppSetting.value).where(
                AppSetting.profile_id == GLOBAL_PROFILE_ID,
                AppSetting.key.in_(list(_FIELD_TO_KEY.values())),
            )
        )
    ).all()
    values = {key: (value or "") for key, value in rows}
    return MobileAppSettings(
        play_store_url=values.get(PLAY_KEY, ""),
        app_store_url=values.get(APP_STORE_KEY, ""),
        apk_enabled=values.get(APK_KEY, "true").strip().lower() != "false",
        file_name=values.get(FILE_NAME_KEY, "").strip() or DEFAULT_FILE_NAME,
    )


async def save(db: AsyncSession, updates: dict, *, updated_by: str | None) -> None:
    """Upsert the given fields (already validated). Unknown fields are ignored."""
    for field, value in updates.items():
        key = _FIELD_TO_KEY.get(field)
        if key is None or value is None:
            continue
        stored = ("true" if value else "false") if field == "apk_enabled" else str(value)
        await db.execute(
            _insert(db)(AppSetting)
            .values(profile_id=GLOBAL_PROFILE_ID, key=key, value=stored, updated_by=updated_by)
            .on_conflict_do_update(
                index_elements=[AppSetting.profile_id, AppSetting.key],
                set_={"value": stored, "updated_by": updated_by, "updated_at": datetime.now(UTC)},
            )
        )
