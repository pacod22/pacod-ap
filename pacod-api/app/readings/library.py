"""The entries of a reading agent's library: what each thing that can be laid out is.

A reading kind may name a library (``KindSpec.library``): a fixed set of entries, each
with a picture, keywords and a few short texts, that a person can open beside their
reading and browse as a whole. The same entries are the list the model picks from, so
the story and the entry rest on the same meaning and a symbol links to exactly one entry.

Its frame (label, groups, section headings) is part of the reading spec, which the
browser gets with every page. The entries are not: they are a document of their own,

    {
      "format": "pacod-reading-library/1",
      "id": "shapes",                       # the spec's libraries[].id
      "entries": [{
        "id": "ring", "group": "round",     # a group of the spec's library
        "name": {"en": "Ring"},
        "brief": "return, a promise kept",  # for the model, in English; not shown
        "image": "/site-assets/shapes/ring.webp",
        "keywords": {"en": "return, promise"},
        "texts": {"shows": {"en": "…"}}     # by the key of the library's sections
      }]
    }

stored one row per entry (``reading_entries``) and replaced whole
(``scripts/seed_reading_library.py``, ``PUT /api/v1/reading-config/library``).

This is deliberately not the vector knowledge base: that finds passages in long
documents by likeness, and a likeness can be the wrong entry. Here an id is looked up.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from sqlalchemy import delete as sa_delete
from sqlalchemy import insert as sa_insert
from sqlalchemy import select

from app.core.db import session_scope
from app.core.db_models import ReadingEntry
from app.core.logging import get_logger
from app.readings.spec import _KEY, _LIBRARY_ID, LibrarySpec, Localized, _Model, localized
from app.services.runtime_settings import _decode

log = get_logger(__name__)

FORMAT = "pacod-reading-library/1"
MAX_ENTRIES = 500
_ENTRY_ID = r"^[a-z0-9][a-z0-9_-]{0,63}$"  # reading_entries.entry_id is String(64)
# A picture of the site itself, never another host's: the page's CSP allows no others.
_IMAGE = re.compile(r"^/(?!/)[A-Za-z0-9/_.-]{1,255}$")
_CACHE_PREFIX = "config:reading_library"
_CACHE_TTL_SECONDS = 60


class EntrySpec(_Model):
    id: str = Field(pattern=_ENTRY_ID)
    group: str | None = Field(default=None, pattern=_KEY)
    name: Localized = Field(min_length=1)
    brief: str = Field(default="", max_length=400)
    image: str = ""
    keywords: Localized = {}
    texts: dict[Annotated[str, Field(pattern=_KEY)], Localized] = {}

    @field_validator("brief")
    @classmethod
    def _one_line(cls, value: str) -> str:
        # It becomes one line of the prompt's list.
        return " ".join(value.split())

    @field_validator("image")
    @classmethod
    def _own_site(cls, value: str) -> str:
        if value and (not _IMAGE.match(value) or ".." in value):
            raise ValueError("a path on the site itself, e.g. /site-assets/shapes/ring.webp")
        return value


class LibraryDocument(_Model):
    format: Literal["pacod-reading-library/1"]
    id: str = Field(pattern=_LIBRARY_ID)
    entries: list[EntrySpec] = Field(min_length=1, max_length=MAX_ENTRIES)

    @model_validator(mode="after")
    def _unique(self) -> LibraryDocument:
        ids = [e.id for e in self.entries]
        if len(ids) != len(set(ids)):
            twice = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"entry ids must be unique: {', '.join(twice)}")
        return self


class ReadingLibraryError(ValueError):
    """The document is not a valid library. ``errors`` is pydantic's list."""

    def __init__(self, message: str, errors: list | None = None):
        super().__init__(message)
        self.errors = errors or []


@dataclass(frozen=True)
class EntryHead:
    """An entry without its texts: what a list, a link and the model's list need."""

    id: str
    group: str | None
    name: dict[str, str]
    brief: str = ""
    image: str = ""
    keywords: dict[str, str] | None = None

    def label(self, language: str) -> str:
        return localized(self.name, language, self.id)

    def public(self) -> dict:
        """As a front end gets it: without ``brief``, which is the prompt's."""
        return {
            "id": self.id,
            "group": self.group,
            "name": self.name,
            "image": self.image,
            "keywords": self.keywords or {},
        }


def parse_library(data: Any) -> LibraryDocument:
    """Validate a decoded document. Raises ReadingLibraryError."""
    if isinstance(data, str | bytes):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise ReadingLibraryError(f"not JSON: {e}") from None
    if not isinstance(data, dict):
        raise ReadingLibraryError("a reading library is a JSON object")
    if data.get("format") != FORMAT:
        raise ReadingLibraryError(f'"format" must be "{FORMAT}"')
    try:
        return LibraryDocument.model_validate(data)
    except ValidationError as e:
        errors = e.errors(include_url=False, include_context=False)
        first = errors[0] if errors else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise ReadingLibraryError(f"{where}: {first.get('msg', 'invalid')}", errors) from None


