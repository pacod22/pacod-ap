"""Admin routes for the readings of the reading agents (``ui_kind='reading'``).

    GET    /api/v1/readings-admin              list, filtered + profile-scoped
    GET    /api/v1/readings-admin/{id}         one reading with its photos + cost
    DELETE /api/v1/readings-admin/{id}         delete (rows + files)
    POST   /api/v1/readings-admin/{id}/unshare revoke a public link
    GET    /api/v1/reading-config              {effective, env_default}
    PATCH  /api/v1/reading-config              update runtime config
    GET    /api/v1/reading-config/spec         the agent's reading spec (with its prompts)
    PUT    /api/v1/reading-config/spec         replace it (validated: app/readings/spec.py)
    GET    /api/v1/reading-config/libraries    the spec's libraries, with how many entries each has
    PUT    /api/v1/reading-config/library      replace one library's entries (app/readings/library.py)

The path is `readings-admin`, not `readings`: the frontend proxy routes by plain
prefix, and `/api/v1/readings` is the END-USER route on the chat api. A shared
prefix would send every user upload to the admin container.

Deliberately read-and-delete only. An admin can see what an agent produced, take
down a shared link, and remove a reading — but not edit someone's reading, which
would put words in the reader's mouth under the user's name.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from admin_api.dependencies import get_redis, require_admin
from admin_api.routes.llm_config import validate_template_ids
from admin_api.schemas import ReadingConfigRead
from app.agent_editor.effective import _known
from app.agent_editor.legacy_lock import published_overlay, with_owned, without_owned
from app.core.db import get_db
from app.core.db_models import DEFAULT_PROFILE_ID, Reading, ReadingEntry, ReadingPhoto
from app.core.logging import get_logger
from app.readings import library as reading_library
from app.readings import purge
from app.readings import spec as reading_spec
from app.readings.config import (
    ReadingConfig,
    get_reading_config,
    get_reading_config_state,
    set_reading_config,
)
from app.readings.contract import error_text
from app.services.agent_runtime_config import AgentRuntimeConfig, get_agent_runtime_config
from app.services.gateway_models import available_models
from app.services.llm_params import VISION_READING_FIELDS, VISION_RUNTIME_FIELDS
from app.services.profiles import get_profile

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1/readings-admin", tags=["admin:readings"])
config_router = APIRouter(prefix="/api/v1/reading-config", tags=["admin:readings"])


class AdminReadingPhoto(BaseModel):
    slot: int
    label: str | None = None
    width: int
    height: int
    bytes: int
    quality: dict | None = None


class AdminReadingSummary(BaseModel):
    id: str
    profile_id: str
    user_id: str
    kind: str
    status: str
    language: str
    title: str | None = None
    model: str | None = None
    cost_usd: float = 0.0
    photo_count: int = 0
    audio_status: str | None = None
    is_shared: bool = False
    created_at: datetime
    completed_at: datetime | None = None
    error: str | None = None


class AdminReadingDetail(AdminReadingSummary):
    question: str | None = None
    result: dict | None = None
    photos: list[AdminReadingPhoto] = []


class ReadingConfigUpdate(BaseModel):
    vision_model: str | None = None
    max_output_tokens: int | None = None
    max_photos: int | None = None
    max_upload_mb: int | None = None
    tts_enabled: bool | None = None
    tts_model: str | None = None
    tts_voice: str | None = None
    share_enabled: bool | None = None
    draft_ttl_hours: int | None = None
    retention_days: int | None = None
    vision_template: str | None = None  # LLM template id; "" → vision_model etc.


def _summary(row: Reading, photo_count: int) -> AdminReadingSummary:
    return AdminReadingSummary(
        id=row.id,
        profile_id=row.profile_id,
        user_id=row.user_id,
        kind=row.kind,
        status=row.status,
        language=row.language,
        title=row.title,
        model=row.model,
        cost_usd=row.cost_usd or 0.0,
        photo_count=photo_count,
        audio_status=row.audio_status,
        # The slug itself is never returned: an admin needs to know a reading is
        # public and be able to revoke it, not to be handed the private link.
        is_shared=bool(row.share_slug),
        created_at=row.created_at,
        completed_at=row.completed_at,
        error=error_text(row.error),
    )


@router.get("", response_model=list[AdminReadingSummary])
async def list_readings(
    profile_id: str | None = Query(None, description="Scope to one agent; omitted = all"),
    user_id: str | None = Query(None),
    kind: str | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_admin),
):
    stmt = select(Reading)
    if profile_id:
        stmt = stmt.where(Reading.profile_id == profile_id)
    if user_id:
        stmt = stmt.where(Reading.user_id == user_id)
    if kind:
        stmt = stmt.where(Reading.kind == kind)
    if status:
        stmt = stmt.where(Reading.status == status)

    rows = list(
        (await db.execute(stmt.order_by(Reading.created_at.desc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    counts: dict[str, int] = {}
    if rows:
        for (reading_id,) in await db.execute(
            select(ReadingPhoto.reading_id).where(ReadingPhoto.reading_id.in_([r.id for r in rows]))
        ):
            counts[reading_id] = counts.get(reading_id, 0) + 1
    return [_summary(r, counts.get(r.id, 0)) for r in rows]


@router.get("/{reading_id}", response_model=AdminReadingDetail)
async def get_reading(
    reading_id: str,
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_admin),
):
    row = (await db.execute(select(Reading).where(Reading.id == reading_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "No such reading"}
        )
    photos = list(
        (await db.execute(select(ReadingPhoto).where(ReadingPhoto.reading_id == reading_id)))
        .scalars()
        .all()
    )
    base = _summary(row, len(photos)).model_dump()
    return AdminReadingDetail(
        **base,
        question=row.question,
        result=json.loads(row.result_json) if row.result_json else None,
        photos=[
            AdminReadingPhoto(
                slot=p.slot,
                label=p.label,
                width=p.width,
                height=p.height,
                bytes=p.bytes,
                quality=json.loads(p.quality_json) if p.quality_json else None,
            )
            for p in sorted(photos, key=lambda p: p.slot)
        ],
    )


@router.delete("/{reading_id}", status_code=204)
async def delete_reading(
    reading_id: str,
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_admin),
):
    """Remove a reading entirely. Rows first, then the files — a storage fault
    must never leave an undeletable row behind."""
    row = (await db.execute(select(Reading).where(Reading.id == reading_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "No such reading"}
        )
    keys = [(row.profile_id, reading_id)]
    await purge.delete_reading_rows(db, keys)
    await db.commit()
    purge.delete_files(keys)
    log.info("admin_reading_deleted", reading_id=reading_id)


@router.post("/{reading_id}/unshare", status_code=204)
async def unshare_reading(
    reading_id: str,
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_admin),
):
    """Take down a public link without touching the reading itself — the
    moderation action that does not destroy the user's copy."""
    await db.execute(
        sa_update(Reading).where(Reading.id == reading_id).values(share_slug=None, shared_at=None)
    )
    await db.commit()
    log.info("admin_reading_unshared", reading_id=reading_id)


