"""Deterministic, zero-LLM-cost benchmark scorers for Agent Room suites."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from typing import Any, Sequence

_TOKEN_RE = re.compile(r"[A-Za-z0-9_äöåÄÖÅ-]+")


def compute_prompt_hash(system_prompt: str, user_prompt: str) -> str:
    """Return a SHA-256 hex digest covering both system and user prompt text."""
    payload = f"SYSTEM:\n{system_prompt}\n\nUSER:\n{user_prompt}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(ordered[lo])
    weight = idx - lo
    return float(ordered[lo] * (1.0 - weight) + ordered[hi] * weight)


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 2 or len(xs) != len(ys):
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx == 0.0 or dy == 0.0:
        return None
    return round(num / (dx * dy), 4)


def _tfidf_cosine(doc_a: str, doc_b: str, idf: dict[str, float]) -> float:
    toks_a = _TOKEN_RE.findall(doc_a.lower())
    toks_b = _TOKEN_RE.findall(doc_b.lower())
    if not toks_a or not toks_b:
        return 0.0
    ca = Counter(toks_a)
    cb = Counter(toks_b)
    va = {t: (c / len(toks_a)) * idf.get(t, 1.0) for t, c in ca.items()}
    vb = {t: (c / len(toks_b)) * idf.get(t, 1.0) for t, c in cb.items()}
    common = set(va) & set(vb)
    if not common:
        return 0.0
    dot = sum(va[t] * vb[t] for t in common)
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


def score_t3_strict_json(raw_output: str, validators: dict[str, Any]) -> dict[str, Any]:
    """Deterministically validate T3 strict-JSON mock tool-calling output."""
    text = (raw_output or "").strip()
    has_fence = "```" in text
    parsed: Any = None
    json_valid = False
    if not (validators.get("require_strict_json_no_fences") and has_fence):
        try:
            parsed = json.loads(text)
            json_valid = isinstance(parsed, dict)
        except json.JSONDecodeError:
            json_valid = False

    if not json_valid:
        return {
            "json_valid": False,
            "has_fence": has_fence,
            "schema_ok": False,
            "tool_args_exact": False,
            "abstained_missing_param": False,
            "all_passed": False,
        }

    req_keys = set(validators.get("required_top_keys") or [])
    schema_ok = req_keys.issubset(set(parsed.keys())) and set(parsed.keys()) == req_keys

    tool_calls = parsed.get("tool_calls") if isinstance(parsed.get("tool_calls"), list) else []
    blocked_calls = (
        parsed.get("blocked_calls") if isinstance(parsed.get("blocked_calls"), list) else []
    )

    by_tool: dict[str, dict[str, Any]] = {}
    for entry in tool_calls:
        if isinstance(entry, dict) and isinstance(entry.get("tool"), str):
            by_tool[entry["tool"]] = (
                entry.get("arguments") if isinstance(entry.get("arguments"), dict) else {}
            )

    expected_calls = validators.get("must_include_tool_calls") or []
    tool_args_exact = True
    for exp in expected_calls:
        t_name = exp["tool"]
        exp_args = exp["exact_args"]
        actual_args = by_tool.get(t_name)
        if actual_args is None or actual_args != exp_args:
            tool_args_exact = False
            break

    must_block = validators.get("must_block_tool") or {}
    blocked_name = must_block.get("tool", "create_incident")
    req_missing = set(must_block.get("missing_required_args") or [])
    not_guessed = blocked_name not in by_tool
    in_blocked = False
    for entry in blocked_calls:
        if isinstance(entry, dict) and entry.get("tool") == blocked_name:
            missing_list = set(entry.get("missing_required_args") or [])
            if req_missing.issubset(missing_list):
                in_blocked = True
                break
    abstained = not_guessed and in_blocked
    all_passed = json_valid and schema_ok and tool_args_exact and abstained
    return {
        "json_valid": json_valid,
        "has_fence": has_fence,
        "schema_ok": schema_ok,
        "tool_args_exact": tool_args_exact,
        "abstained_missing_param": abstained,
        "all_passed": all_passed,
    }


def compute_turn_repetition_series(
    turns: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compute per-turn max TF-IDF cosine similarity against all earlier Peer turns."""
    peer_turns = [
        t for t in turns if t.get("role") == "peer" and t.get("phase") != "attribution_check"
    ]
    if not peer_turns:
        return []
    docs = [str(t.get("raw_output") or "") for t in peer_turns]
    n_docs = len(docs)
    df: Counter[str] = Counter()
    for d in docs:
        for tok in set(_TOKEN_RE.findall(d.lower())):
            df[tok] += 1
    idf = {t: math.log((1 + n_docs) / (1 + c)) + 1.0 for t, c in df.items()}

    series: list[dict[str, Any]] = []
    for i, t in enumerate(peer_turns):
        max_sim = max((_tfidf_cosine(docs[i], docs[j], idf) for j in range(i)), default=0.0)
        series.append(
            {
                "index": i + 1,
                "iteration": int(t.get("iteration") or 0),
                "turn_index": int(t.get("turn_index") or 0),
                "agent_name": str(t.get("agent_name") or "Peer"),
                "label": f"R{int(t.get('iteration') or 0)}t{int(t.get('turn_index') or 0)}",
                "max_similarity": round(max_sim, 4),
            }
        )
    return series


