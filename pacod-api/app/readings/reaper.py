"""Keep the readings volume bounded.

Two sweeps, run daily by the newsletter worker's scheduler (it is the always-on
process that already owns the daily jobs):

*Drafts* — a reading whose photos were uploaded but never interpreted. Cheap for
a user to abandon (close the tab mid-ritual) and invisible to them afterwards, so
without this they accumulate forever. Held for ``draft_ttl_hours`` so a user who
comes back to an interrupted ritual still finds their photos.

*Retention* — finished readings older than ``retention_days``. 0 means keep
forever, which is the honest default for something a user chose to save; a
deployment with a data-minimisation policy sets a number.

Both delete the rows *and* the file tree, and both are per profile so one agent's
retention policy does not govern another's.

Then two orphan sweeps, the safety net behind every other deleter:

*Orphaned owners* — readings whose user no longer exists. ``readings.user_id``
has no foreign key, so a user deleted before account deletion purged readings
(or by any path that forgets to) left their photos and questions behind.

*Orphaned directories* — a reading directory with no row, left by a file delete
that failed or never ran (e.g. a process without the volume mounted). Only
directories older than ``ORPHAN_DIR_GRACE`` are touched: an upload writes its
photos BEFORE it inserts the row.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from app.agent_editor.effective import resolve_effective_agent
from app.core.db import session_scope
from app.core.db_models import Profile, Reading, User
from app.core.logging import get_logger
from app.readings import purge, storage
from app.readings.config import get_reading_config
from app.services.profiles import _row_to_context

log = get_logger(__name__)

# An upload writes its photo files before the reading row exists; never treat a
# directory that young as an orphan.
ORPHAN_DIR_GRACE = timedelta(hours=1)


async def reap_readings(redis=None) -> dict:
    """Delete expired drafts and out-of-retention readings. Never raises."""
    stats = {"drafts": 0, "expired": 0, "profiles": 0, "orphaned_owner": 0, "orphaned_dirs": 0}
    try:
        async with session_scope() as db:
            profiles = list(
                (await db.execute(select(Profile).where(Profile.ui_kind == "reading")))
                .scalars()
                .all()
            )
    except Exception as e:
        log.warning("reading_reaper_profiles_failed", error=str(e))
        return stats

    now = datetime.now(UTC)
    for profile in profiles:
        stats["profiles"] += 1
        try:
            # Retention as the published agent version sets it (agent editor).
            ctx = _row_to_context(profile)
            eff = await resolve_effective_agent(ctx, "prod", redis=redis)
            cfg = eff.reading or await get_reading_config(redis, profile_id=profile.id)
            stats["drafts"] += await _sweep(
                profile.id,
                before=now - timedelta(hours=max(1, cfg.draft_ttl_hours)),
                statuses=("draft", "failed", "processing"),
            )
            if cfg.retention_days > 0:
                stats["expired"] += await _sweep(
                    profile.id,
                    before=now - timedelta(days=cfg.retention_days),
                    statuses=("ready",),
                )
        except Exception as e:  # one bad profile must not stop the sweep
            log.warning("reading_reaper_profile_failed", profile_id=profile.id, error=str(e))

    try:
        stats["orphaned_owner"] = await sweep_orphaned_owners()
    except Exception as e:
        log.warning("reading_reaper_orphaned_owner_failed", error=str(e))
    try:
        stats["orphaned_dirs"] = await sweep_orphaned_dirs(now=now)
    except Exception as e:
        log.warning("reading_reaper_orphaned_dirs_failed", error=str(e))

    if any(stats[k] for k in ("drafts", "expired", "orphaned_owner", "orphaned_dirs")):
        log.info("reading_reaper_done", **stats)
    return stats


async def _sweep(profile_id: str, *, before: datetime, statuses: tuple[str, ...]) -> int:
    """Delete matching readings, rows first then bytes (see ``purge``)."""
    async with session_scope() as db:
        ids = list(
            (
                await db.execute(
                    select(Reading.id).where(
                        Reading.profile_id == profile_id,
                        Reading.status.in_(statuses),
                        Reading.created_at < before,
                    )
                )
            )
            .scalars()
            .all()
        )
        keys = [(profile_id, reading_id) for reading_id in ids]
        await purge.delete_reading_rows(db, keys)

    purge.delete_files(keys)
    return len(keys)


async def sweep_orphaned_owners() -> int:
    """Delete readings whose owner no longer exists (across every profile)."""
    async with session_scope() as db:
        keys = list(
            (
                await db.execute(
                    select(Reading.profile_id, Reading.id).where(
                        ~Reading.user_id.in_(select(User.id))
                    )
                )
            )
            .tuples()
            .all()
        )
        await purge.delete_reading_rows(db, keys)

    purge.delete_files(keys)
    if keys:
        log.info("reading_reaper_orphaned_owner", count=len(keys))
    return len(keys)


def _reading_dirs(root: Path) -> list[tuple[str, str, float]]:
    """(profile_id, reading_id, mtime) for every ``<root>/<profile>/<reading>`` dir."""
    if not root.is_dir():
        return []
    found = []
    for profile_dir in root.iterdir():
        if not profile_dir.is_dir():
            continue
        for reading_dir in profile_dir.iterdir():
            if reading_dir.is_dir():
                found.append((profile_dir.name, reading_dir.name, reading_dir.stat().st_mtime))
    return found


async def sweep_orphaned_dirs(*, now: datetime) -> int:
    """Remove reading directories that have no row and are older than the grace period."""
    cutoff = (now - ORPHAN_DIR_GRACE).timestamp()
    candidates = [
        (profile_id, reading_id)
        for profile_id, reading_id, mtime in await asyncio.to_thread(_reading_dirs, storage.root())
        if mtime < cutoff
    ]
    if not candidates:
        return 0
    async with session_scope() as db:
        existing = set(
            (
                await db.execute(
                    select(Reading.id).where(Reading.id.in_([rid for _, rid in candidates]))
                )
            )
            .scalars()
            .all()
        )
    orphans = [key for key in candidates if key[1] not in existing]
    purge.delete_files(orphans)
    if orphans:
        log.info("reading_reaper_orphaned_dirs", count=len(orphans))
    return len(orphans)
