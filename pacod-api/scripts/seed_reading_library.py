"""Store the entries of a reading agent's library (app/readings/library.py) from a JSON file.

    python -m scripts.seed_reading_library --profile <id> --file <library.json> [--replace]

The file is a ``pacod-reading-library/1`` document: one library's entries with their
names, pictures, keywords and texts. It is validated whole first; an invalid file
changes nothing. Its library is replaced as a whole, in one transaction.

Without ``--replace`` a library that already has entries is kept, as
``seed_reading_spec`` keeps a spec. Load a library before the spec that names it, so
that no page offers a library that is still empty.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.readings import library as reading_library
from app.readings import spec as reading_spec
from app.services.profiles import get_profile

log = get_logger(__name__)


async def seed_reading_library(
    profile_id: str, path: Path, *, replace: bool = False
) -> tuple[str, reading_library.LibraryDocument, list[str]]:
    """('stored' or 'kept', the document, what the profile's spec does not know of it), or
    raises on a bad file (ReadingLibraryError) or an unknown or non-reading profile
    (ValueError)."""
    from app.api.dependencies import get_redis

    data = json.loads(path.read_text(encoding="utf-8"))
    document = reading_library.parse_library(data)  # refuse a bad file before anything else
    profile = await get_profile(profile_id, redis=None)
    if profile is None:
        raise ValueError(f"no profile {profile_id!r}")
    if not profile.is_reading:
        raise ValueError(
            f"profile {profile_id!r} is not a reading agent (ui_kind={profile.ui_kind})"
        )
    if not replace and await reading_library.load_heads(None, profile_id, document.id):
        log.info("reading_library_kept", profile_id=profile_id, library=document.id)
        return "kept", document, []
    await reading_library.save_library(
        data, profile_id=profile_id, updated_by="seed", redis=get_redis()
    )
    spec = (await reading_spec.load_spec(None, profile_id)).spec
    frame = spec.library(document.id) if spec else None
    return "stored", document, reading_library.mismatches(document, frame)


async def main(profile_id: str, path: Path, replace: bool) -> int:
    configure_logging()
    get_settings()
    try:
        outcome, document, warnings = await seed_reading_library(profile_id, path, replace=replace)
    except (reading_library.ReadingLibraryError, ValueError, OSError) as e:
        print(f"seed_reading_library: {e}", file=sys.stderr)
        return 1
    finally:
        from app.api.dependencies import get_redis

        await get_redis().aclose()
    print(f"{profile_id}: library {document.id} {outcome} ({len(document.entries)} entries)")
    for warning in warnings:
        print(f"  note: {warning}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--profile", required=True)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.profile, args.file, args.replace)))
