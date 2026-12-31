"""The reading kinds' prompts as rows of the admin's Prompts page.

The page's other prompts are fixed in code (``agent_prompts.PROMPT_SPECS``). A reading
agent's come from its spec, so its rows are built per profile: one for each kind and each
language of the spec, key ``reading_<kind>.<language>``. An edit is stored like the others,
as the ``app_settings`` row ``prompt.<key>``, and wins over the spec's text
(``spec.prompt_for``, which the readings themselves use, so that a row shows what runs).

A profile may also have a prompt stored for every language of a kind, ``reading_<kind>``.
It wins over the spec's prompts by language, so it is a row of its own as long as it is
there, and the languages that use it say so (``PromptState.inherited_from``).
"""

from __future__ import annotations

from sqlalchemy import select

from app.core.db import session_scope
from app.core.db_models import AppSetting
from app.core.logging import get_logger
from app.readings.messages import language_name
from app.readings.spec import (
    PROMPT_KEY_PREFIX,
    PROMPT_KEYS,
    KindSpec,
    LoadedSpec,
    ReadingSpec,
    load_spec,
    localized,
    override_id,
    pick_override,
    prompt_for,
)
from app.services.agent_prompts import RENDER_FORMAT, PromptSpec, PromptState

log = get_logger(__name__)

KEY_PREFIX = "reading_"
# What an edit must keep: without them the photos have no names, and the person's question
# is not asked.
_REQUIRED = ("{photo_plan}", "{question_block}")

_DESCRIPTION = (
    "What the agent is told for this kind of reading, {scope}. Keep {{photo_plan}} (what the "
    "photos show, or that nothing was photographed), {{question_block}} (the person's question) "
    "and the JSON shape of the answer; {{language}} is the English name of the reading's "
    "language. Double every other brace. What the engine adds after it is not shown here: what "
    "to look for in a photo, when to turn it down, the list of the library's entries."
)
_DESCRIPTION_ALL = (
    " It is stored for this agent and wins over the spec's prompts for the single languages: "
    "reset it to use those."
)


def is_reading_key(key: str) -> bool:
    return key.startswith(KEY_PREFIX)


def _prompt_spec(kind: KindSpec, language: str | None, default_text: str) -> PromptSpec:
    name = localized(kind.label, "en", kind.id)
    scope = f"in {language_name(language)}" if language else "in every language"
    return PromptSpec(
        key=KEY_PREFIX + override_id(kind.id, language),
        phase=f"Reading ({language.upper()})" if language else "Reading",
        language=language or "all",
        label=f"{name} — {language_name(language) if language else 'all languages'}",
        description=_DESCRIPTION.format(scope=scope) + ("" if language else _DESCRIPTION_ALL),
        render=RENDER_FORMAT,
        default_text=default_text,
        required_tokens=_REQUIRED if language else (*_REQUIRED, "{language}"),
        format_keys=PROMPT_KEYS,
    )


def _split(spec: ReadingSpec, key: str) -> tuple[KindSpec, str | None] | None:
    """The kind and the language (None: every language) a key names, if the spec has them."""
    kind_id, _, language = key.removeprefix(KEY_PREFIX).partition(".")
    kind = spec.kind(kind_id)
    if kind is None or (language and language not in spec.languages):
        return None
    if key != KEY_PREFIX + override_id(kind_id, language or None):
        return None
    return kind, language or None


def _state(
    loaded: LoadedSpec, kind: KindSpec, language: str | None, edited: dict[str, tuple]
) -> PromptState:
    """One row: what a reading of ``kind`` in ``language`` uses, and as its default what it
    would use without its own edit, or, where the prompt for every language is in use, the
    language's own from the spec, to compare the two."""
    own = override_id(kind.id, language)
    now = prompt_for(loaded, kind, language)
    overridden = now.source == "setting" and now.language == language
    inherited = now.source == "setting" and not overridden
    others = {k: v for k, v in loaded.prompt_overrides.items() if k != own and not inherited}
    default = prompt_for(LoadedSpec(loaded.spec, others), kind, language)
    updated_by, updated_at = edited.get(own, (None, None)) if overridden else (None, None)
    row = _prompt_spec(kind, language, default.template)
    return PromptState(
        key=row.key,
        phase=row.phase,
        language=row.language,
        label=row.label,
        description=row.description,
        render=row.render,
        required_tokens=list(row.required_tokens),
        default_text=row.default_text,
        content=now.template,
        is_overridden=overridden,
        updated_by=updated_by,
        updated_at=updated_at.isoformat() if updated_at else None,
        inherited_from=KEY_PREFIX + kind.id if inherited else None,
    )


async def _edited(profile_id: str) -> dict[str, tuple]:
    """{override id: (updated_by, updated_at)} of the stored prompts. Never raises."""
    try:
        async with session_scope() as db:
            rows = (
                await db.execute(
                    select(AppSetting.key, AppSetting.updated_by, AppSetting.updated_at).where(
                        AppSetting.profile_id == profile_id,
                        AppSetting.key.startswith(PROMPT_KEY_PREFIX, autoescape=True),
                    )
                )
            ).all()
    except Exception as e:  # who edited it is not worth a failed page
        log.warning("reading_prompts_list_failed", error=str(e))
        return {}
    return {key[len(PROMPT_KEY_PREFIX) :]: (by, at) for key, by, at in rows}


async def list_states(profile_id: str) -> list[PromptState]:
    """The rows of a reading agent, by kind and language; none for any other agent."""
    loaded = await load_spec(None, profile_id)
    if loaded.spec is None:
        return []
    edited = await _edited(profile_id)
    out = []
    for kind in loaded.spec.kinds:
        languages: list[str | None] = list(loaded.spec.languages)
        if pick_override(loaded.prompt_overrides, kind.id, None, source="setting"):
            languages.insert(0, None)
        out += [_state(loaded, kind, language, edited) for language in languages]
    return out


async def get_state(key: str, profile_id: str) -> PromptState | None:
    """One row. That of every language is found even when none is stored: it is what is
    left to show after a reset."""
    loaded = await load_spec(None, profile_id)
    found = _split(loaded.spec, key) if loaded.spec else None
    if found is None:
        return None
    return _state(loaded, *found, await _edited(profile_id))


async def find_spec(key: str, profile_id: str) -> PromptSpec | None:
    """What an edit of ``key`` is checked against; None when the agent has no such prompt."""
    loaded = await load_spec(None, profile_id)
    found = _split(loaded.spec, key) if loaded.spec else None
    return _prompt_spec(*found, default_text="") if found else None


def version_text(key: str, version_prompts: dict[str, str] | None) -> str | None:
    """What an agent-editor version's per-kind prompts say for the row ``key``, or None."""
    kind_id, _, language = key.removeprefix(KEY_PREFIX).partition(".")
    found = pick_override(version_prompts, kind_id, language or None, source="version")
    return found[0] if found else None
