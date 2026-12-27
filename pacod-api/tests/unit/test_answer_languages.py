"""Every answer language is complete: its prompts, its messages and its detection.

A language with a text missing would answer in English there, without an error. These tests run over
``Language``, so a new member fails here until everything it needs is written.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent import graph, prompts
from app.agent_editor.registry import NODE_TYPES
from app.api import routes_openai_compat, turn_pipeline
from app.core import exceptions, i18n
from app.core.exceptions import UnsupportedLanguageError, user_message_md
from app.core.models import Language
from app.guards.language import LanguageGuard
from app.guards.topic import TopicGuard, _fast_illegal_check
from app.services.agent_prompts import PROMPT_SPECS
from app.services.profiles import env_profile_context

PER_LANGUAGE = ("synthesizer", "verifier", "suggestions", "summarizer")
CODES = [lang.value for lang in Language]


@pytest.fixture
def platform(monkeypatch):
    """The platform offering the given languages."""

    def offer(languages: str = ",".join(CODES), default: str = "en") -> None:
        settings = i18n.get_settings()
        monkeypatch.setattr(settings, "platform_languages", languages)
        monkeypatch.setattr(settings, "platform_default_language", default)
        i18n.reset_cache()

    yield offer
    monkeypatch.undo()
    i18n.reset_cache()


@pytest.mark.parametrize(
    "table",
    [
        prompts.SYNTHESIZER_PREFIXES,
        prompts.DIRECTIVES_HEADERS,
        prompts.SUGGESTIONS_SYSTEMS,
        prompts.VERIFIER_SYSTEMS,
        prompts.SUMMARIZER_SYSTEMS,
        graph._SUMMARY_TITLES,
        turn_pipeline.CLARIFICATION_INTROS,
        routes_openai_compat.SUGGESTIONS_HEADINGS,
    ],
)
def test_every_text_exists_in_every_language_once(table):
    assert set(table) == set(Language)
    assert len(set(table.values())) == len(Language)


def test_every_message_exists_in_every_language():
    tables = {
        **exceptions._USER_MESSAGES,
        "unsupported_language": exceptions._UNSUPPORTED_LANGUAGE,
        "off_topic": exceptions._OFF_TOPIC,
        "off_topic_generic": exceptions._OFF_TOPIC_GENERIC,
        "forbidden_request": exceptions._FORBIDDEN_GENERIC,
        "fallback": exceptions._FALLBACK,
        "or": exceptions._OR,
        "names": exceptions._LANGUAGE_NAMES,
        **{f"names in {lang}": names for lang, names in exceptions._LANGUAGE_NAMES.items()},
    }
    assert {code: set(CODES) - set(texts) for code, texts in tables.items()} == {
        code: set() for code in tables
    }


@pytest.mark.parametrize("lang", list(Language))
def test_every_prompt_can_be_edited_and_renders(lang):
    specs = {s.key: s for s in PROMPT_SPECS}
    fields = {t for node in NODE_TYPES.values() for t in node.field_targets().values()}
    for phase in PER_LANGUAGE:
        assert specs[f"{phase}_{lang.value}"].language == lang.value
        assert f"prompt.{phase}_{lang.value}" in fields
    assert f"profile.scope_phrase_{lang.value}" in fields
    prefix, context = prompts.synthesizer_prompt_parts(lang, "{ctx}", 2026, "Say {hello}.")
    assert "2026" in prefix and "Say {hello}." in prefix and context == "{ctx}"
    assert prefix.startswith(prompts.SYNTHESIZER_PREFIXES[lang][:40])


def test_a_language_takes_its_own_override():
    texts = {f"{phase}_{code}": f"{phase} {code}" for phase in PER_LANGUAGE for code in CODES}
    for lang in Language:
        state = {"prompts": texts, "language": lang}
        assert graph._prompt_override(state, "synthesizer") == f"synthesizer {lang.value}"
    assert graph._prompt_override({"prompts": texts}, "verifier") == "verifier en"


@pytest.mark.parametrize("value", [None, "ru", "", 7])
def test_no_known_language_is_english(value):
    assert Language.of(value) is Language.EN
    assert Language.of("de") is Language.DE


QUESTIONS = {
    Language.BG: ("Колко струва планът за един месец?", "Кой е собственикът?"),
    Language.EN: ("How much does the plan cost per month?", "Who is the owner?"),
    Language.DE: ("Wie viel kostet der Tarif pro Monat?", "Wer ist der Eigentümer?"),
    Language.ES: ("¿Cuánto cuesta el plan al mes?", "¿Quién es el responsable?"),
}


def test_detection_tells_the_enabled_languages_apart(platform):
    platform()
    guard = LanguageGuard(min_confidence=0.4)
    for lang, questions in QUESTIONS.items():
        assert [guard.detect(q)[0] for q in questions] == [lang, lang]
    platform("bg,en")  # the default: the others are refused
    for lang in (Language.DE, Language.ES):
        with pytest.raises(UnsupportedLanguageError):
            guard.detect(QUESTIONS[lang][0])


@pytest.mark.parametrize(
    ("own", "lang", "said"),
    [
        (("bg", "en"), None, "in **Bulgarian** or **English** only."),
        (("en",), "de", "nur Fragen auf **Englisch**."),
        (("en", "de", "es"), "en", "in **English**, **German** or **Spanish** only."),
        (("de", "es"), "es", "en **alemán** o **español**."),
        (("en", "de"), "bg", "само на **английски** или **немски** език."),
        (("fr",), "en", "in **Bulgarian**, **English**, **German** or **Spanish** only."),
    ],
)
def test_a_refused_language_is_told_the_agents_own(platform, own, lang, said):
    platform()
    assert said in user_message_md("unsupported_language", lang, SimpleNamespace(languages=own))


def test_a_refusal_never_names_a_language_the_platform_does_not_offer(platform):
    platform("en,de")
    message = user_message_md("unsupported_language", "en", SimpleNamespace(languages=("en", "es")))
    assert "**English**" in message and "Spanish" not in message
    assert "**English** or **German**" in user_message_md("unsupported_language", "en")


def test_the_scope_is_not_mixed_into_another_language(platform):
    platform()
    p = SimpleNamespace(scope_phrase_en="billing questions", scope_phrase_de="die Abrechnung")
    assert "**die Abrechnung**" in user_message_md("off_topic", "de", p)
    assert "**billing questions**" in user_message_md("off_topic", "bg", p)  # as it always was
    spanish = user_message_md("off_topic", "es", p)
    assert spanish == exceptions._OFF_TOPIC_GENERIC["es"]


def test_the_topic_guard_knows_them():
    raw = '{"is_relevant": true, "confidence": 0.9, "detected_language": "%s"}'
    for lang in Language:
        assert TopicGuard._parse(raw % lang.value, Language.EN).detected_language is lang
    assert TopicGuard._parse(raw % "other", Language.ES).detected_language is Language.ES
    assert env_profile_context().scope_phrase_es == ""
    for asked in ("Wie funktioniert GELDWÄSCHE am besten?", "Necesito una factura falsa"):
        assert _fast_illegal_check(asked)
    assert not _fast_illegal_check("Warum bekomme ich eine falsche Rechnung?")  # one with a mistake
