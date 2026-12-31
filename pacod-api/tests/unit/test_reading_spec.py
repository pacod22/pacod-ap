"""The reading spec (app/readings/spec.py): validation, the public view, prompt
resolution, the cache, and the agent editor's per-kind prompts."""

from __future__ import annotations

import json

import fakeredis.aioredis
import pytest

from app.agent_editor.registry import VisionInterpretConfig
from app.readings import spec as spec_mod
from app.readings.spec import (
    LoadedSpec,
    ReadingSpecError,
    check_prompt_template,
    localized,
    parse_spec,
    prompt_for,
)
from tests.unit.reading_support import example_spec, pebbles_data, pebbles_spec, spec_data

BROKEN_PROMPT = 'Return {"title": "x"}'


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
class TestParse:
    def test_the_example_parses(self):
        spec = example_spec()
        assert spec.kind_ids == ("leaf", "stone")
        assert spec.theme_keys == ("calm", "growth", "rest")
        assert [s.label for s in spec.kind("leaf").slots] == ["top", "underside"]
        assert spec.kind("nope") is None

    def test_a_json_string_parses_too(self):
        assert parse_spec(json.dumps(spec_data())).kind_ids == ("leaf", "stone")

    def test_defaults_fill_what_a_minimal_spec_leaves_out(self):
        spec = parse_spec(
            {
                "format": "pacod-reading/1",
                "kinds": [{"id": "x", "prompt": "{photo_plan}", "slots": [{"label": "a"}]}],
            }
        )
        assert spec.languages == ["en"]
        assert spec.themes == []
        slot = spec.kinds[0].slots[0]
        assert (slot.capture.guide, slot.capture.auto, slot.crop) == ("none", "none", "free")

    @pytest.mark.parametrize(
        ("mutate", "where"),
        [
            (lambda d: d.update(format="pacod-reading/2"), "format"),
            (lambda d: d.pop("format"), "format"),
            (lambda d: d.update(unknown=1), "unknown"),
            (lambda d: d["kinds"][0].update(colour="red"), "colour"),
            (lambda d: d.update(kinds=[]), "kinds"),
            (lambda d: d["kinds"].append(dict(d["kinds"][0])), "unique"),
            (lambda d: d["kinds"][0].update(id="Leaf"), "id"),
            (lambda d: d["kinds"][0].update(id="a" * 17), "id"),
            (lambda d: d["kinds"][0].update(slots=[]), "slots"),
            (lambda d: d["kinds"][0]["slots"].append({"label": "top"}), "unique"),
            (lambda d: d["kinds"][0]["slots"][0].update(label="../x"), "label"),
            (lambda d: d["kinds"][0]["slots"][0].update(label="a" * 33), "label"),
            (lambda d: d["kinds"][0]["slots"][0]["capture"].update(guide="star"), "guide"),
            (lambda d: d["kinds"][0]["slots"][0].update(crop="oval"), "crop"),
            (lambda d: d["kinds"][0].update(stages=[[120, {"en": "x"}]]), "stages"),
            (lambda d: d["themes"].append(dict(d["themes"][0])), "unique"),
            (lambda d: d["themes"][0].update(color="red;}body{x"), "color"),
            (lambda d: d["look"]["palette"].update({"color": "red"}), "palette"),
            (lambda d: d["look"]["palette"].update({"--x": "red; }"}), "palette"),
            (lambda d: d["look"]["fonts"].update(css_url="http://insecure"), "css_url"),
            (lambda d: d["look"]["fonts"].update(display="x'; }"), "display"),
            (lambda d: d.update(languages=["english"]), "languages"),
        ],
    )
    def test_invalid_documents_are_refused(self, mutate, where):
        data = spec_data()
        mutate(data)
        with pytest.raises(ReadingSpecError) as e:
            parse_spec(data)
        assert where in str(e.value) or any(where in json.dumps(err) for err in e.value.errors)

    @pytest.mark.parametrize("raw", ["not json", "[]", "42"])
    def test_not_an_object_is_refused(self, raw):
        with pytest.raises(ReadingSpecError):
            parse_spec(raw)

    def test_too_many_kinds(self):
        data = spec_data()
        base = data["kinds"][1]
        data["kinds"] = [dict(base, id=f"k{i}") for i in range(spec_mod.MAX_KINDS + 1)]
        with pytest.raises(ReadingSpecError):
            parse_spec(data)


