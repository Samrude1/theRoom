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

    csv_with_text_path = Path(
        store.export_run_csv("run001", include_text=True, include_reasoning=False)
    )
    with csv_with_text_path.open("r", encoding="utf-8-sig") as fh:
        rows_text = list(csv.DictReader(fh))
    assert rows_text[0]["raw_output"] == "Found a critical flaw."
    assert "reasoning_content" not in rows_text[0]
    assert "latency_s" in rows_text[0]
    assert "cum_cost_usd" in rows_text[0]
    assert rows_text[0]["model_short"] == "deepseek-chat"

    eu_csv_path = Path(store.export_run_csv("run001", eu_locale=True))
    with eu_csv_path.open("r", encoding="utf-8-sig") as fh:
        eu_rows = list(csv.DictReader(fh, delimiter=";"))
    assert eu_rows[0]["cost_usd"] == "0,002500000"
    assert eu_rows[0]["latency_s"] == "0,42"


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
    csv_path = Path(
        store.export_run_csv(cfg.run_id, include_text=True, include_reasoning=True)
    )
    with csv_path.open("r", encoding="utf-8-sig") as fh:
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


def test_render_turn_feed_markdown_and_xss_safety() -> None:
    raw = "\n".join(
        [
            "## Iteration 3 Focus: Addressing Critical Challenger Concerns",
            "### **Bold Header**",
            "",
            "**Specific Tasks:**",
            "** Padded Header **",
            "",
            "1. **Partial Credit Consumption:** Define a concrete protocol.",
            "",
            "```python",
            "x = 2 ** 3",
            "```",
            "",
            "<script>alert(1)</script>",
            "[bad](javascript:alert(1))",
            "![beacon](https://evil.test/p.png)",
            "[docs](https://example.com)",
        ]
    )
    turn = TurnRecord(
        run_id="md_test_1",
        iteration=3,
        turn_index=0,
        agent_name="Leader",
        role="leader",
        model_id="google/gemini-2.5-flash-lite",
        raw_output=raw,
    )
    rendered = agent_room_app.render_turn_feed([turn])

    assert "<h2>Iteration 3 Focus: Addressing Critical Challenger Concerns</h2>" in rendered
    assert "<h3>Bold Header</h3>" in rendered
    assert "<strong>Specific Tasks:</strong>" in rendered
    assert "<strong>Padded Header</strong>" in rendered
    assert "<ol>" in rendered
    assert "<li><strong>Partial Credit Consumption:</strong> Define a concrete protocol.</li>" in rendered

    # Code fence preserves literal `**` untouched.
    assert "x = 2 ** 3" in rendered

    # Ensure no stray markdown header/bold stars appear outside the code block.
    without_code = rendered.split("<pre><code", 1)[0] + rendered.split("</code></pre>", 1)[1]
    assert "**" not in without_code
    assert "## " not in without_code

    # XSS and image-beacon protections.
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert 'href="javascript:' not in rendered.lower()
    assert "<img" not in rendered.lower()
    assert (
        '<a href="https://example.com" target="_blank" rel="noopener noreferrer">docs</a>'
        in rendered
    )

    # Blackboard normalization also strips stray bold stars on headings.
    bb_md = agent_room_app.render_blackboard_markdown(
        BlackboardState(
            iteration=3,
            current_solution="## **Architecture Summary**\nDetails here.",
            open_issues=[],
            resolved_decisions=[],
            key_assumptions=[],
        )
    )
    assert "## Architecture Summary" in bb_md
    assert "## **Architecture Summary**" not in bb_md


