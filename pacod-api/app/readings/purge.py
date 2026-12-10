"""Delete readings together with their files — the one place that knows how.

A reading is two things: rows (``readings`` + ``reading_photos``) and a
directory of photos/audio on the readings volume. Every deleter follows the same
order — rows first, files after the commit — so a storage fault can never leave
an undeletable row behind, and a rolled-back transaction never loses files whose
rows still exist.

``readings.user_id`` has no foreign key to ``users`` (readings predate the
constraint and live in their own module), so deleting a user does NOT cascade
here. Account deletion must call :func:`delete_user_readings` in the same
transaction as the user row; the reaper's orphan sweeps are the safety net for
anything that slipped through before this existed.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db_models import Reading, ReadingPhoto
from app.readings import storage

# (profile_id, reading_id) — what the file tree is keyed by.
ReadingKey = tuple[str, str]


async def delete_reading_rows(db: AsyncSession, keys: list[ReadingKey]) -> None:
    """Delete the rows for ``keys``. Does NOT commit — the caller owns the transaction."""
    if not keys:
        return
    ids = [reading_id for _, reading_id in keys]
    await db.execute(sa_delete(ReadingPhoto).where(ReadingPhoto.reading_id.in_(ids)))
    await db.execute(sa_delete(Reading).where(Reading.id.in_(ids)))


async def delete_user_readings(db: AsyncSession, user_id: str) -> list[ReadingKey]:
    """Delete every reading row owned by ``user_id`` (does not commit).

    Returns the keys whose files the caller must remove with
    :func:`delete_files` once the transaction has committed.
    """
    keys: list[ReadingKey] = list(
        (await db.execute(select(Reading.profile_id, Reading.id).where(Reading.user_id == user_id)))
        .tuples()
        .all()
    )
    await delete_reading_rows(db, keys)
    return keys


def delete_files(keys: Iterable[ReadingKey]) -> None:
    """Remove each reading's directory. Best-effort, never raises (see storage)."""
    for profile_id, reading_id in keys:
        storage.delete_reading(profile_id, reading_id)