@config_router.get("", response_model=ReadingConfigRead)
async def read_config(
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    _admin=Depends(require_admin),
):
    return await _reading_state(redis, profile_id)


async def _reading_state(redis, profile_id: str) -> dict:
    state = await get_reading_config_state(redis, profile_id=profile_id)
    overlay = await published_overlay(profile_id, redis)
    owned = overlay.reading if overlay else {}
    owned_runtime = overlay.runtime if overlay else {}
    # The vision call as a turn sends it: a published version that sets any of
    # its legacy fields owns it (template ignored, overlay values used).
    vision_managed = bool(
        VISION_READING_FIELDS & owned.keys() or VISION_RUNTIME_FIELDS & owned_runtime.keys()
    )
    cfg = await get_reading_config(redis, profile_id=profile_id)
    runtime = await get_agent_runtime_config(redis, profile_id=profile_id)
    runtime = replace(runtime, **_known(AgentRuntimeConfig, owned_runtime))
    cfg = replace(cfg, **_known(ReadingConfig, owned))
    if vision_managed:
        cfg = replace(cfg, roles={})
    return {
        **state,
        "effective": with_owned(state["effective"], owned),
        "managed_fields": sorted(owned),
        "vision_params": cfg.vision(runtime).to_dict(),
        "vision_managed": vision_managed,
    }


@config_router.patch("", response_model=ReadingConfigRead)
async def update_config(
    body: ReadingConfigUpdate,
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    admin=Depends(require_admin),
):
    updates = body.model_dump(exclude_unset=True, exclude_none=True)
    overlay = await published_overlay(profile_id, redis)
    updates = without_owned(updates, overlay.reading if overlay else None)

    # The vision model is picked from the same catalogue as every other model
    # dropdown, so validate it the way PATCH /llm-config does: skip when the
    # registry is unavailable, and allow blank = "inherit the primary model".
    # `tts_model` is deliberately NOT checked — a speech model is not in the
    # chat-model union, and rejecting it would make the field unsettable.
    vision_model = updates.get("vision_model")
    if vision_model:
        available = await available_models()
        if available and vision_model not in available:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "unknown_model",
                    "message": f"vision_model={vision_model!r} is not a registered model",
                },
            )

    await validate_template_ids(updates, ("vision_template",))

    await set_reading_config(updates, updated_by=admin.email, redis=redis, profile_id=profile_id)
    return await _reading_state(redis, profile_id)


