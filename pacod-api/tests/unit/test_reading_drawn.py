"""A reading drawn on the screen instead of photographed (app/readings/drawn.py).

Nothing has to be recognised, so nothing may be guessed either: a draw that does not fit is
refused before it costs anything, the model never gets a picture, and what lies where comes
from the draw, whatever the model answers."""

from __future__ import annotations

import io
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile

from app.api import routes_readings
from app.readings import contract, drawn, interpret
from app.readings.drawn import BadDrawError, DrawnThing
from app.readings.spec import LoadedSpec, ReadingSpecError, parse_spec
from tests.unit.reading_support import (
    example_spec,
    jpeg,
    library_heads,
    pebbles_data,
    pebbles_spec,
)
from tests.unit.test_reading_routes import (
    _capture_debug_rows,
    _drain,
    _llm_returning,
    _patch_interpret,
)

DRAW = [
    {"position": "right", "entry": "wedge", "reversed": False},
    {"position": "left", "entry": "ring", "reversed": True},
    {"position": "middle", "entry": "egg"},
]
THINGS = [
    DrawnThing("left", "ring", True),
    DrawnThing("middle", "egg", False),
    DrawnThing("right", "wedge", False),
]


@pytest.fixture
def pebbles():
    return pebbles_spec().kind("pebbles")


class TestSpec:
    def test_the_plan_is_the_model_s_alone(self):
        kind = next(k for k in pebbles_spec().public_view()["kinds"] if k["id"] == "pebbles")
        assert set(kind["draw"]) == {"intro", "back_svg", "aspect", "reversed"}
        assert "bag" not in json.dumps({**kind, "draw": {**kind["draw"], "intro": {}}})

    def test_a_kind_without_one_says_so(self):
        assert all(k["draw"] is None for k in example_spec().public_view()["kinds"])

    @pytest.mark.parametrize("missing", ["layout", "library"])
    def test_it_needs_places_and_things(self, missing):
        data = pebbles_data()
        kind = data["kinds"][-1]
        del kind[missing]
        kind["slots"][0]["capture"]["guide"] = "none"
        with pytest.raises(ReadingSpecError, match="a draw needs a layout and a library"):
            parse_spec(data)

    @pytest.mark.parametrize("field", [{"aspect": 0}, {"reversed": 1.5}, {"back": "x"}])
    def test_its_numbers_are_bounded(self, field):
        data = pebbles_data()
        data["kinds"][-1]["draw"].update(field)
        with pytest.raises(ReadingSpecError):
            parse_spec(data)


class TestParse:
    def test_a_complete_draw_in_the_order_of_the_places(self, pebbles):
        assert drawn.parse(json.dumps(DRAW), pebbles, library_heads()) == THINGS
        # As it is stored, and read again when the reading is asked for.
        assert drawn.parse(drawn.encode(THINGS), pebbles, library_heads()) == THINGS

    @pytest.mark.parametrize(
        "raw",
        [
            "not json",
            "{}",
            "[1, 2, 3]",
            DRAW[:2],
            [*DRAW, {"position": "left", "entry": "egg"}],
            [*DRAW[:2], {"position": "above", "entry": "egg"}],
            [*DRAW[:2], {"position": "middle", "entry": "cube"}],
            [*DRAW[:2], {"position": "middle", "entry": ["egg"]}],
            [*DRAW[:2], {"position": ["middle"], "entry": "egg"}],
            [*DRAW[:2], {"position": "middle", "entry": "ring"}],
            [*DRAW[:2], {"position": "middle", "entry": "egg", "reversed": "yes"}],
        ],
        ids=[
            "no json", "no list", "no objects", "a place empty", "a place twice",
            "no such place", "no such entry", "entry no text", "place no text",
            "an entry twice", "reversed no bool",
        ],
    )  # fmt: skip
    def test_a_draw_that_does_not_fit_is_refused(self, pebbles, raw):
        with pytest.raises(BadDrawError):
            drawn.parse(raw, pebbles, library_heads())

    def test_without_the_library_s_entries_there_is_no_draw(self, pebbles):
        """E.g. a library that could not be loaded: better no reading than one of ids."""
        with pytest.raises(BadDrawError):
            drawn.parse(DRAW, pebbles, [])

    def test_a_kind_that_is_only_photographed(self):
        with pytest.raises(BadDrawError):
            drawn.parse(DRAW, example_spec().kind("leaf"), library_heads())


