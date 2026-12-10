"""The readings API's wire contract, as installed native clients use it.

A native reading app is released separately and cannot be updated in step with the
server: it calls ``/api/v1/{auth/me,quota,my-profiles,readings…}`` (behind the edge's
``/native/`` prefix) with the paths, multipart fields, response fields, SSE frames and
status codes pinned here. A change that breaks one of these breaks every installed app,
so these tests change only with a new client version that no longer needs the old
shape. Adding a field is always fine; renaming or removing one is not.
"""

from __future__ import annotations

import inspect
import json
from types import SimpleNamespace

import pytest
from fastapi.params import File, Form

from app.api import routes_auth, routes_chat, routes_readings
from app.core.exceptions import QuotaExceededError, RateLimitError
from app.core.models import QuotaState
from app.readings import interpret


def _routes(router) -> set[tuple[str, str]]:
    return {(m, r.path) for r in router.routes for m in getattr(r, "methods", ())}


def _required(model) -> set[str]:
    return {name for name, f in model.model_fields.items() if f.is_required()}


class TestPaths:
    def test_the_reading_routes(self):
        assert {
            ("POST", "/api/v1/readings"),
            ("GET", "/api/v1/readings"),
            ("GET", "/api/v1/readings/{reading_id}"),
            ("DELETE", "/api/v1/readings/{reading_id}"),
            ("POST", "/api/v1/readings/{reading_id}/interpret"),
            ("GET", "/api/v1/readings/{reading_id}/photos/{slot}"),
            ("POST", "/api/v1/readings/{reading_id}/audio"),
            ("GET", "/api/v1/readings/{reading_id}/audio"),
            ("POST", "/api/v1/readings/{reading_id}/share"),
            ("DELETE", "/api/v1/readings/{reading_id}/share"),
            ("GET", "/api/v1/public/readings/{slug}"),
            ("GET", "/api/v1/public/readings/{slug}/photo"),
            ("GET", "/api/v1/public/readings/{slug}/audio"),
        } <= _routes(routes_readings.router)

    def test_who_am_i_profiles_and_quota(self):
        assert ("GET", "/api/v1/auth/me") in _routes(routes_auth.router)
        assert {("GET", "/api/v1/my-profiles"), ("GET", "/api/v1/quota")} <= _routes(
            routes_chat.router
        )

    def test_the_list_takes_profile_limit_and_offset(self):
        params = inspect.signature(routes_readings.list_readings).parameters
        assert {"profile_id", "limit", "offset"} <= set(params)


class TestUpload:
    def test_the_multipart_fields(self):
        params = inspect.signature(routes_readings.create_reading).parameters
        forms = {n for n, p in params.items() if isinstance(p.default, Form)}
        files = {n for n, p in params.items() if isinstance(p.default, File)}
        assert {"kind", "profile_id", "language", "question"} <= forms
        assert files == {"files"}

    def test_only_kind_and_files_are_required(self):
        params = inspect.signature(routes_readings.create_reading).parameters
        required = {
            n
            for n, p in params.items()
            if isinstance(p.default, Form | File) and p.default.is_required()
        }
        assert required == {"kind", "files"}

    def test_a_new_reading_is_201(self):
        route = next(
            r
            for r in routes_readings.router.routes
            if r.path == "/api/v1/readings" and "POST" in r.methods
        )
        assert route.status_code == 201


class TestShapes:
    def test_reading(self):
        fields = set(routes_readings.ReadingOut.model_fields)
        assert {
            "id",
            "profile_id",
            "kind",
            "status",
            "language",
            "question",
            "title",
            "result",
            "photos",
            "audio_status",
            "share_slug",
            "created_at",
            "completed_at",
            "error",
        } <= fields
        # A client without a default for these fails to decode a reading that lacks one.
        assert {"id", "kind", "status", "created_at"} <= _required(routes_readings.ReadingOut)

    def test_photo(self):
        fields = routes_readings.PhotoOut.model_fields
        assert {"slot", "label", "width", "height", "quality"} <= set(fields)
        assert "slot" in _required(routes_readings.PhotoOut)

    def test_share(self):
        assert set(routes_readings.ShareOut.model_fields) >= {"share_slug", "url_path"}

    def test_my_profile_carries_its_kind(self):
        fields = set(routes_chat.MyProfile.model_fields)
        assert {"id", "slug", "name", "description", "ui_kind", "release_state"} <= fields

    def test_quota(self):
        assert {
            "request_enabled",
            "request_used",
            "request_limit",
            "request_remaining",
            "request_period",
            "requests_this_minute",
            "requests_per_minute_limit",
            "daily_tokens_remaining",
            "token_enabled",
        } <= set(QuotaState.model_fields)


