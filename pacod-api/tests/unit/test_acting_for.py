"""Whom a turn is for (app/services/acting_for.py): whose token the gateway gets with a tool's
call, when, and how it is kept good. The gateway is a fake behind httpx.MockTransport; pacod-id's
part, the delegated grant, is a fake too."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from pacod_id.client import ApiError
from pacod_id.grant import SignedOut

from app.core import config
from app.guards.auth import AuthenticatedUser
from app.services import acting_for as module
from app.services.acting_for import acting_for, current
from app.services.gateway_mcp import GatewayMcpClient, GatewayToolError

ANSWER = {"jsonrpc": "2.0", "id": 1, "result": {"content": [], "tools": []}}


def _token(name: str = "ada", *, seconds: float = 300) -> str:
    return jwt.encode({"sub": f"usr_{name}", "exp": time.time() + seconds}, "x" * 32)


def _person(name: str = "ada", *, seconds: float = 300, **changed) -> AuthenticatedUser:
    given = {
        "user_id": f"usr_{name}",
        "session_id": f"sid_{name}",
        "access_token": _token(name, seconds=seconds),
    }
    return AuthenticatedUser(**{**given, **changed})


class Gateway:
    """The gateway's /mcp, recording whose token came with what."""

    def __init__(self) -> None:
        self.seen: list[tuple[str, str | None]] = []
        self.expired: set[str] = set()
        self.refusal: dict | None = None

    async def handle(self, request: httpx.Request) -> httpx.Response:
        sent = request.headers.get("x-gw-user-token")
        self.seen.append((json.loads(request.content)["method"], sent))
        await asyncio.sleep(0)
        if self.refusal is not None:
            return httpx.Response(401, json={"error": self.refusal})
        if sent in self.expired:
            error = {"type": "user_token_expired", "message": "over"}
            return httpx.Response(401, json={"error": error})
        return httpx.Response(200, json=ANSWER)


class Grant:
    """pacod_id.grant.DelegatedGrant."""

    made: list[Grant]
    fails: Exception | None
    waits: asyncio.Event | None

    def __init__(self, token: str) -> None:
        self.of, self.closed, self.refused = token, False, None

    @classmethod
    async def start(cls, _client, token: str) -> Grant:
        if cls.waits is not None:
            await cls.waits.wait()
        if cls.fails is not None:
            raise cls.fails
        cls.made.append(grant := cls(token))
        return grant

    async def access_token(self) -> str:
        if self.refused is not None:
            raise self.refused
        return f"renewed-{len(Grant.made)}"

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def gateway():
    return Gateway()


@pytest.fixture
def client(gateway):
    return GatewayMcpClient(transport=httpx.MockTransport(gateway.handle))


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv("GATEWAY_USER_TOKENS", "true")
    config.get_settings.cache_clear()
    monkeypatch.setattr(module, "get_identity", lambda: SimpleNamespace(client=object()))
    monkeypatch.setattr(module, "DelegatedGrant", Grant)
    Grant.made, Grant.fails, Grant.waits = [], None, None


async def _settled() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def _call(client) -> None:
    await client.call_tool("starter", "knowledge__search", {})


async def test_a_tools_call_carries_the_persons_token_and_nothing_else_does(client, gateway):
    ada = _person()
    with acting_for(ada):
        await client.list_tools("starter")
        await _call(client)
    await _call(client)
    assert gateway.seen == [
        ("tools/list", None),
        ("tools/call", ada.access_token),
        ("tools/call", None),
    ]
    assert Grant.made == []


async def test_off_by_default(client, gateway, monkeypatch):
    monkeypatch.delenv("GATEWAY_USER_TOKENS")
    assert config.Settings(_env_file=None).gateway_user_tokens is False
    monkeypatch.setenv("GATEWAY_USER_TOKENS", "false")
    config.get_settings.cache_clear()
    with acting_for(_person()):
        await _call(client)
    assert gateway.seen == [("tools/call", None)]


@pytest.mark.parametrize("missing", ["access_token", "session_id"])
async def test_who_is_no_signed_in_person_is_not_named(client, gateway, missing):
    with acting_for(_person(**{missing: None})):
        assert current() is None
        await _call(client)
    assert gateway.seen == [("tools/call", None)]


async def test_without_pacod_id(client, gateway, monkeypatch):
    monkeypatch.setattr(module, "get_identity", lambda: None)
    with acting_for(_person()):
        await _call(client)
    assert gateway.seen == [("tools/call", None)]


async def test_turns_at_once_are_not_mixed_up(client):
    people = [_person(f"p{n}") for n in range(5)]
    said: dict[str, list[str | None]] = {}

    async def _handle(request: httpx.Request) -> httpx.Response:
        asked = json.loads(request.content)["params"]["arguments"]["by"]
        await asyncio.sleep(0.001)
        said.setdefault(asked, []).append(request.headers.get("x-gw-user-token"))
        return httpx.Response(200, json=ANSWER)

    shared = GatewayMcpClient(transport=httpx.MockTransport(_handle))

    async def _turn(user: AuthenticatedUser | None) -> None:
        name = user.user_id if user else "nobody"
        args = {"by": name}
        if user is None:
            await shared.call_tool("starter", "knowledge__search", args)
            return
        with acting_for(user):
            # Several at once, as the executor calls a turn's tools.
            await asyncio.gather(
                *[shared.call_tool("starter", "knowledge__search", args) for _ in range(4)]
            )

    await asyncio.gather(*[_turn(u) for u in [None, *people] * 5])
    assert said.pop("nobody") == [None] * 5
    assert said == {p.user_id: [p.access_token] * 20 for p in people}