class TestPrompt:
    def test_it_says_what_lies_where_and_asks_for_nothing_else(self, pebbles):
        text = interpret.system_prompt(
            pebbles.prompt,
            photo_plan=drawn.photo_plan(pebbles),
            language="de",
            question=None,
            contract=drawn.drawn_block(pebbles, THINGS, library_heads()),
        )
        assert "No photo — three pebbles taken out of a bag." in text
        assert "left — Morning: Ring, upside down — a return; turned: a detour" in text
        assert "middle — Noon: Egg, the right way up — a beginning" in text
        assert "right — Evening: Wedge, the right way up\n" in text
        # None of the photo's contract: nothing to look at, to refuse or to pick from.
        for photo_only in ("LOOK FIRST", '"seen"', '"refused"', "THE LIST", "Photo 0"):
            assert photo_only not in text

    def test_a_draw_without_a_plan_of_its_own(self, pebbles):
        bare = pebbles.model_copy(update={"draw": pebbles.draw.model_copy(update={"plan": ""})})
        assert "No photo" in drawn.photo_plan(bare)

    def test_the_plan_in_the_language_of_the_prompt(self, pebbles):
        both = pebbles.model_copy(
            update={"draw": pebbles.draw.model_copy(update={"plans": {"de": "Kein Foto."}})}
        )
        assert drawn.photo_plan(both, "de") == "Kein Foto."
        assert drawn.photo_plan(both, "fr") == drawn.photo_plan(both) == pebbles.draw.plan


class TestSymbols:
    def _symbols(self, pebbles, answered, language="de"):
        heads = library_heads()
        return interpret.normalise_result(
            {"symbols": drawn.symbols(pebbles, THINGS, heads, answered)},
            photo_count=0,
            entries=heads,
            seen=drawn.seen(THINGS),
            language=language,
        )["symbols"]

    def test_only_what_is_said_comes_from_the_model(self, pebbles):
        out = self._symbols(
            pebbles,
            [
                {"position": "Middle", "name": "Der Keil", "meaning": "m", "reversed": True},
                {"position": "left", "entry": "egg", "meaning": "l", "box": {"x": 0}},
            ],
        )
        assert [(s["position"], s["entry"], s["reversed"], s["name"], s["meaning"]) for s in out] == [
            ("left", "ring", True, "Ringstein", "l"),
            ("middle", "egg", False, "Ei", "m"),
            ("right", "wedge", False, "Keil", ""),
        ]  # fmt: skip
        assert all(s["photo_index"] == 0 and set(s["box"]) == {"x", "y", "w", "h"} for s in out)

    def test_an_answer_that_names_no_places_is_taken_in_order(self, pebbles):
        out = self._symbols(pebbles, [{"meaning": m} for m in "abc"])
        assert [s["meaning"] for s in out] == ["a", "b", "c"]
        assert [s["meaning"] for s in self._symbols(pebbles, [{"meaning": "a"}])] == ["", "", ""]

    @pytest.mark.parametrize("answered", [None, "none", [], [1, None]])
    def test_all_of_them_are_there_whatever_the_answer(self, pebbles, answered):
        assert [s["entry"] for s in self._symbols(pebbles, answered)] == ["ring", "egg", "wedge"]


