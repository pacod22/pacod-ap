"""Unit tests for the reading module (app/readings/).

DB-free. Covers the four things that would silently break the product:
  * image normalisation — EXIF stripped, orientation honoured, size bounded;
  * the LLM boundary — multimodal blocks assembled correctly, and image payloads
    redacted out of everything that reaches the logs / debug_interactions;
  * result coercion — a creative reply still renders, a nonsense box is dropped;
  * prompt safety — the templates render, and a user question can't break them.

The kinds, slots and themes are the example spec's (tests/fixtures/reading/spec.json).
"""

from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from app.readings import images, interpret, storage
from app.services.llm_client import _redact_content, _user_preview
from tests.unit.reading_support import example_spec
from tests.unit.reading_support import jpeg as _jpeg

THEMES = ("calm", "growth", "rest")


class TestNormalise:
    def test_bounds_the_longest_edge(self):
        out = images.normalise(_jpeg(4000, 3000), max_px=1568, quality=85)
        assert max(out.width, out.height) == 1568
        assert out.height == 1176  # aspect ratio preserved

    def test_small_image_is_not_upscaled(self):
        out = images.normalise(_jpeg(400, 300), max_px=1568, quality=85)
        assert (out.width, out.height) == (400, 300)

    def test_strips_exif(self):
        exif = Image.new("RGB", (10, 10)).getexif()
        exif[0x010F] = "TestCamera"  # Make
        exif[0x0112] = 1  # Orientation
        original = _jpeg(600, 400, exif=exif.tobytes())
        assert Image.open(io.BytesIO(original)).getexif(), "fixture must carry EXIF"

        out = images.normalise(original, max_px=1568, quality=85)
        assert not Image.open(io.BytesIO(out.data)).getexif()

    def test_honours_orientation_flag(self):
        """A phone photo tagged 'rotate 90°' must come out already rotated —
        otherwise the model reads a sideways photo and its boxes are rotated too."""
        exif = Image.new("RGB", (10, 10)).getexif()
        exif[0x0112] = 6  # rotate 90° CW on display
        out = images.normalise(_jpeg(800, 400, exif=exif.tobytes()), max_px=1568, quality=85)
        assert (out.width, out.height) == (400, 800)

    def test_sha256_is_of_the_stored_bytes(self):
        import hashlib

        out = images.normalise(_jpeg(), max_px=1568, quality=85)
        assert out.sha256 == hashlib.sha256(out.data).hexdigest()

    def test_rejects_a_non_image(self):
        with pytest.raises(images.UnreadableImageError):
            images.normalise(b"this is not a jpeg", max_px=1568, quality=85)


class TestQuality:
    def test_flat_dark_frame_is_flagged(self):
        q = images.score_quality(_jpeg(400, 400, (2, 2, 2)))
        assert not q.ok
        assert q.hint in {"blurred", "too_dark"}

    def test_textured_frame_passes(self):
        assert images.score_quality(_jpeg(600, 600)).ok

    def test_never_raises_on_garbage(self):
        q = images.score_quality(b"not an image")
        assert q.ok is True  # degrades to "usable" rather than blocking an upload


class TestUserContent:
    def _photos(self, n=2):
        return [
            interpret.ReadingPhotoInput(slot=i, label=f"angle_{i}", data=_jpeg(64, 64))
            for i in range(n)
        ]

    def test_each_photo_is_announced_before_it_is_sent(self):
        content = interpret.build_user_content(self._photos(3))
        # text, image, text, image, text, image, closing text
        assert len(content) == 7
        for i in range(3):
            assert content[i * 2]["type"] == "text"
            assert f"Photo index {i}" in content[i * 2]["text"]
            assert content[i * 2 + 1]["type"] == "image_url"

    def test_images_are_inline_data_uris(self):
        url = interpret.build_user_content(self._photos(1))[1]["image_url"]["url"]
        assert url.startswith("data:image/jpeg;base64,")


