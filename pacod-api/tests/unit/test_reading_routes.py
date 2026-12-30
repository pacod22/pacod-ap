"""Route-level tests for the reading module — the boundaries, not the plumbing.

DB-free: the guards and helpers under test are the ones that decide *access*, and
they are exercised directly rather than through a live database, which is what
lets these run in the normal unit suite.

What is deliberately NOT covered here (integration-only, needs Postgres): the
actual `WHERE profile_id =` filtering, the upload → storage → row write path, and
the reaper's deletes.
"""

from __future__ import annotations

import fakeredis.aioredis
import pytest
from fastapi import HTTPException

from app.api import routes_readings
from app.readings.config import env_reading_config
from app.readings.spec import LoadedSpec
from app.services.profiles import ProfileAccessError, ProfileContext
from tests.unit.reading_support import example_spec


@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


def _profile(**over) -> ProfileContext:
    base = {
        "id": "garden",
        "slug": "garden",
        "name": "The Gardener",
        "topic_name": "garden",
        "topic_description_bg": "",
        "topic_description_en": "",
        "legal_year": 2026,
        "languages": ("bg", "en"),
        "base_collection": "pacod_garden_kb",
        "curated_collection": "pacod_garden_curated",
        "ui_kind": "reading",
    }
    base.update(over)
    return ProfileContext(**base)


class _User:
    def __init__(self, user_id="u1", admin=False):
        self.user_id = user_id
        self._admin = admin

    def is_admin(self) -> bool:
        return self._admin


@pytest.mark.asyncio
class TestReadingProfileGate:
    """A reading route must reject a chat agent as firmly as an unassigned one."""

    async def test_reading_profile_passes(self, monkeypatch):
        async def fake_resolve(requested, **kw):
            return _profile()

        monkeypatch.setattr(routes_readings, "resolve_profile_id", fake_resolve)
        got = await routes_readings._resolve_reading_profile("garden", _User(), None)
        assert got.id == "garden"

    async def test_chat_profile_is_refused(self, monkeypatch):
        async def fake_resolve(requested, **kw):
            return _profile(ui_kind="chat", id="default", name="Accounting")

        monkeypatch.setattr(routes_readings, "resolve_profile_id", fake_resolve)
        with pytest.raises(HTTPException) as e:
            await routes_readings._resolve_reading_profile("default", _User(), None)
        assert e.value.status_code == 400
        assert e.value.detail["code"] == "not_a_reading_profile"

    async def test_unassigned_profile_is_403(self, monkeypatch):
        async def fake_resolve(requested, **kw):
            raise ProfileAccessError("not assigned")

        monkeypatch.setattr(routes_readings, "resolve_profile_id", fake_resolve)
        with pytest.raises(HTTPException) as e:
            await routes_readings._resolve_reading_profile("garden", _User(), None, "de")
        assert e.value.status_code == 403
        assert e.value.detail["code"] == "profile_forbidden"
        # A localized user message in the reading's language, not the internal reason.
        assert "not assigned" not in e.value.detail["message"]
        assert "Zugriff" in e.value.detail["message"]


@pytest.mark.asyncio
class TestOneReadingOneCredit:
    """A reading spans two requests (upload, then interpret) but is ONE credit.

    The front end promises "1 reading credit will be used" and the archive shows
    a remaining count; charging the upload as well would make both a lie and
    halve every user's allowance.
    """

    async def test_upload_does_not_reserve(self):
        calls = []

        class Guard:
            redis = None

            async def check_and_reserve(self, user_id, *, profile_id=None):
                calls.append(("reserve", profile_id))

            async def check_throttle(self, user_id, *, profile_id=None):
                calls.append(("throttle", profile_id))

        await routes_readings._quota(Guard(), "u1", reserve=False, profile_id="garden")
        assert calls == [("throttle", "garden")]

    async def test_interpret_reserves(self):
        calls = []

        class Guard:
            redis = None

            async def check_and_reserve(self, user_id, *, profile_id=None):
                calls.append(("reserve", profile_id))

            async def check_throttle(self, user_id, *, profile_id=None):
                calls.append(("throttle", profile_id))

        await routes_readings._quota(Guard(), "u1", reserve=True, profile_id="garden")
        # The gateway is asked as the reading agent, as for a chat turn.
        assert calls == [("reserve", "garden")]

    async def test_throttle_path_still_rejects(self):
        from app.core.exceptions import RateLimitError

        class Guard:
            redis = None

            async def check_throttle(self, user_id, *, profile_id=None):
                raise RateLimitError("too fast", limit=10)

        with pytest.raises(HTTPException) as e:
            await routes_readings._quota(Guard(), "u1", reserve=False)
        assert e.value.status_code == 429