@pytest.mark.parametrize(
    ("aspect", "expected"),
    [
        # The frame is 1.5 wide: a place of 0.25 x 0.4 is 0.375 x 0.4 in heights.
        (0.5, {"x": 0.05 + (0.25 - 0.4 * 0.5 / 1.5) / 2, "y": 0.3, "w": 0.4 * 0.5 / 1.5, "h": 0.4}),
        (1.25, {"x": 0.05, "y": 0.3 + (0.4 - 0.3) / 2, "w": 0.25, "h": 0.3}),
    ],
    ids=["narrower than its place", "wider"],
)
def test_a_thing_fills_its_place_without_being_stretched(pebbles, aspect, expected):
    # The same numbers as in pacod-ui's draw.test.ts: the browser draws the picture by them.
    box = drawn.frame(pebbles.layout.positions[0], pebbles.layout, aspect)
    assert box == pytest.approx(expected)
    assert box["w"] * pebbles.layout.aspect / box["h"] == pytest.approx(aspect)


# --------------------------------------------------------------------------- #
# The routes
# --------------------------------------------------------------------------- #
@pytest.fixture
def world(monkeypatch):
    """A drawn reading of the pebbles, its picture gone from the disk."""
    debug = _capture_debug_rows(monkeypatch)
    guard = _patch_interpret(monkeypatch, photo_bytes=None)
    seen = SimpleNamespace(
        audits=[], credits=0, written=[], added=[], sent=[], heads=library_heads(), debug=debug
    )
    row = SimpleNamespace(
        id="r1", status="draft", kind="pebbles", language="de", question=None, error=None,
        profile_id="garden", agent_variant=None, agent_version_id=None,
        drawn_json=drawn.encode(THINGS),
    )  # fmt: skip

    async def fake_load(reading_id, user, lang="en"):
        return row

    async def fake_spec(redis=None, profile_id=""):
        return LoadedSpec(pebbles_spec(), {})

    async def fake_heads(redis, profile_id, library_id):
        return seen.heads

    async def fake_audit(**kw):
        seen.audits.append(kw)

    async def fake_quota(*a, reserve, **k):
        seen.credits += int(reserve)

    async def no_photos(reading_id):  # pragma: no cover - must not be asked for
        raise AssertionError("a drawn reading looks at no photo")

    async def fake_effective(profile, variant, redis=None):
        return SimpleNamespace(version_id=None, reading=None)

    @asynccontextmanager
    async def fake_db():
        class _S:
            async def execute(self, stmt):
                seen.written.append(dict(stmt.compile().params))

            async def flush(self):
                return None

            def add(self, obj):
                seen.added.append(obj)

        yield _S()

    def answers(content: dict):
        def client():
            llm = _llm_returning(json.dumps(content))
            ask = llm.chat_json

            async def recorded(**kw):
                seen.sent.append(kw)
                return await ask(**kw)

            llm.chat_json = recorded
            return llm

        monkeypatch.setattr(routes_readings, "get_llm_client", client)

    m = routes_readings
    monkeypatch.setattr(m, "_load_owned", fake_load)
    monkeypatch.setattr(m, "load_spec", fake_spec)
    monkeypatch.setattr(m.library, "load_heads", fake_heads)
    monkeypatch.setattr(m, "record_audit", fake_audit)
    monkeypatch.setattr(m, "_quota", fake_quota)
    monkeypatch.setattr(m, "_photos_of", no_photos)
    monkeypatch.setattr(m, "session_scope", fake_db)
    monkeypatch.setattr(m, "resolve_effective_agent", fake_effective)
    monkeypatch.setattr(m, "turn_variant", lambda profile, variant: variant)
    monkeypatch.setattr(m.storage, "write_bytes", lambda path, data: None)
    seen.guard, seen.row, seen.answers = guard, row, answers
    return seen


async def _interpret(world) -> list[dict]:
    response = await routes_readings.interpret_reading(
        "r1", request=None, credentials=None, auth=None, quota_guard=world.guard, lang="en"
    )
    return [{**e, "data": json.loads(e["data"])} for e in await _drain(response)]