class TestRedaction:
    """The guard that keeps base64 photos out of debug_interactions and the logs."""

    def _messages(self):
        return [
            {"role": "system", "content": "you are a reader"},
            {
                "role": "user",
                "content": interpret.build_user_content(
                    [interpret.ReadingPhotoInput(slot=0, label="a", data=_jpeg(256, 256))]
                ),
            },
        ]

    def test_image_payload_is_replaced_by_a_size_marker(self):
        redacted = _redact_content(self._messages())
        blob = json.dumps(redacted)
        assert "base64," not in blob
        assert "<image ~" in blob

    def test_text_blocks_survive(self):
        redacted = _redact_content(self._messages())
        assert redacted[0]["content"] == "you are a reader"
        assert "Photo index 0" in redacted[1]["content"][0]["text"]

    def test_short_urls_are_left_alone(self):
        block = {"type": "image_url", "image_url": {"url": "https://example.com/leaf.jpg"}}
        assert _redact_content(block) == block

    def test_preview_of_a_multimodal_turn_is_bounded_and_image_free(self):
        content = interpret.build_user_content(
            [interpret.ReadingPhotoInput(slot=0, label="a", data=_jpeg(512, 512))]
        )
        preview = _user_preview(content, limit=500)
        assert len(preview) <= 500
        assert "base64," not in preview

    def test_plain_string_turn_is_unchanged(self):
        assert _user_preview("what is the VAT rate?") == "what is the VAT rate?"


class TestParseResult:
    def test_plain_json(self):
        assert interpret.parse_result('{"title": "x"}') == {"title": "x"}

    def test_markdown_fence(self):
        assert interpret.parse_result('```json\n{"title": "x"}\n```') == {"title": "x"}

    def test_surrounding_chatter(self):
        got = interpret.parse_result('Here is the reading:\n{"title": "x"}\nHope it helps.')
        assert got == {"title": "x"}

    def test_unparseable_raises(self):
        from app.core.exceptions import UpstreamError

        with pytest.raises(UpstreamError):
            interpret.parse_result("the leaf is blank and so am I")


class TestNormaliseResult:
    def _full(self):
        return {
            "title": "A bird at the rim",
            "narrative": ["First.", "Second."],
            "symbols": [
                {
                    "name": "bird",
                    "meaning": "freedom",
                    "photo_index": 1,
                    "box": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4},
                },
            ],
            "themes": [{"key": "calm", "score": 0.74, "line": "It arrives."}],
            "timeline": [{"when": "days", "label": "the bird"}],
            "closing_line": "It does not ask.",
        }

    def test_timeline_words_left_in_english_are_translated(self):
        data = {"timeline": [{"when": w, "label": "x"} for w in ("Days", "a year", "лято")]}

        def whens(language):
            out = interpret.normalise_result(data, photo_count=1, language=language)
            return [p["when"] for p in out["timeline"]]

        assert whens("bg") == ["дни", "година", "лято"]
        assert whens("en") == whens("fr") == ["Days", "a year", "лято"]

    def test_happy_path(self):
        out = interpret.normalise_result(self._full(), photo_count=3, theme_keys=THEMES)
        assert out["title"] == "A bird at the rim"
        assert out["symbols"][0]["box"] == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}
        assert out["symbols"][0]["photo_index"] == 1

    def test_every_spec_theme_in_the_spec_order(self):
        out = interpret.normalise_result(self._full(), photo_count=1, theme_keys=THEMES)
        assert [t["key"] for t in out["themes"]] == ["calm", "growth", "rest"]
        assert out["themes"][1]["score"] == 0.0  # absent → nothing to say, not missing

    def test_a_theme_the_spec_does_not_name_is_dropped(self):
        data = self._full()
        data["themes"].append({"key": "money", "score": 0.9, "line": "x"})
        out = interpret.normalise_result(data, photo_count=1, theme_keys=THEMES)
        assert "money" not in [t["key"] for t in out["themes"]]

    def test_no_themes_in_the_spec_means_none_in_the_result(self):
        assert interpret.normalise_result(self._full(), photo_count=1)["themes"] == []

    def test_percentage_scores_are_accepted(self):
        data = self._full()
        data["themes"] = [{"key": "growth", "score": 74, "line": "x"}]
        out = interpret.normalise_result(data, photo_count=1, theme_keys=THEMES)
        assert out["themes"][1]["score"] == 0.74

    def test_out_of_range_photo_index_falls_back_to_the_first(self):
        data = self._full()
        data["symbols"][0]["photo_index"] = 9
        assert interpret.normalise_result(data, photo_count=2)["symbols"][0]["photo_index"] == 0

    def test_missing_box_is_allowed(self):
        data = self._full()
        del data["symbols"][0]["box"]
        assert "box" not in interpret.normalise_result(data, photo_count=1)["symbols"][0]

    def test_nonsense_box_is_dropped_not_the_symbol(self):
        data = self._full()
        data["symbols"][0]["box"] = {"x": "left", "y": 0.2, "w": 0.3, "h": 0.4}
        out = interpret.normalise_result(data, photo_count=1)
        assert out["symbols"][0]["name"] == "bird"
        assert "box" not in out["symbols"][0]

    def test_overflowing_box_is_clamped(self):
        data = self._full()
        data["symbols"][0]["box"] = {"x": 0.8, "y": 0.9, "w": 0.9, "h": 0.9}
        box = interpret.normalise_result(data, photo_count=1)["symbols"][0]["box"]
        assert box["x"] + box["w"] <= 1.0 and box["y"] + box["h"] <= 1.0

    def test_zero_area_box_is_dropped(self):
        data = self._full()
        data["symbols"][0]["box"] = {"x": 0.1, "y": 0.1, "w": 0, "h": 0.2}
        assert "box" not in interpret.normalise_result(data, photo_count=1)["symbols"][0]

    def test_empty_reply_degrades_rather_than_raising(self):
        out = interpret.normalise_result({}, photo_count=1, theme_keys=THEMES)
        assert out["title"] == "" and out["symbols"] == [] and out["narrative"] == []
        assert len(out["themes"]) == 3

    def test_narrative_given_as_one_blob_is_split(self):
        out = interpret.normalise_result({"narrative": "One.\n\nTwo."}, photo_count=1)
        assert out["narrative"] == ["One.", "Two."]

    def test_narrative_text_joins_the_speakable_parts(self):
        result = interpret.normalise_result(self._full(), photo_count=1, theme_keys=THEMES)
        text = interpret.narrative_text(result)
        assert "A bird at the rim" in text and "It arrives." in text and "It does not ask." in text


