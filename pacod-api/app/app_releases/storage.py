"""Where uploaded APKs live.

    /srv/app-releases/.incoming/<upload_id>.part   an upload in progress
    /srv/app-releases/releases/<code>-<sha12>.apk  a finished release

An APK is 60–110 MB, and the admin upload path cannot carry that in one request:
adapter-node caps request bodies at ``BODY_SIZE_LIMIT`` (50 MiB) and Node gives a
whole request 300 s. So the browser sends ~8 MiB chunks, each appended here. The
state of an upload is the ``.part`` file's size and nothing else — admin-api may
run several workers, so no upload may be tracked in process memory.

Paths are built only from ids the API generated (uuid4 hex, version code, hash),
never from an uploaded file name. Nothing here is a static mount: the file is
served by an authenticating route on ``api``, which mounts the volume read-only.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

CHUNK_BYTES = 8 * 1024 * 1024  # what the browser is told to send
MAX_CHUNK_BYTES = 16 * 1024 * 1024  # what the server accepts (well under 50 MiB)
STALE_UPLOAD_SECONDS = 24 * 3600

_UPLOAD_ID = re.compile(r"^[0-9a-f]{32}$")


class UploadError(Exception):
    """An upload request the caller must correct. ``status`` is the HTTP status."""

    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


def root() -> Path:
    return Path(get_settings().app_release_storage_dir)


def max_bytes() -> int:
    return get_settings().app_release_max_mb * 1024 * 1024


def _incoming_dir() -> Path:
    return root() / ".incoming"


def part_path(upload_id: str) -> Path:
    if not _UPLOAD_ID.match(upload_id or ""):
        raise UploadError(404, "upload_not_found", "Unknown upload.")
    return _incoming_dir() / f"{upload_id}.part"


def release_relpath(version_code: int, sha256: str) -> str:
    return f"releases/{int(version_code)}-{sha256[:12]}.apk"


def absolute(relpath: str) -> Path:
    """Resolve a stored ``file_path`` under the storage root, refusing escapes."""
    base = root().resolve()
    path = (base / relpath).resolve()
    if base not in path.parents:
        raise ValueError(f"release path escapes storage root: {relpath!r}")
    return path


def start_upload(upload_id: str) -> None:
    sweep_stale()
    path = part_path(upload_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False)


def received_bytes(upload_id: str) -> int:
    try:
        return part_path(upload_id).stat().st_size
    except FileNotFoundError as e:
        raise UploadError(404, "upload_not_found", "Unknown or expired upload.") from e


def append_chunk(upload_id: str, offset: int, data: bytes) -> int:
    """Append ``data`` at ``offset``; returns the new size.

    ``offset`` must equal what is already on disk. A mismatch is a 409 carrying
    the real size, which is how the browser resumes after a dropped request (the
    chunk may or may not have landed). Uploads are sequential per upload id, so
    check-then-append needs no lock.
    """
    if len(data) > MAX_CHUNK_BYTES:
        raise UploadError(413, "chunk_too_large", "Chunk exceeds the maximum chunk size.")
    size = received_bytes(upload_id)
    if offset != size:
        raise UploadError(409, "offset_mismatch", "Offset does not match.", received=size)
    if size + len(data) > max_bytes():
        raise UploadError(
            413,
            "file_too_large",
            f"The file exceeds the {get_settings().app_release_max_mb} MB limit.",
        )
    with part_path(upload_id).open("ab") as fh:
        fh.write(data)
    return size + len(data)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def install(upload_id: str, relpath: str) -> Path:
    """Move a finished upload to its release path (same filesystem → atomic)."""
    dest = absolute(relpath)
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(part_path(upload_id), dest)
    return dest


def discard_upload(upload_id: str) -> None:
    with contextlib.suppress(FileNotFoundError, UploadError):
        part_path(upload_id).unlink()


def delete_release_file(relpath: str) -> None:
    """Best-effort: a storage fault must not make a row undeletable."""
    try:
        absolute(relpath).unlink(missing_ok=True)
    except Exception as e:  # pragma: no cover - defensive
        log.warning("app_release_file_delete_failed", path=relpath, error=str(e))


def sweep_stale(now: float | None = None) -> int:
    """Delete abandoned ``.part`` files. Runs when an upload starts, so no reaper."""
    cutoff = (now or time.time()) - STALE_UPLOAD_SECONDS
    removed = 0
    incoming = _incoming_dir()
    if not incoming.is_dir():
        return 0
    for entry in incoming.glob("*.part"):
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink()
                removed += 1
        except OSError:
            continue
    if removed:
        log.info("app_release_stale_uploads_swept", removed=removed)
    return removed
