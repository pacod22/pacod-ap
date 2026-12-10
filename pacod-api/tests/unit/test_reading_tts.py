"""Readings' text-to-speech goes through the gateway (app/readings/tts.py), not LiteLLM."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.readings import tts
from app.services import gateway_agents
from app.services import llm_client as lc
from app.services.debug_audit import debug_scope


@pytest.fixture(autouse=True)
def _fresh_client(monkeypatch):
    monkeypatch.setattr(tts, "_client_singleton", None)


@respx.mock
async def test_speech_goes_to_the_gateway_with_attribution_and_its_cost():
    route = respx.post("http://127.0.0.1:1/v1/audio/speech").mock(
        return_value=httpx.Response(
            200,
            content=b"ID3mp3-bytes",
            headers={"content-type": "audio/mpeg", "x-gw-cost": "0.000240 USD"},
        )
    )
    with lc.usage_scope() as acc:
        audio = await tts.synthesize(
            "Grüße aus Sofia!", model="openai/gpt-4o-mini-tts", voice="alloy"
        )

    assert audio == b"ID3mp3-bytes"
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer pgw_unit_test"
    assert request.headers["x-gw-retries"] == "1"  # the gateway makes one attempt
    body = json.loads(request.content)
    assert body["model"] == "openai/gpt-4o-mini-tts" and body["response_format"] == "mp3"
    assert body["gateway"]["task"] == "reading_tts"
    assert body["gateway"]["tags"]["purpose"] == "reading_tts"
    usage = acc.by_purpose_model[("reading_tts", "openai/gpt-4o-mini-tts")]
    assert usage.cost_usd == pytest.approx(0.00024)
    assert acc.total().cost_usd == 0  # kept out of the per-turn totals shown to the user


@respx.mock
async def test_a_refusal_is_tts_unavailable():
    respx.post("http://127.0.0.1:1/v1/audio/speech").mock(
        return_value=httpx.Response(403, json={"error": {"message": "model not granted"}})
    )
    with pytest.raises(tts.TTSUnavailableError):
        await tts.synthesize("text", model="openai/gpt-4o-mini-tts", voice="alloy")


def test_the_gateway_cost_header():
    assert tts._gateway_cost("0.000240 USD") == pytest.approx(0.00024)
    assert tts._gateway_cost(None) == 0.0
    assert tts._gateway_cost("n/a") == 0.0


@respx.mock
@pytest.mark.parametrize(
    ("state", "header"),
    [
        (None, "pacod-ap"),  # never published: the fallback agent
        (
            gateway_agents.AgentState(
                mode="registered",
                fallback="pacod-ap",
                bound=frozenset({"garden"}),
                registered=frozenset({"pacod-ap", "garden"}),
            ),
            "garden",  # bound: the reading agent's own
        ),
    ],
)
async def test_speech_names_the_gateway_agent_like_every_other_call(state, header):
    # A key bound to several agents refuses a call without x-gw-agent-id (403), and admin-api
    # binds every profile to the API's key: speech must name its agent as LLMClient does.
    gateway_agents.set_cached_state(state)
    route = respx.post("http://127.0.0.1:1/v1/audio/speech").mock(
        return_value=httpx.Response(200, content=b"ID3", headers={"content-type": "audio/mpeg"})
    )
    try:
        with debug_scope("turn_1", "usr_1", None, enabled=False, profile_id="garden"):
            await tts.synthesize("text", model="openai/gpt-4o-mini-tts", voice="alloy")
    finally:
        gateway_agents.reset_cache()
    request = route.calls.last.request
    assert request.headers.get("x-gw-agent-id") == header
    assert "agent_id" not in json.loads(request.content)["gateway"]