# --------------------------------------------------------------------------- #
# The agent's reading spec
# --------------------------------------------------------------------------- #
class ReadingSpecRead(BaseModel):
    profile_id: str
    # The stored spec, prompts included; null when the agent has none yet.
    spec: dict | None = None
    # {<kind> or <kind>.<lang>: prompt} from ``prompt.reading_…`` settings, which win over the spec.
    prompt_overrides: dict[str, str] = {}


async def _reading_profile(profile_id: str, redis):
    profile = await get_profile(profile_id, redis=redis)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"Profile '{profile_id}' not found")
    if not profile.is_reading:
        raise HTTPException(
            status_code=400,
            detail={"code": "not_a_reading_profile", "message": "Not a reading agent."},
        )
    return profile


@config_router.get("/spec", response_model=ReadingSpecRead)
async def read_spec(
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    _admin=Depends(require_admin),
):
    await _reading_profile(profile_id, redis)
    loaded = await reading_spec.load_spec(redis, profile_id)
    return ReadingSpecRead(
        profile_id=profile_id,
        spec=loaded.spec.model_dump(mode="json") if loaded.spec else None,
        prompt_overrides=loaded.prompt_overrides,
    )


@config_router.put("/spec", response_model=ReadingSpecRead)
async def replace_spec(
    body: dict = Body(...),
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    admin=Depends(require_admin),
):
    """Replace the agent's reading spec. A document that does not validate is
    refused whole (422, with pydantic's errors): a reading agent never runs on half
    a spec."""
    await _reading_profile(profile_id, redis)
    try:
        await reading_spec.save_spec(
            body, profile_id=profile_id, updated_by=admin.email, redis=redis
        )
    except reading_spec.ReadingSpecError as e:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_reading_spec", "message": str(e), "errors": e.errors},
        ) from e
    log.info("admin_reading_spec_replaced", profile_id=profile_id, by=admin.email)
    return await read_spec(profile_id=profile_id, redis=redis, _admin=admin)


# --------------------------------------------------------------------------- #
# The spec's libraries
# --------------------------------------------------------------------------- #
class LibraryState(BaseModel):
    id: str
    label: dict[str, str] = {}
    # In the spec; false for entries that were stored before the spec names their library.
    in_spec: bool = True
    entries: int = 0


class LibraryWrite(BaseModel):
    id: str
    entries: int
    # What the spec does not know of the document (such a text or group is not shown).
    warnings: list[str] = []


@config_router.get("/libraries", response_model=list[LibraryState])
async def read_libraries(
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    db: AsyncSession = Depends(get_db),
    _admin=Depends(require_admin),
):
    await _reading_profile(profile_id, redis)
    spec = (await reading_spec.load_spec(redis, profile_id)).spec
    stored = await db.execute(
        select(ReadingEntry.library, func.count())
        .where(ReadingEntry.profile_id == profile_id)
        .group_by(ReadingEntry.library)
    )
    counts = dict(stored.tuples().all())
    out = [
        LibraryState(id=lib.id, label=lib.label, entries=counts.pop(lib.id, 0))
        for lib in (spec.libraries if spec else [])
    ]
    return out + [LibraryState(id=k, in_spec=False, entries=n) for k, n in sorted(counts.items())]


@config_router.put("/library", response_model=LibraryWrite)
async def replace_library(
    body: dict = Body(...),
    profile_id: str = Query(DEFAULT_PROFILE_ID),
    redis: Redis = Depends(get_redis),
    admin=Depends(require_admin),
):
    """Replace the entries of one library (the document's ``id``). Refused whole (422) when
    it does not validate."""
    await _reading_profile(profile_id, redis)
    try:
        document = await reading_library.save_library(
            body, profile_id=profile_id, updated_by=admin.email, redis=redis
        )
    except reading_library.ReadingLibraryError as e:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_reading_library", "message": str(e), "errors": e.errors},
        ) from e
    log.info(
        "admin_reading_library_replaced",
        profile_id=profile_id,
        library=document.id,
        by=admin.email,
    )
    spec = (await reading_spec.load_spec(redis, profile_id)).spec
    frame = spec.library(document.id) if spec else None
    return LibraryWrite(
        id=document.id,
        entries=len(document.entries),
        warnings=reading_library.mismatches(document, frame),
    )