class TestPrompts:
    def _render(self, kind_id="leaf", *, language="en", question=None):
        kind = example_spec().kind(kind_id)
        return interpret.system_prompt(
            kind.prompt, photo_plan=kind.photo_plan, language=language, question=question
        )

    def test_every_kind_renders(self):
        for kind in example_spec().kind_ids:
            out = self._render(kind, language="bg")
            for key in ("{language}", "{photo_plan}", "{question_block}", "{{"):
                assert key not in out  # every placeholder filled, every literal brace single
            assert "Bulgarian" in out

    def test_doubled_braces_come_out_single(self):
        assert '{"title": "…"' in self._render("leaf")

    def test_photo_plan_is_the_kind_s(self):
        assert "underside" in self._render("leaf")
        assert "Photo 0 — the stone." in self._render("stone")

    def test_question_is_spliced_as_a_value_not_a_format_string(self):
        """A question full of braces must not blow up (or inject into) the template."""
        out = self._render(question="Will {they} call? {oops")
        assert "Will {they} call? {oops" in out

    def test_no_question_says_so(self):
        assert "None was asked" in self._render(question="   ")

    @pytest.mark.parametrize(
        ("written_in", "heading"),
        [(None, "THE QUESTION"), ("en", "THE QUESTION"), ("fr", "THE QUESTION"),
         ("bg", "ВЪПРОСЪТ"), ("de", "DIE FRAGE"), ("ru", "ВОПРОС")],
    )  # fmt: skip
    @pytest.mark.parametrize("question", [None, "Will {they} call?"])
    def test_the_question_s_lines_follow_the_prompt_s_language(self, written_in, heading, question):
        block = interpret.question_block(question, written_in)
        assert block.startswith(f"\n{heading}\n") and block.endswith("\n")
        assert (question in block) if question else (len(block.splitlines()) == 3)


class TestStoragePaths:
    def test_paths_are_scoped_by_profile_and_reading(self, monkeypatch):
        from app.core.config import get_settings

        monkeypatch.setattr(get_settings(), "reading_storage_dir", "/srv/readings")
        assert str(storage.photo_path("garden", "abc123", 2)) == "/srv/readings/garden/abc123/2.jpg"
        assert (
            str(storage.audio_path("garden", "abc123")) == "/srv/readings/garden/abc123/audio.mp3"
        )

    @pytest.mark.parametrize("bad", ["../etc", "a/b", "", "x" * 100])
    def test_traversal_segments_are_refused(self, bad):
        with pytest.raises(ValueError):
            storage.reading_dir(bad, "ok")
        with pytest.raises(ValueError):
            storage.reading_dir("ok", bad)
