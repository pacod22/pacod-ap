"""The agent's reading spec: everything about a reading agent that is content.

A reading agent (``ui_kind='reading'``) reads photos of something; *what* it reads,
how the photos are taken and in which voice it answers is the agent's data, not
this code's. One JSON document per agent, format ``pacod-reading/1``, stored in
``app_settings`` (row ``reading.spec`` of the agent's profile) and cached in Redis.
It is seeded from a ``reading.json`` beside the agent's ``profile.json``
(``scripts/seed_reading_spec.py``, ``seed_profile --spec``) and replaced from the
admin Readings page (``PUT /api/v1/reading-config/spec``).

    {
      "format": "pacod-reading/1",
      "languages": ["en", "de"],                  # the reading languages offered
      "kinds": [{
        "id": "leaf",                             # stored in readings.kind (≤ 16)
        "label": {"en": "A leaf"}, "subtitle": {...}, "icon_svg": "<svg …>",
        "prompt": "… {photo_plan} … {question_block} … {language} …",
        "prompts": {"de": "… {photo_plan} … {question_block} …"},   # by the reading's language
        "photo_plan": "Photo 0 — the top of the leaf. …",
        "photo_plans": {"de": "Foto 0 — die Oberseite des Blatts. …"},
        "slots": [{"label": "top",                # stored in reading_photos.label
                   "title": {...}, "hint": {...},
                   "capture": {"guide": "circle|hand|layout|none", "auto": "none|skin",
                               "quality": "none|detail", "upload": "fallback|first"},
                   "crop": "round|square|free"}],
        "guide": {"svg": "<svg …>", "caption": {...}, "good": {...}, "bad": {...},
                  "steps": [{"en": "…"}]},        # numbered instructions, before the photo
        "layout": {"aspect": 1.0,                 # where things must lie in the photo
                   "positions": [{"id": "left", "label": {...},
                                  "x": 0.05, "y": 0.3, "w": 0.25, "h": 0.4}]},
        "refusals": [{"key": "layout", "when": "for the model: …", "text": {"en": "…"}}],
        "library": "<id of one of the spec's libraries>",
        "draw": {"intro": {...}, "back_svg": "<svg …>",  # laid out on the screen, no photo
                 "aspect": 0.6, "reversed": 0.3,
                 "plan": "No photo: …", "plans": {"de": "Kein Foto: …"}},
        "question_placeholder": {...}, "opening": {...},
        "stages": [[12, {"en": "…"}], [40, {...}]],   # the waiting screen's lines
        "texts": {"key": {"en": "…"}}             # the kind's other UI copy
      }],
      "libraries": [{"id": "shapes", "label": {...}, "entry_label": {...},
                     "groups": [{"id": "round", "label": {...}}],
                     "sections": [{"key": "upright", "label": {...}}],
                     "reversed": "upside_down"}],  # see library.py: the entries themselves
      "themes": [{"key": "growth", "label": {...}, "color": "#7a8a5e"}],
      "messages": {"reading_not_found": {"en": "…"}},   # the API's texts (messages.py)
      "already_read": {...},
      "texts": {"greeting": {"en": "…"}},          # the persona's UI copy
      "look": {"palette": {"--r-ink": "#201e1d"},
               "fonts": {"css_url": "https://…", "display": "…", "body": "…", "hand": "…"}}
    }

``look.palette`` sets the reading app's base CSS tokens (pacod-ui
``src/lib/styles/reading.css``): ``--r-dark``, ``--r-camera``, ``--r-paper``,
``--r-page``, ``--r-raised``, ``--r-ink``, ``--r-on-dark``, ``--r-accent``,
``--r-accent-deep``, ``--r-on-accent``, ``--r-ok``, ``--r-ok-deep``,
``--r-radius-card``, ``--r-radius-tile``; the tints follow from them. ``look.fonts``
sets ``--r-font-display/body/hand``; its ``css_url`` must be on a host the page's CSP
allows for styles and fonts (``fonts.googleapis.com``/``fonts.gstatic.com``).

Localised texts are ``{language: text}``; a missing language falls back to English,
then to any language present. A kind's prompt is a ``str.format`` template: the keys
are ``{photo_plan}``, ``{question_block}`` and ``{language}``, and every literal brace
(the JSON skeleton of the answer) is doubled. ``prompt`` serves every language, with
``{language}`` saying which; ``prompts`` holds one written in a language of its own, for
the readings in that language, and ``photo_plans``/``plans`` what goes into it. No prompt
ever leaves the server: ``public_view`` drops them, the photo plans, the draw's plans and
the refusals' ``when`` before the spec goes to a browser.

A kind with ``refusals`` may turn a photo down instead of reading it, and one with a
``layout`` must (its refusal ``layout``): the engine appends the contract for that to
the kind's prompt and checks the answer (``contract.py``). ``layout`` also draws the
camera's outline (``capture.guide: "layout"``). ``capture.quality: "detail"`` has the
front end look at the photo itself before it is sent, and ``capture.upload: "first"``
offers a file before the camera. All of it is optional: a kind without these fields
reads whatever it is given, as before.

A kind with a ``draw`` can also be read without a photo (``drawn.py``): the front end
shuffles its library, and the person draws an entry for each place of its layout.

A kind's prompt can be overridden by an agent-editor version (the vision node's per-kind
prompts, ``ReadingConfig.prompts``), or else by ``app_settings`` rows of the profile, which
the admin's Prompts page writes (``prompts.py``). Either holds a prompt for one language,
``<kind>.<language>`` (row ``prompt.reading_<kind>.<language>``), or for every language,
``<kind>``; the first wins over the second (``prompt_for``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.core.db import session_scope
from app.core.db_models import AppSetting
from app.core.logging import get_logger
from app.services.runtime_settings import _decode, upsert_setting_rows

log = get_logger(__name__)

FORMAT = "pacod-reading/1"
SETTING_KEY = "reading.spec"
# Per-kind prompt overrides outside the agent editor: ``prompt.reading_`` + ``override_id``.
PROMPT_KEY_PREFIX = "prompt.reading_"
_CACHE_PREFIX = "config:reading_spec"
_CACHE_TTL_SECONDS = 60

# The format keys a kind's prompt may use.
PROMPT_KEYS = ("photo_plan", "question_block", "language")

_KIND_ID = r"^[a-z][a-z0-9_]{0,15}$"  # readings.kind is String(16)
_SLOT_LABEL = r"^[a-z0-9][a-z0-9_]{0,31}$"  # reading_photos.label is String(32)
_KEY = r"^[a-z][a-z0-9_]{0,63}$"
_LIBRARY_ID = r"^[a-z][a-z0-9_-]{0,31}$"  # reading_entries.library is String(32)
_LANG = r"^[a-z]{2,3}$"
_CSS_VAR = r"^--[a-z0-9-]{1,64}$"
# A palette value goes into a style attribute: no character that could end the
# declaration or the attribute.
_CSS_VALUE = re.compile(r"^[^;{}<>\"'\\]{1,128}$")
_FONT_NAME = re.compile(r"^[A-Za-z0-9 _-]{0,64}$")

MAX_KINDS = 8
MAX_SLOTS = 10
MAX_THEMES = 6
MAX_POSITIONS = 12
MAX_REFUSALS = 12
MAX_STEPS = 12
MAX_LIBRARIES = 8

# The refusal a kind with a layout must have: the engine's own check of what the model
# saw at each position ends in it.
LAYOUT_REFUSAL = "layout"

Localized = dict[Annotated[str, Field(pattern=_LANG)], str]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SlotCapture(_Model):
    # An overlay the camera draws to frame the subject.
    # "layout": the outlines of the kind's ``layout``, numbered in its order.
    guide: Literal["circle", "hand", "layout", "none"] = "none"
    # "skin": take the photo by itself once enough skin-coloured pixels fill the guide.
    auto: Literal["none", "skin"] = "none"
    # "detail": the front end checks sharpness, light and size where the photo has the most
    # detail, and says so before anything is sent (and paid for).
    quality: Literal["none", "detail"] = "none"
    # "first": a file is offered before the camera (or beside it, on a phone).
    upload: Literal["fallback", "first"] = "fallback"


class SlotSpec(_Model):
    label: str = Field(pattern=_SLOT_LABEL)
    title: Localized = {}
    hint: Localized = {}
    capture: SlotCapture = SlotCapture()
    crop: Literal["round", "square", "free"] = "free"


class GuideSpec(_Model):
    svg: str = ""
    caption: Localized = {}
    good: Localized = {}
    bad: Localized = {}
    # What to do before the photo is taken, in order.
    steps: list[Localized] = Field(default=[], max_length=MAX_STEPS)


class PositionSpec(_Model):
    """A place in the photo: its box in fractions of the frame (``LayoutSpec.aspect``)."""

    id: str = Field(pattern=_KEY)
    label: Localized = {}
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _inside(self) -> PositionSpec:
        if self.x + self.w > 1.0001 or self.y + self.h > 1.0001:
            raise ValueError(f"position {self.id!r} runs out of the frame")
        return self


class LayoutSpec(_Model):
    # Width / height of the frame the positions are fractions of.
    aspect: float = Field(default=1.0, ge=0.4, le=2.5)
    positions: list[PositionSpec] = Field(min_length=2, max_length=MAX_POSITIONS)

    @model_validator(mode="after")
    def _unique(self) -> LayoutSpec:
        ids = [p.id for p in self.positions]
        if len(ids) != len(set(ids)):
            raise ValueError("position ids must be unique")
        return self

    @property
    def position_ids(self) -> tuple[str, ...]:
        return tuple(p.id for p in self.positions)


class RefusalSpec(_Model):
    """A reason to turn a photo down: ``when`` tells the model, ``text`` the person."""

    key: str = Field(pattern=_KEY)
    when: str = Field(min_length=1, max_length=600)
    text: Localized = Field(min_length=1)


class DrawSpec(_Model):
    """The kind's library as a deck: shuffled and drawn from on the screen, one entry for
    each place of the kind's layout, instead of a photo (``drawn.py``)."""

    intro: Localized = {}
    # What every entry looks like from behind; "" → a plain back of the front end's.
    back_svg: str = ""
    # Width / height of one thing (of the entries' pictures).
    aspect: float = Field(default=1.0, ge=0.25, le=4)
    # The share of the deck that lies upside down.
    reversed: float = Field(default=0.0, ge=0, le=1)
    # For the model, in the prompt's {photo_plan}; never public. ``plans``: by language,
    # for the kind's ``prompts``.
    plan: str = Field(default="", max_length=600)
    plans: dict[Annotated[str, Field(pattern=_LANG)], Annotated[str, Field(max_length=600)]] = {}