@pytest.fixture
def gateway_tokens(monkeypatch):
    """The gateway's per-user token standing: none (no token limit) unless a test sets one."""
    import app.services.gateway_quota as gateway_quota

    standing: dict = {"quota": None, "asked_as": []}

    async def fake(user_id, *, fresh=False, profile_id=None):
        standing["asked_as"].append(profile_id)
        return standing["quota"]

    monkeypatch.setattr(gateway_quota, "user_token_quota", fake)
    return standing


@pytest.mark.asyncio
@pytest.mark.usefixtures("gateway_tokens")
class TestCheckThrottle:
    """The guard method itself: same rejections, no request slot consumed."""

    async def _guard(self, redis, **settings):
        from app.guards.quota import QuotaGuard

        guard = QuotaGuard(redis)
        guard.disabled = False
        eff = {
            "enforce": True,
            "token_enabled": True,
            "token_limit": 1000,
            "token_period": "day",
            "request_enabled": True,
            "request_limit": 2,
            "request_period": "day",
            "minute_limit": 10,
        }
        eff.update(settings)

        from app.guards.quota import _Effective

        async def _resolve(user_id):
            return _Effective(**eff)

        guard._resolve = _resolve  # type: ignore[method-assign]
        return guard

    async def test_does_not_increment_the_request_counter(self, fake_redis):
        guard = await self._guard(fake_redis)
        await guard.check_throttle("u1")
        await guard.check_throttle("u1")
        assert await fake_redis.get("quota:requests:u1") is None

    async def test_check_and_reserve_does_increment(self, fake_redis):
        guard = await self._guard(fake_redis)
        await guard.check_and_reserve("u1")
        assert int(await fake_redis.get("quota:requests:u1")) == 1

    async def test_refuses_a_user_already_out_of_credits(self, fake_redis):
        """Better to say no before the photos are uploaded than after."""
        from app.core.exceptions import QuotaExceededError

        guard = await self._guard(fake_redis)
        await fake_redis.set("quota:requests:u1", "2")  # limit is 2
        with pytest.raises(QuotaExceededError):
            await guard.check_throttle("u1")

    async def test_enforces_the_per_minute_burst_limit(self, fake_redis):
        from app.core.exceptions import RateLimitError

        guard = await self._guard(fake_redis, minute_limit=3)
        for _ in range(3):
            await guard.check_throttle("u1")
        with pytest.raises(RateLimitError):
            await guard.check_throttle("u1")

    async def test_refuses_a_user_out_of_gateway_tokens(self, fake_redis, gateway_tokens):
        from app.core.exceptions import QuotaExceededError
        from app.services.gateway_quota import GatewayTokenQuota

        gateway_tokens["quota"] = GatewayTokenQuota(1000, 1000, 0, "day", None, "lim_1")
        guard = await self._guard(fake_redis)
        with pytest.raises(QuotaExceededError):
            await guard.check_throttle("u1", profile_id="garden")
        assert gateway_tokens["asked_as"] == ["garden"]


class TestProfileContextDefaults:
    def test_ui_kind_defaults_to_chat(self):
        """Every pre-existing profile must keep behaving as a chat agent, including
        one reconstructed from a Redis entry written before the field existed."""
        p = ProfileContext(
            id="default",
            slug="default",
            name="x",
            topic_name="t",
            topic_description_bg="",
            topic_description_en="",
            legal_year=2026,
            languages=("bg",),
            base_collection="b",
            curated_collection="c",
        )
        assert p.ui_kind == "chat"
        assert p.is_reading is False

    def test_reading_profile_reports_itself(self):
        assert _profile().is_reading is True

    def test_stale_cached_json_still_reconstructs(self):
        """A cache entry written before `ui_kind` existed must not break decoding."""
        import json
        from dataclasses import asdict

        from app.services.profiles import _context_from_json

        raw = asdict(_profile())
        raw.pop("ui_kind")
        raw["some_removed_field"] = "ignored"
        restored = _context_from_json(json.dumps(raw))
        assert restored.ui_kind == "chat"  # the safe default, not a crash


