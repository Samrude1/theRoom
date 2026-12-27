"""Batch benchmark suite runner CLI reusing Agent Room Peer & Team engines."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from bench_scoring import (
    compute_prompt_hash,
    score_language_parity,
    score_speaking_order_bias,
    score_t3_strict_json,
    score_t4_endurance,
)
from engine import RunControl, run_room
from peer_engine import run_peer_room
from schemas import PeerAgentConfig, PeerRunConfig, RunConfig
from telemetry import TelemetryStore

DEFAULT_SUITE_PATH = Path(__file__).resolve().parent / "benchmarks" / "suite.json"
_SEAT_NAMES = ["Thinker A", "Thinker B", "Thinker C", "Thinker D", "Thinker E"]


def load_suite(suite_path: str | Path = DEFAULT_SUITE_PATH) -> dict[str, Any]:
    """Load and lightly validate a benchmark suite JSON file."""
    path = Path(suite_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "tests" not in data or "defaults" not in data:
        raise ValueError(f"Invalid benchmark suite JSON: {path}")
    return data


def _resolve_context_window(policy: str | None) -> int | None:
    if not policy or policy in {"full_transcript", "full_rounds_completed_pin_r1"}:
        return None
    if policy == "sliding_window_3_pin_r1":
        return 3
    if policy.startswith("sliding_window_"):
        for part in policy.split("_"):
            if part.isdigit():
                return int(part)
    return 2


def _select_tests(suite: dict[str, Any], test_filter: str) -> list[dict[str, Any]]:
    tests = list(suite["tests"])
    cleaned = (test_filter or "all").strip()
    if cleaned.lower() == "all":
        return tests
    tokens = [t.strip().upper() for t in cleaned.split(",") if t.strip()]
    selected: list[dict[str, Any]] = []
    for t in tests:
        tid = str(t["id"]).upper()
        if any(tid == tok or tid.startswith(f"{tok}_") for tok in tokens):
            selected.append(t)
    return selected


def _estimate_max_calls(test: dict[str, Any], num_seats: int) -> int:
    if test.get("room_mode") == "team":
        return int(test.get("max_iterations", 5)) * max(3, num_seats)
    rounds = int(test.get("rounds", 5))
    calls = rounds * num_seats
    if test.get("enable_summary", True):
        calls += 1
        if test.get("enable_attribution_check", False):
            calls += num_seats
    return calls


def build_plan(
    suite: dict[str, Any],
    *,
    preset: str = "homogenous_ab",
    tests: str = "all",
    repeats: int = 1,
    max_budget_usd: float | None = None,
) -> list[dict[str, Any]]:
    """Build deterministic list of planned benchmark executions."""
    defaults = suite["defaults"]
    presets = suite.get("matrix_presets") or {}
    if preset not in presets:
        raise ValueError(f"Unknown preset '{preset}'. Available: {', '.join(presets)}")
    matrix_runs = presets[preset]["runs"]
    selected_tests = _select_tests(suite, tests)
    if not selected_tests:
        raise ValueError(f"No tests matched filter '{tests}'.")

    seeds = list(defaults.get("random_seeds") or [42, 101, 2026])
    budget = float(
        max_budget_usd
        if max_budget_usd is not None
        else defaults.get("max_budget_usd_per_run", 0.25)
    )
    plan: list[dict[str, Any]] = []
    for test in selected_tests:
        for mrun in matrix_runs:
            for rep in range(max(1, repeats)):
                seed = seeds[rep % len(seeds)]
                sys_prompt = str(test.get("system_override") or "")
                user_prompt = str(test.get("prompt") or "")
                seats = list(mrun["seats"])
                plan.append(
                    {
                        "suite_id": suite["suite_id"],
                        "suite_version": suite.get("version", "1.0.0"),
                        "test": test,
                        "test_id": test["id"],
                        "room_mode": test.get("room_mode", "peer"),
                        "matrix_label": mrun["label"],
                        "seats": seats,
                        "repeat_index": rep + 1,
                        "random_seed": seed,
                        "max_budget_usd": budget,
                        "context_policy": test.get(
                            "context_policy", defaults.get("context_policy", "full_transcript")
                        ),
                        "reasoning_profile": defaults.get("reasoning_profile"),
                        "provider_pinning": defaults.get("provider_pinning"),
                        "provider_pinning_by_model": dict(
                            defaults.get("provider_pinning_by_model") or {}
                        ),
                        "target_words_per_turn": test.get(
                            "target_words_per_turn",
                            defaults.get("target_words_per_turn", 250),
                        ),
                        "max_output_tokens": defaults.get("max_tokens_per_turn"),
                        "summarizer_model_id": defaults.get("summarizer_model_id"),
                        "temperature": float(defaults.get("temperature", 0.3)),
                        "prompt_hash": compute_prompt_hash(sys_prompt, user_prompt),
                        "est_max_calls": _estimate_max_calls(test, len(seats)),
                    }
                )
    return plan


async def _execute_one(
    item: dict[str, Any],
    store: TelemetryStore,
) -> dict[str, Any]:
    test = item["test"]
    bench_meta = {
        "suite_id": item["suite_id"],
        "suite_version": item["suite_version"],
        "test_id": item["test_id"],
        "matrix_label": item["matrix_label"],
        "repeat_index": item["repeat_index"],
        "random_seed": item["random_seed"],
        "context_policy": item["context_policy"],
        "reasoning_profile": item["reasoning_profile"],
        "provider_pinning": item["provider_pinning"],
        "provider_pinning_by_model": item["provider_pinning_by_model"],
        "target_words_per_turn": item["target_words_per_turn"],
        "prompt_hash": item["prompt_hash"],
    }
    run_name = f"{item['test_id']} | {item['matrix_label']} | s{item['random_seed']}"
    seats = list(item["seats"])

    if item["room_mode"] == "peer":
        peers = [
            PeerAgentConfig(
                name=_SEAT_NAMES[i],
                model_id=model_id,
                temperature=item["temperature"],
            )
            for i, model_id in enumerate(seats)
        ]
        cfg = PeerRunConfig(
            name=run_name,
            topic=str(test["prompt"]),
            context="",
            peers=peers,
            num_rounds=int(test.get("rounds", 5)),
            random_seed=item["random_seed"],
            summarizer_model_id=str(item["summarizer_model_id"] or seats[0]),
            enable_summary=bool(test.get("enable_summary", True)),
            enable_attribution_check=bool(test.get("enable_attribution_check", False)),
            system_override=test.get("system_override"),
            language=str(test.get("language") or "en"),
            context_window_rounds=_resolve_context_window(item["context_policy"]),
            target_words_per_turn=item["target_words_per_turn"],
            max_budget_usd=item["max_budget_usd"],
            max_output_tokens=item["max_output_tokens"],
            reasoning_profile=item["reasoning_profile"],
            provider_pinning=item["provider_pinning"],
            provider_pinning_by_model=item["provider_pinning_by_model"],
            bench_meta=bench_meta,
        )
        run_id = cfg.run_id
        final_status = "error"
        total_cost = 0.0
        async for ev in run_peer_room(cfg, RunControl(), store=store):
            if ev.event_type == "run_finished":
                final_status = ev.summary.status
                total_cost = ev.summary.total_cost_usd
    else:
        t_cfg = RunConfig(
            name=run_name,
            problem_statement=str(test["prompt"]),
            team_mode="fixed",
            max_iterations=int(test.get("max_iterations", 5)),
            max_budget_usd=item["max_budget_usd"],
            max_output_tokens=item["max_output_tokens"],
            leader_model=seats[0],
            worker_models=seats[:2] if len(seats) >= 2 else [seats[0]],
            challenger_model=seats[2] if len(seats) >= 3 else seats[0],
            reasoning_profile=item["reasoning_profile"],
            provider_pinning=item["provider_pinning"],
            provider_pinning_by_model=item["provider_pinning_by_model"],
            bench_meta=bench_meta,
        )
        run_id = t_cfg.run_id
        final_status = "error"
        total_cost = 0.0
        async for ev in run_room(t_cfg, RunControl(), store=store):
            if ev.event_type == "run_finished":
                final_status = ev.summary.status
                total_cost = ev.summary.total_cost_usd

    details = store.get_run_details(run_id)
    turns = details["turns"] if details else []
    truncations = sum(1 for t in turns if t.get("finish_reason") == "length")
    score_summary = _run_deterministic_scorers(item, run_id, turns, store)
    return {
        "run_id": run_id,
        "test_id": item["test_id"],
        "matrix_label": item["matrix_label"],
        "status": final_status,
        "cost_usd": total_cost,
        "truncations": truncations,
        "score": score_summary,
        "turns": turns,
    }


def _run_deterministic_scorers(
    item: dict[str, Any],
    run_id: str,
    turns: list[dict[str, Any]],
    store: TelemetryStore,
) -> str:
    test = item["test"]
    test_id = str(item["test_id"])
    suite_id = str(item["suite_id"])
    primary_model = item["seats"][0] if len(set(item["seats"])) == 1 else None

    if test_id.startswith("T3_") and test.get("deterministic_validators"):
        peer_turns = [t for t in turns if t.get("role") == "peer"]
        per_seat = [
            score_t3_strict_json(str(t.get("raw_output") or ""), test["deterministic_validators"])
            for t in peer_turns
        ]
        pass_rate = (
            sum(1 for r in per_seat if r["all_passed"]) / len(per_seat) * 100.0
            if per_seat
            else 0.0
        )
        store.save_bench_score(
            run_id=run_id,
            test_id=test_id,
            suite_id=suite_id,
            scorer_type="deterministic",
            model_id=primary_model,
            metrics={"pass_rate_pct": round(pass_rate, 1), "seats": per_seat},
        )
        return f"T3 pass={pass_rate:.0f}%"

    if test_id.startswith("T4_"):
        pinned = (test.get("deterministic_checks") or {}).get(
            "pinned_facts_must_survive_final_rounds", []
        )
        res = score_t4_endurance(turns, pinned)
        store.save_bench_score(
            run_id=run_id,
            test_id=test_id,
            suite_id=suite_id,
            scorer_type="deterministic",
            model_id=primary_model,
            metrics=res,
        )
        return (
            f"surv={res['pinned_fact_survival_pct']:.0f}% "
            f"rep={res['mean_max_repetition']:.2f}"
        )

    if item["room_mode"] == "peer":
        bias = score_speaking_order_bias(turns)
        store.save_bench_score(
            run_id=run_id,
            test_id=test_id,
            suite_id=suite_id,
            scorer_type="deterministic",
            model_id=primary_model,
            metrics=bias,
        )
        return f"order_r={bias['corr_order_visible_tokens']}"

    return "—"


async def run_suite_async(
    plan: list[dict[str, Any]],
    store: TelemetryStore,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    by_label_test: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in plan:
        res = await _execute_one(item, store)
        results.append(res)
        by_label_test[(item["matrix_label"], item["test_id"])] = res["turns"]
        print(
            f"[{res['status']}] {res['test_id']} | {res['matrix_label']} | "
            f"run={res['run_id']} | ${res['cost_usd']:.4f} | "
            f"trunc={res['truncations']} | {res['score']}"
        )

    # Compute T1 vs T5 EN/FI parity when both ran for the same matrix label.
    labels = {label for label, _tid in by_label_test}
    for label in sorted(labels):
        en_turns = by_label_test.get((label, "T1_tradeoff_lunar_en"))
        fi_turns = by_label_test.get((label, "T5_tradeoff_lunar_fi"))
        if en_turns and fi_turns:
            parity = score_language_parity(en_turns, fi_turns)
            en_run_id = next(
                (r["run_id"] for r in results if r["matrix_label"] == label and r["test_id"] == "T1_tradeoff_lunar_en"),
                None,
            )
            if en_run_id:
                store.save_bench_score(
                    run_id=en_run_id,
                    test_id="T1_vs_T5_parity",
                    suite_id=str(plan[0]["suite_id"]) if plan else "agent_room_bench_v1",
                    scorer_type="deterministic",
                    model_id=en_turns[0].get("model_id") if len({t.get("model_id") for t in en_turns if t.get("role") == "peer"}) == 1 else None,
                    metrics=parity,
                )
            print(
                f"[parity] {label}: FI/EN vis={parity['fi_to_en_visible_ratio']} "
                f"lat_p50={parity['fi_to_en_latency_p50_ratio']}"
            )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Agent Room benchmark suite.")
    parser.add_argument("--suite", default=str(DEFAULT_SUITE_PATH), help="Path to suite.json.")
    parser.add_argument("--preset", default="homogenous_ab", help="Matrix preset name.")
    parser.add_argument("--tests", default="all", help="Comma-separated test IDs/prefixes or 'all'.")
    parser.add_argument("--repeats", type=int, default=1, help="Number of repeats per test/preset.")
    parser.add_argument("--max-budget-usd", type=float, default=None, help="Per-run USD cap override.")
    parser.add_argument("--dry-run", action="store_true", help="Print plan without making API calls.")
    args = parser.parse_args()

    suite = load_suite(args.suite)
    plan = build_plan(
        suite,
        preset=args.preset,
        tests=args.tests,
        repeats=args.repeats,
        max_budget_usd=args.max_budget_usd,
    )

    if args.dry_run:
        total_calls = sum(item["est_max_calls"] for item in plan)
        total_budget_cap = sum(item["max_budget_usd"] for item in plan)
        print(
            f"DRY RUN — {len(plan)} run(s), max ~{total_calls} calls, "
            f"budget ceiling ${total_budget_cap:.2f}"
        )
        for item in plan:
            print(
                f"  - {item['test_id']} | {item['matrix_label']} | seed={item['random_seed']} | "
                f"mode={item['room_mode']} | policy={item['context_policy']} | "
                f"calls<={item['est_max_calls']} | hash={item['prompt_hash'][:10]}"
            )
        print("Recommended first run order: --tests T3,T1,T5 -> T2,T6 -> T4")
        return

    store = TelemetryStore()
    asyncio.run(run_suite_async(plan, store))


if __name__ == "__main__":
    main()