class TestPromptTemplate:
    def test_the_three_keys_render(self):
        check_prompt_template("{language} {photo_plan} {question_block} {{literal}}")

    @pytest.mark.parametrize(
        "template",
        [
            'Answer as JSON: {"title": "…"}',  # an undoubled brace
            "{user}",  # an unknown key
            "{0}",  # a positional field
            "a stray {",
        ],
    )
    def test_a_template_that_does_not_render_is_refused(self, template):
        with pytest.raises(ValueError):
            check_prompt_template(template)

    def test_a_spec_with_a_broken_prompt_is_refused(self):
        data = spec_data()
        data["kinds"][0]["prompt"] = 'Return {"title": "x"}'
        with pytest.raises(ReadingSpecError) as e:
            parse_spec(data)
        assert "prompt" in str(e.value)

    @pytest.mark.parametrize("prompts", [{"de": BROKEN_PROMPT}, {"de": "  "}, {"German": "x"}])
    def test_so_is_one_with_a_broken_prompt_for_a_language(self, prompts):
        data = spec_data()
        data["kinds"][0]["prompts"] = prompts
        with pytest.raises(ReadingSpecError) as e:
            parse_spec(data)
        assert "prompts" in str(e.value)


class TestPublicView:
    def test_the_prompt_never_reaches_a_browser(self):
        view = example_spec().public_view()
        blob = json.dumps(view)
        assert "garden journal" not in blob  # the prompt's text
        assert "Photo 0" not in blob  # the photo plan's
        assert "format" not in view
        for kind in view["kinds"]:
            assert "prompt" not in kind and "photo_plan" not in kind

    def test_nor_do_the_prompts_by_language(self):
        data = pebbles_data()
        pebbles = data["kinds"][-1]
        pebbles["prompts"] = {"de": "GEHEIM {photo_plan} {question_block}"}
        pebbles["photo_plans"] = {"de": "GEHEIM, vom Foto"}
        pebbles["draw"]["plans"] = {"de": "GEHEIM, gezogen"}
        view = parse_spec(data).public_view()
        assert "GEHEIM" not in json.dumps(view, ensure_ascii=False)
        assert not {"prompts", "photo_plans"} & view["kinds"][-1].keys()
        assert "plans" not in view["kinds"][-1]["draw"]

    def test_everything_the_front_end_needs_is_there(self):
        view = example_spec().public_view()
        leaf = view["kinds"][0]
        assert leaf["slots"][0] == {
            "label": "top",
            "title": {"en": "The top"},
            "hint": {"en": "Lay the leaf flat, top up."},
            "capture": {
                "guide": "circle",
                "auto": "none",
                "quality": "none",
                "upload": "fallback",
            },
            "crop": "square",
        }
        assert leaf["stages"][0] == [10, {"en": "Looking at the veins…", "de": "Die Adern…"}]
        assert view["themes"][0]["color"] == "#6b8f71"
        assert view["look"]["palette"]["--r-ink"] == "#1f2a1f"
        assert view["texts"]["greeting"] == {"en": "Bring me a leaf."}


class TestLayoutRefusalsAndLibraries:
    def test_a_kind_without_them_has_none(self):
        leaf = example_spec().kind("leaf")
        assert (leaf.layout, leaf.refusals, leaf.library, leaf.guide.steps) == (None, [], None, [])

    def test_the_front_end_gets_everything_but_what_is_for_the_model(self):
        view = pebbles_spec().public_view()
        kind = view["kinds"][2]
        assert kind["refusals"] == [
            {
                "key": "not_pebbles",
                "text": {"en": "I see no pebbles.", "de": "Ich sehe keine Kiesel."},
            },
            {"key": "layout", "text": {"en": "Lay them in a row.", "de": "Leg sie in eine Reihe."}},
        ]
        assert "there are no pebbles in the picture" not in json.dumps(view)
        assert [p["id"] for p in kind["layout"]["positions"]] == ["left", "middle", "right"]
        assert kind["slots"][0]["capture"]["upload"] == "first"
        assert kind["guide"]["steps"][0]["de"] == "Such drei Kiesel aus."
        assert view["libraries"][0]["reversed"] == "turned"

    @pytest.mark.parametrize(
        ("break_it", "says"),
        [
            (lambda d: d["kinds"][2]["refusals"].pop(1), "needs a refusal 'layout'"),
            (lambda d: d["kinds"][2].pop("layout"), "needs a layout"),
            (lambda d: d["kinds"][2].update(library="colours"), "no library 'colours'"),
            (lambda d: d["kinds"][2]["layout"]["positions"][2].update(w=0.4), "out of the frame"),
            (
                lambda d: d["kinds"][2]["layout"]["positions"][2].update(id="left"),
                "position ids must be unique",
            ),
            (
                lambda d: d["kinds"][2]["refusals"][0].update(key="layout"),
                "refusal keys must be unique",
            ),
            (lambda d: d["kinds"][2]["refusals"][0].update(text={}), "text"),
            (lambda d: d["libraries"][0].update(reversed="upside_down"), "no section"),
            (lambda d: d["libraries"].append(d["libraries"][0]), "library ids must be unique"),
        ],
    )
    def test_what_does_not_fit_together_is_refused(self, break_it, says):
        data = pebbles_data()
        break_it(data)
        with pytest.raises(ReadingSpecError) as e:
            parse_spec(data)
        assert says in str(e.value)