def mismatches(document: LibraryDocument, frame: LibrarySpec | None) -> list[str]:
    """What of the document the spec's library does not know: such a text or group is not
    shown. A warning, not an error, since the two are replaced one after the other."""
    if frame is None:
        return [f"the reading spec has no library {document.id!r} yet"]
    groups = {g.id for g in frame.groups}
    sections = {s.key for s in frame.sections}
    out = []
    if groups:
        unknown = sorted({str(e.group) for e in document.entries if e.group not in groups})
        if unknown:
            out.append(f"groups the spec does not have: {', '.join(unknown)}")
    unknown = sorted({k for e in document.entries for k in e.texts if k not in sections})
    if unknown:
        out.append(f"texts the spec has no section for: {', '.join(unknown)}")
    return out


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def _cache_key(profile_id: str, library: str) -> str:
    return f"{_CACHE_PREFIX}:{profile_id}:{library}"


def _head_dict(entry: EntrySpec) -> dict:
    return entry.model_dump(mode="json", exclude={"id", "group", "texts"})


def _head(entry_id: str, group: str | None, raw: str) -> EntryHead:
    data = json.loads(raw)
    return EntryHead(
        id=entry_id,
        group=group,
        name=data["name"],
        brief=data.get("brief") or "",
        image=data.get("image") or "",
        keywords=data.get("keywords") or {},
    )


async def save_library(
    data: Any, *, profile_id: str, updated_by: str | None = None, redis=None
) -> LibraryDocument:
    """Validate a library and put it in the place of the profile's one with its id, in one
    transaction. Raises ReadingLibraryError; an invalid document changes nothing."""
    document = parse_library(data)
    rows = [
        {
            "profile_id": profile_id,
            "library": document.id,
            "entry_id": e.id,
            "ordinal": n,
            "group_id": e.group,
            "head_json": json.dumps(_head_dict(e), ensure_ascii=False),
            "texts_json": json.dumps(e.texts, ensure_ascii=False),
            "updated_by": updated_by,
        }
        for n, e in enumerate(document.entries)
    ]
    async with session_scope() as db:
        await db.execute(
            sa_delete(ReadingEntry).where(
                ReadingEntry.profile_id == profile_id, ReadingEntry.library == document.id
            )
        )
        await db.execute(sa_insert(ReadingEntry), rows)
    if redis is not None:
        try:
            await redis.delete(_cache_key(profile_id, document.id))
        except Exception as e:  # pragma: no cover - best-effort, it expires by itself
            log.warning("reading_library_cache_invalidate_failed", error=str(e))
    log.info("reading_library_saved", profile_id=profile_id, library=document.id, entries=len(rows))
    return document


async def load_heads(redis, profile_id: str, library: str | None) -> list[EntryHead]:
    """The library's entries in order, without their texts. Redis-cached; never raises:
    a reading without its list is still a reading."""
    if not library:
        return []
    key = _cache_key(profile_id, library)
    if redis is not None:
        try:
            cached = await redis.get(key)
            if cached is not None:
                return [_head(i, g, raw) for i, g, raw in json.loads(_decode(cached))]
        except Exception as e:  # pragma: no cover - cache is best-effort
            log.warning("reading_library_cache_read_failed", error=str(e))
    try:
        async with session_scope() as db:
            rows = (
                await db.execute(
                    select(ReadingEntry.entry_id, ReadingEntry.group_id, ReadingEntry.head_json)
                    .where(ReadingEntry.profile_id == profile_id, ReadingEntry.library == library)
                    .order_by(ReadingEntry.ordinal)
                )
            ).all()
        heads = [_head(i, g, raw) for i, g, raw in rows]
    except Exception as e:
        log.warning(
            "reading_library_load_failed", profile_id=profile_id, library=library, error=str(e)
        )
        return []
    if redis is not None:
        try:
            await redis.set(key, json.dumps([list(r) for r in rows]), ex=_CACHE_TTL_SECONDS)
        except Exception as e:  # pragma: no cover
            log.warning("reading_library_cache_write_failed", error=str(e))
    return heads


async def get_entry(profile_id: str, library: str, entry_id: str) -> dict | None:
    """One entry as a front end gets it, its texts included; None when there is none."""
    async with session_scope() as db:
        row = (
            await db.execute(
                select(
                    ReadingEntry.group_id, ReadingEntry.head_json, ReadingEntry.texts_json
                ).where(
                    ReadingEntry.profile_id == profile_id,
                    ReadingEntry.library == library,
                    ReadingEntry.entry_id == entry_id,
                )
            )
        ).first()
    if row is None:
        return None
    return {**_head(entry_id, row[0], row[1]).public(), "texts": json.loads(row[2])}