@pytest.mark.asyncio
async def test_active_process_indicators_and_engine_status_events(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "active.db", exports_dir=tmp_path / "exports")
    cfg = RunConfig(
        run_id="active1",
        name="Active Indicator Test",
        problem_statement="Design a simple cache.",
        team_mode="fixed",
        max_iterations=1,
        max_budget_usd=1.0,
        leader_model="google/gemini-2.5-flash",
        worker_models=["qwen/qwen3.8-flash", "moonshotai/kimi-k2.7-code"],
        challenger_model="deepseek/deepseek-chat",
    )
    events = [
        ev
        async for ev in run_room(
            cfg,
            RunControl(),
            store=store,
            client=_FakeAsyncOpenAI(),  # type: ignore[arg-type]
        )
    ]
    active_events = [
        ev for ev in events if ev.event_type == "status" and ev.meta.get("active_agent")
    ]
    assert len(active_events) >= 4  # Leader focus + parallel Workers + Challenger + Synthesis
    for ev in active_events:
        assert ev.meta["active_model"]
        assert ev.meta["active_phase"]
        assert ev.meta["active_label"] in {"Thinking...", "Processing..."}

    phases = {ev.meta["active_phase"] for ev in active_events}
    assert "Setting iteration focus" in phases
    assert any("Drafting response" in p for p in phases)
    assert "Red Team evaluation" in phases
    assert "Synthesizing Blackboard" in phases

    # Banner renders running clock SVG when active and escapes HTML.
    step = {
        "active_agent": "Leader <X>",
        "active_role": "leader",
        "active_model": "google/gemini-2.5-flash",
        "active_phase": "Drafting <b>plan</b>",
        "active_label": "Thinking...",
        "iteration": 1,
    }
    running_banner = agent_room_app.render_status_banner(
        "Working", state="running", active_step=step
    )
    assert "ar-clock-svg" in running_banner
    assert "Thinking" in running_banner
    assert "Leader &lt;X&gt;" in running_banner
    assert "&lt;b&gt;plan&lt;/b&gt;" in running_banner
    assert "Thinking..." not in running_banner  # animated dots replace literal ellipsis

    stopping_banner = agent_room_app.render_status_banner(
        "Stop requested", state="stopping"
    )
    assert "ar-clock-svg" in stopping_banner
    assert "Stopping" in stopping_banner

    # Idle and completed banners omit the running clock.
    idle_banner = agent_room_app.render_status_banner("Idle", state="idle")
    assert "ar-clock-svg" not in idle_banner
    done_banner = agent_room_app.render_status_banner("All done", state="completed")
    assert "ar-clock-svg" not in done_banner
    assert "Completed" in done_banner

    # Live feed shows thinking card only when active_step is provided.
    active_feed = agent_room_app.render_turn_feed([], active_step=step)
    assert "ar-thinking-card" in active_feed
    assert "ar-clock-svg" in active_feed
    assert "Leader &lt;X&gt;" in active_feed
    assert "google/gemini-2.5-flash" in active_feed

    quiet_feed = agent_room_app.render_turn_feed([], active_step=None)
    assert "ar-thinking-card" not in quiet_feed


@pytest.mark.asyncio
async def test_markdown_report_export_has_tldr_first(tmp_path: Path) -> None:
    store = TelemetryStore(db_path=tmp_path / "md.db", exports_dir=tmp_path / "exports")
    cfg = RunConfig(
        run_id="mdrep1",
        name="Report Test",
        problem_statement="Design a distributed rate limiter.",
        team_mode="fixed",
        max_iterations=2,
        max_budget_usd=1.0,
    )
    _ = [
        ev
        async for ev in run_room(
            cfg, RunControl(), store=store, client=_FakeAsyncOpenAI()  # type: ignore[arg-type]
        )
    ]
    path = Path(store.export_run_markdown("mdrep1"))
    text = path.read_text(encoding="utf-8")
    assert path.suffix == ".md"
    assert text.index("## TL;DR") < text.index("## Run Overview") < text.index("## Final Solution")
    assert "## Agents and Models" in text
    assert "## Iterations" in text
    assert "Appendix" not in text

    full = Path(store.export_run_markdown("mdrep1", include_transcript=True)).read_text(
        encoding="utf-8"
    )
    assert "## Appendix: Full Discussion Transcript" in full

    with pytest.raises(ValueError, match="Invalid run_id"):
        store.export_run_markdown("../escape")


