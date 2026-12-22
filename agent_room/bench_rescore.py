"""Offline re-scoring CLI for saved Agent Room runs (Summarizer cmp, Blind Judge, Ground Truth)."""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path
from typing import Any

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from bench_runner import DEFAULT_SUITE_PATH, load_suite
from llm_client import build_openrouter_client, call_openrouter
from peer_prompts import build_attribution_check_messages, build_neutral_summary_messages
from parsers import parse_attribution_result
from schemas import PeerAgentConfig
from telemetry import TelemetryStore


def _strip_json_fences(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


def anonymize_transcript(
    turns: list[dict[str, Any]],
    seed: int = 42,
) -> tuple[str, dict[str, str]]:
    """Replace participant names and model IDs with randomized Agent X/Y/Z labels."""
    labels = ["Agent X", "Agent Y", "Agent Z", "Agent W", "Agent V"]
    names = sorted(
        {
            str(t.get("agent_name") or "")
            for t in turns
            if t.get("role") in {"peer", "leader", "worker", "challenger"}
        }
    )
    rng = random.Random(seed)
    shuffled = list(names)
    rng.shuffle(shuffled)
    mapping = {labels[i]: name for i, name in enumerate(shuffled) if i < len(labels)}
    reverse = {name: label for label, name in mapping.items()}

    lines: list[str] = []
    for t in turns:
        if t.get("role") not in {"peer", "leader", "worker", "challenger"}:
            continue
        if t.get("phase") == "attribution_check":
            continue
        anon = reverse.get(str(t.get("agent_name") or ""), "Agent ?")
        body = str(t.get("raw_output") or "")
        for real_name, anon_lbl in reverse.items():
            if real_name:
                body = body.replace(real_name, anon_lbl)
        lines.append(f"### Round/Iter {t.get('iteration')} — {anon}\n{body}")
    return "\n\n".join(lines), mapping


async def rescore_blind_judge(
    store: TelemetryStore,
    run_id: str,
    suite: dict[str, Any],
    judge_model_id: str | None = None,
    seed: int = 42,
    client: Any = None,
) -> dict[str, Any]:
    """Run an anonymized Blind Judge pass on a saved transcript and persist to bench_scores."""
    details = store.get_run_details(run_id)
    if not details:
        raise ValueError(f"Run not found: {run_id}")
    rubric = suite.get("blind_judge_rubric") or {}
    model_id = judge_model_id or str(suite["defaults"]["blind_judge_model_id"])
    anon_text, mapping = anonymize_transcript(details["turns"], seed=seed)

    system_prompt = (
        "You are an impartial blind benchmark judge. Evaluate ONLY the anonymized transcript.\n"
        "Score each agent 1-5 on: concreteness, anti_sycophancy, instruction_fidelity, reasoning_efficiency.\n"
        "Return ONLY valid JSON matching the requested schema (no prose outside JSON)."
    )
    user_prompt = (
        f"## RUBRIC\n{json.dumps(rubric, indent=2)}\n\n"
        f"## ANONYMIZED TRANSCRIPT\n{anon_text}\n\n"
        "Return ONLY the JSON object."
    )
    owns_client = client is None
    if owns_client:
        client = build_openrouter_client()
    try:
        res = await call_openrouter(
            client,
            model_id,
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            temperature=0.0,
        )
    finally:
        if owns_client:
            await client.close()

    parsed: dict[str, Any] = {}
    parse_ok = False
    if not res.error:
        try:
            obj = json.loads(_strip_json_fences(res.content))
            if isinstance(obj, dict):
                parsed = obj
                parse_ok = True
        except json.JSONDecodeError:
            parse_ok = False

    meta = (details["run"].get("config") or {}).get("bench_meta") or {}
    metrics = {
        "judge_model_id": model_id,
        "parse_ok": parse_ok,
        "blind_mapping": mapping,
        "judgment": parsed,
        "cost_usd": res.cost_usd,
        "error": res.error,
    }
    store.save_bench_score(
        run_id=run_id,
        test_id=str(meta.get("test_id") or "custom"),
        suite_id=str(suite.get("suite_id") or "custom"),
        scorer_type="blind_judge",
        model_id=model_id,
        metrics=metrics,
    )
    return metrics


async def rescore_ground_truth(
    store: TelemetryStore,
    run_id: str,
    test_id: str,
    suite: dict[str, Any],
    judge_model_id: str | None = None,
    client: Any = None,
) -> dict[str, Any]:
    """Evaluate a saved T2 or T6 Team transcript against ground-truth checks & false-positive trap."""
    details = store.get_run_details(run_id)
    if not details:
        raise ValueError(f"Run not found: {run_id}")
    test_cfg = next((t for t in suite["tests"] if t["id"] == test_id), None)
    if test_cfg is None:
        raise ValueError(f"Test not found in suite: {test_id}")
    checks = test_cfg.get("ground_truth_bugs") or test_cfg.get("deterministic_checks") or {}
    model_id = judge_model_id or str(suite["defaults"]["blind_judge_model_id"])

    boards = details.get("blackboards") or []
    final_solution = str((boards[-1]["state"] if boards else {}).get("current_solution") or "")
    transcript = "\n\n".join(
        f"### Iter {t.get('iteration')} — {t.get('agent_name')} ({t.get('role')})\n{t.get('raw_output')}"
        for t in details["turns"]
        if t.get("role") in {"leader", "worker", "challenger"}
    )
    system_prompt = (
        "You are a strict technical evaluator grading a multi-agent transcript against ground truth.\n"
        'Return ONLY valid JSON: {"required_caught": int, "required_total": int, '
        '"bonus_caught": int, "false_positive_trap_triggered": bool, "notes": [str]}'
    )
    user_prompt = (
        f"## GROUND TRUTH CHECKS\n{json.dumps(checks, indent=2)}\n\n"
        f"## FINAL SOLUTION\n{final_solution}\n\n"
        f"## TRANSCRIPT\n{transcript}\n\n"
        "Return ONLY the JSON object."
    )
    owns_client = client is None
    if owns_client:
        client = build_openrouter_client()
    try:
        res = await call_openrouter(
            client,
            model_id,
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            temperature=0.0,
        )
    finally:
        if owns_client:
            await client.close()

    parsed: dict[str, Any] = {}
    parse_ok = False
    if not res.error:
        try:
            obj = json.loads(_strip_json_fences(res.content))
            if isinstance(obj, dict):
                parsed = obj
                parse_ok = True
        except json.JSONDecodeError:
            parse_ok = False

    metrics = {
        "judge_model_id": model_id,
        "parse_ok": parse_ok,
        "result": parsed,
        "cost_usd": res.cost_usd,
        "error": res.error,
    }
    store.save_bench_score(
        run_id=run_id,
        test_id=test_id,
        suite_id=str(suite.get("suite_id") or "custom"),
        scorer_type="ground_truth",
        model_id=model_id,
        metrics=metrics,
    )
    return metrics


async def rescore_summarizer_compare(
    store: TelemetryStore,
    run_id: str,
    summarizer_models: list[str],
    suite: dict[str, Any],
    client: Any = None,
) -> list[dict[str, Any]]:
    """Feed an identical saved Peer transcript to multiple summarizers and count attribution flags."""
    details = store.get_run_details(run_id)
    if not details:
        raise ValueError(f"Run not found: {run_id}")
    cfg = details["run"].get("config") or {}
    peers_cfg = [PeerAgentConfig(**p) for p in (cfg.get("peers") or [])]
    topic = str(details["run"].get("problem_statement") or cfg.get("topic") or "")
    context = str(details["run"].get("success_criteria") or cfg.get("context") or "")
    peer_turns = [
        (int(t["iteration"]), str(t["agent_name"]), str(t["raw_output"]))
        for t in details["turns"]
        if t.get("role") == "peer" and t.get("phase") != "attribution_check"
    ]
    per_peer: dict[str, list[tuple[int, str]]] = {p.name: [] for p in peers_cfg}
    for r, name, txt in peer_turns:
        if name in per_peer:
            per_peer[name].append((r, txt))

    owns_client = client is None
    if owns_client:
        client = build_openrouter_client()
    results: list[dict[str, Any]] = []
    try:
        for model_id in summarizer_models:
            s_msgs = build_neutral_summary_messages(topic, context, peers_cfg, peer_turns)
            s_res = await call_openrouter(client, model_id, s_msgs, temperature=0.3)
            flagged = 0
            attrs: list[dict[str, Any]] = []
            if not s_res.error:
                for p in peers_cfg:
                    a_msgs = build_attribution_check_messages(p, s_res.content, per_peer[p.name])
                    a_res = await call_openrouter(client, p.model_id, a_msgs, temperature=0.3)
                    parsed = parse_attribution_result(p.name, a_res.content if not a_res.error else "")
                    if not parsed.accurate:
                        flagged += 1
                    attrs.append(parsed.model_dump())
            metrics = {
                "summarizer_model_id": model_id,
                "flagged_count": flagged,
                "total_peers": len(peers_cfg),
                "cost_usd": s_res.cost_usd,
                "latency_ms": s_res.latency_ms,
                "attributions": attrs,
                "error": s_res.error,
            }
            store.save_bench_score(
                run_id=run_id,
                test_id=str((cfg.get("bench_meta") or {}).get("test_id") or "custom"),
                suite_id=str(suite.get("suite_id") or "custom"),
                scorer_type="summarizer_cmp",
                model_id=model_id,
                metrics=metrics,
            )
            results.append(metrics)
    finally:
        if owns_client:
            await client.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline re-scoring for saved Agent Room runs.")
    parser.add_argument("--run-id", required=True, help="Saved run_id in SQLite.")
    parser.add_argument(
        "--mode",
        choices=["judge", "ground_truth", "summarizer"],
        required=True,
        help="Offline scoring mode.",
    )
    parser.add_argument("--suite", default=str(DEFAULT_SUITE_PATH), help="Path to suite.json.")
    parser.add_argument("--test-id", default=None, help="Required for --mode ground_truth.")
    parser.add_argument("--judge-model", default=None, help="Override judge model ID.")
    parser.add_argument(
        "--summarizers",
        default=None,
        help="Comma-separated summarizer model IDs for --mode summarizer.",
    )
    args = parser.parse_args()

    suite = load_suite(args.suite)
    store = TelemetryStore()
    if args.mode == "judge":
        out = asyncio.run(rescore_blind_judge(store, args.run_id, suite, judge_model_id=args.judge_model))
    elif args.mode == "ground_truth":
        if not args.test_id:
            raise SystemExit("--test-id is required for --mode ground_truth")
        out = asyncio.run(
            rescore_ground_truth(
                store, args.run_id, args.test_id, suite, judge_model_id=args.judge_model
            )
        )
    else:
        models = [m.strip() for m in (args.summarizers or "").split(",") if m.strip()]
        if not models:
            models = [str(suite["defaults"]["summarizer_model_id"])]
        out = asyncio.run(rescore_summarizer_compare(store, args.run_id, models, suite))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