class KindSpec(_Model):
    id: str = Field(pattern=_KIND_ID)
    label: Localized = {}
    subtitle: Localized = {}
    icon_svg: str = ""
    prompt: str = Field(min_length=1)
    # The prompt written in a language, for the readings in it; ``prompt`` for the others.
    prompts: Localized = {}
    photo_plan: str = ""
    photo_plans: Localized = {}
    slots: list[SlotSpec] = Field(min_length=1, max_length=MAX_SLOTS)
    guide: GuideSpec = GuideSpec()
    question_placeholder: Localized = {}
    opening: Localized = {}
    stages: list[tuple[Annotated[int, Field(ge=0, le=100)], Localized]] = []
    texts: dict[Annotated[str, Field(pattern=_KEY)], Localized] = {}
    layout: LayoutSpec | None = None
    refusals: list[RefusalSpec] = Field(default=[], max_length=MAX_REFUSALS)
    library: str | None = Field(default=None, pattern=_LIBRARY_ID)
    draw: DrawSpec | None = None

    @field_validator("prompt")
    @classmethod
    def _prompt_renders(cls, value: str) -> str:
        check_prompt_template(value)
        return value

    @field_validator("prompts")
    @classmethod
    def _prompts_render(cls, value: dict[str, str]) -> dict[str, str]:
        for language, template in value.items():
            if not template.strip():
                raise ValueError(f"{language}: empty")
            try:
                check_prompt_template(template)
            except ValueError as e:
                raise ValueError(f"{language}: {e}") from None
        return value

    @model_validator(mode="after")
    def _unique_slot_labels(self) -> KindSpec:
        labels = [s.label for s in self.slots]
        if len(labels) != len(set(labels)):
            raise ValueError(f"kind {self.id!r}: slot labels must be unique")
        return self

    @model_validator(mode="after")
    def _refusals_and_layout(self) -> KindSpec:
        keys = [r.key for r in self.refusals]
        if len(keys) != len(set(keys)):
            raise ValueError(f"kind {self.id!r}: refusal keys must be unique")
        if self.layout is not None and LAYOUT_REFUSAL not in keys:
            raise ValueError(f"kind {self.id!r}: a layout needs a refusal {LAYOUT_REFUSAL!r}")
        if self.layout is None and any(s.capture.guide == "layout" for s in self.slots):
            raise ValueError(f"kind {self.id!r}: capture.guide 'layout' needs a layout")
        if self.draw is not None and (self.layout is None or self.library is None):
            raise ValueError(f"kind {self.id!r}: a draw needs a layout and a library")
        return self

    def refusal(self, key: str) -> RefusalSpec | None:
        return next((r for r in self.refusals if r.key == key), None)