@pytest.mark.asyncio
class TestInterpret:
    async def test_the_model_gets_names_and_no_picture(self, world):
        world.answers({"title": "Drei", "symbols": [{"position": "left", "meaning": "l"}]})
        events = await _interpret(world)
        assert [e["event"] for e in events][-2:] == ["result", "done"]
        symbols = events[-2]["data"]["result"]["symbols"]
        assert [s["entry"] for s in symbols] == ["ring", "egg", "wedge"]
        (call,) = world.sent
        assert [b["type"] for b in call["user_content"]] == ["text"]
        assert "Ring, upside down" in call["system"]
        assert world.credits == 1
        (audit,) = world.audits
        assert audit["event_type"] == "reading_completed"
        assert json.loads(audit["detail"])["drawn"] is True

    async def test_it_cannot_be_turned_down(self, world):
        world.answers({"seen": [], "refused": {"reason": "layout"}, "title": "Drei"})
        assert (await _interpret(world))[-1]["event"] == "done"
        assert world.written[-1]["status"] == "ready"

    async def test_an_entry_that_is_gone_costs_nothing(self, world):
        world.heads = world.heads[1:]
        with pytest.raises(HTTPException) as e:
            await _interpret(world)
        assert e.value.status_code == 400 and e.value.detail["code"] == "bad_draw"
        assert world.credits == 0 and world.sent == []


@pytest.mark.asyncio
class TestCreate:
    async def _create(self, world, things, files=1, kind="pebbles"):
        return await routes_readings.create_reading(
            kind=kind,
            profile_id=None,
            agent_variant="prod",
            language="de",
            question=None,
            drawn_things=things if things is None else json.dumps(things),
            files=[UploadFile(io.BytesIO(jpeg(300, 200)), filename="0.jpg") for _ in range(files)],
            credentials=None,
            auth=None,
            quota_guard=world.guard,
            lang="en",
        )

    async def test_the_draw_is_kept_with_its_picture(self, world):
        out = await self._create(world, DRAW)
        assert [t.model_dump() for t in out.drawn] == [
            {"position": t.position, "entry": t.entry, "reversed": t.reversed} for t in THINGS
        ]
        row, photo = world.added
        assert drawn.parse(row.drawn_json, pebbles_spec().kind("pebbles"), world.heads) == THINGS
        assert photo.slot == 0
        assert routes_readings._to_out(row, [photo]).drawn == out.drawn

    async def test_a_photographed_reading_has_none(self, world):
        out = await self._create(world, None)
        assert out.drawn is None and world.added[0].drawn_json is None

    @pytest.mark.parametrize(
        ("things", "files", "kind"), [(DRAW[:2], 1, "pebbles"), (DRAW, 2, "pebbles"), (DRAW, 1, "leaf")]
    )  # fmt: skip
    async def test_a_draw_that_does_not_fit_stores_nothing(self, world, things, files, kind):
        with pytest.raises(HTTPException) as e:
            await self._create(world, things, files, kind)
        assert e.value.status_code == 400 and e.value.detail["code"] == "bad_draw"
        assert world.added == []


def test_a_photo_of_the_same_kind_is_read_as_before(pebbles):
    """Being drawable changes nothing for a photo: its contract does not know the draw."""
    undrawn = pebbles.model_copy(update={"draw": None})
    for language in ("English", "German"):
        assert contract.contract_block(pebbles, library_heads(), language) == (
            contract.contract_block(undrawn, library_heads(), language)
        )


@pytest.mark.parametrize("drawn_json, told", [(None, False), ('[{"position": "left"}]', True)])
async def test_a_shared_link_says_that_it_was_drawn_but_not_what(monkeypatch, drawn_json, told):
    """The page words the picture by it; the draw itself stays the owner's."""
    row = SimpleNamespace(
        id="r1",
        profile_id="garden",
        kind="pebbles",
        language="en",
        title="T",
        result_json=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        drawn_json=drawn_json,
    )

    async def by_slug(*_):
        return row

    async def no_spec(*_):
        return SimpleNamespace(spec=None)

    monkeypatch.setattr(routes_readings, "_by_slug", by_slug)
    monkeypatch.setattr(routes_readings, "load_spec", no_spec)
    monkeypatch.setattr(routes_readings, "get_redis", lambda: None)
    monkeypatch.setattr(routes_readings.storage, "read_bytes", lambda *_: None)
    out = await routes_readings.public_reading("slug", "en")
    assert out.drawn is told
    assert "position" not in out.model_dump_json()