def test_pass1_telemetry_and_compare_ui_improvements() -> None:
    from schemas import RunSummary
    from ui import build_agent_summary_table, render_kpi_cards, strip_pinned_goal

    summary = RunSummary(
        run_id="kpi1",
        status="completed",
        current_iteration=5,
        max_iterations=5,
        completed_iterations=5,
        total_cost_usd=0.1643,
        prompt_tokens=142539,
        completion_tokens=111988,
        reasoning_tokens=64926,
        total_tokens=254527,
        avg_latency_ms=69728.0,
        avg_tokens_per_sec=129.2,
        latest_severity=3,
        latest_verdict="REVISE",
        estimated_final_cost_usd=0.1643,
    )
    kpi_html = render_kpi_cards(summary)
    assert "69.7 s" in kpi_html
    assert "Est. final:" not in kpi_html
    assert "Completed" in kpi_html
    assert "Reas (in Out):" in kpi_html
    assert "ar-kpi-progress-fill" in kpi_html

    turns = [
        TurnRecord(
            run_id="kpi1",
            iteration=1,
            turn_index=0,
            agent_name="Architect",
            role="worker",
            model_id="qwen/qwen3.8-flash",
            raw_output="Proposal",
            prompt_tokens=100,
            completion_tokens=50,
            reasoning_tokens=20,
            cost_usd=0.04,
            latency_ms=12500.0,
            tokens_per_sec=40.0,
        ),
        TurnRecord(
            run_id="kpi1",
            iteration=1,
            turn_index=1,
            agent_name="Challenger",
            role="challenger",
            model_id="deepseek/deepseek-chat",
            raw_output="Critique",
            prompt_tokens=80,
            completion_tokens=30,
            cost_usd=0.01,
            latency_ms=800.0,
            tokens_per_sec=80.0,
            challenger_severity=3,
            challenger_verdict="REVISE",
        ),
    ]
    df = build_agent_summary_table(turns)
    assert list(df["Agent"]) == ["Architect", "Challenger"]
    assert list(df["Model"]) == ["qwen3.8-flash", "deepseek-chat"]
    assert list(df["Avg Latency"]) == ["12.5 s", "800 ms"]
    assert list(df["Share (%)"]) == [80.0, 20.0]

    cleaned = strip_pinned_goal(
        "## Pinned Goal & Success Criteria\n- Problem: foo\n\n## Architecture\nReal content"
    )
    assert "Pinned Goal" not in cleaned
    assert "## Architecture" in cleaned


def test_pass2_live_room_ux_and_iteration_breakdown() -> None:
    from schemas import RunSummary
    from ui import (
        build_iteration_summary_table,
        render_blackboard_diff,
        render_run_header,
    )

    long_text = " ".join(["architecture"] * 300)
    turns = [
        TurnRecord(
            run_id="p2",
            iteration=1,
            turn_index=0,
            agent_name="Leader",
            role="leader",
            model_id="google/gemini-2.5-flash",
            raw_output=long_text,
            prompt_tokens=100,
            completion_tokens=200,
            cost_usd=0.01,
            latency_ms=1500.0,
        ),
        TurnRecord(
            run_id="p2",
            iteration=1,
            turn_index=1,
            agent_name="Challenger",
            role="challenger",
            model_id="deepseek/deepseek-chat",
            raw_output="Critique 1",
            prompt_tokens=100,
            completion_tokens=50,
            cost_usd=0.01,
            latency_ms=2500.0,
            challenger_severity=4,
            challenger_verdict="REVISE",
        ),
        TurnRecord(
            run_id="p2",
            iteration=2,
            turn_index=0,
            agent_name="Challenger",
            role="challenger",
            model_id="deepseek/deepseek-chat",
            raw_output="Connection timeout",
            prompt_tokens=0,
            completion_tokens=0,
            cost_usd=0.0,
            latency_ms=0.0,
        ),
        TurnRecord(
            run_id="p2",
            iteration=2,
            turn_index=1,
            agent_name="System",
            role="error",
            model_id="local",
            raw_output="OpenRouter 502 error",
        ),
    ]

    # Long turn collapsible + Jump to latest toolbar + error card
    all_html = agent_room_app.render_turn_feed(turns, role_filter="all")
    assert "ar-jump-btn" in all_html
    assert "Show full response" in all_html
    assert "ar-error-card" in all_html
    assert "OpenRouter 502 error" in all_html

    # Role filter narrows output
    err_only = agent_room_app.render_turn_feed(turns, role_filter="error")
    assert "OpenRouter 502 error" in err_only
    assert "Show full response" not in err_only

    # Sticky run header with elapsed and budget bar
    header_html = render_run_header(
        RunSummary(
            run_id="p2",
            status="running",
            current_iteration=1,
            max_iterations=3,
            total_cost_usd=0.85,
        ),
        run_name="Pass 2 Test",
        elapsed_s=12.4,
        max_budget_usd=1.0,
    )
    assert "Pass 2 Test" in header_html
    assert "12.4 s" in header_html
    assert "85%" in header_html
    assert 'data-running="1"' in header_html
    assert 'data-base-sec="12.400"' in header_html

    # Per-iteration table
    iter_df = build_iteration_summary_table(turns)
    assert list(iter_df["Iter"]) == [1, 2]
    assert iter_df.iloc[0]["Slowest Call"] == "Challenger (2.5 s)"

    # Blackboard diff
    b0 = BlackboardState(iteration=0, current_solution="Line A", open_issues=["Issue 1"])
    b1 = BlackboardState(iteration=1, current_solution="Line A\nLine B", open_issues=["Issue 2"])
    diff_md = render_blackboard_diff(b0, b1)
    assert "Changes: Iteration 0 → 1" in diff_md
    assert "~~Issue 1~~" in diff_md
    assert "+Line B" in diff_md