async def test_a_turn_inside_another_is_its_own(client, gateway):
    ada = _person()
    with acting_for(ada):
        with acting_for(_person(access_token=None)):
            await _call(client)
        await _call(client)
    assert [t for _, t in gateway.seen] == [None, ada.access_token]


# ---- a turn that outlasts the token ----------------------------------------------------------


async def test_a_token_about_to_end_is_exchanged(client, gateway):
    ada = _person(seconds=20)
    with acting_for(ada):
        await _call(client)
        await _call(client)
    assert [t for _, t in gateway.seen] == ["renewed-1", "renewed-1"]
    (grant,) = Grant.made
    assert grant.of == ada.access_token
    await _settled()
    assert grant.closed


async def test_it_is_exchanged_while_it_can_be(client, gateway, monkeypatch):
    """Not when a tool is called: by then it may have ended."""
    monkeypatch.setattr(module, "RENEW_BEFORE_SECONDS", 30.0)
    with acting_for(_person(seconds=30.05)):
        await _settled()
        assert Grant.made == []
        await asyncio.sleep(0.1)
        assert len(Grant.made) == 1
        await _call(client)
    assert [t for _, t in gateway.seen] == ["renewed-1"]


async def test_a_short_turn_exchanges_nothing():
    with acting_for(_person(seconds=30.05)):
        pass
    await asyncio.sleep(0.1)
    assert Grant.made == []


async def test_one_the_gateway_calls_expired_is_exchanged_once(client, gateway):
    ada = _person()
    gateway.expired = {ada.access_token}
    with acting_for(ada):
        await _call(client)
    assert [t for _, t in gateway.seen] == [ada.access_token, "renewed-1"]
    gateway.seen.clear()
    gateway.expired = {ada.access_token, "renewed-2"}
    with acting_for(ada), pytest.raises(GatewayToolError) as e:
        await _call(client)
    assert e.value.code == "refused:user_token_expired"
    assert [t for _, t in gateway.seen] == [ada.access_token, "renewed-2"]


@pytest.mark.parametrize("kind", ["user_token_invalid", "not_allowed", "identity_unavailable"])
async def test_other_refusals_are_not_tried_again(client, gateway, kind):
    gateway.refusal = {"type": kind, "message": "no"}
    with acting_for(_person()), pytest.raises(GatewayToolError) as e:
        await _call(client)
    assert e.value.code == f"refused:{kind}"
    assert len(gateway.seen) == 1


@pytest.mark.parametrize("why", [SignedOut("invalid_grant"), ApiError(0, "unreachable")])
async def test_no_call_is_made_for_nobody_instead(client, gateway, why):
    ada = _person()
    gateway.expired = {ada.access_token}
    Grant.fails = why
    with acting_for(ada), pytest.raises(GatewayToolError) as e:
        await _call(client)
    assert e.value.code == "signed_out"
    assert [t for _, t in gateway.seen] == [ada.access_token]
    gateway.seen.clear()
    with acting_for(_person(seconds=-1)), pytest.raises(GatewayToolError) as e:
        await _call(client)
    assert e.value.code == "signed_out"
    assert gateway.seen == []


async def test_who_signs_out_meanwhile(client, gateway):
    with acting_for(_person(seconds=20)):
        await _call(client)
        Grant.made[0].refused = SignedOut("invalid_grant")
        current()._ends = time.time() - 1
        with pytest.raises(GatewayToolError) as e:
            await _call(client)
    assert e.value.code == "signed_out"
    assert len(gateway.seen) == 1


async def test_a_token_that_cannot_be_exchanged_is_used_while_it_lasts(client, gateway):
    Grant.fails = ApiError(0, "unreachable")
    ada = _person(seconds=20)
    with acting_for(ada):
        await _call(client)
    assert [t for _, t in gateway.seen] == [ada.access_token]


# ---- when the turn is over -------------------------------------------------------------------


async def test_what_outlives_the_turn_is_for_nobody(client, gateway):
    go = asyncio.Event()

    async def _later() -> None:
        await go.wait()
        await _call(client)

    with acting_for(_person()):
        task = asyncio.create_task(_later())
        await _settled()
    go.set()
    await task
    assert gateway.seen == [("tools/call", None)]


async def test_an_exchange_under_way_is_undone(client):
    Grant.waits = asyncio.Event()
    with acting_for(_person(seconds=20)):
        await _settled()
        assert Grant.made == []
    Grant.waits.set()
    await _settled()
    (grant,) = Grant.made
    assert grant.closed