class TestSharePayloadShape:
    """The public view must not leak what the owner's view carries."""

    def test_public_model_omits_owner_fields(self):
        fields = set(routes_readings.PublicReadingOut.model_fields)
        for leaked in ("question", "photos", "share_slug", "id", "profile_id", "user_id"):
            assert leaked not in fields, f"public share view leaks {leaked}"

    def test_owner_model_carries_them(self):
        fields = set(routes_readings.ReadingOut.model_fields)
        assert {"question", "photos", "share_slug", "id"} <= fields


class TestPrefixes:
    def test_admin_and_user_paths_do_not_share_a_prefix(self):
        """The frontend proxy routes by plain prefix. If the admin router were
        mounted at /api/v1/readings, every user photo upload would be sent to the
        admin container."""
        from admin_api.routes.readings import router as admin_router

        assert not admin_router.prefix.startswith("/api/v1/readings/")
        assert admin_router.prefix == "/api/v1/readings-admin"

    def test_the_spec_route_is_not_under_the_readings_prefix(self):
        """``/readings/{id}`` would otherwise swallow it."""
        paths = {r.path for r in routes_readings.router.routes}
        assert "/api/v1/reading-spec" in paths

    def test_the_public_spec_is_under_the_public_prefix(self):
        """Not under ``/public/readings``: that prefix is the shared readings', which
        the frontend proxy lets browsers reach. The door reads the spec server-side."""
        paths = {r.path for r in routes_readings.router.routes}
        assert "/api/v1/public/reading-spec/{profile_id}" in paths


class _NoRedisGuard:
    redis = None


@pytest.mark.asyncio
class TestPublicSpec:
    """A reading site's door, before sign-in: a released reading agent's spec, never
    its prompts, and nothing at all of any other agent."""

    @pytest.fixture
    def served(self, monkeypatch):
        variants: list[str] = []

        async def fake_resolve(profile, variant, redis=None):
            variants.append(variant)
            raise routes_readings.NotReleased(profile.id)

        async def fake_config(redis=None, profile_id=""):
            return env_reading_config()

        async def fake_spec(redis=None, profile_id=""):
            return LoadedSpec(example_spec(), {"reading_leaf": "an override {language}"})

        monkeypatch.setattr(routes_readings, "resolve_effective_agent", fake_resolve)
        monkeypatch.setattr(routes_readings, "get_reading_config", fake_config)
        monkeypatch.setattr(routes_readings, "load_spec", fake_spec)
        return variants

    def _with_profile(self, monkeypatch, profile):
        async def fake_get_profile(profile_id, redis=None):
            return profile

        monkeypatch.setattr(routes_readings, "get_profile", fake_get_profile)

    async def test_a_released_reading_agent_is_served_without_prompts(self, monkeypatch, served):
        self._with_profile(monkeypatch, _profile())
        out = await routes_readings.get_public_reading_spec("garden", "en", _NoRedisGuard())
        assert out.profile_id == "garden"
        assert [k["id"] for k in out.spec["kinds"]] == ["leaf", "stone"]
        assert all("prompt" not in k and "photo_plan" not in k for k in out.spec["kinds"])
        assert "an override" not in out.model_dump_json()
        assert served == ["prod"]

    @pytest.mark.parametrize(
        "profile",
        [
            None,
            _profile(is_active=False),
            _profile(release_state="dev"),
            _profile(ui_kind="chat"),
        ],
        ids=["unknown", "inactive", "in-development", "a-chat-agent"],
    )
    async def test_any_other_agent_is_404(self, monkeypatch, served, profile):
        self._with_profile(monkeypatch, profile)
        with pytest.raises(HTTPException) as e:
            await routes_readings.get_public_reading_spec("garden", "en", _NoRedisGuard())
        assert e.value.status_code == 404
        assert e.value.detail["code"] == "not_found"
        assert served == []


class _Admin:
    email = "admin@example.com"