class GroupSpec(_Model):
    id: str = Field(pattern=_KEY)
    label: Localized = {}


class SectionSpec(_Model):
    key: str = Field(pattern=_KEY)
    label: Localized = {}


class LibrarySpec(_Model):
    """A library's frame: its name, groups and section headings. The entries are stored
    apart (``library.py``), since this document goes to the browser with every page."""

    id: str = Field(pattern=_LIBRARY_ID)
    label: Localized = {}
    intro: Localized = {}
    groups: list[GroupSpec] = []
    sections: list[SectionSpec] = Field(min_length=1, max_length=16)
    # The sections for a thing that lies the right way up, and upside down: the one that
    # applies to what the reader laid comes first.
    upright: str | None = None
    reversed: str | None = None

    @model_validator(mode="after")
    def _keys(self) -> LibrarySpec:
        for what, ids in (
            ("group ids", [g.id for g in self.groups]),
            ("section keys", [s.key for s in self.sections]),
        ):
            if len(ids) != len(set(ids)):
                raise ValueError(f"library {self.id!r}: {what} must be unique")
        for key in (self.upright, self.reversed):
            if key is not None and key not in {s.key for s in self.sections}:
                raise ValueError(f"library {self.id!r}: no section {key!r}")
        return self


class ThemeSpec(_Model):
    key: str = Field(pattern=_KEY)
    label: Localized = {}
    color: str = ""

    @field_validator("color")
    @classmethod
    def _color(cls, value: str) -> str:
        if value and not _CSS_VALUE.match(value):
            raise ValueError("not a CSS colour")
        return value