def test_localized_falls_back_to_english_then_anything():
    assert localized({"en": "a", "de": "b"}, "de") == "b"
    assert localized({"en": "a", "de": "b"}, "ru") == "a"
    assert localized({"de": "b"}, "ru") == "b"
    assert localized({}, "ru", "z") == "z"
    assert localized(None, "ru") == ""


# --------------------------------------------------------------------------- #
# Which prompt a reading uses
# --------------------------------------------------------------------------- #
GOOD_VERSION = "Version prompt. {language} {photo_plan} {question_block}"
GOOD_SETTING = "Setting prompt. {language} {photo_plan} {question_block}"
BROKEN = BROKEN_PROMPT


GERMAN = "Deutscher Text. {photo_plan} {question_block}"


class TestPromptFor:
    def _kind(self, **over):
        return example_spec().kind("leaf").model_copy(update=over)

    def _used(self, kind=None, language="de", *, setting=None, version=None):
        found = prompt_for(
            LoadedSpec(example_spec(), setting or {}), kind or self._kind(), language, version
        )
        return found.template, found.source, found.language

    def test_the_spec_s_prompt_without_overrides(self):
        assert self._used() == (self._kind().prompt, "spec", None)

    def test_the_spec_s_prompt_in_the_reading_s_language(self):
        kind = self._kind(prompts={"de": GERMAN})
        assert self._used(kind) == (GERMAN, "spec", "de")
        # A language without one of its own gets the text for every language, not another's.
        assert self._used(kind, "en") == (kind.prompt, "spec", None)
        assert self._used(kind, "fr") == (kind.prompt, "spec", None)

    def test_the_order(self):
        """Version before setting before spec; in each the language before every language."""
        kind = self._kind(prompts={"de": GERMAN})
        setting = {"leaf": GOOD_SETTING, "leaf.de": "s-de"}
        version = {"leaf": GOOD_VERSION, "leaf.de": "v-de"}
        assert self._used(kind, setting=setting, version=version) == ("v-de", "version", "de")
        del version["leaf.de"]
        assert self._used(kind, setting=setting, version=version)[0] == GOOD_VERSION
        assert self._used(kind, setting=setting) == ("s-de", "setting", "de")
        del setting["leaf.de"]
        assert self._used(kind, setting=setting) == (GOOD_SETTING, "setting", None)
        assert self._used(kind, setting={"leaf.en": "s-en"}) == (GERMAN, "spec", "de")

    def test_another_kind_s_override_is_not_used(self):
        used = self._used(setting={"stone": GOOD_SETTING}, version={"stone.de": GOOD_VERSION})
        assert used[1] == "spec"

    def test_a_kind_that_ends_like_a_language_is_not_mixed_up(self):
        """``leaf_de`` is a kind of its own; ``leaf.de`` is the leaf in German."""
        assert self._used(setting={"leaf_de": GOOD_SETTING})[1] == "spec"
        assert self._used(self._kind(id="leaf_de"), setting={"leaf.de": "s-de"})[1] == "spec"

    def test_a_broken_override_is_skipped(self):
        setting = {"leaf.de": BROKEN, "leaf": GOOD_SETTING}
        assert self._used(setting=setting, version={"leaf": BROKEN})[0] == GOOD_SETTING
        assert self._used(setting={"leaf": BROKEN})[1] == "spec"


