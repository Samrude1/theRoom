"""Live OpenRouter model catalog fetching, filtering, and dropdown formatting."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import httpx

from config import (
    DEFAULT_MODELS,
    OPENROUTER_BASE_URL,
    OPENROUTER_HEADERS,
    get_openrouter_api_key,
)

_REASONING_TOKENS = ("r1", "o1", "o3", "o4", "thinking", "qwq", "reasoner")
_REASONING_PARAMS = {"reasoning", "include_reasoning"}
_CHEAP_PROMPT_MAX_PER_M = 0.50
_CHEAP_COMPLETION_MAX_PER_M = 2.00


@dataclass(frozen=True)
class OpenRouterModel:
    """Normalized metadata for one OpenRouter model entry."""

    id: str
    name: str
    context_length: int = 0
    prompt_per_m: float = 0.0
    completion_per_m: float = 0.0
    is_free: bool = False
    is_reasoning: bool = False
    input_modalities: tuple[str, ...] = ("text",)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["input_modalities"] = list(self.input_modalities)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OpenRouterModel:
        raw_mods = data.get("input_modalities") or ("text",)
        return cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            context_length=int(data.get("context_length", 0) or 0),
            prompt_per_m=float(data.get("prompt_per_m", 0.0) or 0.0),
            completion_per_m=float(data.get("completion_per_m", 0.0) or 0.0),
            is_free=bool(data.get("is_free", False)),
            is_reasoning=bool(data.get("is_reasoning", False)),
            input_modalities=tuple(str(x).lower() for x in raw_mods),
        )


def _safe_price_per_m(raw: Any) -> float:
    """Convert OpenRouter per-token price string to USD per 1M tokens."""
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if val < 0:
        return 0.0
    return val * 1_000_000.0


def _detect_reasoning(model_id: str, supported_params: Any) -> bool:
    if isinstance(supported_params, (list, set, tuple)):
        if any(str(p).lower() in _REASONING_PARAMS for p in supported_params):
            return True
    lowered = model_id.lower()
    # Split on non-alphanumeric separators to avoid matching substrings like "pro1" or "v3".
    parts = [p for p in lowered.replace("/", "-").replace("_", "-").replace(".", "-").split("-") if p]
    return any(tok in parts for tok in _REASONING_TOKENS)


_NON_CHAT_SUFFIXES = (":batch",)


def _is_chat_compatible(model_id: str, item: dict[str, Any]) -> bool:
    """Exclude batch-only and non-text models that cannot run on /chat/completions."""
    lowered = model_id.lower()
    if lowered.endswith(_NON_CHAT_SUFFIXES):
        return False

    arch = item.get("architecture")
    if isinstance(arch, dict):
        out_mods = arch.get("output_modalities")
        if isinstance(out_mods, list) and out_mods and "text" not in [str(m).lower() for m in out_mods]:
            return False
        in_mods = arch.get("input_modalities")
        if isinstance(in_mods, list) and in_mods and "text" not in [str(m).lower() for m in in_mods]:
            return False
    return True


def parse_openrouter_models(payload: dict[str, Any]) -> list[OpenRouterModel]:
    """Parse OpenRouter /models JSON payload into chat-compatible OpenRouterModel records."""
    raw_items = payload.get("data", [])
    if not isinstance(raw_items, list):
        return []

    parsed: list[OpenRouterModel] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id", "")).strip()
        if not model_id or model_id in seen or not _is_chat_compatible(model_id, item):
            continue
        seen.add(model_id)

        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        prompt_per_m = _safe_price_per_m(pricing.get("prompt"))
        completion_per_m = _safe_price_per_m(pricing.get("completion"))
        is_free = model_id.endswith(":free") or (prompt_per_m == 0.0 and completion_per_m == 0.0)
        is_reasoning = _detect_reasoning(model_id, item.get("supported_parameters"))
        arch = item.get("architecture") if isinstance(item.get("architecture"), dict) else {}
        raw_in_mods = arch.get("input_modalities")
        in_mods = (
            tuple(str(m).lower() for m in raw_in_mods)
            if isinstance(raw_in_mods, list) and raw_in_mods
            else ("text",)
        )

        parsed.append(
            OpenRouterModel(
                id=model_id,
                name=str(item.get("name", model_id)).strip() or model_id,
                context_length=int(item.get("context_length", 0) or 0),
                prompt_per_m=prompt_per_m,
                completion_per_m=completion_per_m,
                is_free=is_free,
                is_reasoning=is_reasoning,
                input_modalities=in_mods,
            )
        )
    return parsed


async def fetch_openrouter_models(
    timeout: float = 15.0,
    client: httpx.AsyncClient | None = None,
) -> list[OpenRouterModel]:
    """Fetch the live OpenRouter model catalog."""
    url = f"{OPENROUTER_BASE_URL.rstrip('/')}/models"
    headers = dict(OPENROUTER_HEADERS)
    api_key = get_openrouter_api_key()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    if client is not None:
        resp = await client.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        return parse_openrouter_models(resp.json())

    async with httpx.AsyncClient(timeout=timeout) as owned_client:
        resp = await owned_client.get(url, headers=headers)
        resp.raise_for_status()
        return parse_openrouter_models(resp.json())


def filter_models(
    models: list[OpenRouterModel],
    mode: str = "all",
    search_query: str = "",
) -> list[OpenRouterModel]:
    """Filter models by preset category and optional search query, pinning DEFAULT_MODELS."""
    normalized = (mode or "all").lower().strip()
    if normalized == "free":
        filtered = [m for m in models if m.is_free]
    elif normalized == "cheap":
        filtered = [
            m
            for m in models
            if m.prompt_per_m <= _CHEAP_PROMPT_MAX_PER_M
            and m.completion_per_m <= _CHEAP_COMPLETION_MAX_PER_M
        ]
    elif normalized == "reasoning":
        filtered = [m for m in models if m.is_reasoning]
    else:
        filtered = list(models)

    query = (search_query or "").strip().lower()
    if query:
        filtered = [m for m in filtered if query in m.id.lower() or query in m.name.lower()]

    preset_rank = {mid: idx for idx, mid in enumerate(DEFAULT_MODELS)}
    return sorted(
        filtered,
        key=lambda m: (preset_rank.get(m.id, len(preset_rank)), m.id.lower()),
    )


def _format_ctx(tokens: int) -> str:
    if tokens >= 1_000_000:
        val = tokens / 1_000_000
        return f"{val:.1f}M ctx".replace(".0M", "M")
    if tokens >= 1_000:
        return f"{tokens // 1_000}k ctx"
    if tokens > 0:
        return f"{tokens} ctx"
    return "n/a ctx"


def format_model_choices(models: list[OpenRouterModel]) -> list[tuple[str, str]]:
    """Format OpenRouter models as Gradio Dropdown (label, model_id) tuples with tier badges."""
    choices: list[tuple[str, str]] = []
    for m in models:
        ctx = _format_ctx(m.context_length)
        tags: list[str] = ["[CHAT]"]
        if "image" in m.input_modalities:
            tags.append("[VISION]")
        if m.is_free:
            tags.append("[FREE]")
        elif (
            m.prompt_per_m <= _CHEAP_PROMPT_MAX_PER_M
            and m.completion_per_m <= _CHEAP_COMPLETION_MAX_PER_M
        ):
            tags.append("[CHEAP]")
        if m.is_reasoning:
            tags.append("[REASONING]")
        badge_suffix = f" {' '.join(tags)}" if tags else ""

        if m.is_free:
            label = f"{m.id} — FREE ({ctx}){badge_suffix}"
        else:
            label = f"{m.id} — ${m.prompt_per_m:.2f}/${m.completion_per_m:.2f} / 1M ({ctx}){badge_suffix}"
        choices.append((label, m.id))
    return choices