class FontsSpec(_Model):
    # A stylesheet that loads the fonts (e.g. a Google Fonts URL). https only; the
    # page's CSP decides whether the browser may fetch it.
    css_url: str = ""
    display: str = ""
    body: str = ""
    hand: str = ""

    @field_validator("css_url")
    @classmethod
    def _https(cls, value: str) -> str:
        if value and not value.startswith("https://"):
            raise ValueError("css_url must be an https:// URL")
        return value

    @field_validator("display", "body", "hand")
    @classmethod
    def _family(cls, value: str) -> str:
        if not _FONT_NAME.match(value):
            raise ValueError("a font family name: letters, digits, spaces, '-' and '_'")
        return value


class LookSpec(_Model):
    palette: dict[Annotated[str, Field(pattern=_CSS_VAR)], str] = {}
    fonts: FontsSpec = FontsSpec()

    @field_validator("palette")
    @classmethod
    def _palette(cls, value: dict[str, str]) -> dict[str, str]:
        for name, css in value.items():
            if not _CSS_VALUE.match(css):
                raise ValueError(f"palette {name}: not a plain CSS value")
        return value


class ReadingSpec(_Model):
    format: Literal["pacod-reading/1"]
    languages: list[Annotated[str, Field(pattern=_LANG)]] = ["en"]
    kinds: list[KindSpec] = Field(min_length=1, max_length=MAX_KINDS)
    libraries: list[LibrarySpec] = Field(default=[], max_length=MAX_LIBRARIES)
    themes: list[ThemeSpec] = Field(default=[], max_length=MAX_THEMES)
    messages: dict[Annotated[str, Field(pattern=_KEY)], Localized] = {}
    already_read: Localized = {}
    texts: dict[Annotated[str, Field(pattern=_KEY)], Localized] = {}
    look: LookSpec = LookSpec()

    @model_validator(mode="after")
    def _unique(self) -> ReadingSpec:
        ids = [k.id for k in self.kinds]
        if len(ids) != len(set(ids)):
            raise ValueError("kind ids must be unique")
        keys = [t.key for t in self.themes]
        if len(keys) != len(set(keys)):
            raise ValueError("theme keys must be unique")
        libraries = [lib.id for lib in self.libraries]
        if len(libraries) != len(set(libraries)):
            raise ValueError("library ids must be unique")
        for k in self.kinds:
            if k.library is not None and k.library not in libraries:
                raise ValueError(f"kind {k.id!r}: no library {k.library!r}")
        return self

    def kind(self, kind_id: str) -> KindSpec | None:
        return next((k for k in self.kinds if k.id == kind_id), None)

    def library(self, library_id: str | None) -> LibrarySpec | None:
        return next((lib for lib in self.libraries if lib.id == library_id), None)

    @property
    def kind_ids(self) -> tuple[str, ...]:
        return tuple(k.id for k in self.kinds)

    @property
    def theme_keys(self) -> tuple[str, ...]:
        return tuple(t.key for t in self.themes)

    def public_view(self) -> dict:
        """The spec as the front end gets it: no prompt, no photo plan, no plan of a draw,
        and of a refusal only what the person reads."""
        data = self.model_dump(mode="json")
        for kind in data["kinds"]:
            for private in ("prompt", "prompts", "photo_plan", "photo_plans"):
                kind.pop(private, None)
            if kind["draw"]:
                kind["draw"].pop("plan", None)
                kind["draw"].pop("plans", None)
            for refusal in kind["refusals"]:
                refusal.pop("when", None)
        data.pop("format", None)
        return data