@pytest.mark.asyncio
class TestReadingConfigModelValidation:
    """The vision model is picked from the same catalogue as every other model
    dropdown, so PATCH /reading-config must reject an id the gateway will not
    serve — a typo there costs the whole reading, after the user has paid for it.
    """

    async def _patch(self, monkeypatch, body: dict, *, available: list[str]) -> dict:
        from admin_api.routes import readings as admin_readings

        written: dict = {}

        async def fake_available():
            return available

        async def fake_set(updates, **_kw):
            written.update(updates)

        async def fake_state(_redis=None, profile_id="default"):
            return {"effective": {}, "env_default": {}}

        monkeypatch.setattr(admin_readings, "available_models", fake_available)
        monkeypatch.setattr(admin_readings, "set_reading_config", fake_set)
        monkeypatch.setattr(admin_readings, "get_reading_config_state", fake_state)

        await admin_readings.update_config(
            body=admin_readings.ReadingConfigUpdate(**body),
            profile_id="garden",
            redis=None,
            admin=_Admin(),
        )
        return written

    async def test_catalogue_model_is_accepted(self, monkeypatch):
        written = await self._patch(
            monkeypatch,
            {"vision_model": "gemini-3.1-pro-preview"},
            available=["gemini-3.1-pro-preview"],
        )
        assert written["vision_model"] == "gemini-3.1-pro-preview"

    async def test_unknown_model_is_rejected(self, monkeypatch):
        with pytest.raises(HTTPException) as exc:
            await self._patch(
                monkeypatch,
                {"vision_model": "gemini-3.1-pro-pruview"},
                available=["gemini-3.1-pro-preview"],
            )
        assert exc.value.status_code == 422
        assert exc.value.detail["code"] == "unknown_model"

    async def test_blank_means_inherit_and_is_accepted(self, monkeypatch):
        """Blank is how an admin says 'use the profile's primary model' — it must
        never be validated as a model id."""
        written = await self._patch(
            monkeypatch, {"vision_model": ""}, available=["gemini-3.1-pro-preview"]
        )
        assert written["vision_model"] == ""

    async def test_registry_outage_does_not_block_a_write(self, monkeypatch):
        """An empty catalogue means the gateway is unreachable, not that every
        model has been un-deployed."""
        written = await self._patch(monkeypatch, {"vision_model": "anything"}, available=[])
        assert written["vision_model"] == "anything"

    async def test_tts_model_is_not_validated(self, monkeypatch):
        """A speech model is not in the chat-model union; validating it the same
        way would make the field unsettable."""
        written = await self._patch(
            monkeypatch,
            {"tts_model": "openai/gpt-4o-mini-tts"},
            available=["gemini-3.1-pro-preview"],
        )
        assert written["tts_model"] == "openai/gpt-4o-mini-tts"


# --------------------------------------------------------------------------- #
# Debug Console: a reading is one flow (turn_id = reading_id), stamped with the
# reading agent's profile, and its photos never reach the debug rows.
# --------------------------------------------------------------------------- #
def _capture_debug_rows(monkeypatch) -> list[dict]:
    """Capture every debug_interactions insert (the real writer, fake session)."""
    from contextlib import asynccontextmanager

    from app.services import debug_audit

    rows: list[dict] = []

    class _Session:
        async def execute(self, stmt):
            rows.append(dict(stmt.compile().params))

    @asynccontextmanager
    async def fake_scope():
        yield _Session()

    monkeypatch.setattr(debug_audit, "session_scope", fake_scope)
    return rows