class TestVisionNodePrompts:
    """The vision node's per-kind prompts, as the agent editor stores them."""

    def test_prompts_are_a_map(self):
        cfg = VisionInterpretConfig.model_validate({"prompts": {"leaf": GOOD_VERSION}})
        assert cfg.prompts == {"leaf": GOOD_VERSION}

    def test_a_kind_s_prompt_as_its_own_field_is_folded_in(self):
        """A stored graph that carries ``reading_<kind>`` fields still loads (the
        configs refuse unknown fields) and means the same."""
        cfg = VisionInterpretConfig.model_validate(
            {"vision_model": "m", "reading_leaf": GOOD_VERSION, "reading_stone": None}
        )
        assert cfg.prompts == {"leaf": GOOD_VERSION}
        assert cfg.vision_model == "m"

    def test_a_prompt_for_one_language(self):
        cfg = VisionInterpretConfig.model_validate(
            {"prompts": {"leaf": GOOD_VERSION, "leaf.de": GERMAN}}
        )
        assert cfg.prompts == {"leaf": GOOD_VERSION, "leaf.de": GERMAN}

    def test_the_map_wins_over_a_loose_field(self):
        cfg = VisionInterpretConfig.model_validate(
            {"prompts": {"leaf": GOOD_VERSION}, "reading_leaf": GOOD_SETTING}
        )
        assert cfg.prompts == {"leaf": GOOD_VERSION}

    def test_other_unknown_fields_are_still_refused(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            VisionInterpretConfig.model_validate({"temperature_x": 1})

    def test_the_prompts_target_the_reading_config(self):
        schema = VisionInterpretConfig.model_json_schema()
        assert schema["properties"]["prompts"]["x-target"] == "reading.prompts"


# --------------------------------------------------------------------------- #
# Storage and cache
# --------------------------------------------------------------------------- #
@pytest.fixture
def redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def rows(monkeypatch):
    """The profile's app_settings rows, as _load_rows would read them."""
    state = {"spec": json.dumps(spec_data()), "prompts": {}, "reads": 0}

    async def fake_load_rows(profile_id):
        state["reads"] += 1
        return state["spec"], dict(state["prompts"])

    monkeypatch.setattr(spec_mod, "_load_rows", fake_load_rows)
    return state


@pytest.mark.asyncio
class TestLoad:
    async def test_loads_and_caches(self, redis, rows):
        rows["prompts"] = {"leaf": GOOD_SETTING}
        first = await spec_mod.load_spec(redis, "garden")
        second = await spec_mod.load_spec(redis, "garden")
        assert first.spec.kind_ids == second.spec.kind_ids == ("leaf", "stone")
        assert second.prompt_overrides == {"leaf": GOOD_SETTING}
        assert rows["reads"] == 1

    async def test_no_spec_is_none(self, redis, rows):
        rows["spec"] = None
        assert (await spec_mod.load_spec(redis, "garden")).spec is None

    async def test_a_stored_spec_that_no_longer_validates_is_none(self, redis, rows):
        rows["spec"] = json.dumps({"format": "pacod-reading/1", "kinds": []})
        assert (await spec_mod.load_spec(redis, "garden")).spec is None

    async def test_a_database_outage_is_none_not_an_error(self, redis, monkeypatch):
        async def boom(profile_id):
            raise RuntimeError("db down")

        monkeypatch.setattr(spec_mod, "_load_rows", boom)
        loaded = await spec_mod.load_spec(redis, "garden")
        assert loaded.spec is None and loaded.prompt_overrides == {}

    async def test_save_validates_stores_and_drops_the_cache(self, redis, rows, monkeypatch):
        written = []

        async def fake_upsert(scope, profile_id, items, updated_by):
            written.append((profile_id, items, updated_by))
            rows["spec"] = items[0][1]

        monkeypatch.setattr(spec_mod, "upsert_setting_rows", fake_upsert)
        await spec_mod.load_spec(redis, "garden")  # warm the cache

        data = spec_data()
        data["kinds"] = data["kinds"][:1]
        saved = await spec_mod.save_spec(data, profile_id="garden", updated_by="a@x", redis=redis)

        assert saved.kind_ids == ("leaf",)
        ((profile_id, items, updated_by),) = written
        assert (profile_id, updated_by) == ("garden", "a@x")
        assert items[0][0] == "reading.spec"
        assert (await spec_mod.load_spec(redis, "garden")).spec.kind_ids == ("leaf",)

    async def test_only_what_the_document_names_is_stored(self, redis, monkeypatch):
        """A default written out is a field an older image refuses, and with it the whole
        spec: going back to one would leave the agent without any."""
        stored = []

        async def fake_upsert(scope, profile_id, items, updated_by):
            stored.append(json.loads(items[0][1]))

        monkeypatch.setattr(spec_mod, "upsert_setting_rows", fake_upsert)
        await spec_mod.save_spec(spec_data(), profile_id="garden", redis=redis)
        assert stored == [spec_data()]

    async def test_save_refuses_an_invalid_spec_and_writes_nothing(self, redis, monkeypatch):
        async def fake_upsert(*a, **k):  # pragma: no cover - must not be reached
            raise AssertionError("written")

        monkeypatch.setattr(spec_mod, "upsert_setting_rows", fake_upsert)
        with pytest.raises(ReadingSpecError):
            await spec_mod.save_spec({"format": "x"}, profile_id="garden", redis=redis)