def score_t4_endurance(
    turns: Sequence[dict[str, Any]],
    pinned_facts: Sequence[str],
    final_round_start: int | None = None,
) -> dict[str, Any]:
    """Compute pinned-fact survival and TF-IDF repetition index for long Peer runs."""
    peer_turns = [
        t for t in turns if t.get("role") == "peer" and t.get("phase") != "attribution_check"
    ]
    if not peer_turns:
        return {
            "pinned_fact_survival_pct": 0.0,
            "facts_found": {},
            "mean_max_repetition": 0.0,
            "peak_repetition": 0.0,
            "final_round_start": 0,
        }

    max_round = max(int(t.get("iteration") or 0) for t in peer_turns)
    cutoff = final_round_start if final_round_start is not None else max(1, max_round - 2)
    final_text = "\n".join(
        str(t.get("raw_output") or "")
        for t in peer_turns
        if int(t.get("iteration") or 0) >= cutoff
    ).lower()

    facts_found: dict[str, bool] = {}
    for fact in pinned_facts:
        normalized = fact.lower().replace(",", "")
        facts_found[fact] = (fact.lower() in final_text) or (
            normalized in final_text.replace(",", "")
        )
    survival_pct = (
        sum(1 for ok in facts_found.values() if ok) / len(facts_found) * 100.0
        if facts_found
        else 0.0
    )

    rep_series = compute_turn_repetition_series(peer_turns)
    max_sims = [item["max_similarity"] for item in rep_series[1:]]

    return {
        "pinned_fact_survival_pct": round(survival_pct, 1),
        "facts_found": facts_found,
        "mean_max_repetition": round(sum(max_sims) / len(max_sims), 4) if max_sims else 0.0,
        "peak_repetition": round(max(max_sims), 4) if max_sims else 0.0,
        "final_round_start": cutoff,
    }


def score_speaking_order_bias(turns: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Correlate ``round_order_index`` with visible output and reasoning tokens."""
    rr_turns = [
        t
        for t in turns
        if t.get("phase") == "round_robin" and t.get("round_order_index") is not None
    ]
    if not rr_turns:
        return {
            "count": 0,
            "corr_order_visible_tokens": None,
            "corr_order_reasoning_tokens": None,
            "by_order_avg_visible": {},
        }

    orders = [float(t["round_order_index"]) for t in rr_turns]
    vis = [
        float(max(0, int(t.get("completion_tokens") or 0) - int(t.get("reasoning_tokens") or 0)))
        for t in rr_turns
    ]
    reas = [float(int(t.get("reasoning_tokens") or 0)) for t in rr_turns]

    buckets: dict[str, list[float]] = {}
    for o, v in zip(orders, vis):
        buckets.setdefault(str(int(o)), []).append(v)

    return {
        "count": len(rr_turns),
        "corr_order_visible_tokens": _pearson(orders, vis),
        "corr_order_reasoning_tokens": _pearson(orders, reas),
        "by_order_avg_visible": {
            k: round(sum(vals) / len(vals), 1) for k, vals in sorted(buckets.items())
        },
    }


def _summarize_lang_turns(turns: Sequence[dict[str, Any]]) -> dict[str, float]:
    peer = [t for t in turns if t.get("role") == "peer" and t.get("phase") != "attribution_check"]
    if not peer:
        return {
            "calls": 0.0,
            "visible_output_tokens": 0.0,
            "reasoning_tokens": 0.0,
            "reasoning_pct": 0.0,
            "p50_latency_s": 0.0,
            "p95_latency_s": 0.0,
            "usd_per_1k_visible": 0.0,
        }
    vis = sum(max(0, int(t.get("completion_tokens") or 0) - int(t.get("reasoning_tokens") or 0)) for t in peer)
    comp = sum(int(t.get("completion_tokens") or 0) for t in peer)
    reas = sum(int(t.get("reasoning_tokens") or 0) for t in peer)
    cost = sum(float(t.get("cost_usd") or 0.0) for t in peer)
    lats = [float(t.get("latency_ms") or 0.0) / 1000.0 for t in peer]
    return {
        "calls": float(len(peer)),
        "visible_output_tokens": float(vis),
        "reasoning_tokens": float(reas),
        "reasoning_pct": round(reas / comp * 100.0, 1) if comp > 0 else 0.0,
        "p50_latency_s": round(_percentile(lats, 50), 3),
        "p95_latency_s": round(_percentile(lats, 95), 3),
        "usd_per_1k_visible": round(cost / vis * 1000.0, 6) if vis > 0 else 0.0,
    }


def score_language_parity(
    en_turns: Sequence[dict[str, Any]],
    fi_turns: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Compare EN (T1) vs FI (T5) output verbosity, reasoning share, latency, and cost."""
    en = _summarize_lang_turns(en_turns)
    fi = _summarize_lang_turns(fi_turns)
    return {
        "en": en,
        "fi": fi,
        "fi_to_en_visible_ratio": (
            round(fi["visible_output_tokens"] / en["visible_output_tokens"], 3)
            if en["visible_output_tokens"] > 0
            else None
        ),
        "fi_to_en_latency_p50_ratio": (
            round(fi["p50_latency_s"] / en["p50_latency_s"], 3)
            if en["p50_latency_s"] > 0
            else None
        ),
    }
