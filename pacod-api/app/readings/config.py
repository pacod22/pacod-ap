"""Runtime-mutable configuration for a reading profile.

Built on ``app/services/runtime_settings.py`` (SettingsGroup) like every other
config service here: env default → DB override (``app_settings`` row
``reading.<field>``, per profile) → Redis cache (60 s); an admin write busts the
cache, so the admin Readings page takes effect without a redeploy.

Only the knobs an admin should turn live here. The storage directory and the
image-normalisation bounds stay on ``Settings`` — they are deployment facts, and
changing them at runtime would make already-stored photos inconsistent with new
ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.db_models import DEFAULT_PROFILE_ID
from app.core.logging import get_logger
from app.services.llm_params import VISION_ROLE, LLMCallParams, legacy_vision_params
from app.services.runtime_settings import SettingsGroup

if TYPE_CHECKING:  # pragma: no cover
    from app.services.agent_runtime_config import AgentRuntimeConfig

log = get_logger(__name__)


@dataclass(frozen=True)
class ReadingConfig:
    """Effective reading configuration for one profile."""

    # Blank → fall back to the profile's primary model from the LLM-config panel.
    vision_model: str
    max_output_tokens: int
    max_photos: int
    max_upload_mb: int
    tts_enabled: bool
    tts_model: str
    tts_voice: str
    share_enabled: bool
    draft_ttl_hours: int
    retention_days: int  # 0 → keep forever
    # LLM template for the vision call ("" → vision_model / max_output_tokens
    # above + the warm 0.8 temperature gated by the runtime switch).
    vision_template: str
    # {"vision": LLMCallParams dict} when the template exists. Not persisted.
    roles: dict = field(default_factory=dict, compare=False)
    # {kind or kind.language: prompt template} set by an agent-editor version (the vision
    # node's per-kind prompts). Not a setting: without a version, a kind's prompt is the
    # reading spec's (spec.py, ``prompt_for``).
    prompts: dict = field(default_factory=dict, compare=False)

    def vision(self, runtime: AgentRuntimeConfig) -> LLMCallParams:
        resolved = self.roles.get(VISION_ROLE)
        if resolved:
            return LLMCallParams(**resolved)
        return legacy_vision_params(self, runtime)


_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("vision_model", "reading.vision_model", "str"),
    ("max_output_tokens", "reading.max_output_tokens", "int"),
    ("max_photos", "reading.max_photos", "int"),
    ("max_upload_mb", "reading.max_upload_mb", "int"),
    ("tts_enabled", "reading.tts_enabled", "bool"),
    ("tts_model", "reading.tts_model", "str"),
    ("tts_voice", "reading.tts_voice", "str"),
    ("share_enabled", "reading.share_enabled", "bool"),
    ("draft_ttl_hours", "reading.draft_ttl_hours", "int"),
    ("retention_days", "reading.retention_days", "int"),
    ("vision_template", "reading.vision_template", "str"),
)


def _env_defaults() -> dict:
    s = get_settings()
    return {
        "vision_model": s.reading_vision_model,
        "max_output_tokens": s.reading_max_output_tokens,
        "max_photos": s.reading_max_photos,
        "max_upload_mb": s.reading_max_upload_mb,
        "tts_enabled": s.reading_tts_enabled,
        "tts_model": s.reading_tts_model,
        "tts_voice": s.reading_tts_voice,
        "share_enabled": s.reading_share_enabled,
        "draft_ttl_hours": s.reading_draft_ttl_hours,
        "retention_days": s.reading_retention_days,
        "vision_template": "",
    }


# Shared app_settings → Redis → env implementation. The lambdas re-resolve this
# module's `_env_defaults` / `_load_overrides` / `session_scope` on every call so
# the unit tests' monkeypatches of those names keep working (see runtime_settings).
GROUP: SettingsGroup[ReadingConfig] = SettingsGroup(
    name="reading_config",
    cache_prefix="config:reading",
    fields=_FIELDS,
    config_cls=ReadingConfig,
    env_defaults=lambda: _env_defaults(),
    load_overrides=lambda pid: _load_overrides(pid),
    session_scope=lambda: session_scope,
)


def _cache_key(profile_id: str) -> str:
    return GROUP.cache_key(profile_id)


async def _load_overrides(profile_id: str) -> dict:
    """{field: parsed_value} for every persisted row. Never raises. (Seam kept for
    tests; the body lives in SettingsGroup.read_overrides.)"""
    return await GROUP.read_overrides(profile_id)


def env_reading_config() -> ReadingConfig:
    """Config built purely from env defaults (no DB). Safety fallback."""
    return GROUP.env_config()


async def get_reading_config(redis=None, profile_id: str = DEFAULT_PROFILE_ID) -> ReadingConfig:
    """Effective config for this profile. Redis-cached; never raises. The vision
    template is resolved on every read (live link, see llm_templates)."""
    cfg = await GROUP.get(redis, profile_id=profile_id)
    from app.services.llm_templates import resolve_assignments

    roles = await resolve_assignments(redis, {VISION_ROLE: cfg.vision_template})
    return replace(cfg, roles=roles) if roles else cfg


async def get_reading_config_state(redis=None, profile_id: str = DEFAULT_PROFILE_ID) -> dict:
    """{effective, env_default} for the admin UI."""
    return await GROUP.get_state(redis, profile_id=profile_id)


async def set_reading_config(
    updates: dict,
    *,
    updated_by: str | None = None,
    redis=None,
    profile_id: str = DEFAULT_PROFILE_ID,
) -> None:
    """Upsert the given fields and flush the cache. Unknown fields are ignored."""
    await GROUP.set(updates, updated_by=updated_by, redis=redis, profile_id=profile_id)


async def invalidate_reading_config_cache(redis, profile_id: str = DEFAULT_PROFILE_ID) -> None:
    await GROUP.invalidate(redis, profile_id=profile_id)