class TestResult:
    """The ``result`` dict a client renders (``interpret.normalise_result``)."""

    def test_the_keys_and_their_types(self):
        out = interpret.normalise_result(
            {
                "title": "t",
                "narrative": ["a"],
                "symbols": [
                    {
                        "name": "n",
                        "meaning": "m",
                        "photo_index": 0,
                        "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
                    }
                ],
                "themes": [{"key": "calm", "score": 0.5, "line": "l"}],
                "timeline": [{"when": "days", "label": "x"}],
                "closing_line": "c",
            },
            photo_count=1,
            theme_keys=("calm", "growth"),
        )
        assert set(out) == {"title", "narrative", "symbols", "themes", "timeline", "closing_line"}
        assert set(out["symbols"][0]) == {"name", "meaning", "photo_index", "box"}
        assert set(out["symbols"][0]["box"]) == {"x", "y", "w", "h"}
        assert [set(t) for t in out["themes"]] == [{"key", "score", "line"}] * 2
        assert 0.0 <= out["themes"][0]["score"] <= 1.0
        assert set(out["timeline"][0]) == {"when", "label"}


@pytest.mark.asyncio
class TestStream:
    async def test_a_replay_is_stage_result_done(self):
        row = SimpleNamespace(id="r1", result_json=json.dumps({"title": "t"}))
        frames = [f async for f in routes_readings._replay(row, "en", None)]
        assert [f["event"] for f in frames] == ["stage", "result", "done"]
        stage, result, done = (json.loads(f["data"]) for f in frames)
        assert set(stage) == {"pct", "line"} and stage["pct"] == 100 and stage["line"]
        assert result == {"id": "r1", "result": {"title": "t"}}
        assert done["id"] == "r1"

    async def test_a_quota_refusal_is_429_with_a_code_and_message(self):
        class Guard:
            async def check_and_reserve(self, user_id, *, profile_id=None):
                raise QuotaExceededError("out", used=3, limit=3)

        with pytest.raises(Exception) as e:
            await routes_readings._quota(Guard(), "u1", reserve=True)
        assert e.value.status_code == 429
        assert e.value.detail["code"] == "quota_exceeded" and e.value.detail["message"]

    async def test_a_burst_is_429_too(self):
        class Guard:
            async def check_and_reserve(self, user_id, *, profile_id=None):
                raise RateLimitError("fast", limit=3)

        with pytest.raises(Exception) as e:
            await routes_readings._quota(Guard(), "u1", reserve=True)
        assert e.value.status_code == 429


@pytest.mark.asyncio
async def test_speech_unavailable_is_503_tts_unavailable(monkeypatch):
    """The client's cue to speak the reading itself."""
    row = SimpleNamespace(
        id="r1", status="ready", audio_status=None, narrative="x", profile_id="p", language="en"
    )

    async def fake_auth(credentials, auth, lang="en"):
        return SimpleNamespace(user_id="u1")

    async def fake_load(reading_id, user, lang="en"):
        return row

    async def fake_agent(row, redis):
        return SimpleNamespace(
            reading=SimpleNamespace(tts_enabled=False, tts_model="", tts_voice="")
        )

    m = routes_readings
    monkeypatch.setattr(m, "_authenticate", fake_auth)
    monkeypatch.setattr(m, "_load_owned", fake_load)
    monkeypatch.setattr(m, "_row_agent", fake_agent)
    with pytest.raises(Exception) as e:
        await m.generate_reading_audio(
            "r1", credentials=None, auth=None, quota_guard=SimpleNamespace(redis=None), lang="en"
        )
    assert e.value.status_code == 503
    assert e.value.detail["code"] == "tts_unavailable"


@pytest.mark.asyncio
async def test_the_share_link_is_r_slash_slug(monkeypatch):
    row = SimpleNamespace(id="r1", status="ready", share_slug="abc", profile_id="p", language="en")

    async def fake_auth(credentials, auth, lang="en"):
        return SimpleNamespace(user_id="u1")

    async def fake_load(reading_id, user, lang="en"):
        return row

    async def fake_agent(row, redis):
        return SimpleNamespace(reading=SimpleNamespace(share_enabled=True))

    m = routes_readings
    monkeypatch.setattr(m, "_authenticate", fake_auth)
    monkeypatch.setattr(m, "_load_owned", fake_load)
    monkeypatch.setattr(m, "_row_agent", fake_agent)
    out = await m.share_reading(
        "r1", credentials=None, auth=None, lang="en", quota_guard=SimpleNamespace(redis=None)
    )
    assert out.url_path == "/r/abc" and out.share_slug == "abc"
