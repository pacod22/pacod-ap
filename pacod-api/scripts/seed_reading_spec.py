"""Store a reading agent's reading spec (app/readings/spec.py) from a JSON file.

    python -m scripts.seed_reading_spec --profile <id> --file <reading.json> [--replace]

The file is a ``pacod-reading/1`` document: the agent's reading kinds with their
photo slots and prompts, the waiting-screen lines, the themes, the texts and the
look. It is validated whole first; an invalid file changes nothing.

Without ``--replace`` a profile that already has a spec keeps it (an admin may have
edited it on the Readings page since), as ``seed_profile`` keeps an admin's prompt
overrides. ``seed_profile --spec <profile.json>`` runs this for a reading agent whose
``reading.json`` sits beside its ``profile.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.readings import spec as reading_spec
from app.services.profiles import get_profile

log = get_logger(__name__)

SPEC_FILE = "reading.json"


async def seed_reading_spec(profile_id: str, path: Path, *, replace: bool = False) -> str:
    """'stored', 'kept' (a spec was there and replace is off) or raises on a bad file
    (ReadingSpecError) or an unknown or non-reading profile (ValueError)."""
    from app.api.dependencies import get_redis

    data = json.loads(path.read_text(encoding="utf-8"))
    reading_spec.parse_spec(data)  # refuse a bad file before touching anything
    profile = await get_profile(profile_id, redis=None)
    if profile is None:
        raise ValueError(f"no profile {profile_id!r}")
    if not profile.is_reading:
        raise ValueError(
            f"profile {profile_id!r} is not a reading agent (ui_kind={profile.ui_kind})"
        )
    redis = get_redis()
    if not replace and (await reading_spec.load_spec(None, profile_id)).spec is not None:
        log.info("reading_spec_kept", profile_id=profile_id)
        return "kept"
    await reading_spec.save_spec(data, profile_id=profile_id, updated_by="seed", redis=redis)
    return "stored"


async def main(profile_id: str, path: Path, replace: bool) -> int:
    configure_logging()
    get_settings()
    try:
        outcome = await seed_reading_spec(profile_id, path, replace=replace)
    except (reading_spec.ReadingSpecError, ValueError, OSError) as e:
        print(f"seed_reading_spec: {e}", file=sys.stderr)
        return 1
    finally:
        from app.api.dependencies import get_redis

        await get_redis().aclose()
    print(f"{profile_id}: reading spec {outcome}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--profile", required=True)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.profile, args.file, args.replace)))
