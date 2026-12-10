"""The readings API's texts: the agent's wording (its spec) over neutral English defaults,
in the reader's language."""

import pytest
from fastapi import HTTPException

from app.api import routes_readings
from app.core.exceptions import user_message_md
from app.readings import messages
from app.readings.messages import (
    already_read_line,
    language_from_header,
    language_name,
    pick_language,
    reading_error,
    reading_message,
    stage_script,
)
from tests.unit.reading_support import example_spec, spec_data


def test_every_default_is_plain_english_with_its_placeholders():
    for key, text in messages._DEFAULTS.items():
        assert text and text.strip() == text, key
    assert "{kinds}" in messages._DEFAULTS["bad_kind"]
    assert "{max_photos}" in messages._DEFAULTS["too_many_photos"]


def test_the_spec_words_a_message_in_the_reader_s_language():
    spec = example_spec()
    assert reading_message("reading_not_found", "de", spec) == "Kein solches Blatt."
    assert reading_message("reading_not_found", "en", spec) == "No such leaf."


def test_a_language_the_spec_lacks_falls_back_to_its_english():
    assert reading_message("reading_not_found", "ru", example_spec()) == "No such leaf."


def test_a_message_the_spec_does_not_word_is_the_default():
    assert reading_message("not_shared", "de", example_spec()) == messages._DEFAULTS["not_shared"]
    assert reading_message("not_shared", "de") == messages._DEFAULTS["not_shared"]


def test_a_spec_placeholder_the_message_lacks_falls_back_to_the_default():
    data = spec_data()
    data["messages"]["too_many_photos"] = {"en": "No more than {limit}."}
    from app.readings.spec import parse_spec

    out = reading_message("too_many_photos", "en", parse_spec(data), max_photos=3)
    assert out == "At most 3 photos."


@pytest.mark.parametrize("key", ["authentication_error", "quota_exceeded", "rate_limit"])
def test_shared_codes_come_from_the_platform_messages(key):
    for lang in ("en", "bg", "de", "ru"):
        assert reading_message(key, lang) == user_message_md(key, lang)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("de-DE,de;q=0.9,en;q=0.8", "de"),
        ("ru", "ru"),
        ("xx-YY,bg;q=0.5", "bg"),
        ("fr", "fr"),
        ("xx", "en"),
        (None, "en"),
        ("", "en"),
    ],
)
def test_language_from_header(header, expected):
    assert language_from_header(header) == expected


def test_reading_language_wins_over_header():
    assert pick_language("ru", "de") == "ru"
    assert pick_language(None, "de") == "de"
    assert pick_language("xx", "de") == "de"


def test_language_names_for_the_prompt():
    assert language_name("bg") == "Bulgarian"
    assert language_name(None) == "English"
    assert language_name("xx") == "English"


def test_placeholders_are_filled():
    assert "5" in reading_message("too_many_photos", "de", max_photos=5)
    assert "{" not in reading_message("unreadable_photo", "bg", n=2)


def test_reading_error_keeps_code_and_uses_key_wording():
    err = reading_error(404, "not_found", "ru", key="not_shared")
    assert err.status_code == 404
    assert err.detail == {"code": "not_found", "message": reading_message("not_shared", "ru")}


def test_stage_script_is_the_kind_s_lines_in_order():
    spec = example_spec()
    assert stage_script(spec, "leaf", "de") == [
        (10, "Die Adern…"),
        (60, "Reading the edges…"),
    ]
    assert stage_script(spec, "stone", "en") == []
    assert stage_script(spec, "nope", "en") == []
    assert stage_script(None, "leaf", "en") == []


def test_already_read_line():
    assert already_read_line(example_spec(), "en") == "This leaf has been read."
    assert already_read_line(None, "en") == messages._ALREADY_READ


@pytest.mark.asyncio
async def test_authentication_failure_is_localized():
    from app.core.exceptions import AuthenticationError

    class Auth:
        async def authenticate(self, authorization):
            raise AuthenticationError("bad token")

    with pytest.raises(HTTPException) as e:
        await routes_readings._authenticate(None, Auth(), "de")
    assert e.value.status_code == 401
    assert e.value.detail["message"] == reading_message("authentication_error", "de")