def _llm_returning(content: str):
    import httpx
    from openai import AsyncOpenAI

    from app.services.llm_client import LLMClient

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    client = LLMClient()
    client._client = AsyncOpenAI(
        api_key="test",
        base_url="http://gateway.local/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return client


def _patch_interpret(monkeypatch, *, photo_bytes: bytes | None):
    from contextlib import asynccontextmanager
    from dataclasses import replace as dc_replace
    from types import SimpleNamespace

    row = SimpleNamespace(
        id="r1",
        status="draft",
        kind="leaf",
        language="en",
        question="Will I travel?",
        profile_id="garden",
        agent_variant=None,
        agent_version_id=None,
        drawn_json=None,
    )

    async def noop(*a, **k):
        return None

    async def fake_auth(credentials, auth, lang="en"):
        return _User()

    async def fake_load(reading_id, user, lang="en"):
        return row

    async def fake_profile(profile_id, user, redis, language=None, variant="prod"):
        return _profile()

    async def fake_photos(reading_id):
        return [SimpleNamespace(slot=0, label="top", mime="image/jpeg")]

    async def fake_agent(row, redis):  # the config pinned at upload
        return SimpleNamespace(
            reading=dc_replace(env_reading_config(), vision_model="m", max_output_tokens=500),
            runtime=SimpleNamespace(primary_model="m", temperature_enabled=False),
            prompts={},
        )

    async def debug_on(redis=None):
        return True

    async def fake_spec(redis=None, profile_id=""):
        return LoadedSpec(example_spec(), {})

    @asynccontextmanager
    async def fake_db():
        class _S:
            async def execute(self, stmt):
                return None

        yield _S()

    m = routes_readings
    monkeypatch.setattr(m, "_authenticate", fake_auth)
    monkeypatch.setattr(m, "_load_owned", fake_load)
    monkeypatch.setattr(m, "_resolve_reading_profile", fake_profile)
    monkeypatch.setattr(m, "_quota", noop)
    monkeypatch.setattr(m, "_photos_of", fake_photos)
    monkeypatch.setattr(m, "_row_agent", fake_agent)
    monkeypatch.setattr(m, "is_debug_audit_enabled", debug_on)
    monkeypatch.setattr(m, "_set_status", noop)
    monkeypatch.setattr(m, "record_usage_events", noop)
    monkeypatch.setattr(m, "record_audit", noop)
    monkeypatch.setattr(m, "record_activity", noop)
    monkeypatch.setattr(m, "load_spec", fake_spec)
    monkeypatch.setattr(m, "session_scope", fake_db)
    monkeypatch.setattr(m.storage, "read_bytes", lambda path: photo_bytes)
    monkeypatch.setattr(
        m, "get_llm_client", lambda: _llm_returning('{"title": "A long road", "symbols": []}')
    )

    class Guard:
        redis = None

        async def record_token_usage(self, user_id, tokens):
            return None

    return Guard()


async def _drain(response) -> list[dict]:
    return [event async for event in response.body_iterator]


@pytest.mark.asyncio
class TestReadingDebugFlow:
    async def test_interpret_records_one_flow_for_the_reading_agent(self, monkeypatch):
        from tests.unit.reading_support import jpeg as _jpeg

        rows = _capture_debug_rows(monkeypatch)
        guard = _patch_interpret(monkeypatch, photo_bytes=_jpeg(256, 256))

        response = await routes_readings.interpret_reading(
            "r1", request=None, credentials=None, auth=None, quota_guard=guard, lang="en"
        )
        events = await _drain(response)
        assert [e["event"] for e in events][-2:] == ["result", "done"]

        names = [(r["kind"], r["name"]) for r in rows]
        assert names == [("decision", "reading_interpret"), ("llm", "reading_vision")]
        assert {r["turn_id"] for r in rows} == {"r1"}
        assert {r["profile_id"] for r in rows} == {"garden"}
        assert "Will I travel?" in rows[0]["request"]
        # The photo is redacted out of the debug copy of the vision request.
        assert "<image ~" in rows[1]["request"]
        assert "base64," not in rows[1]["request"]

    async def test_a_failed_reading_records_an_error_step(self, monkeypatch):
        rows = _capture_debug_rows(monkeypatch)
        guard = _patch_interpret(monkeypatch, photo_bytes=None)  # photos gone from disk

        response = await routes_readings.interpret_reading(
            "r1", request=None, credentials=None, auth=None, quota_guard=guard, lang="en"
        )
        events = await _drain(response)
        assert events[-1]["event"] == "error"

        failed = [r for r in rows if r["name"] == "reading_failed"]
        assert len(failed) == 1
        assert "no longer on file" in failed[0]["error"]
        assert failed[0]["profile_id"] == "garden"

    async def test_audio_joins_the_flow_without_the_audio_bytes(self, monkeypatch):
        from types import SimpleNamespace

        rows = _capture_debug_rows(monkeypatch)
        guard = _patch_interpret(monkeypatch, photo_bytes=None)
        row = SimpleNamespace(
            id="r1",
            status="ready",
            audio_status=None,
            narrative="The road is long.",
            profile_id="garden",
            language="en",
        )

        async def fake_load(reading_id, user, lang="en"):
            return row

        async def fake_agent(row, redis):
            return SimpleNamespace(
                reading=SimpleNamespace(tts_enabled=True, tts_model="tts", tts_voice="sage")
            )

        async def fake_tts(text, *, model, voice):
            return b"\xff\xfb" * 1000

        async def noop(*a, **k):
            return None

        m = routes_readings
        monkeypatch.setattr(m, "_load_owned", fake_load)
        monkeypatch.setattr(m, "_row_agent", fake_agent)
        monkeypatch.setattr(m.tts, "synthesize", fake_tts)
        monkeypatch.setattr(m.storage, "write_bytes", lambda path, data: None)
        monkeypatch.setattr(m, "_set_audio_status", noop)

        out = await m.generate_reading_audio(
            "r1", credentials=None, auth=None, quota_guard=guard, lang="en"
        )
        assert out == {"audio_status": "ready"}
        assert [(r["kind"], r["name"]) for r in rows] == [("tool", "reading_tts")]
        assert rows[0]["turn_id"] == "r1"
        assert rows[0]["profile_id"] == "garden"
        assert '"bytes": 2000' in rows[0]["response"]
        assert '"chars": 17' in rows[0]["request"]


_SEEN = [{"position": p, "entry": "egg", "reversed": False} for p in ("left", "middle", "right")]


@pytest.mark.asyncio
class TestARefusedPhoto:
    """A photo that went to the model is paid for, whatever the model says to it: its tokens
    are recorded and the credit stays spent. But it is not a completed reading, and asking
    again about the same photo costs nothing."""

    @pytest.fixture
    def world(self, monkeypatch):
        from contextlib import asynccontextmanager
        from types import SimpleNamespace

        from tests.unit.reading_support import jpeg as _jpeg
        from tests.unit.reading_support import pebbles_spec

        _capture_debug_rows(monkeypatch)
        guard = _patch_interpret(monkeypatch, photo_bytes=_jpeg(256, 256))
        seen = SimpleNamespace(audits=[], usage=[], credits=0, written=[], calls=0, tokens=0)
        row = SimpleNamespace(
            id="r1", status="draft", kind="pebbles", language="de", question=None, error=None,
            profile_id="garden", agent_variant=None, agent_version_id=None, drawn_json=None,
        )  # fmt: skip

        async def fake_load(reading_id, user, lang="en"):
            return row

        async def fake_spec(redis=None, profile_id=""):
            return LoadedSpec(pebbles_spec(), {})

        async def fake_audit(**kw):
            seen.audits.append(kw)

        async def fake_usage(**kw):
            seen.usage.append(kw["accumulator"].total())

        async def fake_quota(*a, reserve, **k):
            seen.credits += int(reserve)

        async def record_tokens(user_id, tokens):
            seen.tokens += tokens

        @asynccontextmanager
        async def fake_db():
            class _S:
                async def execute(self, stmt):
                    seen.written.append(dict(stmt.compile().params))

            yield _S()

        def answers(content: str):
            def client():
                seen.calls += 1
                return _llm_returning(content)

            monkeypatch.setattr(routes_readings, "get_llm_client", client)

        guard.record_token_usage = record_tokens
        m = routes_readings
        monkeypatch.setattr(m, "_load_owned", fake_load)
        monkeypatch.setattr(m, "load_spec", fake_spec)
        monkeypatch.setattr(m, "record_audit", fake_audit)
        monkeypatch.setattr(m, "record_usage_events", fake_usage)
        monkeypatch.setattr(m, "_quota", fake_quota)
        monkeypatch.setattr(m, "session_scope", fake_db)
        seen.guard, seen.row, seen.answers = guard, row, answers
        return seen

    async def _interpret(self, world) -> list[dict]:
        import json

        response = await routes_readings.interpret_reading(
            "r1", request=None, credentials=None, auth=None, quota_guard=world.guard, lang="en"
        )
        return [{**e, "data": json.loads(e["data"])} for e in await _drain(response)]

    async def test_it_says_why_and_is_paid_for_but_is_no_reading(self, world):
        world.answers('{"seen": [], "refused": {"reason": "not_pebbles", "detail": "Nur Gras."}}')
        (event,) = (e for e in await self._interpret(world) if e["event"] != "stage")
        assert event == {
            "event": "error",
            "data": {
                "code": "photo_refused",
                "message": "Ich sehe keine Kiesel.",
                "reason": "not_pebbles",
                "detail": "Nur Gras.",
            },
        }
        assert world.credits == 1 and world.tokens == 2 and len(world.usage) == 1
        assert [a["event_type"] for a in world.audits] == ["reading_refused"]
        stored = world.written[-1]
        assert stored["status"] == "failed"
        from app.readings.contract import decode_refusal

        assert decode_refusal(stored["error"]).reason == "not_pebbles"

    async def test_the_engine_refuses_what_the_model_read_in_spite_of_itself(self, world):
        import json

        world.answers(json.dumps({"seen": _SEEN[:2], "title": "Two pebbles", "narrative": ["x"]}))
        event = (await self._interpret(world))[-1]
        assert event["event"] == "error"
        assert event["data"]["reason"] == "layout"
        assert event["data"]["message"] == "Leg sie in eine Reihe."

    async def test_a_reason_without_words_gets_the_neutral_ones(self, world):
        world.answers('{"seen": [], "refused": {"reason": "too_wet"}}')
        event = (await self._interpret(world))[-1]
        assert event["data"]["code"] == "photo_refused" and event["data"]["reason"] == ""
        assert event["data"]["message"].startswith("This photo cannot be read")

    async def test_a_good_photo_is_read(self, world):
        import json

        world.answers(json.dumps({"seen": _SEEN, "title": "Three pebbles", "narrative": ["x"]}))
        events = await self._interpret(world)
        assert [e["event"] for e in events][-2:] == ["result", "done"]
        assert [a["event_type"] for a in world.audits] == ["reading_completed"]

    async def test_asking_again_replays_it_without_a_call_or_a_credit(self, world):
        from app.readings.contract import Refusal, encode_refusal

        world.answers("{}")
        world.row.status = "failed"
        world.row.error = encode_refusal(Refusal("layout", "Zwei fehlen."))
        (event,) = await self._interpret(world)
        assert event["event"] == "error"
        assert event["data"]["message"] == "Leg sie in eine Reihe."
        assert event["data"]["detail"] == "Zwei fehlen."
        assert (world.calls, world.credits, world.tokens) == (0, 0, 0)

    async def test_a_reading_that_failed_otherwise_can_be_tried_again(self, world):
        import json

        world.answers(json.dumps({"seen": _SEEN, "title": "Three pebbles"}))
        world.row.status, world.row.error = "failed", "client disconnected"
        assert (await self._interpret(world))[-1]["event"] == "done"
        assert (world.calls, world.credits) == (1, 1)


def test_a_refused_reading_as_its_owner_gets_it():
    from datetime import UTC, datetime

    from app.core.db_models import Reading
    from app.readings.contract import Refusal, encode_refusal

    row = Reading(
        id="r1", profile_id="garden", user_id="u1", kind="pebbles", status="failed",
        language="en", created_at=datetime.now(UTC), error=encode_refusal(Refusal("layout", "x")),
    )  # fmt: skip
    out = routes_readings._to_out(row, [])
    assert out.error == "photo_refused"
    assert out.refusal.model_dump() == {"reason": "layout", "detail": "x"}
    row.error = "client disconnected"
    out = routes_readings._to_out(row, [])
    assert out.error == "client disconnected" and out.refusal is None


def test_the_share_view_speaks_in_the_agent_s_voice():
    from app.readings.spec import parse_spec
    from tests.unit.reading_support import spec_data

    data = spec_data()
    data["texts"]["brand"] = {"en": "Leaf Reader", "de": "Blattleser"}
    data["kinds"][0]["texts"]["brand"] = {"en": "Leaf Reader (leaves)"}
    spec = parse_spec(data)
    out = routes_readings._public_texts(spec, spec.kind("stone"), "de")
    assert out["brand"] == "Blattleser" and out["greeting"] == "Bring me a leaf."
    out = routes_readings._public_texts(spec, spec.kind("leaf"), "en")
    assert out["brand"] == "Leaf Reader (leaves)" and out["retake"] == "Try again"
    assert routes_readings._public_texts(None, None, "en") == {}
