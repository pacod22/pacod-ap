"""The readings' prompts on the admin's Prompts page (app/readings/prompts.py): one row per
kind and language, showing what a reading really uses, and editing it."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from admin_api.routes import agent_prompts as route
from admin_api.schemas import PromptUpdate
from app.api import routes_readings
from app.guards.auth import AuthenticatedUser
from app.readings import prompts as reading_prompts
from app.readings import spec as spec_mod
from app.services import agent_prompts
from tests.unit.reading_support import jpeg, library_heads, pebbles_data
from tests.unit.test_reading_routes import _drain, _patch_interpret

GERMAN = "Du liest Blätter. {photo_plan} {question_block} {{}}"
EDIT = "Edited. {photo_plan} {question_block}"
EDIT_ALL = "Edited for all. {photo_plan} {question_block} {language}"
WHEN = datetime(2026, 12, 31, tzinfo=UTC)
ROOT = AuthenticatedUser(user_id="root", email="r@example.local", roles=("superuser",))


def _data() -> dict:
    data = pebbles_data()  # languages en, de; kinds leaf, stone, pebbles
    data["kinds"][0]["prompts"] = {"de": GERMAN}
    data["kinds"][0]["photo_plans"] = {"de": "Foto 0 — die Oberseite."}
    data["kinds"][2]["prompts"] = {"de": GERMAN}
    data["kinds"][2]["draw"]["plans"] = {"de": "Kein Foto, gezogen."}
    return data


@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def store(monkeypatch, redis):
    """app_settings of the profile "garden", as far as these functions touch it."""
    rows: dict[str, str] = {}
    state = SimpleNamespace(rows=rows, spec=json.dumps(_data()), overlay=None)

    async def load_rows(profile_id):
        if profile_id != "garden":
            return None, {}
        cut = len(spec_mod.PROMPT_KEY_PREFIX)
        return state.spec, {
            k[cut:]: v for k, v in rows.items() if k.startswith(spec_mod.PROMPT_KEY_PREFIX)
        }

    async def edited(profile_id):
        cut = len(spec_mod.PROMPT_KEY_PREFIX)
        return {k[cut:]: ("root", WHEN) for k in rows}

    @asynccontextmanager
    async def scope():
        class Session:
            async def execute(self, stmt):
                params = stmt.compile(dialect=postgresql.dialect()).params
                if stmt.is_insert:
                    rows[params["key"]] = params["value"]
                elif stmt.is_delete:
                    rows.pop(params["key_1"], None)
                return SimpleNamespace(all=lambda: [])

        yield Session()

    async def overlay(profile_id, redis=None):
        return state.overlay

    monkeypatch.setattr(spec_mod, "_load_rows", load_rows)
    monkeypatch.setattr(reading_prompts, "_edited", edited)
    monkeypatch.setattr(agent_prompts, "session_scope", scope)
    monkeypatch.setattr(route, "published_overlay", overlay)
    monkeypatch.setattr(route, "get_redis", lambda: redis)
    return state


async def _rows() -> dict[str, route.PromptRead]:
    return {p.key: p for p in await route.list_prompts("garden", ROOT)}


@pytest.mark.asyncio
class TestList:
    async def test_a_row_for_each_kind_and_language_before_the_others(self, store):
        rows = await route.list_prompts("garden", ROOT)
        assert [r.key for r in rows[:6]] == [
            f"reading_{kind}.{lang}" for kind in ("leaf", "stone", "pebbles") for lang in ("en", "de")
        ]  # fmt: skip
        assert [r.key for r in rows[6:]] == [s.key for s in agent_prompts.PROMPT_SPECS]
        german = rows[1]
        assert (german.label, german.language, german.phase) == (
            "A leaf — German", "de", "Reading (DE)",
        )  # fmt: skip
        assert german.content == german.default_text == GERMAN
        assert not german.is_overridden and not german.managed and german.inherited_from is None

    async def test_a_language_without_its_own_shows_the_one_for_every_language(self, store):
        rows = await _rows()
        assert rows["reading_stone.de"].content == _data()["kinds"][1]["prompt"]

    async def test_any_other_agent_has_none(self, store):
        assert {p.key for p in await route.list_prompts("chat", ROOT)} == {
            s.key for s in agent_prompts.PROMPT_SPECS
        }

    async def test_a_prompt_stored_for_every_language_is_a_row_and_says_so(self, store):
        store.rows["prompt.reading_leaf"] = EDIT_ALL
        rows = await _rows()
        assert list(rows)[:3] == ["reading_leaf", "reading_leaf.en", "reading_leaf.de"]
        assert rows["reading_leaf"].is_overridden and rows["reading_leaf"].language == "all"
        assert rows["reading_leaf"].default_text == _data()["kinds"][0]["prompt"]
        for key in ("reading_leaf.en", "reading_leaf.de"):
            assert rows[key].content == EDIT_ALL and rows[key].inherited_from == "reading_leaf"
            assert not rows[key].is_overridden and rows[key].updated_by is None
        # Its default is the language's own, to compare the two.
        assert rows["reading_leaf.de"].default_text == GERMAN
        assert rows["reading_stone.en"].inherited_from is None
        # Edited for the language as well: what a reset would leave.
        store.rows["prompt.reading_leaf.de"] = EDIT
        german = (await _rows())["reading_leaf.de"]
        assert (german.content, german.default_text) == (EDIT, EDIT_ALL)

    async def test_a_stored_prompt_that_no_reading_would_use_is_not_shown_as_used(self, store):
        store.rows |= {"prompt.reading_leaf": "{oops}", "prompt.reading_leaf.de": "{oops}"}
        rows = await _rows()
        assert "reading_leaf" not in rows
        assert rows["reading_leaf.de"].content == GERMAN
        assert not rows["reading_leaf.de"].is_overridden


@pytest.mark.asyncio
class TestEdit:
    async def _put(self, key, content, redis):
        return await route.update_prompt(key, PromptUpdate(content=content), "garden", ROOT, redis)

    async def test_an_edit_is_stored_for_its_language_and_used_at_once(self, store, redis):
        await spec_mod.load_spec(redis, "garden")  # cached, as while readings run
        out = await self._put("reading_leaf.de", EDIT, redis)
        assert out.is_overridden and out.content == EDIT and out.default_text == GERMAN
        assert out.updated_by == "root"
        assert store.rows == {"prompt.reading_leaf.de": EDIT}
        loaded = await spec_mod.load_spec(redis, "garden")
        leaf = loaded.spec.kind("leaf")
        assert spec_mod.prompt_for(loaded, leaf, "de").template == EDIT
        assert spec_mod.prompt_for(loaded, leaf, "en").template == leaf.prompt

        out = await route.reset_prompt_route("reading_leaf.de", "garden", ROOT, redis)
        assert out.content == GERMAN and not out.is_overridden
        assert store.rows == {}
        loaded = await spec_mod.load_spec(redis, "garden")
        assert spec_mod.prompt_for(loaded, leaf, "de").template == GERMAN

    async def test_resetting_the_one_for_every_language_gives_the_languages_back(
        self, store, redis
    ):
        store.rows["prompt.reading_leaf"] = EDIT_ALL
        out = await route.reset_prompt_route("reading_leaf", "garden", ROOT, redis)
        assert not out.is_overridden and store.rows == {}
        rows = await _rows()
        assert "reading_leaf" not in rows and rows["reading_leaf.de"].content == GERMAN

    @pytest.mark.parametrize(
        ("key", "content"),
        [
            ("reading_leaf.de", "No plan. {question_block}"),
            ("reading_leaf.de", "No question. {photo_plan}"),
            ("reading_leaf.de", EDIT + ' {"title": 1}'),
            ("reading_leaf.de", EDIT + " {unknown}"),
            ("reading_leaf.de", "  "),
            ("reading_leaf", EDIT),  # for every language: it has to name the language
        ],
    )
    async def test_an_edit_that_would_lose_something_is_refused(self, store, redis, key, content):
        with pytest.raises(HTTPException) as e:
            await self._put(key, content, redis)
        assert e.value.status_code == 422 and store.rows == {}

    @pytest.mark.parametrize(
        "key", ["reading_nope.de", "reading_leaf.fr", "reading_leaf.", "reading_leaf.de.x", "reading_"]
    )  # fmt: skip
    async def test_what_the_agent_does_not_have_is_404(self, store, redis, key):
        with pytest.raises(HTTPException) as e:
            await self._put(key, EDIT, redis)
        assert e.value.status_code == 404 and store.rows == {}


@pytest.mark.asyncio
class TestOwnedByTheAgentEditor:
    def _publish(self, store, prompts):
        store.overlay = SimpleNamespace(prompts={}, reading={"prompts": prompts})

    async def test_the_version_s_text_is_shown_and_read_only(self, store, redis):
        self._publish(store, {"leaf.de": EDIT})
        rows = await _rows()
        assert rows["reading_leaf.de"].managed and rows["reading_leaf.de"].content == EDIT
        assert not rows["reading_leaf.en"].managed
        for call in (
            route.update_prompt("reading_leaf.de", PromptUpdate(content=EDIT), "garden", ROOT, redis),
            route.reset_prompt_route("reading_leaf.de", "garden", ROOT, redis),
        ):  # fmt: skip
            with pytest.raises(HTTPException) as e:
                await call
            assert e.value.status_code == 409
        await route.update_prompt(
            "reading_leaf.en", PromptUpdate(content=EDIT), "garden", ROOT, redis
        )
        assert store.rows == {"prompt.reading_leaf.en": EDIT}

    async def test_one_for_every_language_owns_all_of_them(self, store):
        self._publish(store, {"leaf": EDIT_ALL})
        rows = await _rows()
        assert all(rows[f"reading_leaf.{lang}"].managed for lang in ("en", "de"))
        assert not rows["reading_stone.de"].managed

    async def test_a_version_without_reading_prompts(self, store):
        store.overlay = SimpleNamespace(prompts={}, reading={})
        assert not any(p.managed for p in (await _rows()).values())


@pytest.mark.asyncio
class TestWhatTheModelGets:
    async def _system(self, monkeypatch, *, language, kind="leaf", drawn=None, setting=None):
        guard = _patch_interpret(monkeypatch, photo_bytes=jpeg(256, 256))
        sent = {}
        row = await routes_readings._load_owned("r1", None)
        row.language, row.kind, row.drawn_json = language, kind, drawn

        class Client:
            async def chat_json(self, **kw):
                sent.update(kw)
                return '{"title": "t", "seen": [], "symbols": []}'

        async def fake_spec(redis=None, profile_id=""):
            return spec_mod.LoadedSpec(spec_mod.parse_spec(_data()), setting or {})

        async def heads(redis, profile_id, library):
            return library_heads() if library else []

        monkeypatch.setattr(routes_readings, "load_spec", fake_spec)
        monkeypatch.setattr(routes_readings, "get_llm_client", Client)
        monkeypatch.setattr(routes_readings.library, "load_heads", heads)
        await _drain(
            await routes_readings.interpret_reading(
                "r1", request=None, credentials=None, auth=None, quota_guard=guard, lang="en"
            )
        )
        return sent["system"]

    @pytest.mark.parametrize("language", ["de", "de-AT", "DE"])
    async def test_the_prompt_in_the_reading_s_language(self, monkeypatch, language):
        system = await self._system(monkeypatch, language=language)
        assert system.startswith("Du liest Blätter. Foto 0 — die Oberseite. \nDIE FRAGE\n")
        assert "„Will I travel?“" in system

    @pytest.mark.parametrize(("language", "name"), [("en", "English"), ("fr", "French")])
    async def test_the_one_for_every_language_otherwise(self, monkeypatch, language, name):
        system = await self._system(monkeypatch, language=language)
        assert f"Answer in {name}." in system and "THE QUESTION" in system
        assert "Photo 0" in system

    async def test_a_prompt_for_every_language_keeps_the_english_parts(self, monkeypatch):
        system = await self._system(monkeypatch, language="de", setting={"leaf": EDIT_ALL})
        assert system.startswith("Edited for all. ") and "German" in system
        assert "Photo 0" in system and "THE QUESTION" in system

    async def test_a_drawn_reading(self, monkeypatch):
        draw = json.dumps(
            [
                {"position": p, "entry": e, "reversed": False}
                for p, e in (("left", "ring"), ("middle", "egg"), ("right", "wedge"))
            ]
        )
        system = await self._system(monkeypatch, language="de", kind="pebbles", drawn=draw)
        assert system.startswith("Du liest Blätter. Kein Foto, gezogen. ")
        assert "WHAT LIES THERE" in system  # the engine's own part is the same in every language
