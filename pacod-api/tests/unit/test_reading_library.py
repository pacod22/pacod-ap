"""A reading agent's library: the document, its storage and who gets to read it."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import routes_readings
from app.core.db_models import Base, ReadingEntry
from app.readings import library
from app.readings.library import ReadingLibraryError, mismatches, parse_library
from app.readings.spec import LoadedSpec
from tests.unit.reading_support import example_spec, library_data, pebbles_spec


class TestDocument:
    def test_the_example_is_valid(self):
        document = parse_library(library_data())
        assert [e.id for e in document.entries] == ["ring", "egg", "wedge"]
        assert document.entries[0].brief == "a return; turned: a detour"  # one line of the prompt

    @pytest.mark.parametrize(
        ("change", "says"),
        [
            ({"format": "pacod-reading/1"}, "format"),
            ({"entries": []}, "entries"),
            ({"id": "The Shapes"}, "id"),
            ({"author": "x"}, "author"),
        ],
    )
    def test_a_wrong_document_is_refused(self, change, says):
        with pytest.raises(ReadingLibraryError) as e:
            parse_library({**library_data(), **change})
        assert says in str(e.value)

    def test_two_entries_with_one_id_are_refused(self):
        data = library_data()
        data["entries"][1]["id"] = "ring"
        with pytest.raises(ReadingLibraryError, match="unique: ring"):
            parse_library(data)

    @pytest.mark.parametrize(
        "image",
        [
            "https://example.com/a.webp",
            "//example.com/a.webp",
            "javascript:x",
            "/a/../../b",
            "a.webp",
        ],
    )
    def test_a_picture_is_the_site_s_own(self, image):
        data = library_data()
        data["entries"][0]["image"] = image
        with pytest.raises(ReadingLibraryError, match="image"):
            parse_library(data)

    def test_what_the_spec_does_not_know_is_a_warning(self):
        document = parse_library(library_data())
        frame = pebbles_spec().library("shapes")
        assert mismatches(document, frame) == []
        assert "no library 'shapes' yet" in mismatches(document, None)[0]
        data = library_data()
        data["entries"][0]["group"] = "flat"
        data["entries"][0]["texts"]["smell"] = {"en": "x"}
        assert mismatches(parse_library(data), frame) == [
            "groups the spec does not have: flat",
            "texts the spec has no section for: smell",
        ]


@pytest.fixture
async def stored(monkeypatch):
    """The library's table in memory, with ``library.session_scope`` pointed at it."""
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[ReadingEntry.__table__]))
    maker = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def scope():
        async with maker() as db:
            yield db
            await db.commit()

    monkeypatch.setattr(library, "session_scope", scope)
    yield
    await engine.dispose()


@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.mark.asyncio
@pytest.mark.usefixtures("stored")
class TestStorage:
    async def test_saved_entries_come_back_in_order_and_from_the_cache(self, redis, monkeypatch):
        await library.save_library(library_data(), profile_id="garden", redis=redis)
        heads = await library.load_heads(redis, "garden", "shapes")
        assert [h.id for h in heads] == ["ring", "egg", "wedge"]
        assert (
            heads[0].label("de") == "Ringstein" and heads[0].brief == "a return; turned: a detour"
        )

        monkeypatch.setattr(library, "session_scope", None)  # the database is not asked again
        assert await library.load_heads(redis, "garden", "shapes") == heads

    async def test_replacing_drops_what_is_gone_and_the_cache(self, redis):
        await library.save_library(library_data(), profile_id="garden", redis=redis)
        await library.load_heads(redis, "garden", "shapes")
        data = library_data()
        data["entries"] = data["entries"][1:]
        await library.save_library(data, profile_id="garden", redis=redis)
        assert [h.id for h in await library.load_heads(redis, "garden", "shapes")] == [
            "egg",
            "wedge",
        ]
        assert await library.get_entry("garden", "shapes", "ring") is None

    async def test_an_invalid_document_changes_nothing(self, redis):
        await library.save_library(library_data(), profile_id="garden", redis=redis)
        with pytest.raises(ReadingLibraryError):
            await library.save_library({"format": "x"}, profile_id="garden", redis=redis)
        assert len(await library.load_heads(None, "garden", "shapes")) == 3

    async def test_another_agent_s_library_is_another(self, redis):
        await library.save_library(library_data(), profile_id="garden", redis=redis)
        assert await library.load_heads(redis, "shore", "shapes") == []
        assert await library.get_entry("shore", "shapes", "ring") is None

    async def test_an_entry_has_its_texts_and_not_the_prompt_s_line(self):
        await library.save_library(library_data(), profile_id="garden")
        entry = await library.get_entry("garden", "shapes", "ring")
        assert entry["texts"]["turned"] == {"en": "It takes a detour."}
        assert entry["image"] == "/site-assets/shapes/ring.webp"
        assert "brief" not in entry

    async def test_a_database_outage_costs_the_list_not_the_reading(self, monkeypatch):
        def boom():
            raise RuntimeError("db down")

        monkeypatch.setattr(library, "session_scope", boom)
        assert await library.load_heads(None, "garden", "shapes") == []


