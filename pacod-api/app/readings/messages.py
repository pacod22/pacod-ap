"""User-facing texts of the readings API, in the reader's language.

The reading front ends (the web's and a native app's) show ``detail.message``
verbatim, so every error a reader can meet comes back in the reader's language,
not only in the chat languages that ``app.core.exceptions`` covers.

The wording is the agent's: a reading spec's ``messages`` (keyed as ``_DEFAULTS``
below, ``{language: text}``) replace the neutral English defaults here, and its
``already_read`` and per-kind ``stages`` are the waiting screen's lines. Codes the
spec does not word and that are not reading-specific (auth, quota, rate limit)
come from ``user_message_md``.

Language, in order: the reading's own ``language`` (the UI locale it was created
in), else the request's ``Accept-Language`` (the web proxy sets it to the UI
locale), else English.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import HTTPException, Request

from app.core.exceptions import user_message_md
from app.readings.spec import localized

if TYPE_CHECKING:  # pragma: no cover
    from app.readings.spec import ReadingSpec

DEFAULT_LANGUAGE = "en"

# The names put into a prompt's {language}. A reading's language is one of these.
LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "bg": "Bulgarian",
    "de": "German",
    "ru": "Russian",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "nl": "Dutch",
    "pl": "Polish",
    "cs": "Czech",
    "sk": "Slovak",
    "ro": "Romanian",
    "el": "Greek",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "sr": "Serbian",
    "hr": "Croatian",
    "mk": "Macedonian",
    "sv": "Swedish",
    "da": "Danish",
    "no": "Norwegian",
    "fi": "Finnish",
    "hu": "Hungarian",
}

# key → English text. Keys are message ids, not API codes: one code (``not_found``,
# ``no_photos``) can have several wordings.
_DEFAULTS: dict[str, str] = {
    "not_a_reading_profile": "This assistant does not do readings.",
    "agent_not_found": "There is no such reading agent.",
    "reading_not_configured": "This assistant has no reading kinds yet.",
    "reading_not_found": "This reading does not exist.",
    "bad_kind": "Unknown kind of reading. Choose one of: {kinds}.",
    "no_photos": "At least one photo is required.",
    "reading_has_no_photos": "This reading has no photos.",
    "too_many_photos": "At most {max_photos} photos.",
    "photo_too_large": "Each photo must be under {max_mb} MB.",
    "unreadable_photo": "Photo {n} is not a readable image.",
    "already_processing": "This reading is already being read.",
    "reading_failed": "The reading failed. Please try again.",
    # What was drawn does not fit the kind, or an entry has left the library since.
    "bad_draw": "What was drawn cannot be read. Please draw again.",
    # A photo the reader turned down for a reason the spec has no words for.
    "photo_refused": "This photo cannot be read. Please take another one.",
    "library_not_found": "There is no such collection.",
    "entry_not_found": "There is no such entry.",
    "photos_missing": "The photos of this reading are no longer available. Please start a new reading.",
    "photo_not_found": "No such photo.",
    "audio_not_found": "There is no audio for this reading.",
    "not_shared": "This reading is not shared.",
    "not_ready": "This reading is not finished yet.",
    "tts_disabled": "Spoken readings are switched off.",
    "tts_failed": "The spoken reading is unavailable right now.",
    "share_disabled": "Sharing is switched off.",
}

_ALREADY_READ = "This reading is ready."

# The timeline's usual words. A prompt shows them in English, and a model that writes the
# rest of a reading in its language sometimes leaves them as they stand there.
_WHEN: dict[str, dict[str, str]] = {
    "days": {"bg": "дни", "de": "Tage", "ru": "дни"},
    "weeks": {"bg": "седмици", "de": "Wochen", "ru": "недели"},
    "months": {"bg": "месеци", "de": "Monate", "ru": "месяцы"},
    "a year": {"bg": "година", "de": "ein Jahr", "ru": "год"},
}


def language_name(code: str | None) -> str:
    return LANGUAGE_NAMES.get((code or DEFAULT_LANGUAGE).lower(), "English")


def timeline_when(when: str, language: str) -> str:
    """``when`` in the reading's language if it is one of the usual words left in English."""
    return _WHEN.get(when.lower(), {}).get(language, when)


def _normalise(code: str | None) -> str | None:
    if not code:
        return None
    base = code.strip().lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGE_NAMES else None


def language_from_header(accept_language: str | None) -> str:
    """The first known language in an ``Accept-Language`` header (q-values are
    ignored — browsers already list in preference order), else English."""
    for part in (accept_language or "").split(","):
        lang = _normalise(part.split(";")[0])
        if lang:
            return lang
    return DEFAULT_LANGUAGE


def request_language(request: Request) -> str:
    """FastAPI dependency: the caller's language from ``Accept-Language``."""
    return language_from_header(request.headers.get("accept-language"))


def pick_language(preferred: str | None, fallback: str) -> str:
    """``preferred`` (e.g. a reading's stored language) when known, else ``fallback``."""
    return _normalise(preferred) or fallback


def reading_message(key: str, language: str, spec: ReadingSpec | None = None, **fmt) -> str:
    """The text for ``key`` in ``language``: the spec's wording, else the default;
    shared codes (auth, quota, rate limit) come from ``user_message_md``."""
    text = localized(spec.messages.get(key), language) if spec is not None else ""
    if not text:
        text = _DEFAULTS.get(key, "")
    if not text:
        return user_message_md(key, language)
    try:
        return text.format(**fmt) if fmt else text
    except (KeyError, IndexError, ValueError):
        # A spec text naming a placeholder this message does not have: the default.
        default = _DEFAULTS.get(key)
        if default is None:
            return text
        try:
            return default.format(**fmt)
        except (KeyError, IndexError, ValueError):  # pragma: no cover - our own texts
            return default


def reading_error(
    status_code: int,
    code: str,
    language: str,
    *,
    key: str | None = None,
    spec: ReadingSpec | None = None,
    **fmt,
) -> HTTPException:
    """An ``HTTPException`` with the usual ``{code, message}`` detail; ``key`` picks
    the wording when it differs from the API ``code``."""
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": reading_message(key or code, language, spec, **fmt)},
    )


def stage_script(spec: ReadingSpec | None, kind: str, language: str) -> list[tuple[int, str]]:
    """The waiting screen's ``(pct, line)`` lines for ``kind`` in ``language``.
    Percentages are about order, not progress. No spec or no stages → none."""
    kind_spec = spec.kind(kind) if spec is not None else None
    if kind_spec is None:
        return []
    out = []
    for pct, lines in kind_spec.stages:
        line = localized(lines, language)
        if line:
            out.append((pct, line))
    return out


def already_read_line(spec: ReadingSpec | None, language: str) -> str:
    return localized(spec.already_read if spec else None, language) or _ALREADY_READ
