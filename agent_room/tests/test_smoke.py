"""Smoke tests for Agent Room (SQLite telemetry, exports, engine, and Gradio UI)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import app as agent_room_app
from engine import RunControl, run_room
from schemas import BlackboardState, RunConfig, TurnRecord
from telemetry import TelemetryStore


class _FakeCompletions:
    """Deterministic async mock of OpenAI chat.completions for two different models."""

    def __init__(self, dynamic_mode: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.dynamic_mode = dynamic_mode

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        model_id = kwargs.get("model", "mock/model")
        messages = kwargs.get("messages", [])
        sys_prompt = messages[0]["content"] if messages else ""
        user_prompt = messages[-1]["content"] if messages else ""

        reasoning_text: str | None = None
        if "assembling a specialist team" in user_prompt:
            content = json.dumps(
                {
                    "workers": [
                        {
                            "name": "API Designer",
                            "specialty": "Distributed Rate Limiting",
                            "perspective": "Low-latency edge enforcement",
                            "system_prompt": "You design distributed API limiters in natural English.",
                        },
                        {
                            "name": "SRE Lead",
                            "specialty": "Resilience & Fallbacks",
                            "perspective": "Graceful degradation under Redis outage",
                            "system_prompt": "You ensure fault tolerance and clear SLOs in natural English.",
                        },
                    ]
                }
            )
            reasoning_text = "Selected complementary API Designer and SRE Lead roles."
        elif "system-locked Challenger" in sys_prompt:
            iteration_2 = "Iteration 2/" in user_prompt
            content = json.dumps(
                {
                    "critique": (
                        "All critical edge cases are addressed with fallback bounds."
                        if iteration_2
                        else "Missing Redis outage fallback and clock-skew handling."
                    ),
                    "severity": 1 if iteration_2 else 4,
                    "verdict": "APPROVE" if iteration_2 else "REVISE",
                }
            )
            reasoning_text = "Checked failure modes and goal alignment."
        elif "Synthesize **Iteration" in user_prompt:
            iteration_num = 2 if "Iteration 2/" in user_prompt else 1
            content = json.dumps(
                {
                    "summary": f"Iteration {iteration_num} incorporated team and Challenger feedback.",
                    "blackboard": {
                        "iteration": iteration_num,
                        "current_solution": f"Token-bucket limiter v{iteration_num} with local fallback.",
                        "open_issues": [] if iteration_num == 2 else ["Redis outage fallback"],
                        "resolved_decisions": ["Use sliding-window / token bucket hybrid"],
                        "key_assumptions": ["Per-tenant burst limit fits in L1 cache"],
                    },
                }
            )
        elif "You are opening **Iteration" in user_prompt:
            content = "Focus on concrete rate-limiting algorithm, distributed state, and fallback behavior."
        else:
            content = f"From {model_id}: proposing token bucket with local burst cache and atomic sync."
            reasoning_text = f"Weighed latency vs consistency for {model_id}."

        usage = SimpleNamespace(
            prompt_tokens=180,
            completion_tokens=90,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=30),
            prompt_tokens_details=SimpleNamespace(cached_tokens=40),
            cost=0.0012,
        )
        message = SimpleNamespace(
            content=content,
            reasoning_content=reasoning_text,
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=usage,
        )


class _FakeAsyncOpenAI:
    def __init__(self, dynamic_mode: bool = False) -> None:
        self.chat = SimpleNamespace(completions=_FakeCompletions(dynamic_mode=dynamic_mode))


def test_telemetry_store_crud_and_exports(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "test.db", exports_dir=tmp_path / "exports")
    cfg = RunConfig(
        run_id="run001",
        name="Unit Test Run",
        problem_statement="Test problem",
        success_criteria="Measurable criteria",
        team_mode="fixed",
        max_iterations=2,
        max_budget_usd=1.0,
    )
    store.save_run(cfg)
    turn = TurnRecord(
        run_id=cfg.run_id,
        iteration=1,
        turn_index=0,
        agent_name="Challenger",
        role="challenger",
        model_id="deepseek/deepseek-chat",
        raw_output="Found a critical flaw.",
        reasoning_content="Checked edge cases.",
        prompt_tokens=100,
        completion_tokens=50,
        reasoning_tokens=20,
        cached_tokens=10,
        cost_usd=0.0025,
        latency_ms=420.0,
        tokens_per_sec=119.0,
        challenger_severity=4,
        challenger_verdict="REVISE",
    )
    store.save_turn(turn, input_messages=[{"role": "user", "content": "Evaluate"}])
    store.save_blackboard(
        cfg.run_id,
        BlackboardState(
            iteration=1,
            current_solution="Draft v1",
            open_issues=["Edge case A"],
            resolved_decisions=["Choice B"],
            key_assumptions=["Assumption C"],
        ),
    )
    store.update_run_stats(
        cfg.run_id,
        status="completed",
        total_cost_usd=0.0025,
        total_tokens=150,
        completed_iterations=1,
        final_verdict="REVISE",
    )

    runs = store.list_runs()
    assert len(runs) == 1
    assert runs[0]["run_id"] == "run001"
    assert runs[0]["status"] == "completed"

    details = store.get_run_details("run001")
    assert details is not None
    assert len(details["turns"]) == 1
    assert len(details["blackboards"]) == 1
    assert details["blackboards"][0]["state"]["current_solution"] == "Draft v1"

    jsonl_path = Path(store.export_run_jsonl("run001"))
    assert jsonl_path.exists()
    records = [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert {r["record_type"] for r in records} == {"run", "turn", "blackboard_snapshot"}

    csv_path = Path(store.export_run_csv("run001", include_text=False))
    assert csv_path.exists()
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert "raw_output" not in rows[0]
    assert rows[0]["challenger_verdict"] == "REVISE"

    csv_with_text_path = Path(store.export_run_csv("run001", include_text=True))
    with csv_with_text_path.open("r", encoding="utf-8") as fh:
        rows_text = list(csv.DictReader(fh))
    assert rows_text[0]["raw_output"] == "Found a critical flaw."


@pytest.mark.asyncio
async def test_run_room_fixed_and_dynamic_two_iterations(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "runs.db", exports_dir=tmp_path / "exports")

    # 1) Fixed mode with 2 different models and HITL message
    fixed_cfg = RunConfig(
        run_id="fixed2",
        name="Fixed 2-Iter Smoke",
        problem_statement="Design a distributed rate limiter.",
        team_mode="fixed",
        max_iterations=2,
        max_budget_usd=1.0,
        leader_model="google/gemini-2.5-flash",
        worker_models=["qwen/qwen3.8-flash", "moonshotai/kimi-k2.7-code"],
        challenger_model="deepseek/deepseek-chat",
    )
    fixed_control = RunControl()
    fixed_control.push_human_message("Prioritize Redis outage fallback.")
    fixed_events = [
        ev
        async for ev in run_room(
            fixed_cfg,
            fixed_control,
            store=store,
            client=_FakeAsyncOpenAI(dynamic_mode=False),  # type: ignore[arg-type]
        )
    ]
    assert fixed_events[-1].event_type == "run_finished"
    assert fixed_events[-1].summary.status == "completed"
    assert fixed_events[-1].summary.completed_iterations == 2
    assert fixed_events[-1].summary.reasoning_tokens > 0
    assert fixed_events[-1].summary.cached_tokens > 0
    assert fixed_events[-1].summary.total_cost_usd > 0

    fixed_details = store.get_run_details("fixed2")
    assert fixed_details is not None
    roles = {t["role"] for t in fixed_details["turns"]}
    assert {"leader", "worker", "challenger", "human"}.issubset(roles)
    assert len(fixed_details["blackboards"]) == 3  # iter 0, 1, 2

    # 2) Dynamic mode verifying locked Challenger is always included
    dyn_cfg = RunConfig(
        run_id="dyn2",
        name="Dynamic 2-Iter Smoke",
        problem_statement="Design a distributed rate limiter.",
        team_mode="dynamic",
        max_iterations=2,
        max_workers=3,
        max_budget_usd=1.0,
        leader_model="google/gemini-2.5-flash",
        worker_models=["qwen/qwen3.8-flash", "moonshotai/kimi-k2.7-code"],
        challenger_model="deepseek/deepseek-chat",
    )
    dyn_control = RunControl()
    dyn_events = [
        ev
        async for ev in run_room(
            dyn_cfg,
            dyn_control,
            store=store,
            client=_FakeAsyncOpenAI(dynamic_mode=True),  # type: ignore[arg-type]
        )
    ]
    assert dyn_events[-1].summary.status == "completed"
    team_ready = next(ev for ev in dyn_events if ev.event_type == "team_ready")
    assert any(a.role == "challenger" for a in team_ready.agents)
    assert any(a.name == "API Designer" for a in team_ready.agents)

    # 3) Comparison helpers work across both runs
    df, fig, col1, col2, _col3 = agent_room_app.build_comparison_outputs(
        ["fixed2", "dyn2"], store
    )
    assert len(df) == 2
    assert len(fig.data) >= 2
    assert "Fixed 2-Iter Smoke" in col1
    assert "Dynamic 2-Iter Smoke" in col2


@pytest.mark.asyncio
async def test_run_room_stop_flag_halts_gracefully(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "stop.db", exports_dir=tmp_path / "exports")
    cfg = RunConfig(
        run_id="stop1",
        name="Stop Test",
        problem_statement="Test graceful stop.",
        team_mode="fixed",
        max_iterations=5,
        max_budget_usd=1.0,
    )
    control = RunControl()
    control.request_stop()
    events = [
        ev
        async for ev in run_room(
            cfg,
            control,
            store=store,
            client=_FakeAsyncOpenAI(),  # type: ignore[arg-type]
        )
    ]
    assert events[-1].summary.status == "stopped"
    assert events[-1].summary.completed_iterations == 0


def test_gradio_build_app_succeeds(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "ui.db", exports_dir=tmp_path / "exports")
    demo = agent_room_app.build_app(store=store)
    assert demo is not None
    assert demo.title == "Agent Room"


def test_export_security_hardening(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "sec.db", exports_dir=tmp_path / "exports")

    # LOW-01: Reject path-traversal run_id values before writing files.
    for bad_id in ("../escape", "..\\escape", "a/b", "run id"):
        with pytest.raises(ValueError, match="Invalid run_id"):
            store.export_run_csv(bad_id)
        with pytest.raises(ValueError, match="Invalid run_id"):
            store.export_run_jsonl(bad_id)

    # LOW-02: Neutralize spreadsheet formula prefixes in exported CSV cells.
    cfg = RunConfig(
        run_id="csv_sec_1",
        name="Formula Test",
        problem_statement="Test CSV formula neutralization.",
    )
    store.save_run(cfg)
    store.save_turn(
        TurnRecord(
            run_id=cfg.run_id,
            iteration=1,
            turn_index=0,
            agent_name="Worker",
            role="worker",
            model_id="qwen/qwen3.8-flash",
            raw_output="=SUM(A1:A2)",
            reasoning_content="+cmd|'/C calc'!A0",
        )
    )
    csv_path = Path(store.export_run_csv(cfg.run_id, include_text=True))
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1
    assert rows[0]["raw_output"] == "'=SUM(A1:A2)"
    assert rows[0]["reasoning_content"] == "'+cmd|'/C calc'!A0"


@pytest.mark.asyncio
async def test_model_catalog_parse_filter_and_fetch() -> None:
    import httpx
    from model_catalog import (
        fetch_openrouter_models,
        filter_models,
        format_model_choices,
        parse_openrouter_models,
    )

    payload = {
        "data": [
            {
                "id": "expensive/frontier-pro",
                "name": "Frontier Pro",
                "context_length": 200000,
                "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                "supported_parameters": ["temperature"],
            },
            {
                "id": "deepseek/deepseek-r1:free",
                "name": "DeepSeek R1 Free",
                "context_length": 128000,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["reasoning"],
            },
            {
                "id": "google/gemini-2.5-flash",
                "name": "Gemini 2.5 Flash",
                "context_length": 1000000,
                "pricing": {"prompt": "0.00000015", "completion": "0.0000006"},
                "supported_parameters": ["reasoning", "temperature"],
            },
            {
                "id": "bad/negative-price",
                "name": "Auto Router",
                "context_length": 0,
                "pricing": {"prompt": "-1", "completion": "-1"},
            },
        ]
    }

    models = parse_openrouter_models(payload)
    assert len(models) == 4

    free_models = filter_models(models, "free")
    assert {m.id for m in free_models} == {"deepseek/deepseek-r1:free", "bad/negative-price"}

    cheap_models = filter_models(models, "cheap")
    assert "expensive/frontier-pro" not in {m.id for m in cheap_models}
    assert "google/gemini-2.5-flash" in {m.id for m in cheap_models}

    reasoning_models = filter_models(models, "reasoning")
    assert {m.id for m in reasoning_models} == {
        "google/gemini-2.5-flash",
        "deepseek/deepseek-r1:free",
    }

    # Preset model should be pinned first
    all_sorted = filter_models(models, "all")
    assert all_sorted[0].id == "google/gemini-2.5-flash"

    choices = format_model_choices(all_sorted)
    assert choices[0][1] == "google/gemini-2.5-flash"
    assert "$0.15/$0.60 / 1M (1M ctx)" in choices[0][0]
    assert any("FREE (128k ctx)" in label for label, _mid in choices)

    # Verify fetch_openrouter_models with mocked httpx transport
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        fetched = await fetch_openrouter_models(client=mock_client)
    assert len(fetched) == 4