async def test_a_turn_that_fails_or_is_cancelled_ends_too(client):
    for error in (RuntimeError, asyncio.CancelledError):
        Grant.made = []
        with contextlib.suppress(error), acting_for(_person(seconds=20)):
            await _call(client)
            raise error
        assert current() is None
        await _settled()
        assert Grant.made[0].closed


async def test_a_stream_closed_from_elsewhere():
    """A reader that goes away: the generator is closed in another context."""

    async def _stream():
        with acting_for(_person(seconds=20)):
            await _settled()
            yield 1
            yield 2

    stream = _stream()
    assert await asyncio.create_task(anext(stream)) == 1
    await asyncio.create_task(stream.aclose())
    await _settled()
    assert Grant.made[0].closed
    assert current() is None


async def test_the_token_is_in_no_record(client, caplog, monkeypatch):
    kept = []

    async def _record(**what) -> None:
        kept.append(what)

    from app.services import gateway_mcp

    monkeypatch.setattr(gateway_mcp, "debug_active", lambda: True)
    monkeypatch.setattr(gateway_mcp, "record_debug_interaction", _record)
    ada = _person()
    with caplog.at_level("DEBUG"), acting_for(ada):
        await _call(client)
        Grant.fails = ApiError(0, "unreachable")
        with contextlib.suppress(Exception):
            await current().token(anew=True)
    assert kept and ada.access_token not in json.dumps(kept, default=str)
    assert ada.access_token not in caplog.text
    assert ada.access_token not in repr(ada)


# ---- the turns that are in somebody's name ---------------------------------------------------


class Runner:
    """The agent: notes whom the turn is for, and gives up."""

    def __init__(self) -> None:
        self.seen: list[str | None] = []

    async def plan(self, **_) -> None:
        person = current()
        self.seen.append(await person.token() if person else None)
        raise RuntimeError("enough")

    prepare = plan


async def _nothing(*_args, **_kwargs):
    return None


def _turn_context(*_args, **_kwargs):
    async def _loaded():
        return SimpleNamespace(directives=[], runtime=None, prompts=None, compacted=None)

    return _loaded()


CLEAR = SimpleNamespace(
    needs_clarification=False,
    confidence=1.0,
    reason="",
    detected_language=SimpleNamespace(value="en"),
)
PROFILE = SimpleNamespace(id="p1", slug="starter", legal_year=2026)
AGENT = SimpleNamespace(
    profile=PROFILE,
    prompts=None,
    runtime=None,
    cache_namespace="p1",
    pipeline=None,
    allowed_tools=None,
    respcache=SimpleNamespace(enabled=False),
)


@pytest.mark.parametrize("streamed", [True, False])
async def test_an_openai_compatible_turn(monkeypatch, streamed):
    from app.api import routes_openai_compat as routes

    monkeypatch.setattr(routes, "load_turn_context", _turn_context)
    runner, ada = Runner(), _person()
    given = {
        "runner": runner,
        "quota_guard": SimpleNamespace(redis=None),
        "user": ada,
        "profile": PROFILE,
        "session_id": "s",
        "turn_id": "t",
        "cmpl_id": "c",
        "user_message": "hello",
        "history": [],
        "language": SimpleNamespace(value="en"),
        "legal_year": 2026,
        "classifier_total": None,
        "_classification": CLEAR,
        "start": 0.0,
        "agent": AGENT,
    }
    if streamed:
        assert [x async for x in routes._stream_sse(**given)]
    else:
        assert await routes._collect(**given)
    assert runner.seen == [ada.access_token]
    assert current() is None


async def test_a_chat_turn(monkeypatch):
    from app.api import routes_chat as routes

    async def _accounted(**_):
        told = SimpleNamespace(model_dump=dict)
        return told, told

    async def _false(**_):
        return False

    async def _is(value):
        return value

    for name, stand_in in {
        "resolve_profile_id": lambda *_a, **_k: _is(PROFILE),
        "resolve_turn_agent": lambda *_a, **_k: _is(AGENT),
        "run_topic_gate": lambda *_a, **_k: _is(CLEAR),
        "assert_language_allowed": lambda *_a: None,
        "is_debug_audit_enabled": _false,
        "record_usage_events": _nothing,
        "record_audit": _nothing,
        "load_turn_context": _turn_context,
        "finalize_turn": _accounted,
    }.items():
        monkeypatch.setattr(routes, name, stand_in)
    runner, ada = Runner(), _person()
    request = SimpleNamespace(
        message="hello", history=[], session_id="s", profile_id=None, agent_variant=None,
        legal_year=None,
    )  # fmt: skip
    answer = await routes.chat(
        req=request,
        request=None,
        credentials=None,
        auth=SimpleNamespace(authenticate=lambda _token: _is(ada)),
        lang_guard=SimpleNamespace(detect=lambda _text: (SimpleNamespace(value="en"), 1.0)),
        topic_guard=None,
        quota_guard=SimpleNamespace(redis=None, check_and_reserve=_nothing),
        runner=runner,
        embeddings=None,
    )
    events = [e["event"] async for e in answer.body_iterator]
    assert events == ["error", "done"]
    assert runner.seen == [ada.access_token]
    assert current() is None
