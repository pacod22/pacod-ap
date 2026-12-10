"""Shared read/format helpers for app releases (used by both api and admin-api)."""

from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db_models import AppRelease

# The front end's languages (pacod-ui/frontend/messages/*.json). Stored notes are
# keyed by these codes, so the list only ever grows.
NOTE_LANGUAGES = ("en", "bg", "de", "ru")
MAX_NOTE_CHARS = 4000

DEFAULT_FILE_NAME = "app-{version}.apk"

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def clean_notes(notes: dict[str, str] | None) -> dict[str, str]:
    """Keep the front end's languages, trimmed and non-empty. Raises ``ValueError``
    on an over-long note. Notes are plain text — the page renders them as text,
    never HTML."""
    out: dict[str, str] = {}
    for lang in NOTE_LANGUAGES:
        text = ((notes or {}).get(lang) or "").strip()
        if not text:
            continue
        if len(text) > MAX_NOTE_CHARS:
            raise ValueError(f"Release notes ({lang}) exceed {MAX_NOTE_CHARS} characters.")
        out[lang] = text
    return out


def notes_of(row: AppRelease) -> dict[str, str]:
    try:
        data = json.loads(row.notes_json or "{}")
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if k in NOTE_LANGUAGES and isinstance(v, str)}


def download_filename(row: AppRelease, pattern: str = DEFAULT_FILE_NAME) -> str:
    """The name a download is saved under: ``pattern`` (the ``mobile_app.file_name``
    setting) with ``{version}`` replaced by the build's versionName.

    A plain replace, not ``str.format``: the pattern is admin input, and a format
    string can reach attributes. Whatever comes out is reduced to a safe file name.
    """
    version = _UNSAFE_FILENAME.sub("-", row.version_name).strip("-.") or str(row.version_code)
    name = _UNSAFE_FILENAME.sub("-", (pattern or DEFAULT_FILE_NAME).replace("{version}", version))
    name = name.strip("-.")
    if not name.endswith(".apk"):
        name = f"{name or 'app'}.apk"
    return name


async def current_release(db: AsyncSession) -> AppRelease | None:
    return (
        await db.execute(select(AppRelease).where(AppRelease.is_current.is_(True)))
    ).scalar_one_or_none()
