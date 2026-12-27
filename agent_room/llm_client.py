"""OpenRouter AsyncOpenAI client construction and usage-accounting call wrapper."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)

from config import (
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    LLM_MAX_RETRIES,
    LLM_RETRY_BASE_DELAY_SECONDS,
    OPENROUTER_BASE_URL,
    OPENROUTER_HEADERS,
    get_openrouter_api_key,
)


@dataclass
class LLMCallResult:
    """Parsed output and atomic telemetry from a single OpenRouter call."""

    content: str
    reasoning_content: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    tokens_per_sec: float = 0.0
    error: str | None = None
    retries: int = 0
    provider: str | None = None
    finish_reason: str | None = None


def _get_attr_or_extra(obj: Any, key: str, default: Any = None) -> Any:
    """Safely read an attribute from a Pydantic/OpenAI object or its model_extra/dict."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    val = getattr(obj, key, None)
    if val is not None:
        return val
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict) and key in extra:
        return extra[key]
    return default


def _extract_reasoning_content(message: Any) -> str | None:
    """Extract separate reasoning chain without mixing it into the visible output."""
    for key in ("reasoning_content", "reasoning"):
        val = _get_attr_or_extra(message, key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _is_retryable_error(exc: Exception) -> bool:
    """Return True only for transient network/rate-limit/5xx errors."""
    if isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError, TimeoutError)):
        return True
    if isinstance(exc, APIStatusError):
        return getattr(exc, "status_code", 0) >= 500
    return False


def build_openrouter_client(api_key: str | None = None) -> AsyncOpenAI:
    """Create an AsyncOpenAI client pointed at OpenRouter."""
    key = (api_key or get_openrouter_api_key()).strip()
    if not key:
        raise ValueError(
            "OPENROUTER_API_KEY is missing. Copy agent_room/.env.example to agent_room/.env "
            "and set your OpenRouter API key."
        )
    return AsyncOpenAI(
        api_key=key,
        base_url=OPENROUTER_BASE_URL,
        default_headers=OPENROUTER_HEADERS,
    )


async def call_openrouter(
    client: AsyncOpenAI,
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float = DEFAULT_TEMPERATURE,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_tokens: int | None = None,
    max_retries: int = LLM_MAX_RETRIES,
    base_delay_seconds: float = LLM_RETRY_BASE_DELAY_SECONDS,
    reasoning_profile: dict[str, Any] | None = None,
    provider_pinning: dict[str, Any] | None = None,
) -> LLMCallResult:
    """Execute one OpenRouter chat completion with retry/backoff and usage telemetry.

    ``latency_ms`` reflects the final (successful or failing) attempt so that
    ``tokens_per_sec`` is never skewed by retry backoff sleeps.
    """
    extra_body: dict[str, Any] = {"usage": {"include": True}}
    if reasoning_profile is not None:
        extra_body["reasoning"] = dict(reasoning_profile)
    if provider_pinning is not None:
        extra_body["provider"] = dict(provider_pinning)
    req_kwargs: dict[str, Any] = {
        "model": model_id,
        "messages": messages,  # type: ignore[arg-type]
        "temperature": temperature,
        "timeout": timeout,
        "extra_body": extra_body,
    }
    if max_tokens is not None:
        req_kwargs["max_tokens"] = int(max_tokens)

    retries = 0
    empty_retried = False
    while True:
        start = time.perf_counter()
        try:
            response = await client.chat.completions.create(**req_kwargs)
        except Exception as exc:
            latency_ms = (time.perf_counter() - start) * 1000.0
            if retries < max_retries and _is_retryable_error(exc):
                retries += 1
                delay = base_delay_seconds * (2 ** (retries - 1)) * (0.8 + random.random() * 0.4)
                await asyncio.sleep(delay)
                continue
            return LLMCallResult(
                content="",
                latency_ms=latency_ms,
                error=f"{type(exc).__name__}: {exc}",
                retries=retries,
            )

        latency_ms = (time.perf_counter() - start) * 1000.0
        choice = response.choices[0] if getattr(response, "choices", None) else None
        message = getattr(choice, "message", None)
        finish_reason = getattr(choice, "finish_reason", None) or "unknown"
        raw_provider = _get_attr_or_extra(response, "provider")
        provider = str(raw_provider).strip() if raw_provider else None
        raw_content = getattr(message, "content", "") or ""
        if isinstance(raw_content, list):
            raw_content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in raw_content
            )
        content = str(raw_content).strip()

        usage = getattr(response, "usage", None)
        prompt_tokens = int(_get_attr_or_extra(usage, "prompt_tokens", 0) or 0)
        completion_tokens = int(_get_attr_or_extra(usage, "completion_tokens", 0) or 0)
        comp_details = _get_attr_or_extra(usage, "completion_tokens_details")
        reasoning_tokens = int(_get_attr_or_extra(comp_details, "reasoning_tokens", 0) or 0)
        prompt_details = _get_attr_or_extra(usage, "prompt_tokens_details")
        cached_tokens = int(_get_attr_or_extra(prompt_details, "cached_tokens", 0) or 0)

        raw_cost = _get_attr_or_extra(usage, "cost", 0.0)
        try:
            cost_usd = float(raw_cost or 0.0)
        except (TypeError, ValueError):
            cost_usd = 0.0

        if not content:
            if not empty_retried and retries < max_retries and str(finish_reason) != "length":
                empty_retried = True
                retries += 1
                delay = base_delay_seconds * (0.8 + random.random() * 0.4)
                await asyncio.sleep(delay)
                continue
            return LLMCallResult(
                content="",
                reasoning_content=_extract_reasoning_content(message),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                reasoning_tokens=reasoning_tokens,
                cached_tokens=cached_tokens,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
                error=(
                    f"EmptyResponse: finish_reason={finish_reason}, "
                    f"reasoning_tokens={reasoning_tokens}"
                ),
                retries=retries,
                provider=provider,
                finish_reason=str(finish_reason),
            )

        tokens_per_sec = (
            completion_tokens / (latency_ms / 1000.0)
            if latency_ms > 0 and completion_tokens > 0
            else 0.0
        )

        return LLMCallResult(
            content=content,
            reasoning_content=_extract_reasoning_content(message),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            cached_tokens=cached_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            tokens_per_sec=tokens_per_sec,
            retries=retries,
            provider=provider,
            finish_reason=str(finish_reason),
        )