class ReadingSpecError(ValueError):
    """The document is not a valid reading spec. ``errors`` is pydantic's list."""

    def __init__(self, message: str, errors: list | None = None):
        super().__init__(message)
        self.errors = errors or []


def check_prompt_template(template: str) -> None:
    """Raise ValueError unless ``template`` renders with the prompt's format keys."""
    try:
        template.format(**{k: "" for k in PROMPT_KEYS})
    except (KeyError, IndexError) as e:
        raise ValueError(
            f"unknown format key {e} (allowed: {', '.join('{' + k + '}' for k in PROMPT_KEYS)};"
            " double every literal brace)"
        ) from None
    except ValueError as e:
        raise ValueError(f"not a format template: {e} (double every literal brace)") from None


def parse_spec(data: Any) -> ReadingSpec:
    """Validate a decoded document. Raises ReadingSpecError."""
    if isinstance(data, str | bytes):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise ReadingSpecError(f"not JSON: {e}") from None
    if not isinstance(data, dict):
        raise ReadingSpecError("a reading spec is a JSON object")
    if data.get("format") != FORMAT:
        raise ReadingSpecError(f'"format" must be "{FORMAT}"')
    try:
        return ReadingSpec.model_validate(data)
    except ValidationError as e:
        errors = e.errors(include_url=False, include_context=False)
        first = errors[0] if errors else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise ReadingSpecError(f"{where}: {first.get('msg', 'invalid')}", errors) from None


def localized(texts: dict[str, str] | None, language: str, default: str = "") -> str:
    """``texts`` in ``language``, else English, else any language present."""
    if not texts:
        return default
    return texts.get(language) or texts.get("en") or next(iter(texts.values()), default)


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def _cache_key(profile_id: str) -> str:
    return f"{_CACHE_PREFIX}:{profile_id}"


async def _load_rows(profile_id: str) -> tuple[str | None, dict[str, str]]:
    """(the spec row's value, {kind: prompt override}) from app_settings. Raises."""
    from sqlalchemy import or_, select

    async with session_scope() as db:
        rows = (
            await db.execute(
                select(AppSetting.key, AppSetting.value).where(
                    AppSetting.profile_id == profile_id,
                    or_(
                        AppSetting.key == SETTING_KEY,
                        AppSetting.key.startswith(PROMPT_KEY_PREFIX, autoescape=True),
                    ),
                )
            )
        ).all()
    spec_raw: str | None = None
    prompts: dict[str, str] = {}
    for key, value in rows:
        if key == SETTING_KEY:
            spec_raw = value
        elif value and key.startswith(PROMPT_KEY_PREFIX):
            prompts[key[len(PROMPT_KEY_PREFIX) :]] = value
    return spec_raw, prompts


class LoadedSpec:
    """A profile's spec plus its ``prompt.reading_<kind>`` overrides."""

    __slots__ = ("spec", "prompt_overrides")

    def __init__(self, spec: ReadingSpec | None, prompt_overrides: dict[str, str]):
        self.spec = spec
        self.prompt_overrides = prompt_overrides


