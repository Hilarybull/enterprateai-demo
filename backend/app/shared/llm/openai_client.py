from __future__ import annotations

import asyncio
import logging
import time
import weakref
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.shared.llm.usage import record_ai_usage

_NO_TEMPERATURE: set[str] = {"claude-opus-5-5"}  # Known incompatible models and models that reject temperature at runtime

logger = logging.getLogger(__name__)

_slots: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()
_today = {"day": 0, "calls": 0}


class AIBusy(RuntimeError):
    """Too many AI calls at once, or today's ceiling reached. Fails like any other model failure: nothing is charged."""


@asynccontextmanager
async def ai_slot():
    settings = get_settings()
    day = int(time.time() // 86400)
    if _today["day"] != day:
        _today.update(day=day, calls=0)
    if settings.ai_daily_call_limit and _today["calls"] >= settings.ai_daily_call_limit:
        logger.error("AI daily call limit of %s reached", settings.ai_daily_call_limit)
        raise AIBusy("The AI daily limit has been reached.")
    _today["calls"] += 1
    loop = asyncio.get_running_loop()
    slots = _slots.get(loop)
    if slots is None:
        slots = _slots[loop] = asyncio.Semaphore(max(1, settings.ai_max_concurrent))
    try:
        await asyncio.wait_for(slots.acquire(), settings.ai_queue_seconds)
    except asyncio.TimeoutError as e:
        logger.warning("AI calls are at capacity: one gave up waiting after %ss", settings.ai_queue_seconds)
        raise AIBusy("The AI service is busy.") from e
    try:
        yield
    finally:
        slots.release()


@dataclass(frozen=True)
class LLMTextResult:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class LLMClient:
    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:  # pragma: no cover
        raise NotImplementedError


class OpenAIResponsesClient(LLMClient):
    """
    Uses OpenAI's Responses API via raw HTTP to avoid tight coupling to a specific SDK version.
    This client is used ONLY for narrative generation and explanations.
    """

    def __init__(self, *, user_id: str | None = None) -> None:
        self._settings = get_settings()
        self._user_id = user_id

    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        if not self._settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY not configured")

        headers = {"Authorization": f"Bearer {self._settings.openai_api_key}"}
        payload = {
            "model": self._settings.openai_model,
            "max_output_tokens": max_tokens or 9000,
            "input": [
                {"role": "system", "content": [{"type": "input_text", "text": system}]},
                {"role": "user", "content": [{"type": "input_text", "text": prompt}]},
            ],
        }

        async with ai_slot(), httpx.AsyncClient(timeout=self._settings.ai_http_seconds) as client:
            try:
                resp = await client.post("https://api.openai.com/v1/responses", json=payload, headers=headers)
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                body = e.response.text if e.response is not None else ""
                raise RuntimeError(f"OpenAI API error {e.response.status_code if e.response else 'unknown'}: {body}") from e
            data = resp.json()

        text = ""
        if isinstance(data, dict):
            if isinstance(data.get("output_text"), str):
                text = data["output_text"]
            elif isinstance(data.get("output"), list):
                chunks: list[str] = []
                for item in data["output"]:
                    if not isinstance(item, dict):
                        continue
                    for c in item.get("content", []) if isinstance(item.get("content"), list) else []:
                        if isinstance(c, dict) and c.get("type") in ("output_text", "text"):
                            val = c.get("text") or c.get("value")
                            if isinstance(val, str):
                                chunks.append(val)
                text = "\n".join([c for c in chunks if c]).strip()

        text = text.strip()
        if not text:
            logger.warning("OpenAI response did not include output text; returning empty string")
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
        await record_ai_usage(
            user_id=self._user_id,
            feature=feature,
            provider="openai",
            model=self._settings.openai_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            request_id=data.get("id") if isinstance(data, dict) else None,
        )
        return LLMTextResult(
            text=text,
            provider="openai",
            model=self._settings.openai_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )


class NoopLLMClient(LLMClient):
    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        return LLMTextResult(text="", provider="noop", model="none")


class AnthropicMessagesClient(LLMClient):
    """
    Minimal Anthropic Messages API client.
    Used ONLY for narrative generation and explanations.
    """

    def __init__(self, *, user_id: str | None = None) -> None:
        self._settings = get_settings()
        self._user_id = user_id

    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        if not self._settings.claude_api_key:
            raise RuntimeError("CLAUDE_API_KEY not configured")

        headers = {
            "x-api-key": self._settings.claude_api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        payload = {
            "model": self._settings.claude_model,
            # Room for the model's own thinking before its answer: a small cap (220, 500) let thinking use it all and the reply
            # came back empty. Only the tokens used are billed, never the cap.
            # and room on top of what the caller needs for its answer: a 2,400 cap let thinking leave the research's JSON cut
            # off ("the model's answer could not be read", 30 Oct)
            "max_tokens": min(max(max_tokens or 8000, 2048) + 6000, 32000),
            "system": system,
            "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}],
        }
        # Only when a caller asks for it: newer Claude models reject `temperature` (30 Oct: "`temperature` is deprecated for
        # this model", every call failing over to an empty OpenAI account)
        if temperature is not None and self._settings.claude_model not in _NO_TEMPERATURE:
            payload["temperature"] = temperature

        async with ai_slot(), httpx.AsyncClient(timeout=self._settings.ai_http_seconds) as client:
            try:
                resp = await client.post("https://api.anthropic.com/v1/messages", json=payload, headers=headers)
                if resp.status_code == 400 and "temperature" in payload and "temperature" in resp.text:
                    _NO_TEMPERATURE.add(self._settings.claude_model)      # remembered: never sent to this model again
                    payload.pop("temperature")      # this model takes none: asked again without it
                    resp = await client.post("https://api.anthropic.com/v1/messages", json=payload, headers=headers)
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                body = e.response.text if e.response is not None else ""
                raise RuntimeError(f"Anthropic API error {e.response.status_code if e.response else 'unknown'}: {body}") from e
            data = resp.json()

        text = ""
        if isinstance(data, dict) and isinstance(data.get("content"), list):
            chunks: list[str] = []
            for c in data["content"]:
                if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str):
                    chunks.append(c["text"])
            text = "\n".join(chunks).strip()
        if isinstance(data, dict) and data.get("stop_reason") == "max_tokens":
            logger.warning("Anthropic reply cut off at max_tokens=%s for %s", payload["max_tokens"], feature)
        usage = data.get("usage") if isinstance(data, dict) and isinstance(data.get("usage"), dict) else {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        total_tokens = input_tokens + output_tokens
        await record_ai_usage(
            user_id=self._user_id,
            feature=feature,
            provider="anthropic",
            model=self._settings.claude_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            request_id=data.get("id") if isinstance(data, dict) else None,
        )
        return LLMTextResult(
            text=text,
            provider="anthropic",
            model=self._settings.claude_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )


class GeminiGenerateClient(LLMClient):
    """
    Minimal Google Gemini API client.
    Used ONLY for narrative generation and explanations.
    """

    def __init__(self, *, user_id: str | None = None) -> None:
        self._settings = get_settings()
        self._user_id = user_id

    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        if not self._settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY not configured")

        # Gemini uses an API key in the query string.
        model = self._settings.gemini_model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": f"{system}\n\n{prompt}"}],
                }
            ],
            "generationConfig": {"temperature": 0.5 if temperature is None else temperature, "maxOutputTokens": max_tokens or 8000},
        }

        async with ai_slot(), httpx.AsyncClient(timeout=self._settings.ai_http_seconds) as client:
            try:
                resp = await client.post(url, params={"key": self._settings.gemini_api_key}, json=payload)
                resp.raise_for_status()
            except httpx.HTTPStatusError as e:
                body = e.response.text if e.response is not None else ""
                raise RuntimeError(f"Gemini API error {e.response.status_code if e.response else 'unknown'}: {body}") from e
            data = resp.json()

        text = ""
        if isinstance(data, dict) and isinstance(data.get("candidates"), list) and data["candidates"]:
            cand = data["candidates"][0]
            if isinstance(cand, dict):
                content = cand.get("content")
                if isinstance(content, dict) and isinstance(content.get("parts"), list):
                    chunks: list[str] = []
                    for p in content["parts"]:
                        if isinstance(p, dict) and isinstance(p.get("text"), str):
                            chunks.append(p["text"])
                    text = "\n".join(chunks).strip()
        usage = data.get("usageMetadata") if isinstance(data, dict) and isinstance(data.get("usageMetadata"), dict) else {}
        input_tokens = int(usage.get("promptTokenCount") or 0)
        output_tokens = int(usage.get("candidatesTokenCount") or 0)
        total_tokens = int(usage.get("totalTokenCount") or (input_tokens + output_tokens))
        await record_ai_usage(
            user_id=self._user_id,
            feature=feature,
            provider="gemini",
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )
        return LLMTextResult(
            text=text,
            provider="gemini",
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )


