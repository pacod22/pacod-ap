"""Speak a reading.

Routed through the LLM gateway (pacod-gw) like every other model call: its
``/v1/audio/speech`` serves a speech model the platform is granted
(``deploy/pacod-gw/platform-config.*.json``), keyed and priced per character there,
and the call carries the same attribution as a chat call (the ``gateway`` block and the
``x-gw-agent-id`` header), so its cost lands in the gateway's usage and cost reports with
the reading's user, profile, agent and trace.

Best-effort by design: the frontend falls back to the browser's own speech
synthesis when this fails or is switched off, so "hear the reading" is never
unavailable — only ever lower fidelity.
"""

from __future__ import annotations

from openai import AsyncOpenAI

from app.core import metrics
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.models import TokenUsage
from app.services.llm_client import _attribution, _current_accumulator

log = get_logger(__name__)

# Roughly one minute of speech. Longer inputs are truncated rather than rejected:
# a slightly clipped reading is better than a silent button.
MAX_INPUT_CHARS = 4000


class TTSUnavailableError(RuntimeError):
    """The gateway could not produce audio (model not granted, key missing, down)."""


_client_singleton: AsyncOpenAI | None = None


def _client() -> AsyncOpenAI:
    """One gateway client per process — a fresh AsyncOpenAI (and its httpx pool)
    per TTS call was never closed and defeated connection reuse. Same settings as
    ``LLMClient``: the service's own gateway key, no SDK retries, one attempt at
    the gateway (``x-gw-retries: 1``) — a speech request is never sent twice."""
    global _client_singleton
    if _client_singleton is None:
        s = get_settings()
        _client_singleton = AsyncOpenAI(
            base_url=f"{s.gateway_url.rstrip('/')}/v1",
            api_key=s.gateway_api_key or "missing-gateway-key",
            timeout=120.0,
            max_retries=0,
            default_headers={"x-gw-retries": "1"},
        )
    return _client_singleton


def _gateway_cost(header: str | None) -> float:
    """The gateway's price of the call (``x-gw-cost: 0.000240 USD``, known before the
    audio): speech is priced per character of text. Missing or unreadable → 0."""
    try:
        return float((header or "").split()[0])
    except (IndexError, ValueError):
        return 0.0


def _record_call(model: str, cost_usd: float) -> None:
    """Count the call, at the gateway's price, in the per-model breakdown of the turn.

    Recorded via ``record_aux`` (the channel web search uses), so it stays out of the
    per-turn *token* totals shown to the user; the gateway's own report has the call.
    """
    acc = _current_accumulator.get()
    if acc is None:
        return
    acc.record_aux("reading_tts", model, TokenUsage(cost_usd=cost_usd), count_call=True)


async def synthesize(text: str, *, model: str, voice: str) -> bytes:
    """Render ``text`` to mp3 bytes. Raises TTSUnavailableError on any failure."""
    body = (text or "").strip()[:MAX_INPUT_CHARS]
    if not body:
        raise TTSUnavailableError("nothing to speak")
    try:
        # The same attribution as LLMClient's calls, x-gw-agent-id included: once admin-api
        # binds the profiles to the API's key, the gateway refuses a call that names no agent
        # (403, "this key speaks for several agents").
        block, agent_headers = await _attribution("reading_tts")
        raw = await _client().audio.speech.with_raw_response.create(
            model=model,
            voice=voice,
            input=body,
            response_format="mp3",
            extra_body={"gateway": block},
            **({"extra_headers": agent_headers} if agent_headers else {}),
        )
        audio = raw.http_response.content
        cost = _gateway_cost(raw.headers.get("x-gw-cost"))
    except Exception as e:
        log.warning("reading_tts_failed", model=model, error=str(e))
        # TTS bypasses LLMClient (own audio client), so account the failure here.
        metrics.record_llm_call(model, "reading_tts", "error")
        from app.services.llm_errors import record_llm_error

        await record_llm_error(
            model=model,
            purpose="reading_tts",
            error_type="timeout" if "timeout" in type(e).__name__.lower() else "upstream",
            message=str(e),
            status_code=getattr(e, "status_code", None),
        )
        raise TTSUnavailableError(str(e)) from e

    if not audio:
        raise TTSUnavailableError("empty audio response")
    _record_call(model, cost)
    metrics.record_llm_call(model, "reading_tts", "ok")
    log.info("reading_tts_ok", model=model, voice=voice, chars=len(body), bytes=len(audio))
    return audio
