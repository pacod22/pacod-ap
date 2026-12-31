"""Readings — the API of the agents with ``ui_kind='reading'``.

    GET    /api/v1/reading-spec                    the agent's reading spec (no prompts)
    GET    /api/v1/public/reading-spec/{id}        ditto, a released agent's (NO AUTH)
    GET    /api/v1/reading-library/{lib}           a library of the spec: its entries' heads
    GET    /api/v1/reading-library/{lib}/{entry}   one entry, with its texts
    POST   /api/v1/readings                        upload photos (or a draw), create a draft
    POST   /api/v1/readings/{id}/interpret         SSE: read them (the one LLM call)
    GET    /api/v1/readings                        the caller's archive
    GET    /api/v1/readings/{id}                   one reading
    DELETE /api/v1/readings/{id}                   forget it (rows + files)
    GET    /api/v1/readings/{id}/photos/{slot}     photo bytes
    POST   /api/v1/readings/{id}/audio             speak it
    GET    /api/v1/readings/{id}/audio             audio bytes
    POST   /api/v1/readings/{id}/share             mint a public link
    DELETE /api/v1/readings/{id}/share             revoke it
    GET    /api/v1/public/readings/{slug}          the public link (NO AUTH)
    GET    /api/v1/public/readings/{slug}/photo    ditto, cover photo
    GET    /api/v1/public/readings/{slug}/audio    ditto, audio

The guard chain mirrors ``routes_chat.py``: authenticate → resolve **and
authorize** the profile → require it to be a reading agent → quota. The
``/public/*`` routes are the deliberate exception: they authenticate nothing.
The shared readings authorize on possession of an unguessable slug, which is why
they are a separate path prefix (the frontend proxy allow-lists it) and why they
expose only the cover photo rather than every photo of a reading. The public
spec is what a reading site shows a visitor before sign-in (its door wears the
agent's look and words): only a released reading agent's, and only the part a
signed-in user's front end gets anyway, never the prompts.

What a reading agent reads, and how it words it, is its reading spec
(``app/readings/spec.py``): the kinds and their photo slots, the prompts, the
waiting-screen lines, the themes and the API's texts.

The paths, fields, events and status codes are a contract with the native app
that calls them (through the edge's ``/native/api/*``): change them only by adding.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy import update as sa_update
from sse_starlette.sse import EventSourceResponse

from app.agent_editor.effective import (
    EffectiveAgent,
    NoDevDeployment,
    NotReleased,
    resolve_effective_agent,
    resolve_for_version,
    turn_variant,
)
from app.api.dependencies import get_auth_guard, get_llm_client, get_quota_guard, get_redis
from app.core.db import session_scope
from app.core.db_models import Reading, ReadingPhoto
from app.core.exceptions import (
    AuthenticationError,
    QuotaExceededError,
    RateLimitError,
    UpstreamError,
    user_message_md,
)
from app.core.logging import get_logger
from app.core.metrics import record_guard_rejection
from app.guards.auth import AuthGuard
from app.guards.quota import QuotaGuard
from app.readings import contract, drawn, images, interpret, library, storage, tts
from app.readings.config import ReadingConfig, get_reading_config
from app.readings.messages import (
    DEFAULT_LANGUAGE,
    already_read_line,
    language_name,
    pick_language,
    reading_error,
    reading_message,
    request_language,
    stage_script,
)
from app.readings.spec import LoadedSpec, ReadingSpec, load_spec, localized, prompt_for
from app.services.audit import record_audit, record_usage_events
from app.services.debug_audit import debug_scope, is_debug_audit_enabled, record_debug_interaction
from app.services.llm_client import usage_scope
from app.services.profiles import (
    ProfileAccessError,
    ProfileContext,
    get_profile,
    resolve_profile_id,
)
from app.services.user_activity import record_activity

router = APIRouter(prefix="/api/v1", tags=["readings"])
log = get_logger(__name__)

_http_bearer = HTTPBearer(auto_error=False)


# --------------------------------------------------------------------------- #
# Response models
# --------------------------------------------------------------------------- #
class PhotoOut(BaseModel):
    slot: int
    label: str | None = None
    width: int
    height: int
    quality: dict | None = None


class RefusalOut(BaseModel):
    """Why the reader turned the photo down: ``reason`` is the key of one of the kind's
    refusals (its ``text`` is in the spec; "" when none fits), ``detail`` what it saw."""

    reason: str
    detail: str = ""


class DrawnOut(BaseModel):
    """One thing of a reading that was drawn on the screen (``drawn.py``)."""

    position: str
    entry: str
    reversed: bool = False


class ReadingOut(BaseModel):
    id: str
    profile_id: str
    kind: str
    status: str
    language: str
    question: str | None = None
    title: str | None = None
    result: dict | None = None
    photos: list[PhotoOut] = []
    audio_status: str | None = None
    share_slug: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    error: str | None = None
    # Set on a ``failed`` reading whose photo was refused; ``error`` is then its code.
    refusal: RefusalOut | None = None
    # Set on a reading that was drawn, not photographed: what lies where. Its photo is
    # then the front end's picture of the draw.
    drawn: list[DrawnOut] | None = None


class ShareOut(BaseModel):
    share_slug: str
    url_path: str


class PublicReadingOut(BaseModel):
    """The share view. Deliberately narrower than ReadingOut: no owner, no
    question (it may be personal), no photo list — just the reading itself, and
    what the share page needs to show it as its agent does (the kind's label, the
    themes' labels and colours, the look)."""

    kind: str
    language: str
    title: str | None = None
    result: dict | None = None
    has_audio: bool = False
    created_at: datetime
    # Drawn on the screen: the photo is a picture of the draw.
    drawn: bool = False
    kind_label: str | None = None
    themes: list[dict] = []
    look: dict | None = None
    # The agent's UI texts (its spec's ``texts``, the kind's own over them) in the
    # reading's language: the share page speaks in the agent's voice too.
    texts: dict[str, str] = {}


class ReadingSpecOut(BaseModel):
    """What a reading front end needs to drive an agent: its spec without the
    prompts, and the switches it shows or hides buttons by."""

    profile_id: str
    spec: dict | None = None
    max_photos: int
    max_upload_mb: int
    tts_enabled: bool
    share_enabled: bool


class LibraryEntryOut(BaseModel):
    id: str
    group: str | None = None
    name: dict[str, str]
    image: str = ""
    keywords: dict[str, str] = {}
    # By the key of the library's sections; only of a single entry, not in a list.
    texts: dict[str, dict[str, str]] | None = None


class LibraryOut(BaseModel):
    """A library of the agent's spec: its frame (as in the spec) and its entries."""

    profile_id: str
    library: dict
    entries: list[LibraryEntryOut]


class LibraryEntryPageOut(BaseModel):
    profile_id: str
    library: dict
    entry: LibraryEntryOut


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #
async def _authenticate(credentials, auth: AuthGuard, lang: str = DEFAULT_LANGUAGE):
    authorization = f"Bearer {credentials.credentials}" if credentials else None
    try:
        return await auth.authenticate(authorization)
    except AuthenticationError as e:
        record_guard_rejection("auth")
        raise reading_error(401, e.code, lang) from e


async def _resolve_reading_profile(
    profile_id: str | None, user, redis, language: str | None = None, variant: str = "prod"
) -> ProfileContext:
    """Resolve + authorize the profile, then require it to be a reading agent.

    The second check matters as much as the first: a chat profile has no reading
    prompts and no reading config, so letting one through here would produce a
    confident reading from an agent nobody configured for it.
    """
    try:
        profile = await resolve_profile_id(
            profile_id,
            user_id=user.user_id,
            is_admin=user.is_admin(),
            redis=redis,
            variant=variant,
        )
    except ProfileAccessError as e:
        record_guard_rejection("profile")
        log.info(
            "reading_profile_denied", user_id=user.user_id, requested=profile_id, reason=str(e)
        )
        raise HTTPException(
            status_code=403,
            detail={
                "code": "profile_forbidden",
                "message": user_message_md("profile_forbidden", language or DEFAULT_LANGUAGE),
            },
        ) from e
    if not profile.is_reading:
        raise reading_error(400, "not_a_reading_profile", language or DEFAULT_LANGUAGE)
    return profile


async def _row_agent(row: Reading, redis) -> EffectiveAgent:
    """The config a stored reading was created under (agent-editor version
    pinned at upload; NULL = the legacy config)."""
    profile = await get_profile(row.profile_id, redis=redis)
    if profile is None:
        raise reading_error(404, "not_found", DEFAULT_LANGUAGE, key="reading_not_found")
    variant = "dev" if row.agent_variant == "dev" else "prod"
    return await resolve_for_version(profile, row.agent_version_id, variant, redis=redis)


async def _reading_config(agent: EffectiveAgent, redis, profile_id: str) -> ReadingConfig:
    return agent.reading or await get_reading_config(redis, profile_id=profile_id)


def _require_spec(loaded: LoadedSpec, lang: str) -> ReadingSpec:
    if loaded.spec is None:
        raise reading_error(409, "reading_not_configured", lang)
    return loaded.spec


class _PhotosGoneError(UpstreamError):
    """The draft's photo files were reaped or lost before interpretation."""


async def _quota(
    quota_guard: QuotaGuard,
    user_id: str,
    *,
    reserve: bool,
    profile_id: str | None = None,
    lang: str = DEFAULT_LANGUAGE,
) -> None:
    """Apply the quota guard.

    ONE reading must cost ONE credit, but a reading spans two requests: the
    upload and the interpretation. So only ``/interpret`` reserves
    (``reserve=True``); the upload takes the throttle-only path, which still
    bounds an upload loop and still refuses a user who is already out of credits,
    without spending a second one.
    """
    try:
        if reserve:
            await quota_guard.check_and_reserve(user_id, profile_id=profile_id)
        else:
            await quota_guard.check_throttle(user_id, profile_id=profile_id)
    except (QuotaExceededError, RateLimitError) as e:
        record_guard_rejection("rate_limit" if isinstance(e, RateLimitError) else "quota")
        raise reading_error(e.http_status, e.code, lang) from e


async def _load_owned(reading_id: str, user, lang: str = DEFAULT_LANGUAGE) -> Reading:
    """Fetch a reading the caller is allowed to see (its owner, or any admin)."""
    async with session_scope() as db:
        row = (
            await db.execute(select(Reading).where(Reading.id == reading_id))
        ).scalar_one_or_none()
    if row is None:
        raise reading_error(404, "not_found", lang, key="reading_not_found")
    if row.user_id != user.user_id and not user.is_admin():
        # 404 rather than 403: whether a given id exists is not the caller's business.
        raise reading_error(404, "not_found", lang, key="reading_not_found")
    return row


# --------------------------------------------------------------------------- #
# Serialisation
# --------------------------------------------------------------------------- #
def _result_of(row: Reading) -> dict | None:
    if not row.result_json:
        return None
    try:
        return json.loads(row.result_json)
    except json.JSONDecodeError:  # pragma: no cover - written by us, always valid
        return None


def _to_out(row: Reading, photos: list[ReadingPhoto]) -> ReadingOut:
    refusal = contract.decode_refusal(row.error)
    return ReadingOut(
        id=row.id,
        profile_id=row.profile_id,
        kind=row.kind,
        status=row.status,
        language=row.language,
        question=row.question,
        title=row.title,
        result=_result_of(row),
        photos=[
            PhotoOut(
                slot=p.slot,
                label=p.label,
                width=p.width,
                height=p.height,
                quality=json.loads(p.quality_json) if p.quality_json else None,
            )
            for p in sorted(photos, key=lambda p: p.slot)
        ],
        audio_status=row.audio_status,
        share_slug=row.share_slug,
        created_at=row.created_at,
        completed_at=row.completed_at,
        error=contract.REFUSED_CODE if refusal else row.error,
        refusal=RefusalOut(reason=refusal.reason, detail=refusal.detail) if refusal else None,
        drawn=drawn.stored(row.drawn_json),
    )


async def _photos_of(reading_id: str) -> list[ReadingPhoto]:
    async with session_scope() as db:
        return list(
            (await db.execute(select(ReadingPhoto).where(ReadingPhoto.reading_id == reading_id)))
            .scalars()
            .all()
        )


# --------------------------------------------------------------------------- #
# The agent's reading spec
# --------------------------------------------------------------------------- #
async def _spec_out(profile: ProfileContext, variant: str, redis) -> ReadingSpecOut:
    try:
        agent = await resolve_effective_agent(profile, turn_variant(profile, variant), redis=redis)
    except (NotReleased, NoDevDeployment):
        agent = None
    cfg = (
        await _reading_config(agent, redis, profile.id)
        if agent is not None
        else await get_reading_config(redis, profile_id=profile.id)
    )
    spec = (await load_spec(redis, profile.id)).spec
    return ReadingSpecOut(
        profile_id=profile.id,
        spec=spec.public_view() if spec else None,
        max_photos=cfg.max_photos,
        max_upload_mb=cfg.max_upload_mb,
        tts_enabled=cfg.tts_enabled,
        share_enabled=cfg.share_enabled,
    )


@router.get("/reading-spec", response_model=ReadingSpecOut)
async def get_reading_spec(
    profile_id: str | None = Query(None),
    agent_variant: str = Query("prod"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """The reading agent's spec for a front end: kinds, slots, texts, themes and
    look, never the prompts. ``spec`` is null for an agent that has none yet."""
    user = await _authenticate(credentials, auth, lang)
    variant = "dev" if agent_variant == "dev" else "prod"
    profile = await _resolve_reading_profile(profile_id, user, quota_guard.redis, lang, variant)
    return await _spec_out(profile, variant, quota_guard.redis)


@router.get("/public/reading-spec/{profile_id}", response_model=ReadingSpecOut)
async def get_public_reading_spec(
    profile_id: str,
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """A released reading agent's spec, as ``/reading-spec`` gives it, to anyone
    (NO AUTH): a reading site's door, before sign-in. Its released (prod) version
    only; an agent that is unknown, inactive, still in development or not a
    reading agent is 404, whichever it is."""
    profile = await get_profile(profile_id, redis=quota_guard.redis)
    if profile is None or not profile.is_user_visible or not profile.is_reading:
        raise reading_error(404, "not_found", lang, key="agent_not_found")
    return await _spec_out(profile, "prod", quota_guard.redis)


# --------------------------------------------------------------------------- #
# The spec's libraries
# --------------------------------------------------------------------------- #
async def _library_frame(
    library_id: str, profile_id: str | None, agent_variant: str, credentials, auth, lang, redis
) -> tuple[ProfileContext, dict]:
    """The caller's reading agent and the frame of its library, or 404. The spec decides
    which libraries there are: entries stored for one it no longer names are not served."""
    user = await _authenticate(credentials, auth, lang)
    variant = "dev" if agent_variant == "dev" else "prod"
    profile = await _resolve_reading_profile(profile_id, user, redis, lang, variant)
    spec = (await load_spec(redis, profile.id)).spec
    frame = spec.library(library_id) if spec else None
    if frame is None:
        raise reading_error(404, "not_found", lang, key="library_not_found", spec=spec)
    return profile, frame.model_dump(mode="json")


@router.get("/reading-library/{library_id}", response_model=LibraryOut)
async def get_library(
    library_id: str,
    profile_id: str | None = Query(None),
    agent_variant: str = Query("prod"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """A library to browse: every entry's name, picture and keywords. No LLM call, so no
    quota: reading about a thing costs nothing."""
    profile, frame = await _library_frame(
        library_id, profile_id, agent_variant, credentials, auth, lang, quota_guard.redis
    )
    heads = await library.load_heads(quota_guard.redis, profile.id, library_id)
    return LibraryOut(
        profile_id=profile.id,
        library=frame,
        entries=[LibraryEntryOut(**h.public()) for h in heads],
    )


@router.get("/reading-library/{library_id}/{entry_id}", response_model=LibraryEntryPageOut)
async def get_library_entry(
    library_id: str,
    entry_id: str,
    profile_id: str | None = Query(None),
    agent_variant: str = Query("prod"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    profile, frame = await _library_frame(
        library_id, profile_id, agent_variant, credentials, auth, lang, quota_guard.redis
    )
    entry = await library.get_entry(profile.id, library_id, entry_id)
    if entry is None:
        raise reading_error(404, "not_found", lang, key="entry_not_found")
    return LibraryEntryPageOut(profile_id=profile.id, library=frame, entry=LibraryEntryOut(**entry))


# --------------------------------------------------------------------------- #
# Upload
# --------------------------------------------------------------------------- #
@router.post("/readings", response_model=ReadingOut, status_code=201)
async def create_reading(
    kind: str = Form(...),
    profile_id: str | None = Form(None),
    agent_variant: str = Form("prod"),
    language: str = Form("en"),
    question: str | None = Form(None),
    drawn_things: str | None = Form(None, alias="drawn"),
    files: list[UploadFile] = File(...),
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """Store the photos and open a draft reading.

    The throttle is checked here as well as at interpret time: without it an
    upload loop could fill the volume without ever spending a reading credit.
    Drafts that are never interpreted are reaped (see ``reap_readings``).

    ``drawn`` (JSON, ``app/readings/drawn.py``) says what was drawn on the screen, for a
    kind with a ``draw``. The one file is then the front end's picture of it, stored as
    the reading's photo and never read.
    """
    lang = pick_language(language, lang)
    user = await _authenticate(credentials, auth, lang)
    variant = "dev" if agent_variant == "dev" else "prod"
    profile = await _resolve_reading_profile(profile_id, user, quota_guard.redis, lang, variant)
    try:
        variant = turn_variant(profile, variant)
        agent = await resolve_effective_agent(profile, variant, redis=quota_guard.redis)
    except NotReleased as e:
        raise HTTPException(status_code=409, detail={"code": "not_released"}) from e
    except NoDevDeployment as e:
        raise HTTPException(status_code=409, detail={"code": "no_dev_deployment"}) from e
    await _quota(quota_guard, user.user_id, reserve=False, profile_id=profile.id, lang=lang)

    spec = _require_spec(await load_spec(quota_guard.redis, profile.id), lang)
    kind_spec = spec.kind(kind)
    if kind_spec is None:
        raise reading_error(400, "bad_kind", lang, spec=spec, kinds=", ".join(spec.kind_ids))
    cfg = await _reading_config(agent, quota_guard.redis, profile.id)
    if not files:
        raise reading_error(400, "no_photos", lang, spec=spec)
    if len(files) > cfg.max_photos:
        raise reading_error(400, "too_many_photos", lang, spec=spec, max_photos=cfg.max_photos)
    things = None
    if drawn_things:
        entries = await library.load_heads(quota_guard.redis, profile.id, kind_spec.library)
        try:
            things = drawn.parse(drawn_things, kind_spec, entries)
            if len(files) != 1:
                raise drawn.BadDrawError("one picture of the draw")
        except drawn.BadDrawError as e:
            log.info("reading_draw_refused", kind=kind, error=str(e))
            raise reading_error(400, "bad_draw", lang, spec=spec) from None

    from app.core.config import get_settings

    settings = get_settings()
    reading_id = uuid.uuid4().hex
    labels = [slot.label for slot in kind_spec.slots]
    stored: list[dict] = []

    try:
        for slot, upload in enumerate(files):
            raw = await upload.read()
            if len(raw) > cfg.max_upload_mb * 1024 * 1024:
                raise reading_error(
                    413, "photo_too_large", lang, spec=spec, max_mb=cfg.max_upload_mb
                )
            try:
                # Pillow decode/resize/re-encode of a 12 MP photo takes long enough
                # to stall every in-flight chat stream if run on the event loop.
                norm = await asyncio.to_thread(
                    images.normalise,
                    raw,
                    max_px=settings.reading_max_image_px,
                    quality=settings.reading_jpeg_quality,
                )
            except images.UnreadableImageError:
                raise reading_error(400, "unreadable_photo", lang, spec=spec, n=slot + 1) from None
            path = storage.photo_path(profile.id, reading_id, slot)
            await asyncio.to_thread(storage.write_bytes, path, norm.data)
            quality = await asyncio.to_thread(images.score_quality, norm.data)
            stored.append(
                {
                    "slot": slot,
                    "label": labels[slot] if slot < len(labels) else None,
                    "path": str(path),
                    "bytes": len(norm.data),
                    "width": norm.width,
                    "height": norm.height,
                    "sha256": norm.sha256,
                    "quality": quality.as_dict(),
                }
            )
    except Exception:
        # Never leave half an upload on disk.
        storage.delete_reading(profile.id, reading_id)
        raise

    now = datetime.now(UTC)
    async with session_scope() as db:
        db.add(
            Reading(
                id=reading_id,
                profile_id=profile.id,
                user_id=user.user_id,
                kind=kind,
                status="draft",
                language=(language or "en")[:8],
                question=(question or None),
                drawn_json=drawn.encode(things) if things else None,
                created_at=now,
                agent_variant=variant,
                agent_version_id=agent.version_id,
            )
        )
        await db.flush()
        for s in stored:
            db.add(
                ReadingPhoto(
                    reading_id=reading_id,
                    profile_id=profile.id,
                    slot=s["slot"],
                    label=s["label"],
                    path=s["path"],
                    bytes=s["bytes"],
                    width=s["width"],
                    height=s["height"],
                    sha256=s["sha256"],
                    quality_json=json.dumps(s["quality"]),
                    created_at=now,
                )
            )

    log.info(
        "reading_created",
        reading_id=reading_id,
        profile_id=profile.id,
        user_id=user.user_id,
        kind=kind,
        photos=len(stored),
        drawn=things is not None,
    )
    return ReadingOut(
        id=reading_id,
        profile_id=profile.id,
        kind=kind,
        status="draft",
        language=(language or "en")[:8],
        question=question or None,
        photos=[
            PhotoOut(
                slot=s["slot"],
                label=s["label"],
                width=s["width"],
                height=s["height"],
                quality=s["quality"],
            )
            for s in stored
        ],
        created_at=now,
        drawn=[DrawnOut(**asdict(t)) for t in things] if things else None,
    )


# --------------------------------------------------------------------------- #
# Interpret (the reading itself)
# --------------------------------------------------------------------------- #
@router.post("/readings/{reading_id}/interpret")
async def interpret_reading(
    reading_id: str,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """Read the photos. SSE: ``stage`` … then ``result`` and ``done``.

    Guards run before the stream opens so a rejection is a real HTTP status; once
    the stream is live, failures arrive as an ``error`` event. So does a photo the
    reader turns down (code ``photo_refused``, with ``reason`` and ``detail``): the call
    was made, so it is paid for like a reading, but it is not one.

    A reading that was drawn (``drawn.py``) is read from its draw: the call carries no
    picture, and there is nothing to turn down.
    """
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    profile = await _resolve_reading_profile(
        row.profile_id,
        user,
        quota_guard.redis,
        lang,
        "dev" if row.agent_variant == "dev" else "prod",
    )

    loaded = await load_spec(quota_guard.redis, profile.id)
    spec = loaded.spec
    if row.status == "ready":
        # Idempotent: re-asking for an answer already paid for just returns it.
        return EventSourceResponse(_replay(row, lang, spec))
    if row.status == "failed" and (refusal := contract.decode_refusal(row.error)) is not None:
        # Idempotent too: the same photo would be refused again, for another credit.
        return EventSourceResponse(_replay_refusal(refusal, row.kind, lang, spec))
    if row.status == "processing":
        raise reading_error(409, "already_processing", lang, spec=spec)
    spec = _require_spec(loaded, lang)
    kind_spec = spec.kind(row.kind)
    if kind_spec is None:
        # The kind was taken out of the spec after this draft was uploaded.
        raise reading_error(400, "bad_kind", lang, spec=spec, kinds=", ".join(spec.kind_ids))

    entries = await library.load_heads(quota_guard.redis, profile.id, kind_spec.library)
    things = None
    if row.drawn_json:
        # Checked again: the spec and its library may have changed since. Before the credit,
        # because nothing can be read without the entries.
        try:
            things = drawn.parse(row.drawn_json, kind_spec, entries)
        except drawn.BadDrawError as e:
            log.warning("reading_draw_stale", reading_id=reading_id, error=str(e))
            raise reading_error(400, "bad_draw", lang, spec=spec) from None

    # The credit is spent here, and only here — one reading, one credit.
    await _quota(quota_guard, user.user_id, reserve=True, profile_id=profile.id, lang=lang)
    photos = [] if things else await _photos_of(reading_id)
    if not photos and not things:
        raise reading_error(400, "no_photos", lang, spec=spec, key="reading_has_no_photos")

    # The version pinned at upload, not whatever is deployed now.
    agent = await _row_agent(row, quota_guard.redis)
    cfg = await _reading_config(agent, quota_guard.redis, profile.id)
    runtime = agent.runtime
    vision = cfg.vision(runtime)
    # The language the reading is written in, and the prompt that is written in it.
    written_in = pick_language(row.language, DEFAULT_LANGUAGE)
    prompt = prompt_for(loaded, kind_spec, written_in, cfg.prompts)
    system = interpret.system_prompt(
        prompt.template,
        photo_plan=(
            drawn.photo_plan(kind_spec, prompt.language)
            if things
            else kind_spec.photo_plans.get(prompt.language or "") or kind_spec.photo_plan
        ),
        language=written_in,
        question=row.question,
        contract=(
            drawn.drawn_block(kind_spec, things, entries)
            if things
            else contract.contract_block(kind_spec, entries, language_name(written_in))
        ),
        prompt_language=prompt.language,
    )
    model = vision.model
    debug_enabled = await is_debug_audit_enabled(redis=quota_guard.redis)
    # A replay (above) is not a new reading; this is the paid interpretation.
    await record_activity(
        user.user_id,
        "reading",
        profile_id=profile.id,
        detail={"reading_id": reading_id, "kind": row.kind},
    )

    async def event_stream() -> AsyncIterator[dict]:
        started = datetime.now(UTC)
        await _set_status(reading_id, "processing")
        # One Debug Console flow per reading (turn_id = reading_id). The vision
        # call auto-records inside this scope; images are redacted by LLMClient.
        with debug_scope(
            reading_id, user.user_id, reading_id, debug_enabled, profile_id=profile.id
        ):
            try:
                await record_debug_interaction(
                    kind="decision",
                    name="reading_interpret",
                    request={
                        "kind": row.kind,
                        "photos": len(photos),
                        **({"drawn": drawn.stored(row.drawn_json)} if things else {}),
                        "language": row.language,
                        "question": row.question,
                        "model": model,
                    },
                )
                # The reader's voice while the one upstream call runs (15–40 s).
                # Percentages are honest about ordering, not about progress.
                for pct, line in stage_script(spec, row.kind, lang):
                    yield {
                        "event": "stage",
                        "data": json.dumps({"pct": pct, "line": line}, ensure_ascii=False),
                    }

                inputs = []
                for p in sorted(photos, key=lambda p: p.slot):
                    data = await asyncio.to_thread(
                        storage.read_bytes, storage.photo_path(profile.id, reading_id, p.slot)
                    )
                    if data:
                        inputs.append(
                            interpret.ReadingPhotoInput(
                                slot=p.slot,
                                label=p.label or f"photo {p.slot}",
                                data=data,
                                mime=p.mime,
                            )
                        )
                if not inputs and not things:
                    raise _PhotosGoneError("The photographs are no longer on file")

                with usage_scope() as usage:
                    raw = await get_llm_client().chat_json(
                        model=model,
                        system=system,
                        user_content=interpret.build_user_content(inputs),
                        purpose="reading_vision",
                        max_tokens=vision.max_tokens,
                        temperature=vision.temperature,
                        **vision.extras(),
                    )
                    answer = interpret.parse_result(raw)
                    if things:
                        verdict = contract.Verdict(seen=drawn.seen(things))
                        answer["symbols"] = drawn.symbols(
                            kind_spec, things, entries, answer.get("symbols")
                        )
                    else:
                        verdict = contract.judge(kind_spec, answer)
                    total = usage.total()
                    await record_usage_events(
                        user_id=user.user_id,
                        session_id=reading_id,
                        turn_id=reading_id,
                        accumulator=usage,
                        profile_id=profile.id,
                    )
                await quota_guard.record_token_usage(
                    user.user_id, total.input_tokens + total.output_tokens
                )

                completed = datetime.now(UTC)
                if verdict.refusal is not None:
                    yield await _refuse(
                        row,
                        verdict.refusal,
                        spec=spec,
                        lang=lang,
                        user_id=user.user_id,
                        model=model,
                        photos=len(inputs),
                        cost_usd=total.cost_usd,
                        started=started,
                        completed=completed,
                    )
                    return

                result = interpret.normalise_result(
                    answer,
                    photo_count=len(inputs),
                    theme_keys=spec.theme_keys,
                    entries=entries,
                    seen=verdict.seen,
                    language=written_in,
                )
                async with session_scope() as db:
                    await db.execute(
                        sa_update(Reading)
                        .where(Reading.id == reading_id)
                        .values(
                            status="ready",
                            model=model,
                            title=result.get("title") or None,
                            narrative=interpret.narrative_text(result),
                            result_json=json.dumps(result, ensure_ascii=False),
                            cost_usd=total.cost_usd,
                            completed_at=completed,
                            error=None,
                        )
                    )
                await record_audit(
                    user_id=user.user_id,
                    session_id=reading_id,
                    profile_id=profile.id,
                    event_type="reading_completed",
                    detail=json.dumps(
                        {
                            "kind": row.kind,
                            "photos": len(inputs),
                            "model": model,
                            **({"drawn": True} if things else {}),
                        }
                    ),
                    turn_id=reading_id,
                    response=(result.get("title") or "")[:8000],
                    duration_ms=int((completed - started).total_seconds() * 1000),
                )
                log.info(
                    "reading_completed",
                    reading_id=reading_id,
                    profile_id=profile.id,
                    model=model,
                    symbols=len(result.get("symbols") or []),
                    cost_usd=total.cost_usd,
                )
                yield {
                    "event": "result",
                    "data": json.dumps({"id": reading_id, "result": result}, ensure_ascii=False),
                }
                yield {
                    "event": "done",
                    "data": json.dumps(
                        {
                            "id": reading_id,
                            "tokens": total.input_tokens + total.output_tokens,
                            "cost_usd": round(total.cost_usd, 6),
                        }
                    ),
                }
            except (asyncio.CancelledError, GeneratorExit):
                # The client went away mid-reading. Without this the row stayed
                # `processing` forever: a retry 409'd, the credit was already spent,
                # and the reaper eventually deleted the photos as an abandoned draft.
                with contextlib.suppress(
                    Exception
                ):  # pragma: no cover - best-effort during teardown
                    await _set_status(reading_id, "failed", error="client disconnected")
                log.info("reading_cancelled", reading_id=reading_id)
                raise
            except Exception as e:
                if isinstance(e, _PhotosGoneError):
                    key = "photos_missing"
                elif isinstance(e, UpstreamError):
                    key = "upstream_error"
                else:
                    key = "reading_failed"
                message = reading_message(key, lang, spec)
                await _set_status(reading_id, "failed", error=str(e)[:2000])
                log.warning("reading_failed", reading_id=reading_id, error=str(e))
                await record_debug_interaction(
                    kind="decision", name="reading_failed", error=str(e)[:2000]
                )
                yield {
                    "event": "error",
                    "data": json.dumps({"code": "reading_failed", "message": message}),
                }

    return EventSourceResponse(event_stream())


async def _replay(
    row: Reading, lang: str = DEFAULT_LANGUAGE, spec: ReadingSpec | None = None
) -> AsyncIterator[dict]:
    """Re-emit an already-finished reading in the same event shape."""
    yield {
        "event": "stage",
        "data": json.dumps({"pct": 100, "line": already_read_line(spec, lang)}, ensure_ascii=False),
    }
    yield {
        "event": "result",
        "data": json.dumps({"id": row.id, "result": _result_of(row)}, ensure_ascii=False),
    }
    yield {"event": "done", "data": json.dumps({"id": row.id, "cached": True})}


async def _refuse(
    row: Reading,
    refusal: contract.Refusal,
    *,
    spec: ReadingSpec,
    lang: str,
    user_id: str,
    model: str,
    photos: int,
    cost_usd: float,
    started: datetime,
    completed: datetime,
) -> dict:
    """Close a reading whose photo was turned down, and return the event that says so.

    The row is ``failed`` with the refusal in ``error`` (no new column, and the reaper
    clears its photos with the other failed ones). Its own audit event: a refusal is not
    a completed reading, and the usage reports count those."""
    async with session_scope() as db:
        await db.execute(
            sa_update(Reading)
            .where(Reading.id == row.id)
            .values(
                status="failed",
                model=model,
                cost_usd=cost_usd,
                completed_at=completed,
                error=contract.encode_refusal(refusal),
            )
        )
    detail = {"kind": row.kind, "photos": photos, "model": model, "reason": refusal.reason}
    await record_audit(
        user_id=user_id,
        session_id=row.id,
        profile_id=row.profile_id,
        event_type="reading_refused",
        detail=json.dumps(detail),
        turn_id=row.id,
        response=refusal.detail,
        duration_ms=int((completed - started).total_seconds() * 1000),
    )
    await record_debug_interaction(
        kind="decision",
        name="reading_refused",
        response={"reason": refusal.reason, "detail": refusal.detail},
    )
    log.info(
        "reading_refused",
        reading_id=row.id,
        profile_id=row.profile_id,
        kind=row.kind,
        reason=refusal.reason,
        cost_usd=cost_usd,
    )
    return _refusal_event(refusal, row.kind, lang, spec)


def _refusal_event(
    refusal: contract.Refusal, kind: str, lang: str, spec: ReadingSpec | None
) -> dict:
    kind_spec = spec.kind(kind) if spec else None
    worded = kind_spec.refusal(refusal.reason) if kind_spec else None
    message = localized(worded.text, lang) if worded else ""
    return {
        "event": "error",
        "data": json.dumps(
            {
                "code": contract.REFUSED_CODE,
                "message": message or reading_message("photo_refused", lang, spec),
                "reason": refusal.reason,
                "detail": refusal.detail,
            },
            ensure_ascii=False,
        ),
    }


async def _replay_refusal(
    refusal: contract.Refusal, kind: str, lang: str, spec: ReadingSpec | None
) -> AsyncIterator[dict]:
    """Say again why the photo was turned down: no second call, no second credit."""
    yield _refusal_event(refusal, kind, lang, spec)


async def _set_status(reading_id: str, status: str, *, error: str | None = None) -> None:
    async with session_scope() as db:
        await db.execute(
            sa_update(Reading).where(Reading.id == reading_id).values(status=status, error=error)
        )


# --------------------------------------------------------------------------- #
# Archive / detail / delete
# --------------------------------------------------------------------------- #
@router.get("/readings", response_model=list[ReadingOut])
async def list_readings(
    profile_id: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """The caller's own readings, newest first. Drafts are included so an
    interrupted reading can be resumed."""
    user = await _authenticate(credentials, auth, lang)
    async with session_scope() as db:
        stmt = select(Reading).where(Reading.user_id == user.user_id)
        if profile_id:
            stmt = stmt.where(Reading.profile_id == profile_id)
        rows = list(
            (await db.execute(stmt.order_by(Reading.created_at.desc()).limit(limit).offset(offset)))
            .scalars()
            .all()
        )
        photos_by_reading: dict[str, list[ReadingPhoto]] = {}
        if rows:
            for p in (
                await db.execute(
                    select(ReadingPhoto).where(ReadingPhoto.reading_id.in_([r.id for r in rows]))
                )
            ).scalars():
                photos_by_reading.setdefault(p.reading_id, []).append(p)
    return [_to_out(r, photos_by_reading.get(r.id, [])) for r in rows]


@router.get("/readings/{reading_id}", response_model=ReadingOut)
async def get_reading(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
):
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    return _to_out(row, await _photos_of(reading_id))


@router.delete("/readings/{reading_id}", status_code=204)
async def delete_reading(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
):
    """Forget a reading: rows first, then the bytes.

    Rows first so a storage fault can never make a reading undeletable — an
    orphaned directory is swept by the reaper, an undeletable row is not.
    """
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    profile_id = row.profile_id
    async with session_scope() as db:
        await db.execute(sa_delete(ReadingPhoto).where(ReadingPhoto.reading_id == reading_id))
        await db.execute(sa_delete(Reading).where(Reading.id == reading_id))
    storage.delete_reading(profile_id, reading_id)
    log.info("reading_deleted", reading_id=reading_id, user_id=user.user_id)
    return Response(status_code=204)


@router.get("/readings/{reading_id}/photos/{slot}")
async def get_reading_photo(
    reading_id: str,
    slot: int,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
):
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    data = await asyncio.to_thread(
        storage.read_bytes, storage.photo_path(row.profile_id, reading_id, slot)
    )
    if data is None:
        raise reading_error(404, "not_found", lang, key="photo_not_found")
    return Response(content=data, media_type="image/jpeg", headers=_private_cache())


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
@router.post("/readings/{reading_id}/audio")
async def generate_reading_audio(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """Speak the reading. Idempotent — an existing recording is returned as-is.

    A failure here is reported as 503 with ``tts_unavailable`` rather than a
    generic error: that is the signal the frontend uses to fall back to the
    browser's own speech synthesis, so the button always does something.
    """
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    if row.status != "ready":
        raise reading_error(409, "not_ready", lang)
    if row.audio_status == "ready" and await asyncio.to_thread(
        storage.read_bytes, storage.audio_path(row.profile_id, reading_id)
    ):
        return {"audio_status": "ready"}

    cfg = await _reading_config(
        await _row_agent(row, quota_guard.redis), quota_guard.redis, row.profile_id
    )
    if not cfg.tts_enabled:
        raise reading_error(503, "tts_unavailable", lang, key="tts_disabled")

    text = row.narrative or interpret.narrative_text(_result_of(row) or {})
    debug_enabled = await is_debug_audit_enabled(redis=quota_guard.redis)
    # Same turn_id as the interpretation, so the audio step joins the reading's
    # Debug Console flow. Metadata only — never the audio bytes.
    tts_request = {"model": cfg.tts_model, "voice": cfg.tts_voice, "chars": len(text)}
    with debug_scope(
        reading_id, user.user_id, reading_id, debug_enabled, profile_id=row.profile_id
    ):
        start = time.monotonic()
        try:
            with usage_scope() as usage:
                audio = await tts.synthesize(text, model=cfg.tts_model, voice=cfg.tts_voice)
                await record_usage_events(
                    user_id=user.user_id,
                    session_id=reading_id,
                    turn_id=reading_id,
                    accumulator=usage,
                    profile_id=row.profile_id,
                )
        except tts.TTSUnavailableError as e:
            await record_debug_interaction(
                kind="tool",
                name="reading_tts",
                request=tts_request,
                duration_ms=int((time.monotonic() - start) * 1000),
                error=str(e),
            )
            await _set_audio_status(reading_id, "failed")
            raise reading_error(503, "tts_unavailable", lang, key="tts_failed") from e
        await record_debug_interaction(
            kind="tool",
            name="reading_tts",
            request=tts_request,
            response={"bytes": len(audio)},
            duration_ms=int((time.monotonic() - start) * 1000),
        )

    path = storage.audio_path(row.profile_id, reading_id)
    await asyncio.to_thread(storage.write_bytes, path, audio)
    await _set_audio_status(reading_id, "ready", path=str(path))
    return {"audio_status": "ready"}


@router.get("/readings/{reading_id}/audio")
async def get_reading_audio(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
):
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    data = await asyncio.to_thread(
        storage.read_bytes, storage.audio_path(row.profile_id, reading_id)
    )
    if data is None:
        raise reading_error(404, "not_found", lang, key="audio_not_found")
    return Response(content=data, media_type="audio/mpeg", headers=_private_cache())


async def _set_audio_status(reading_id: str, status: str, *, path: str | None = None) -> None:
    values: dict = {"audio_status": status}
    if path is not None:
        values["audio_path"] = path
    async with session_scope() as db:
        await db.execute(sa_update(Reading).where(Reading.id == reading_id).values(**values))


# --------------------------------------------------------------------------- #
# Sharing
# --------------------------------------------------------------------------- #
@router.post("/readings/{reading_id}/share", response_model=ShareOut)
async def share_reading(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
    quota_guard: QuotaGuard = Depends(get_quota_guard),
):
    """Mint a public link. The slug is a 16-byte secret, not an id — possession
    of it is the entire authorisation for the public routes."""
    user = await _authenticate(credentials, auth, lang)
    row = await _load_owned(reading_id, user, lang)
    lang = pick_language(row.language, lang)
    if row.status != "ready":
        raise reading_error(409, "not_ready", lang)
    cfg = await _reading_config(
        await _row_agent(row, quota_guard.redis), quota_guard.redis, row.profile_id
    )
    if not cfg.share_enabled:
        raise reading_error(403, "share_disabled", lang)
    slug = row.share_slug
    if not slug:
        slug = secrets.token_urlsafe(16)
        async with session_scope() as db:
            await db.execute(
                sa_update(Reading)
                .where(Reading.id == reading_id)
                .values(share_slug=slug, shared_at=datetime.now(UTC))
            )
        log.info("reading_shared", reading_id=reading_id, user_id=user.user_id)
    return ShareOut(share_slug=slug, url_path=f"/r/{slug}")


@router.delete("/readings/{reading_id}/share", status_code=204)
async def unshare_reading(
    reading_id: str,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
    auth: AuthGuard = Depends(get_auth_guard),
    lang: str = Depends(request_language),
):
    """Revoke the link. The old slug is discarded, never reused."""
    user = await _authenticate(credentials, auth, lang)
    await _load_owned(reading_id, user, lang)  # ownership check
    async with session_scope() as db:
        await db.execute(
            sa_update(Reading)
            .where(Reading.id == reading_id)
            .values(share_slug=None, shared_at=None)
        )
    log.info("reading_unshared", reading_id=reading_id, user_id=user.user_id)
    return Response(status_code=204)


# --------------------------------------------------------------------------- #
# Public share view — NO AUTHENTICATION
# --------------------------------------------------------------------------- #
async def _by_slug(slug: str, lang: str = DEFAULT_LANGUAGE) -> Reading:
    async with session_scope() as db:
        row = (
            await db.execute(
                select(Reading).where(Reading.share_slug == slug, Reading.status == "ready")
            )
        ).scalar_one_or_none()
    if row is None:
        raise reading_error(404, "not_found", lang, key="not_shared")
    return row


@router.get("/public/readings/{slug}", response_model=PublicReadingOut)
async def public_reading(slug: str, lang: str = Depends(request_language)):
    row = await _by_slug(slug, lang)
    lang = pick_language(row.language, lang)
    has_audio = bool(
        await asyncio.to_thread(storage.read_bytes, storage.audio_path(row.profile_id, row.id))
    )
    spec = (await load_spec(get_redis(), row.profile_id)).spec
    kind_spec = spec.kind(row.kind) if spec else None
    return PublicReadingOut(
        kind=row.kind,
        language=row.language,
        title=row.title,
        result=_result_of(row),
        has_audio=has_audio,
        created_at=row.created_at,
        drawn=bool(row.drawn_json),
        kind_label=localized(kind_spec.label, row.language) or None if kind_spec else None,
        themes=[
            {"key": t.key, "label": localized(t.label, row.language), "color": t.color}
            for t in (spec.themes if spec else [])
        ],
        look=spec.look.model_dump(mode="json") if spec else None,
        texts=_public_texts(spec, kind_spec, row.language),
    )


def _public_texts(spec: ReadingSpec | None, kind_spec, language: str) -> dict[str, str]:
    if spec is None:
        return {}
    out = {key: localized(texts, language) for key, texts in spec.texts.items()}
    if kind_spec is not None:
        out.update({key: localized(texts, language) for key, texts in kind_spec.texts.items()})
    return {k: v for k, v in out.items() if v}


@router.get("/public/readings/{slug}/photo")
async def public_reading_photo(slug: str, lang: str = Depends(request_language)):
    """The cover photo only (slot 0). The other photos stay private even when the
    reading is shared."""
    row = await _by_slug(slug, lang)
    lang = pick_language(row.language, lang)
    data = await asyncio.to_thread(
        storage.read_bytes, storage.photo_path(row.profile_id, row.id, 0)
    )
    if data is None:
        raise reading_error(404, "not_found", lang, key="photo_not_found")
    return Response(
        content=data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"}
    )


@router.get("/public/readings/{slug}/audio")
async def public_reading_audio(slug: str, lang: str = Depends(request_language)):
    row = await _by_slug(slug, lang)
    lang = pick_language(row.language, lang)
    data = await asyncio.to_thread(storage.read_bytes, storage.audio_path(row.profile_id, row.id))
    if data is None:
        raise reading_error(404, "not_found", lang, key="audio_not_found")
    return Response(
        content=data, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=3600"}
    )


def _private_cache() -> dict:
    """Owner-only bytes must not be cached by any shared proxy."""
    return {"Cache-Control": "private, max-age=300"}