# The last failure of each provider in this process (Research diagnostics and /health show it).
FAILED_PROVIDERS: dict[str, dict] = {}

# A provider that rejected its key or has no credit left is skipped for a while, never retried on every call (QA, 30 Oct:
# each AI step waited for both providers to fail, 20 to 70 seconds a message). Tried again after the pause, and at once
# once it answers.
DOWN_SECONDS = 300
_DOWN_UNTIL: dict[str, float] = {}
_LASTING = ("401", "403", "invalid x-api-key", "authentication_error", "insufficient_quota", "credit_balance", "no credits", "billing")


def _usable(client: LLMClient) -> bool:
    import time
    return _DOWN_UNTIL.get(type(client).__name__, 0.0) <= time.monotonic()


def _note(client: LLMClient, error: Exception | None) -> None:
    import time
    name = type(client).__name__
    if error is None:
        _DOWN_UNTIL.pop(name, None)
    elif any(w in str(error).lower() for w in _LASTING):
        _DOWN_UNTIL[name] = time.monotonic() + DOWN_SECONDS


class ChainLLMClient(LLMClient):
    """The one AI gateway (the owner's QA, 15 Oct): the providers in order, each tried on an error (an empty balance, 429,
    5xx, a timeout) with the same prompt and output contract. Which one served each call is logged."""

    def __init__(self, clients: list[LLMClient]) -> None:
        self._clients = [c for c in clients if c is not None] or [NoopLLMClient()]

    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        import logging as _logging
        log = _logging.getLogger(__name__)
        last_err: Exception | None = None
        for c in self._clients:
            if not _usable(c):
                last_err = last_err or RuntimeError(f"{type(c).__name__} is paused after a key or credit error")
                continue
            try:
                res = await c.generate_text(system=system, prompt=prompt, feature=feature, max_tokens=max_tokens, temperature=temperature)
                if not (res.text or "").strip() and not isinstance(c, NoopLLMClient):
                    raise RuntimeError(f"{res.provider} returned empty text")
                log.info("LLM served by %s for %s", type(c).__name__, feature)
                _note(c, None)
                return res
            except Exception as e:      # noqa: BLE001 - the next provider answers
                last_err = e
                _note(c, e)
                log.warning("LLM provider %s failed for %s, trying the next one: %s", type(c).__name__, feature, str(e)[:300])
                FAILED_PROVIDERS[type(c).__name__] = {"error": str(e)[:300], "feature": feature}
        if last_err:
            raise last_err
        return await NoopLLMClient().generate_text(system=system, prompt=prompt, feature=feature)