def test_p2_presets_notes_issue_tracker_and_cost_per_sev(tmp_path: Path) -> None:
    from ui import build_issue_tracker_table

    store = TelemetryStore(db_path=tmp_path / "p2.db", exports_dir=tmp_path / "exports")

    # Config presets CRUD
    store.save_preset("Morning Fast", {"run_name": "Morning", "max_iterations": 2})
    assert store.list_presets() == ["Morning Fast"]
    loaded = store.get_preset("Morning Fast")
    assert loaded is not None and loaded["max_iterations"] == 2
    store.delete_preset("Morning Fast")
    assert store.list_presets() == []

    # Editable tags/notes + Cost / Sev ↓ in Compare Runs
    cfg = RunConfig(run_id="p2_run", name="Sev Test", problem_statement="Test", max_iterations=2)
    store.save_run(cfg, status="completed")
    store.update_run_stats("p2_run", total_cost_usd=0.08, completed_iterations=2, final_verdict="APPROVE")
    store.update_run_metadata("p2_run", tags="baseline, fast", notes="Solid 2-iter run")
    store.save_turn(
        TurnRecord(
            run_id="p2_run",
            iteration=1,
            turn_index=0,
            agent_name="Challenger",
            role="challenger",
            model_id="deepseek/deepseek-chat",
            raw_output="Issue A",
            cost_usd=0.04,
            challenger_severity=4,
            challenger_verdict="REVISE",
        )
    )
    store.save_turn(
        TurnRecord(
            run_id="p2_run",
            iteration=2,
            turn_index=0,
            agent_name="Challenger",
            role="challenger",
            model_id="deepseek/deepseek-chat",
            raw_output="Fixed",
            cost_usd=0.04,
            challenger_severity=2,
            challenger_verdict="APPROVE",
        )
    )
    df, _fig, _c1, _c2, _c3 = agent_room_app.build_comparison_outputs(["p2_run"], store)
    assert df.iloc[0]["Tags"] == "baseline, fast"
    assert df.iloc[0]["Cost / Sev ↓"] == "$0.0400"

    # Challenger Issue Tracker across snapshots
    tracker_df = build_issue_tracker_table(
        [
            BlackboardState(iteration=1, open_issues=["Missing fallback", "Unclear TTL"]),
            BlackboardState(iteration=2, open_issues=["Unclear TTL"]),
        ]
    )
    row_fallback = tracker_df[tracker_df["Issue"] == "Missing fallback"].iloc[0]
    row_ttl = tracker_df[tracker_df["Issue"] == "Unclear TTL"].iloc[0]
    assert row_fallback["Opened Iter"] == 1
    assert row_fallback["Resolved Iter"] == 2
    assert row_fallback["Status"] == "Resolved"
    assert row_ttl["Status"] == "Open"


def test_p3_winner_score_radar_and_empty_guidance(tmp_path: Path) -> None:
    from ui import build_comparison_extras, render_blackboard_markdown

    store = TelemetryStore(db_path=tmp_path / "p3.db", exports_dir=tmp_path / "exports")
    for rid, name, cost, sev in (
        ("r_fast", "Fast Cheap", 0.02, 1),
        ("r_slow", "Slow Costly", 0.20, 4),
    ):
        store.save_run(RunConfig(run_id=rid, name=name, problem_statement="P"), status="completed")
        store.update_run_stats(rid, total_cost_usd=cost, total_tokens=1000, completed_iterations=2)
        store.save_turn(
            TurnRecord(
                run_id=rid,
                iteration=1,
                turn_index=0,
                agent_name="Challenger",
                role="challenger",
                model_id="deepseek/deepseek-chat",
                raw_output="Eval",
                cost_usd=cost,
                tokens_per_sec=100.0 if rid == "r_fast" else 20.0,
                challenger_severity=sev,
                challenger_verdict="APPROVE" if sev == 1 else "REVISE",
            )
        )

    df, _fig, _c1, _c2, _c3 = agent_room_app.build_comparison_outputs(["r_fast", "r_slow"], store)
    assert any(str(name).startswith("🏆 Fast Cheap") for name in df["Run Name"])
    assert "Score" in df.columns

    winner_html, radar_fig = build_comparison_extras(["r_fast", "r_slow"], store)
    assert "Winner" in winner_html
    assert "Fast Cheap" in winner_html
    assert len(radar_fig.data) == 2

    empty_bb = render_blackboard_markdown(None)
    assert "Live Room" in empty_bb