class _Guard:
    redis = None


@pytest.mark.asyncio
@pytest.mark.usefixtures("stored")
class TestRoutes:
    @pytest.fixture(autouse=True)
    def signed_in(self, monkeypatch):
        self.spec = pebbles_spec()

        async def fake_auth(credentials, auth, lang="en"):
            if credentials is None:
                raise HTTPException(status_code=401)
            return object()

        async def fake_profile(profile_id, user, redis, language=None, variant="prod"):
            from types import SimpleNamespace

            return SimpleNamespace(id="garden")

        async def fake_spec(redis=None, profile_id=""):
            return LoadedSpec(self.spec, {})

        monkeypatch.setattr(routes_readings, "_authenticate", fake_auth)
        monkeypatch.setattr(routes_readings, "_resolve_reading_profile", fake_profile)
        monkeypatch.setattr(routes_readings, "load_spec", fake_spec)

    async def _list(self, library_id="shapes", credentials="token"):
        return await routes_readings.get_library(
            library_id, None, "prod", credentials, None, "en", _Guard()
        )

    async def _one(self, entry_id, library_id="shapes", credentials="token"):
        return await routes_readings.get_library_entry(
            library_id, entry_id, None, "prod", credentials, None, "en", _Guard()
        )

    async def test_the_list_and_one_entry(self):
        await library.save_library(library_data(), profile_id="garden")
        listed = await self._list()
        assert [e.id for e in listed.entries] == ["ring", "egg", "wedge"]
        assert all(e.texts is None for e in listed.entries)
        assert listed.library["groups"][0]["id"] == "round"
        assert "a return" not in listed.model_dump_json()  # the prompt's line
        one = await self._one("ring")
        assert one.entry.texts["shows"] == {"en": "A pebble with a white ring."}

    async def test_only_for_a_signed_in_user(self):
        for call in (self._list(credentials=None), self._one("ring", credentials=None)):
            with pytest.raises(HTTPException) as e:
                await call
            assert e.value.status_code == 401

    async def test_unknown_libraries_and_entries_are_404(self):
        await library.save_library(library_data(), profile_id="garden")
        for call in (self._list("colours"), self._one("comet"), self._one("ring", "colours")):
            with pytest.raises(HTTPException) as e:
                await call
            assert e.value.status_code == 404

    async def test_entries_of_a_library_the_spec_no_longer_names_are_not_served(self):
        await library.save_library(library_data(), profile_id="garden")
        self.spec = example_spec()
        with pytest.raises(HTTPException) as e:
            await self._one("ring")
        assert e.value.status_code == 404


def test_the_paths_are_not_under_the_readings_prefix():
    """``/readings/{id}`` would swallow them."""
    paths = {r.path for r in routes_readings.router.routes}
    assert {
        "/api/v1/reading-library/{library_id}",
        "/api/v1/reading-library/{library_id}/{entry_id}",
    } <= paths


@pytest.mark.asyncio
@pytest.mark.usefixtures("stored")
class TestSeedScript:
    @pytest.fixture(autouse=True)
    def agent(self, monkeypatch):
        from types import SimpleNamespace

        from app.api import dependencies
        from scripts import seed_reading_library as script

        async def fake_profile(profile_id, redis=None):
            if profile_id == "nobody":
                return None
            return SimpleNamespace(is_reading=profile_id == "garden", ui_kind="chat")

        async def fake_spec(redis=None, profile_id=""):
            return LoadedSpec(pebbles_spec(), {})

        monkeypatch.setattr(script, "get_profile", fake_profile)
        monkeypatch.setattr(script.reading_spec, "load_spec", fake_spec)
        monkeypatch.setattr(dependencies, "get_redis", lambda: None)
        self.seed = script.seed_reading_library

    async def test_stores_keeps_and_replaces(self, tmp_path):
        path = tmp_path / "library.json"
        path.write_text(json.dumps(library_data()))
        assert (await self.seed("garden", path))[0] == "stored"
        data = library_data()
        data["entries"] = data["entries"][:1]
        path.write_text(json.dumps(data))
        assert (await self.seed("garden", path))[0] == "kept"
        assert len(await library.load_heads(None, "garden", "shapes")) == 3
        assert (await self.seed("garden", path, replace=True))[0] == "stored"
        assert len(await library.load_heads(None, "garden", "shapes")) == 1

    async def test_only_for_a_reading_agent(self, tmp_path):
        path = tmp_path / "library.json"
        path.write_text(json.dumps(library_data()))
        for profile_id in ("nobody", "desk"):
            with pytest.raises(ValueError, match="profile"):
                await self.seed(profile_id, path)