class AutoLLMClient(LLMClient):
    """
    Picks the best available LLM provider based on configured keys.
    Order: Claude -> OpenAI -> Gemini -> Noop

    This client is resilient: if a configured provider errors (network, auth, quota),
    it falls back to the next configured provider.
    """

    def __init__(self, *, user_id: str | None = None) -> None:
        self._settings = get_settings()
        self._clients: list[LLMClient] = []
        has_primary = False
        if self._settings.claude_api_key:
            self._clients.append(AnthropicMessagesClient(user_id=user_id))
            has_primary = True
        if self._settings.openai_api_key:
            self._clients.append(OpenAIResponsesClient(user_id=user_id))
            has_primary = True
        if self._settings.gemini_api_key and (not has_primary or self._settings.allow_gemini_fallback):
            self._clients.append(GeminiGenerateClient(user_id=user_id))
        if not self._clients:
            self._clients.append(NoopLLMClient())

    async def generate_text(self, *, system: str, prompt: str, feature: str = "unknown", max_tokens: int | None = None, temperature: float | None = None) -> LLMTextResult:
        last_err: Exception | None = None
        for c in self._clients:
            if not _usable(c):
                last_err = last_err or RuntimeError(f"{type(c).__name__} is paused after a key or credit error")
                continue
            try:
                res = await c.generate_text(system=system, prompt=prompt, feature=feature, max_tokens=max_tokens, temperature=temperature)
                # Some providers can return an HTTP 200 but our parsing yields empty text.
                # Treat that as a failure so we can fall back to the next configured provider.
                if not (res.text or "").strip() and not isinstance(c, NoopLLMClient):
                    raise RuntimeError(f"{res.provider} returned empty text")
                _note(c, None)
                return res
            except Exception as e:
                last_err = e
                _note(c, e)
                # Said, never silent: a provider that fails (a key, a quota, an empty balance) is logged for the superadmin,
                # and the next provider answers.
                import logging as _logging
                _logging.getLogger(__name__).warning("LLM provider %s failed for %s, trying the next one: %s", type(c).__name__, feature, str(e)[:300])
                FAILED_PROVIDERS[type(c).__name__] = {"error": str(e)[:300], "feature": feature}
                continue
        if last_err:
            raise last_err
        return await NoopLLMClient().generate_text(system=system, prompt=prompt, feature=feature)


