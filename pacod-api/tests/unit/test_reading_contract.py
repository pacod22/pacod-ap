"""Look first, then read: what the engine appends to a kind's prompt, and what it makes of
the answer. The one call is paid for either way, so both mistakes cost the reader: a wrong
photo that gets a made-up reading, and a good one that is turned down."""

from __future__ import annotations

import pytest

from app.readings import contract, interpret
from app.readings.contract import Refusal, contract_block, judge
from app.readings.library import EntryHead
from tests.unit.reading_support import example_spec, pebbles_spec

ENTRIES = [
    EntryHead("ring", "round", {"en": "Ring", "de": "Ringstein"}, "a return"),
    EntryHead("egg", "round", {"en": "Egg", "de": "Ei"}, "a beginning"),
    EntryHead("wedge", "edged", {"en": "Wedge"}),
]


def _seen(*items) -> list[dict]:
    return [{"position": p, "entry": e, "reversed": r} for p, e, r in items]


GOOD = _seen(("left", "ring", False), ("middle", "egg", True), ("right", "wedge", False))


@pytest.fixture
def pebbles():
    return pebbles_spec().kind("pebbles")


class TestBlock:
    def test_a_kind_that_asks_for_nothing_gets_nothing(self):
        for kind in example_spec().kinds:
            assert contract_block(kind, [], "English") == ""

    def test_it_names_the_places_the_reasons_and_the_entries(self, pebbles):
        block = contract_block(pebbles, ENTRIES, "German")
        assert "left — Morning: x 0.05, y 0.3, w 0.25, h 0.4" in block
        assert '"left", "middle", "right"' in block
        assert "not_pebbles — there are no pebbles in the picture" in block
        assert '"detail" is written in German' in block
        assert "ring — Ring — a return" in block and "wedge — Wedge\n" in block
        assert block.index('"seen"') < block.index('"refused"') < block.index("THE LIST (")

    def test_without_the_library_s_entries_it_asks_for_no_ids(self, pebbles):
        block = contract_block(pebbles, [], "English")
        assert "THE LIST" not in block and '"entry"' not in block and '"reversed"' not in block
        assert '"position"' in block

    def test_it_is_appended_after_the_prompt_and_braces_in_it_are_literal(self, pebbles):
        text = interpret.system_prompt(
            pebbles.prompt,
            photo_plan=pebbles.photo_plan,
            language="de",
            question="Will {it} rain?",
            contract=contract_block(pebbles, ENTRIES, "German"),
        )
        assert text.index("garden journal") < text.index("LOOK FIRST")
        assert '"seen": [{"position": "left", "entry": "ring", "reversed": false}]' in text


class TestJudge:
    def test_a_complete_pattern_is_read(self, pebbles):
        verdict = judge(pebbles, {"seen": GOOD, "title": "x"})
        assert verdict.refusal is None
        assert verdict.seen["middle"].entry == "egg" and verdict.seen["middle"].reversed is True

    def test_the_model_s_refusal(self, pebbles):
        refused = {"reason": "Not_Pebbles ", "detail": "  Only\n grass. "}
        verdict = judge(pebbles, {"seen": [], "refused": refused})
        assert verdict.refusal == Refusal("not_pebbles", "Only grass.")

    @pytest.mark.parametrize("refused", [{"reason": "too_wet"}, {"detail": "?"}, "no", True])
    def test_a_refusal_for_a_reason_the_kind_does_not_have_is_still_one(self, pebbles, refused):
        assert judge(pebbles, {"seen": GOOD, "refused": refused}).refusal.reason == ""

    @pytest.mark.parametrize("nothing", [None, False, "", {}])
    def test_an_empty_refused_is_not_a_refusal(self, pebbles, nothing):
        assert judge(pebbles, {"seen": GOOD, "refused": nothing}).refusal is None

    @pytest.mark.parametrize(
        "seen",
        [
            GOOD[:2],
            [*GOOD, *_seen(("left", "egg", False))],
            [*GOOD[:2], *_seen(("extra", "wedge", False))],
            [],
        ],
        ids=["one missing", "one twice", "one beside its place", "none at all"],
    )
    def test_a_reading_of_an_incomplete_pattern_is_refused(self, pebbles, seen):
        """The model read it anyway; what it wrote down itself says it should not have."""
        assert judge(pebbles, {"seen": seen, "title": "x"}).refusal == Refusal("layout")

    def test_something_else_on_the_table_does_not_matter(self, pebbles):
        assert judge(pebbles, {"seen": [*GOOD, *_seen(("extra", None, None))]}).refusal is None

    @pytest.mark.parametrize("seen", [None, "three pebbles", [1, 2], [{"place": "left"}]])
    def test_an_answer_without_a_usable_seen_is_let_through(self, pebbles, seen):
        """E.g. an edited prompt that asks for another shape: the call is paid for."""
        assert judge(pebbles, {"seen": seen, "title": "x"}).refusal is None

    def test_a_kind_without_refusals_never_refuses(self):
        leaf = example_spec().kind("leaf")
        assert judge(leaf, {"refused": {"reason": "layout"}, "seen": []}).refusal is None


class TestSymbols:
    def _result(self, pebbles, symbols, language="de", entries=ENTRIES, seen=GOOD):
        verdict = judge(pebbles, {"seen": seen})
        return interpret.normalise_result(
            {"symbols": symbols},
            photo_count=1,
            entries=entries,
            seen=verdict.seen,
            language=language,
        )["symbols"]

    def test_a_symbol_is_the_entry_that_lies_there(self, pebbles):
        (symbol,) = self._result(
            pebbles, [{"name": "das Ei (umgedreht)", "meaning": "m", "position": "middle"}]
        )
        assert symbol == {
            "name": "Ei",
            "meaning": "m",
            "photo_index": 0,
            "position": "middle",
            "entry": "egg",
            "reversed": True,
        }

    def test_what_was_seen_wins_over_what_was_written_later(self, pebbles):
        (symbol,) = self._result(
            pebbles, [{"name": "x", "position": "left", "entry": "wedge", "reversed": True}]
        )
        assert (symbol["entry"], symbol["reversed"]) == ("ring", False)

    def test_an_unknown_entry_only_loses_its_link(self, pebbles):
        seen = _seen(("left", "unknown", False), *[(s["position"], "egg", False) for s in GOOD[1:]])
        (symbol,) = self._result(
            pebbles, [{"name": "A pebble", "position": "left", "entry": "comet"}], seen=seen
        )
        assert symbol["name"] == "A pebble" and "entry" not in symbol

    def test_without_a_library_nothing_is_added(self):
        out = interpret.normalise_result(
            {"symbols": [{"name": "vein", "entry": "ring", "reversed": True, "position": "left"}]},
            photo_count=1,
        )
        assert out["symbols"] == [{"name": "vein", "meaning": "", "photo_index": 0}]


class TestStoredRefusal:
    def test_round_trip(self):
        refusal = Refusal("layout", "Zwei „Kiesel“ fehlen.")
        assert contract.decode_refusal(contract.encode_refusal(refusal)) == refusal
        text = contract.error_text(contract.encode_refusal(refusal))
        assert text == "photo_refused: layout (Zwei „Kiesel“ fehlen.)"

    @pytest.mark.parametrize("error", [None, "", "client disconnected", "refused:", "refused:[]"])
    def test_any_other_error_is_not_one(self, error):
        assert contract.decode_refusal(error) is None
        assert contract.error_text(error) == error
