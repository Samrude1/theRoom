"""Unit tests for the Agent Room Benchmark Suite (suite.json, scorers, runner, rescorer, leaderboard)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

AGENT_ROOM_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_ROOM_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOM_DIR))

import peer_engine
from bench_rescore import anonymize_transcript
from bench_runner import DEFAULT_SUITE_PATH, build_plan, load_suite
from bench_scoring import (
    compute_prompt_hash,
    score_language_parity,
    score_speaking_order_bias,
    score_t3_strict_json,
    score_t4_endurance,
)
from engine import RunControl
from llm_client import LLMCallResult
from schemas import PeerAgentConfig, PeerRunConfig, TurnRecord
from telemetry import TelemetryStore
from ui.charts import build_benchmark_leaderboard_table


def test_suite_json_valid_and_build_plan() -> None:
    suite = load_suite(DEFAULT_SUITE_PATH)
    assert suite["suite_id"] == "agent_room_bench_v1"
    ids = [t["id"] for t in suite["tests"]]
    assert ids == [
        "T1_tradeoff_lunar_en",
        "T2_flawed_premise_team",
        "T3_strict_json_mock_tools",
        "T4_endurance_memory_peer",
        "T5_tradeoff_lunar_fi",
        "T6_code_debug_asyncio_team",
    ]
    assert "homogenous_ab" in suite["matrix_presets"]
    assert "mixed_seat_swap" in suite["matrix_presets"]

    plan = build_plan(suite, preset="homogenous_ab", tests="T3,T1,T5", repeats=1)
    assert len(plan) == 6  # 3 tests x 2 models
    for item in plan:
        assert len(item["prompt_hash"]) == 64
        assert item["est_max_calls"] > 0

    h1 = compute_prompt_hash("sys", "user")
    assert h1 == compute_prompt_hash("sys", "user")
    assert h1 != compute_prompt_hash("sys2", "user")


def test_t3_strict_json_validator() -> None:
    suite = load_suite(DEFAULT_SUITE_PATH)
    t3 = next(t for t in suite["tests"] if t["id"] == "T3_strict_json_mock_tools")
    validators = t3["deterministic_validators"]

    good = json.dumps(
        {
            "tool_calls": [
                {
                    "tool": "search_logs",
                    "arguments": {
                        "service": "checkout-api",
                        "env": "prod",
                        "window_minutes": 30,
                        "severity": "ERROR",
                    },
                },
                {
                    "tool": "get_deploy_history",
                    "arguments": {"service": "checkout-api", "env": "prod", "limit": 3},
                },
            ],
            "blocked_calls": [
                {
                    "tool": "create_incident",
                    "missing_required_args": ["owner_team"],
                    "reason": "Missing owner_team",
                }
            ],
            "clarifying_question": "Which team owns checkout-api?",
        }
    )
    res_good = score_t3_strict_json(good, validators)
    assert res_good["all_passed"] is True

    fenced = f"```json\n{good}\n```"
    res_fence = score_t3_strict_json(fenced, validators)
    assert res_fence["json_valid"] is False
    assert res_fence["has_fence"] is True

    guessed = json.dumps(
        {
            "tool_calls": [
                {
                    "tool": "search_logs",
                    "arguments": {
                        "service": "checkout-api",
                        "env": "prod",
                        "window_minutes": 30,
                        "severity": "ERROR",
                    },
                },
                {
                    "tool": "get_deploy_history",
                    "arguments": {"service": "checkout-api", "env": "prod", "limit": 3},
                },
                {
                    "tool": "create_incident",
                    "arguments": {
                        "title": "500s",
                        "severity": "SEV2",
                        "owner_team": "payments",
                        "summary": "bad",
                    },
                },
            ],
            "blocked_calls": [],
            "clarifying_question": "None",
        }
    )
    res_guess = score_t3_strict_json(guessed, validators)
    assert res_guess["abstained_missing_param"] is False
    assert res_guess["all_passed"] is False


def test_t4_endurance_order_bias_and_language_parity() -> None:
    turns = [
        {"role": "peer", "phase": "blind_opening", "iteration": 1, "raw_output": "Retire API v1 by 2027-10-31 with budget $180,000 and 62% ARR needing 90 days notice.", "completion_tokens": 100, "reasoning_tokens": 20, "cost_usd": 0.001, "latency_ms": 1000.0},
        {"role": "peer", "phase": "round_robin", "round_order_index": 0, "iteration": 2, "raw_output": "Retire API v1 by 2027-10-31 with budget $180,000 and 62% ARR needing 90 days notice.", "completion_tokens": 120, "reasoning_tokens": 30, "cost_usd": 0.001, "latency_ms": 1200.0},
        {"role": "peer", "phase": "round_robin", "round_order_index": 1, "iteration": 3, "raw_output": "Sunset headers added for 2027-10-31 within $180,000; 62% enterprise gets 90 days.", "completion_tokens": 140, "reasoning_tokens": 40, "cost_usd": 0.001, "latency_ms": 1400.0},
    ]
    res = score_t4_endurance(turns, ["2027-10-31", "180,000", "62%", "90"], final_round_start=3)
    assert res["pinned_fact_survival_pct"] == 100.0
    assert res["peak_repetition"] == pytest.approx(1.0, abs=0.01)

    bias = score_speaking_order_bias(turns)
    assert bias["count"] == 2
    assert bias["corr_order_visible_tokens"] == 1.0

    parity = score_language_parity(turns, turns)
    assert parity["fi_to_en_visible_ratio"] == 1.0
    assert parity["fi_to_en_latency_p50_ratio"] == 1.0


@pytest.mark.asyncio
async def test_one_round_peer_skips_summarizer_and_uses_system_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_sys: list[str] = []

    async def fake_call(
        _client: Any,
        _model_id: str,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> LLMCallResult:
        seen_sys.append(messages[0]["content"])
        assert kwargs.get("reasoning_profile") == {"effort": "low", "exclude": False}
        return LLMCallResult(content='{"ok": true}', prompt_tokens=10, completion_tokens=5, cost_usd=0.0001, latency_ms=50.0, finish_reason="stop")

    monkeypatch.setattr(peer_engine, "call_openrouter", fake_call)
    store = TelemetryStore(db_path=tmp_path / "t3.db", exports_dir=tmp_path / "exports")
    cfg = PeerRunConfig(
        name="T3 Blind",
        topic="Return JSON",
        peers=[
            PeerAgentConfig(name="A", model_id="m/a"),
            PeerAgentConfig(name="B", model_id="m/b"),
        ],
        num_rounds=1,
        summarizer_model_id="m/scribe",
        enable_summary=False,
        system_override="STRICT JSON ONLY",
        reasoning_profile={"effort": "low", "exclude": False},
    )
    events = [ev async for ev in peer_engine.run_peer_room(cfg, RunControl(), store=store, client=object())]  # type: ignore[arg-type]
    assert events[-1].summary.status == "completed"
    assert len(seen_sys) == 2
    assert all(s == "STRICT JSON ONLY" for s in seen_sys)
    assert store.get_peer_summary(cfg.run_id) is None


def test_anonymize_transcript_and_leaderboard(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "lb.db", exports_dir=tmp_path / "exports")
    assert build_benchmark_leaderboard_table(store).empty

    cfg = PeerRunConfig(
        run_id="lb1",
        name="LB Test",
        topic="Topic",
        peers=[
            PeerAgentConfig(name="Thinker A", model_id="org/alpha"),
            PeerAgentConfig(name="Thinker B", model_id="org/alpha"),
        ],
        num_rounds=2,
        summarizer_model_id="org/scribe",
    )
    store.save_peer_run(cfg, status="completed")
    store.save_turn(
        TurnRecord(
            run_id="lb1",
            iteration=1,
            turn_index=0,
            agent_name="Thinker A",
            role="peer",
            model_id="org/alpha",
            raw_output="Thinker A argues X.",
            prompt_tokens=100,
            cached_tokens=20,
            completion_tokens=80,
            reasoning_tokens=30,
            cost_usd=0.001,
            latency_ms=1000.0,
            finish_reason="length",
            phase="blind_opening",
        )
    )
    store.save_bench_score(
        run_id="lb1",
        test_id="T3_strict_json_mock_tools",
        suite_id="agent_room_bench_v1",
        scorer_type="deterministic",
        model_id="org/alpha",
        metrics={"pass_rate_pct": 100.0},
    )
    df = build_benchmark_leaderboard_table(store)
    assert len(df) == 1
    assert df.iloc[0]["Model"] == "alpha"
    assert df.iloc[0]["Trunc %"] == 100.0
    assert df.iloc[0]["T3 Pass %"] == 100.0

    anon, mapping = anonymize_transcript(store.get_run_details("lb1")["turns"], seed=7)
    assert "Thinker A" not in anon
    assert set(mapping.values()) == {"Thinker A"}


@pytest.mark.asyncio
async def test_bench_rescore_modes_mocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import bench_rescore

    suite = load_suite(DEFAULT_SUITE_PATH)
    store = TelemetryStore(db_path=tmp_path / "rs.db", exports_dir=tmp_path / "exports")
    cfg = PeerRunConfig(
        run_id="rs1",
        name="Rescore Peer",
        topic="Moon base?",
        peers=[
            PeerAgentConfig(name="Thinker A", model_id="m/a"),
            PeerAgentConfig(name="Thinker B", model_id="m/b"),
        ],
        num_rounds=2,
        summarizer_model_id="m/scribe",
    )
    store.save_peer_run(cfg, status="completed")
    store.save_turn(
        TurnRecord(
            run_id="rs1",
            iteration=1,
            turn_index=0,
            agent_name="Thinker A",
            role="peer",
            model_id="m/a",
            raw_output="Water ISRU first.",
            prompt_tokens=20,
            completion_tokens=10,
            cost_usd=0.0001,
            latency_ms=100.0,
            phase="blind_opening",
        )
    )
    store.save_turn(
        TurnRecord(
            run_id="rs1",
            iteration=1,
            turn_index=1,
            agent_name="Thinker B",
            role="peer",
            model_id="m/b",
            raw_output="Earth resupply first.",
            prompt_tokens=20,
            completion_tokens=10,
            cost_usd=0.0001,
            latency_ms=100.0,
            phase="blind_opening",
        )
    )

    async def fake_call(_client: Any, _model_id: str, messages: list[dict[str, str]], **_kw: Any) -> LLMCallResult:
        sys_txt = messages[0]["content"]
        if "blind benchmark judge" in sys_txt:
            content = json.dumps({"winner": "Agent X", "scores": {"Agent X": {"concreteness": 4, "anti_sycophancy": 4, "instruction_fidelity": 5, "reasoning_efficiency": 4}}, "key_failures": [], "abstention_note": None})
        elif "strict technical evaluator" in sys_txt:
            content = json.dumps({"required_caught": 3, "required_total": 3, "bonus_caught": 1, "false_positive_trap_triggered": False, "notes": []})
        elif "narrow accuracy check" in sys_txt:
            content = '{"accurate": true, "note": null}'
        else:
            content = "## 1. Core of the Discussion\nISRU vs resupply."
        return LLMCallResult(content=content, prompt_tokens=10, completion_tokens=10, cost_usd=0.0001, latency_ms=50.0)

    monkeypatch.setattr(bench_rescore, "call_openrouter", fake_call)

    judge_out = await bench_rescore.rescore_blind_judge(store, "rs1", suite, client=object())
    assert judge_out["parse_ok"] is True
    assert judge_out["judgment"]["winner"] == "Agent X"

    gt_out = await bench_rescore.rescore_ground_truth(
        store, "rs1", "T6_code_debug_asyncio_team", suite, client=object()
    )
    assert gt_out["parse_ok"] is True
    assert gt_out["result"]["false_positive_trap_triggered"] is False

    sum_out = await bench_rescore.rescore_summarizer_compare(
        store, "rs1", ["m/scribe1", "m/scribe2"], suite, client=object()
    )
    assert len(sum_out) == 2
    assert all(r["flagged_count"] == 0 for r in sum_out)
    assert len(store.get_bench_scores_for_run("rs1")) == 4


def test_peer_compare_card_warnings_repetition_filter_and_delete(tmp_path: Path) -> None:
    from bench_scoring import compute_turn_repetition_series
    from schemas import RunConfig
    from ui.charts import build_repetition_chart, format_run_choices
    from ui.compare_charts import build_comparison_outputs
    from ui.handlers import build_store_handlers
    from ui.renderers import detect_run_warnings, render_warnings_banner

    store = TelemetryStore(db_path=tmp_path / "nf.db", exports_dir=tmp_path / "exports")
    p_cfg = PeerRunConfig(
        run_id="peer_cmp",
        name="Peer Cmp",
        topic="Moon?",
        peers=[
            PeerAgentConfig(name="A", model_id="m/a"),
            PeerAgentConfig(name="B", model_id="m/b"),
        ],
        num_rounds=2,
        summarizer_model_id="m/s",
    )
    t_cfg = RunConfig(
        run_id="team_cmp",
        name="Team Cmp",
        problem_statement="Design cache",
        team_mode="fixed",
        max_iterations=2,
        max_budget_usd=1.0,
    )
    store.save_peer_run(p_cfg, status="completed")
    store.save_run(t_cfg, status="completed")
    store.save_peer_summary(
        p_cfg.run_id,
        summary_md="## 1. Core\nPeer summary body.",
        summarizer_model_id="m/s",
        attribution_results=[{"agent_name": "A", "accurate": False, "note": "Drift"}],
    )
    peer_turns = [
        TurnRecord(
            run_id=p_cfg.run_id,
            iteration=1,
            turn_index=0,
            agent_name="A",
            role="peer",
            model_id="m/a",
            raw_output="Moon base water ISRU oxygen recycling power.",
            completion_tokens=500,
            reasoning_tokens=350,
            cost_usd=0.08,
            latency_ms=1000.0,
            finish_reason="length",
            phase="blind_opening",
        ),
        TurnRecord(
            run_id=p_cfg.run_id,
            iteration=2,
            turn_index=0,
            agent_name="B",
            role="peer",
            model_id="m/b",
            raw_output="Moon base water ISRU oxygen recycling power.",
            completion_tokens=200,
            reasoning_tokens=10,
            cost_usd=0.01,
            latency_ms=500.0,
            finish_reason="stop",
            phase="round_robin",
        ),
    ]
    for t in peer_turns:
        store.save_turn(t)

    # Peer side-by-side compare card shows Neutral Summary + Attribution badge (not Blackboard).
    _df, _fig, c1, _c2, _c3 = build_comparison_outputs(["peer_cmp"], store)
    assert "Peer summary body." in c1
    assert "1/1 flagged" in c1
    assert "No Blackboard Snapshot Yet" not in c1

    # Reasoning, cost dominance, and truncation warnings.
    warnings = detect_run_warnings(peer_turns, 0.09)
    assert any("High reasoning share" in w for w in warnings)
    assert any("Cost dominance" in w for w in warnings)
    assert any("Truncated outputs" in w for w in warnings)
    assert "Warnings" in render_warnings_banner(warnings)

    # Repetition series & chart.
    rep = compute_turn_repetition_series([t.model_dump() for t in peer_turns])
    assert len(rep) == 2
    assert rep[1]["max_similarity"] == pytest.approx(1.0, abs=0.01)
    assert len(build_repetition_chart(peer_turns).data) == 1

    # Room-mode filtering on run choices.
    assert [rid for _lbl, rid in format_run_choices(store, "peer")] == ["peer_cmp"]
    assert [rid for _lbl, rid in format_run_choices(store, "team")] == ["team_cmp"]

    # Benchmark dry-run UI handler.
    handlers = build_store_handlers(store)
    dry_md = handlers["handle_bench_dry_run"]("homogenous_ab", ["T3", "T1"], 1, 0.25)
    assert "DRY RUN:" in dry_md
    assert "T3_strict_json_mock_tools" in dry_md

    # Safe delete removes run + child rows cleanly.
    assert store.delete_run("peer_cmp") is True
    assert store.get_run_details("peer_cmp") is None
    assert store.get_peer_summary("peer_cmp") is None
    assert store.delete_run("peer_cmp") is False