_FREE_PLAN_KEYS = {"free_trial", "explorer", "expired", ""}
_SERP_PLAN_KEYS = {"starter_insight", "decision_engine", "growth_navigator", "strategic_business_os"}


async def get_user_plan_info(user_id: str) -> tuple[str, str]:
    """Return (plan_key, status) for the user. Falls back to ('', '') on error."""
    try:
        from app.core.supabase import sb_select
        sub = await sb_select("user_subscriptions", filters=[("user_id", "eq", user_id)], single=True)
        return (sub or {}).get("plan_key") or "", (sub or {}).get("status") or ""
    except Exception:
        return "", ""


async def pick_llm_for_user(user_id: str) -> LLMClient:
    """Free/trial: OpenAI first. Paid or platform-granted: Claude first. Either way the other configured provider answers
    when the first fails (the one gateway with fallback)."""
    settings = get_settings()
    plan_key, status = await get_user_plan_info(user_id)
    claude_first = not (plan_key in _FREE_PLAN_KEYS or status in {"trial", "expired"})
    if not claude_first:
        try:
            from app.modules.credits.service import _has_platform_grant
            claude_first = bool(await _has_platform_grant(user_id, "full_access"))
        except Exception:
            pass
    claude = AnthropicMessagesClient(user_id=user_id) if settings.claude_api_key else None
    openai = OpenAIResponsesClient(user_id=user_id) if settings.openai_api_key else None
    return ChainLLMClient([claude, openai] if claude_first else [openai, claude])


def plan_uses_serp(plan_key: str, status: str) -> bool:
    """SerpAPI search is only enabled for Pro+ plans (decision_engine and above)."""
    if status in {"trial", "expired"}:
        return False
    return plan_key in _SERP_PLAN_KEYS