async def load_spec(redis=None, profile_id: str = "") -> LoadedSpec:
    """The profile's reading spec (None when it has none or it no longer validates).
    Redis-cached; never raises."""
    key = _cache_key(profile_id)
    if redis is not None:
        try:
            cached = await redis.get(key)
            if cached is not None:
                data = json.loads(_decode(cached))
                spec = ReadingSpec.model_validate(data["spec"]) if data.get("spec") else None
                return LoadedSpec(spec, dict(data.get("prompts") or {}))
        except Exception as e:  # pragma: no cover - cache is best-effort
            log.warning("reading_spec_cache_read_failed", error=str(e))

    try:
        raw, prompts = await _load_rows(profile_id)
    except Exception as e:  # pragma: no cover - a config outage must not break a page
        log.warning("reading_spec_load_failed", profile_id=profile_id, error=str(e))
        return LoadedSpec(None, {})
    spec = None
    if raw:
        try:
            spec = parse_spec(raw)
        except ReadingSpecError as e:
            log.warning("reading_spec_invalid", profile_id=profile_id, error=str(e))
    if redis is not None:
        try:
            payload = {"spec": spec.model_dump(mode="json") if spec else None, "prompts": prompts}
            await redis.set(key, json.dumps(payload), ex=_CACHE_TTL_SECONDS)
        except Exception as e:  # pragma: no cover
            log.warning("reading_spec_cache_write_failed", error=str(e))
    return LoadedSpec(spec, prompts)


async def get_spec(redis=None, profile_id: str = "") -> ReadingSpec | None:
    return (await load_spec(redis, profile_id)).spec


async def save_spec(
    data: Any, *, profile_id: str, updated_by: str | None = None, redis=None
) -> ReadingSpec:
    """Validate and store a profile's spec, then drop the cache. Raises ReadingSpecError."""
    spec = parse_spec(data)
    await upsert_setting_rows(
        session_scope,
        profile_id,
        # Only what the document names: a field's default written out would be one an older
        # image does not know, and going back to it would lose the whole spec.
        [
            (
                SETTING_KEY,
                json.dumps(spec.model_dump(mode="json", exclude_unset=True), ensure_ascii=False),
            )
        ],
        updated_by,
    )
    await invalidate(redis, profile_id)
    log.info("reading_spec_saved", profile_id=profile_id, kinds=list(spec.kind_ids))
    return spec


async def invalidate(redis, profile_id: str) -> None:
    if redis is None:
        return
    try:
        await redis.delete(_cache_key(profile_id))
    except Exception as e:  # pragma: no cover - best-effort
        log.warning("reading_spec_cache_invalidate_failed", error=str(e))


@dataclass(frozen=True)
class KindPrompt:
    """A prompt template and where it comes from."""

    template: str
    source: Literal["version", "setting", "spec"]
    # The language it is for; None: one text for every language ({language} names it).
    language: str | None = None


def override_id(kind_id: str, language: str | None = None) -> str:
    """How an override names its kind and language. A dot, because a kind's id may have
    an underscore and end like a language."""
    return f"{kind_id}.{language}" if language else kind_id


def pick_override(
    overrides: dict[str, str] | None, kind_id: str, language: str | None, *, source: str
) -> tuple[str, str | None] | None:
    """(template, the language it is for) of one set of overrides: the language's own, else
    the one for every language. One that does not render is skipped (logged), so a broken
    edit cannot cost a user their reading."""
    for lang in (language, None) if language else (None,):
        template = (overrides or {}).get(override_id(kind_id, lang))
        if not template:
            continue
        try:
            check_prompt_template(template)
            return template, lang
        except ValueError as e:
            log.warning(
                "reading_prompt_override_invalid",
                kind=kind_id,
                language=lang,
                source=source,
                error=str(e),
            )
    return None


def prompt_for(
    loaded: LoadedSpec,
    kind: KindSpec,
    language: str | None = None,
    version_prompts: dict[str, str] | None = None,
) -> KindPrompt:
    """The prompt of a reading of this kind in ``language``: the agent-editor version's,
    else the profile's ``prompt.reading_…`` rows, else the spec's; in each of them the
    language's own before the one for every language."""
    for source, overrides in (("version", version_prompts), ("setting", loaded.prompt_overrides)):
        found = pick_override(overrides, kind.id, language, source=source)
        if found:
            return KindPrompt(found[0], source, found[1])
    own = kind.prompts.get(language or "")
    return KindPrompt(own, "spec", language) if own else KindPrompt(kind.prompt, "spec")
