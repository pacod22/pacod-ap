"""Where a reading's bytes live.

Photos and generated audio are files on the ``readings_data`` volume, not rows:
they are large, immutable, and streamed. The database holds only the path.

    /srv/readings/<profile_id>/<reading_id>/0.jpg
                                           1.jpg
                                           audio.mp3

Nothing here is ever exposed as a static mount — every read goes through a route
that checks ownership (or a share slug) first. Paths are built only from ids the
API generated (uuid4 / int slot), never from user-supplied names, and
``_safe_segment`` is a second line of defence against traversal should that ever
change.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import tempfile
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

_SAFE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _safe_segment(value: str, what: str) -> str:
    if not _SAFE.match(value or ""):
        raise ValueError(f"unsafe {what} path segment: {value!r}")
    return value


def root() -> Path:
    return Path(get_settings().reading_storage_dir)


def reading_dir(profile_id: str, reading_id: str) -> Path:
    return (
        root() / _safe_segment(profile_id, "profile_id") / _safe_segment(reading_id, "reading_id")
    )


def photo_path(profile_id: str, reading_id: str, slot: int) -> Path:
    return reading_dir(profile_id, reading_id) / f"{int(slot)}.jpg"


def audio_path(profile_id: str, reading_id: str) -> Path:
    return reading_dir(profile_id, reading_id) / "audio.mp3"


def write_bytes(path: Path, data: bytes) -> None:
    """Write atomically: a reader (or a crash) never sees a half-written photo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".part")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def read_bytes(path: Path) -> bytes | None:
    """File contents, or None if it is missing.

    Missing bytes are a 404, not a 500: the row can outlive the file (a restored
    DB dump without the volume, a manual cleanup), and that should read as "gone".
    """
    try:
        return path.read_bytes()
    except OSError:
        return None


def delete_reading(profile_id: str, reading_id: str) -> None:
    """Remove a reading's whole directory. Best-effort — a storage fault must not
    block the DB delete, or the row becomes undeletable."""
    try:
        shutil.rmtree(reading_dir(profile_id, reading_id), ignore_errors=True)
    except Exception as e:  # pragma: no cover - defensive
        log.warning("reading_storage_delete_failed", reading_id=reading_id, error=str(e))
