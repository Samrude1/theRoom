"""Gradio web interface for Agent Room (3 tabs: Live Room, Telemetry, Benchmark)."""

from __future__ import annotations

import inspect
import sys
import threading
import time
from pathlib import Path
from typing import Any, AsyncGenerator
from uuid import uuid4

# Ensure local modules resolve whether launched from repo root or agent_room/.
_THIS_DIR = str(Path(__file__).resolve().parent)
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

import gradio as gr

from config import (
    APP_TITLE,
    DEFAULT_CHALLENGER_MODEL,
    DEFAULT_DISCUSSION_ROUNDS,
    DEFAULT_LEADER_MODEL,
    DEFAULT_MAX_BUDGET_USD,
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_MAX_WORKERS,
    DEFAULT_MODELS,
    DEFAULT_WORKER_1_MODEL,
    DEFAULT_WORKER_2_MODEL,
    MAX_DISCUSSION_ROUNDS,
    MAX_ITERATIONS_LIMIT,
    MAX_WORKERS_LIMIT,
    MIN_WORKERS_LIMIT,
)
from engine import RunControl, run_room
from model_catalog import (
    OpenRouterModel,
    fetch_openrouter_models,
    filter_models,
    format_model_choices,
)
from schemas import BlackboardState, RunConfig, RunSummary, TurnRecord
from telemetry import TelemetryStore
from ui import (
    CUSTOM_CSS,
    build_agent_cost_chart,
    build_agent_latency_chart,
    build_agent_summary_table,
    build_challenger_pulse_chart,
    build_comparison_extras,
    build_comparison_outputs,
    build_issue_tracker_table,
    build_iteration_summary_table,
    build_tokens_chart,
    empty_figure,
    format_run_choices,
    render_blackboard_diff,
    render_blackboard_markdown,
    render_kpi_cards,
    render_run_header,
    render_status_banner,
    render_turn_feed,
    render_winner_banner,
)

__all__ = [
    "build_app",
    "build_comparison_outputs",
    "main",
    "render_blackboard_markdown",
    "render_kpi_cards",
    "render_status_banner",
    "render_turn_feed",
]

# Thread-safe active RunControl registry (supports concurrent Stop & HITL).
_CONTROL_LOCK = threading.Lock()
_ACTIVE_CONTROLS: dict[str, RunControl] = {}


def _register_control(session_id: str, control: RunControl) -> None:
    with _CONTROL_LOCK:
        _ACTIVE_CONTROLS[session_id] = control


def _get_control(session_id: str) -> RunControl | None:
    with _CONTROL_LOCK:
        return _ACTIVE_CONTROLS.get(session_id)


def _clear_control(session_id: str, control: RunControl) -> None:
    with _CONTROL_LOCK:
        if _ACTIVE_CONTROLS.get(session_id) is control:
            del _ACTIVE_CONTROLS[session_id]


_ELAPSED_TIMER_JS = """
if (!element._arTimerInstalled) {
  element._arTimerInstalled = true;
  setInterval(function () {
    const chip = element.querySelector('.ar-elapsed-chip[data-running="1"]');
    if (!chip) return;
    if (!chip._arT0) {
      const base = parseFloat(chip.dataset.baseSec || '0') || 0;
      chip._arT0 = Date.now() - base * 1000;
    }
    const sec = Math.max(0, (Date.now() - chip._arT0) / 1000);
    if (sec < 90) {
      chip.textContent = 'Elapsed: ' + sec.toFixed(1) + ' s';
    } else {
      const m = Math.floor(sec / 60);
      const s = Math.floor(sec % 60);
      chip.textContent = 'Elapsed: ' + m + 'm ' + String(s).padStart(2, '0') + 's';
    }
  }, 200);
}
if (!window._arKeysInstalled) {
  window._arKeysInstalled = true;
  document.addEventListener('keydown', function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      const btn = document.getElementById('ar-start-btn');
      if (btn && !btn.disabled) btn.click();
    } else if (e.key === 'Escape') {
      const btn = document.getElementById('ar-stop-btn');
      if (btn) btn.click();
    }
  });
}
"""


def _default_theme() -> gr.themes.Base:
    return gr.themes.Base(primary_hue="sky", secondary_hue="violet", neutral_hue="slate")


def build_app(store: TelemetryStore | None = None) -> gr.Blocks:
    """Build and return the Agent Room Gradio Blocks application."""
    store = store or TelemetryStore()
    initial_choices = format_run_choices(store)

    blocks_kwargs: dict[str, Any] = {"title": APP_TITLE}
    blocks_sig = inspect.signature(gr.Blocks.__init__)
    if "css" in blocks_sig.parameters:
        blocks_kwargs["css"] = CUSTOM_CSS
    if "theme" in blocks_sig.parameters:
        blocks_kwargs["theme"] = _default_theme()

    with gr.Blocks(**blocks_kwargs) as demo:
        session_id_state = gr.State(value=lambda: uuid4().hex)
        turns_state = gr.State(value=[])
        blackboards_state = gr.State(value={})
        catalog_state = gr.State(value=[])

        with gr.Row():
            gr.HTML(
                """
                <div class="ar-header">
                  <h1>Agent Room — Multi-Agent Discussion &amp; Benchmark Lab</h1>
                  <p>Observe emergent model dynamics, enforce a locked Red Team Challenger, and capture atomic OpenRouter telemetry in SQLite.</p>
                </div>
                """,
                scale=8,
            )
            theme_toggle = gr.Checkbox(label="Light Theme", value=False, scale=1)

        sticky_header_kwargs: dict[str, Any] = {"value": render_run_header(None)}
        if "js_on_load" in inspect.signature(gr.HTML.__init__).parameters:
            sticky_header_kwargs["js_on_load"] = _ELAPSED_TIMER_JS
        sticky_header = gr.HTML(**sticky_header_kwargs)

        with gr.Tabs():
            # Tab 1: Live Room (Control & Discussion)
            with gr.Tab("Live Room"):
                with gr.Row():
                    with gr.Column(scale=4):
                        with gr.Accordion("Config Presets (Save / Load)", open=False):
                            with gr.Row():
                                preset_dropdown = gr.Dropdown(
                                    label="Saved Presets",
                                    choices=store.list_presets(),
                                    scale=3,
                                )
                                load_preset_btn = gr.Button("Load", size="sm", scale=1)
                                delete_preset_btn = gr.Button("Delete", size="sm", scale=1)
                            with gr.Row():
                                preset_name_input = gr.Textbox(
                                    label="Preset Name",
                                    placeholder="e.g., Fast 2-Iter Morning Test",
                                    scale=3,
                                )
                                save_preset_btn = gr.Button("Save Current", size="sm", scale=1)
                            preset_status = gr.Markdown("")
                        run_name = gr.Textbox(
                            label="Run Name / Tag",
                            value="Qwen3.8 vs Kimi - Benchmark 1",
                            placeholder="e.g., Qwen3.8 vs Kimi - Test 1",
                        )
                        problem_statement = gr.Textbox(
                            label="Problem Statement (Pinned Goal)",
                            lines=4,
                            placeholder="Describe the problem the multi-agent team must solve...",
                            value="Design a resilient rate-limiting architecture for a multi-tenant public API handling bursty traffic with minimal p99 latency overhead.",
                        )
                        success_criteria = gr.Textbox(
                            label="Success Criteria (optional)",
                            lines=2,
                            placeholder="List concrete, verifiable requirements...",
                            value="Include algorithm choice, distributed state strategy, failure-mode fallback, and clear verification metrics.",
                        )
                        team_mode = gr.Radio(
                            label="Team Mode",
                            choices=[
                                ("Fixed (Benchmark)", "fixed"),
                                ("Dynamic (Leader Recruits)", "dynamic"),
                            ],
                            value="fixed",
                        )
                        with gr.Row():
                            max_workers = gr.Slider(
                                label="Max Workers (Dynamic)",
                                minimum=MIN_WORKERS_LIMIT,
                                maximum=MAX_WORKERS_LIMIT,
                                step=1,
                                value=DEFAULT_MAX_WORKERS,
                            )
                            discussion_rounds = gr.Slider(
                                label="Discussion Rounds / Iter",
                                minimum=1,
                                maximum=MAX_DISCUSSION_ROUNDS,
                                step=1,
                                value=DEFAULT_DISCUSSION_ROUNDS,
                            )

                        gr.Markdown("#### Model Selection (choose preset, sync live catalog, or paste any ID)")
                        with gr.Row():
                            model_filter = gr.Radio(
                                label="Catalog Filter",
                                choices=[
                                    ("All", "all"),
                                    ("Cheap (≤$0.50/M)", "cheap"),
                                    ("Reasoning", "reasoning"),
                                    ("Free", "free"),
                                ],
                                value="all",
                                scale=3,
                            )
                            sync_models_btn = gr.Button("Sync OpenRouter Models", size="sm", scale=1)
                        catalog_status = gr.Markdown(
                            "_Using 4 preset models — click **Sync OpenRouter Models** to load the full catalog._"
                        )
                        leader_model = gr.Dropdown(
                            label="Leader Model",
                            choices=DEFAULT_MODELS,
                            value=DEFAULT_LEADER_MODEL,
                            allow_custom_value=True,
                        )
                        worker_1_model = gr.Dropdown(
                            label="Worker 1 Model",
                            choices=DEFAULT_MODELS,
                            value=DEFAULT_WORKER_1_MODEL,
                            allow_custom_value=True,
                        )
                        worker_2_model = gr.Dropdown(
                            label="Worker 2 Model",
                            choices=DEFAULT_MODELS,
                            value=DEFAULT_WORKER_2_MODEL,
                            allow_custom_value=True,
                        )
                        challenger_model = gr.Dropdown(
                            label="Challenger Model (System-Locked Red Team)",
                            choices=DEFAULT_MODELS,
                            value=DEFAULT_CHALLENGER_MODEL,
                            allow_custom_value=True,
                        )

                        with gr.Row():
                            max_iterations = gr.Slider(
                                label="Iterations",
                                minimum=1,
                                maximum=MAX_ITERATIONS_LIMIT,
                                step=1,
                                value=DEFAULT_MAX_ITERATIONS,
                            )
                            max_budget_usd = gr.Number(
                                label="Budget Cap (USD)",
                                value=DEFAULT_MAX_BUDGET_USD,
                                minimum=0.0,
                                precision=4,
                            )
                            repeat_runs = gr.Slider(
                                label="Repeat Runs (Consistency)",
                                minimum=1,
                                maximum=5,
                                step=1,
                                value=1,
                            )
                        early_stopping = gr.Checkbox(
                            label="Early Stopping (stop if Challenger returns APPROVE and severity <= 1)",
                            value=False,
                        )

                        with gr.Row():
                            start_btn = gr.Button("Start", variant="primary", elem_id="ar-start-btn")
                            stop_btn = gr.Button("Stop / Abort", variant="stop", elem_id="ar-stop-btn")

                        status_banner = gr.HTML(value=render_status_banner("Idle", state="idle"))

                        gr.Markdown("#### Human-in-the-Loop")
                        hitl_input = gr.Textbox(
                            label="Inject guidance mid-run",
                            placeholder="e.g., Focus on Redis outage behavior before finalizing.",
                            lines=2,
                        )
                        hitl_btn = gr.Button("Inject Message into Room")
                        hitl_status = gr.Markdown("")

                    with gr.Column(scale=7):
                        with gr.Tabs():
                            with gr.Tab("Live Discussion"):
                                turn_filter = gr.Radio(
                                    label="Filter Turns",
                                    choices=[
                                        ("All", "all"),
                                        ("Leader", "leader"),
                                        ("Workers", "worker"),
                                        ("Challenger", "challenger"),
                                        ("Errors", "error"),
                                    ],
                                    value="all",
                                )
                                live_feed = gr.HTML(value=render_turn_feed([]))
                            with gr.Tab("Blackboard & Timeline"):
                                timeline_slider = gr.Slider(
                                    label="Iteration Snapshot",
                                    minimum=0,
                                    maximum=1,
                                    step=1,
                                    value=0,
                                    interactive=True,
                                )
                                blackboard_view = gr.Markdown(value=render_blackboard_markdown(None))
                                with gr.Accordion("Changes from Previous Iteration", open=False):
                                    blackboard_diff = gr.Markdown(
                                        value=render_blackboard_diff(None, None)
                                    )

            # Tab 2: Live Telemetry & Analytics
            with gr.Tab("Live Telemetry & Analytics"):
                kpi_html = gr.HTML(value=render_kpi_cards(None))
                with gr.Row():
                    tokens_plot = gr.Plot(value=build_tokens_chart([]), show_label=False)
                    pulse_plot = gr.Plot(value=build_challenger_pulse_chart([]), show_label=False)
                with gr.Row():
                    agent_cost_plot = gr.Plot(value=build_agent_cost_chart([]), show_label=False)
                    agent_latency_plot = gr.Plot(value=build_agent_latency_chart([]), show_label=False)
                agent_summary_table = gr.Dataframe(
                    value=build_agent_summary_table([]),
                    label="Per-Agent Summary",
                    interactive=False,
                )
                iteration_summary_table = gr.Dataframe(
                    value=build_iteration_summary_table([]),
                    label="Per-Iteration Breakdown",
                    interactive=False,
                )
                issue_tracker_table = gr.Dataframe(
                    value=build_issue_tracker_table([]),
                    label="Challenger Issue Tracker",
                    interactive=False,
                )

            # Tab 3: Benchmark & Compare Runs
            with gr.Tab("Benchmark & Compare Runs"):
                with gr.Row():
                    compare_selector = gr.Dropdown(
                        label="Select Saved Runs to Compare (2–3 recommended)",
                        choices=initial_choices,
                        multiselect=True,
                        scale=5,
                    )
                    select_latest_btn = gr.Button("Select Latest 2", scale=1)
                    clear_compare_btn = gr.Button("Clear", scale=1)
                    refresh_runs_btn = gr.Button("Refresh Runs", scale=1)

                compare_winner_html = gr.HTML(value=render_winner_banner([]))
                compare_table = gr.Dataframe(label="Comparison Table", interactive=False)
                with gr.Row():
                    compare_plot = gr.Plot(
                        value=empty_figure(
                            "Run Comparison: Severity & Cumulative Cost",
                            "Select 1–3 runs to compare",
                        ),
                        show_label=False,
                    )
                    compare_radar_plot = gr.Plot(
                        value=empty_figure(
                            "Multi-Metric Radar Comparison",
                            "Select 1–3 runs to compare",
                        ),
                        show_label=False,
                    )

                gr.Markdown("### Final Blackboard Solutions (Side-by-Side)")
                with gr.Row():
                    compare_col_1 = gr.HTML(value="", visible=False)
                    compare_col_2 = gr.HTML(value="", visible=False)
                    compare_col_3 = gr.HTML(value="", visible=False)

                gr.Markdown("### Export Run Data")
                export_run_selector = gr.Dropdown(
                    label="1. Choose Saved Run",
                    choices=initial_choices,
                )
                with gr.Row():
                    export_format = gr.Radio(
                        label="2. Choose Format",
                        choices=[
                            ("Markdown Report (TL;DR + Summary)", "md"),
                            ("Spreadsheet (CSV)", "csv"),
                            ("Raw Log (JSONL)", "jsonl"),
                        ],
                        value="md",
                        scale=4,
                    )
                    export_btn = gr.Button("Export", variant="primary", scale=1)
                with gr.Accordion("Export Options (Full Text, Reasoning, EU/Finnish CSV)", open=False):
                    with gr.Row():
                        export_include_text = gr.Checkbox(
                            label="Include full discussion text (MD / CSV)",
                            value=False,
                        )
                        export_include_reasoning = gr.Checkbox(
                            label="Include model reasoning (CSV)",
                            value=False,
                        )
                        export_eu_csv = gr.Checkbox(
                            label="EU / Finnish CSV (; delimiter, comma decimals)",
                            value=False,
                        )
                export_file = gr.File(label="Click to Download", visible=False)
                export_status = gr.Markdown("")

                gr.Markdown("### Run Notes & Tags")
                with gr.Row():
                    notes_tags_input = gr.Textbox(
                        label="Tags (comma-separated)",
                        placeholder="e.g., baseline, cheap, morning-routine",
                        scale=2,
                    )
                    notes_body_input = gr.Textbox(
                        label="Notes",
                        placeholder="Observations about this run...",
                        lines=2,
                        scale=4,
                    )
                    save_notes_btn = gr.Button("Save Notes & Tags", scale=1)
                notes_status = gr.Markdown("")

                with gr.Accordion("Replay Saved Run Turn-by-Turn", open=False):
                    with gr.Row():
                        replay_run_selector = gr.Dropdown(
                            label="Select Run to Replay",
                            choices=initial_choices,
                            scale=3,
                        )
                        replay_slider = gr.Slider(
                            label="Turn Step",
                            minimum=0,
                            maximum=1,
                            step=1,
                            value=0,
                            interactive=True,
                            scale=4,
                        )
                    replay_feed = gr.HTML(value=render_turn_feed([]))

        # Event handlers
        async def handle_start(
            session_id: str,
            name: str,
            problem: str,
            criteria: str,
            mode: str,
            workers_cap: int,
            rounds_per_iter: int,
            m_leader: str,
            m_w1: str,
            m_w2: str,
            m_chal: str,
            iters: int,
            budget: float,
            repeats: int,
            early_stop: bool,
            active_filter: str,
        ) -> AsyncGenerator[tuple[Any, ...], None]:
            if not (problem or "").strip():
                yield (
                    render_run_header(None),
                    render_status_banner(
                        "Please enter a Problem Statement before starting.",
                        state="error",
                    ),
                    render_turn_feed([], role_filter=active_filter or "all"),
                    render_blackboard_markdown(None),
                    render_blackboard_diff(None, None),
                    gr.update(minimum=0, maximum=1, value=0),
                    render_kpi_cards(None),
                    build_tokens_chart([]),
                    build_challenger_pulse_chart([]),
                    build_agent_cost_chart([]),
                    build_agent_latency_chart([]),
                    build_agent_summary_table([]),
                    build_iteration_summary_table([]),
                    build_issue_tracker_table([]),
                    [],
                    {},
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(interactive=True, value="Start"),
                )
                return

            repeat_count = max(1, min(5, int(repeats or 1)))
            base_name = (name or "Untitled Benchmark Run").strip()

            control = RunControl()
            _register_control(session_id, control)

            turns: list[TurnRecord] = []
            bb_map: dict[int, BlackboardState] = {}
            latest_bb: BlackboardState | None = None
            max_iter_seen = 0
            last_summary: RunSummary | None = None
            run_start_ts = time.monotonic()
            role_filter = active_filter or "all"
            active_step: dict[str, Any] | None = {
                "active_agent": "System",
                "active_role": "system",
                "active_model": (m_leader or DEFAULT_LEADER_MODEL).strip(),
                "active_phase": "Starting session",
                "active_label": "Processing",
                "iteration": 0,
            }

            yield (
                render_run_header(
                    RunSummary(
                        run_id="pending",
                        status="running",
                        max_iterations=int(iters),
                    ),
                    run_name=base_name,
                    elapsed_s=0.0,
                    max_budget_usd=float(budget or 0.0),
                ),
                render_status_banner("Starting session...", state="running", active_step=active_step),
                render_turn_feed([], active_step=active_step, role_filter=role_filter),
                render_blackboard_markdown(None),
                render_blackboard_diff(None, None),
                gr.update(minimum=0, maximum=1, value=0),
                render_kpi_cards(None),
                build_tokens_chart([]),
                build_challenger_pulse_chart([]),
                build_agent_cost_chart([]),
                build_agent_latency_chart([]),
                build_agent_summary_table([]),
                build_iteration_summary_table([]),
                build_issue_tracker_table([]),
                [],
                {},
                gr.update(),
                gr.update(),
                gr.update(),
                gr.update(interactive=False, value="Processing..."),
            )

            repeat_summaries: list[RunSummary] = []
            try:
                for rep_idx in range(1, repeat_count + 1):
                    if control.stop_requested:
                        break
                    run_label = f"{base_name} [{rep_idx}/{repeat_count}]" if repeat_count > 1 else base_name
                    config = RunConfig(
                        name=run_label,
                        problem_statement=problem.strip(),
                        success_criteria=(criteria or "").strip(),
                        team_mode="dynamic" if mode == "dynamic" else "fixed",
                        max_iterations=int(iters),
                        max_workers=int(workers_cap),
                        discussion_rounds_per_iteration=int(rounds_per_iter),
                        max_budget_usd=float(budget or 0.0),
                        early_stopping=bool(early_stop),
                        leader_model=(m_leader or DEFAULT_LEADER_MODEL).strip(),
                        worker_models=[
                            (m_w1 or DEFAULT_WORKER_1_MODEL).strip(),
                            (m_w2 or DEFAULT_WORKER_2_MODEL).strip(),
                        ],
                        challenger_model=(m_chal or DEFAULT_CHALLENGER_MODEL).strip(),
                    )
                    turns = []
                    bb_map = {}
                    latest_bb = None
                    max_iter_seen = 0

                    async for event in run_room(config=config, control=control, store=store):
                        last_summary = event.summary
                        elapsed_s = time.monotonic() - run_start_ts
                        if event.event_type == "status" and event.meta.get("active_agent"):
                            active_step = dict(event.meta)
                            label = str(active_step.get("active_label", "Processing")).strip().rstrip(".") or "Processing"
                            yield (
                                render_run_header(
                                    last_summary,
                                    run_name=run_label,
                                    elapsed_s=elapsed_s,
                                    max_budget_usd=config.max_budget_usd,
                                ),
                                render_status_banner(
                                    event.message,
                                    state="running",
                                    active_step=active_step,
                                ),
                                render_turn_feed(turns, active_step=active_step, role_filter=role_filter),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(),
                                gr.update(interactive=False, value=f"{label}..."),
                            )
                            continue

                        if event.turn is not None:
                            turns.append(event.turn)
                        if event.blackboard is not None:
                            bb_map[event.blackboard.iteration] = event.blackboard
                            latest_bb = event.blackboard
                            max_iter_seen = max(max_iter_seen, event.blackboard.iteration)

                        prev_bb = bb_map.get(latest_bb.iteration - 1) if latest_bb else None
                        is_last_repeat = rep_idx == repeat_count or control.stop_requested

                        if event.event_type == "run_finished":
                            repeat_summaries.append(event.summary)
                            if is_last_repeat:
                                active_step = None
                                banner_state = event.summary.status
                                choices_update = gr.update(choices=format_run_choices(store))
                                btn_update = gr.update(interactive=True, value="Start")
                                final_msg = event.message
                                if len(repeat_summaries) > 1:
                                    costs = [s.total_cost_usd for s in repeat_summaries]
                                    sevs = [s.latest_severity for s in repeat_summaries if s.latest_severity is not None]
                                    sev_txt = (
                                        f" · Severity range {min(sevs)}–{max(sevs)}/5"
                                        if sevs
                                        else ""
                                    )
                                    final_msg = (
                                        f"Consistency ({len(repeat_summaries)} runs): "
                                        f"mean cost ${sum(costs)/len(costs):.4f} "
                                        f"(min ${min(costs):.4f}, max ${max(costs):.4f}){sev_txt}."
                                    )
                            else:
                                banner_state = "running"
                                choices_update = gr.update(choices=format_run_choices(store))
                                btn_update = gr.update(interactive=False, value="Processing...")
                                final_msg = f"Completed run {rep_idx}/{repeat_count} — starting next repeat..."
                        else:
                            banner_state = "running"
                            choices_update = gr.update()
                            btn_update = gr.update(interactive=False, value="Processing...")
                            final_msg = event.message

                        yield (
                            render_run_header(
                                last_summary,
                                run_name=run_label,
                                elapsed_s=elapsed_s,
                                max_budget_usd=config.max_budget_usd,
                            ),
                            render_status_banner(
                                final_msg,
                                state=banner_state,
                                active_step=active_step,
                            ),
                            render_turn_feed(turns, active_step=active_step, role_filter=role_filter),
                            render_blackboard_markdown(latest_bb),
                            render_blackboard_diff(prev_bb, latest_bb),
                            gr.update(minimum=0, maximum=max(1, max_iter_seen), value=max_iter_seen),
                            render_kpi_cards(last_summary),
                            build_tokens_chart(turns),
                            build_challenger_pulse_chart(turns),
                            build_agent_cost_chart(turns),
                            build_agent_latency_chart(turns),
                            build_agent_summary_table(turns),
                            build_iteration_summary_table(turns),
                            build_issue_tracker_table([bb_map[k] for k in sorted(bb_map)]),
                            [t.model_dump() for t in turns],
                            {str(k): v.model_dump() for k, v in bb_map.items()},
                            choices_update,
                            choices_update,
                            choices_update,
                            btn_update,
                        )
            finally:
                _clear_control(session_id, control)

        def handle_stop(session_id: str) -> str:
            control = _get_control(session_id)
            if control is None:
                return render_status_banner("No active run to stop.", state="idle")
            control.request_stop()
            return render_status_banner(
                "Stop requested — halting gracefully after the current call...",
                state="stopping",
            )

        def handle_hitl(session_id: str, message: str) -> tuple[str, str]:
            cleaned = (message or "").strip()
            if not cleaned:
                return "", "_Enter a message before injecting._"
            control = _get_control(session_id)
            if control is None:
                return message, "_No active run. Start a run first to inject guidance._"
            control.push_human_message(cleaned)
            return "", f"_Queued for next checkpoint: {cleaned}_"

        def handle_timeline(selected_iter: int, bb_dict: dict[str, Any]) -> tuple[str, str]:
            if not bb_dict:
                return render_blackboard_markdown(None), render_blackboard_diff(None, None)
            key = str(int(selected_iter))
            if key in bb_dict:
                curr_iter = int(selected_iter)
            else:
                keys = sorted(int(k) for k in bb_dict.keys())
                curr_iter = max((k for k in keys if k <= int(selected_iter)), default=keys[0])
            curr_bb = bb_dict[str(curr_iter)]
            prev_bb = bb_dict.get(str(curr_iter - 1))
            return render_blackboard_markdown(curr_bb), render_blackboard_diff(prev_bb, curr_bb)

        def handle_filter_turns(role_filter: str, raw_turns: list[dict[str, Any]] | None) -> str:
            parsed = [TurnRecord.model_validate(item) for item in (raw_turns or [])]
            return render_turn_feed(parsed, role_filter=role_filter or "all")

        def handle_refresh_runs() -> tuple[Any, Any, Any]:
            choices = format_run_choices(store)
            return gr.update(choices=choices), gr.update(choices=choices), gr.update(choices=choices)

        def _dropdown_update_preserving_value(
            choices: list[tuple[str, str]],
            current_value: str | None,
        ) -> Any:
            available = {val for _label, val in choices}
            if current_value and current_value not in available:
                return gr.update(
                    choices=[(f"{current_value} (selected)", current_value), *choices],
                    value=current_value,
                )
            return gr.update(choices=choices, value=current_value)

        def _apply_catalog_filter(
            models: list[OpenRouterModel],
            filter_mode: str,
            cur_leader: str,
            cur_w1: str,
            cur_w2: str,
            cur_chal: str,
            status_prefix: str = "",
        ) -> tuple[Any, ...]:
            filtered = filter_models(models, mode=filter_mode)
            choices = format_model_choices(filtered)
            label_map = {
                "all": "All",
                "cheap": "Cheap (≤$0.50/M)",
                "reasoning": "Reasoning",
                "free": "Free",
            }
            mode_label = label_map.get(filter_mode, filter_mode)
            status_msg = (
                f"{status_prefix}Showing **{len(filtered)}** of **{len(models)}** models "
                f"(filter: _{mode_label}_). Presets pinned at top."
            )
            return (
                _dropdown_update_preserving_value(choices, cur_leader),
                _dropdown_update_preserving_value(choices, cur_w1),
                _dropdown_update_preserving_value(choices, cur_w2),
                _dropdown_update_preserving_value(choices, cur_chal),
                [m.to_dict() for m in models],
                status_msg,
            )

        async def handle_sync_models(
            filter_mode: str,
            cur_leader: str,
            cur_w1: str,
            cur_w2: str,
            cur_chal: str,
        ) -> tuple[Any, ...]:
            try:
                models = await fetch_openrouter_models()
            except Exception as exc:
                return (
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    f"_Failed to sync OpenRouter models: {type(exc).__name__}: {exc}_",
                )
            if not models:
                return (
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    [],
                    "_OpenRouter returned an empty model list._",
                )
            return _apply_catalog_filter(
                models,
                filter_mode,
                cur_leader,
                cur_w1,
                cur_w2,
                cur_chal,
                status_prefix="Synced live catalog — ",
            )

        async def handle_filter_models(
            filter_mode: str,
            raw_catalog: list[dict[str, Any]] | None,
            cur_leader: str,
            cur_w1: str,
            cur_w2: str,
            cur_chal: str,
        ) -> tuple[Any, ...]:
            if not raw_catalog:
                return await handle_sync_models(filter_mode, cur_leader, cur_w1, cur_w2, cur_chal)
            models = [OpenRouterModel.from_dict(item) for item in raw_catalog]
            return _apply_catalog_filter(models, filter_mode, cur_leader, cur_w1, cur_w2, cur_chal)

        def handle_export(
            run_id: str | None,
            fmt: str,
            include_text: bool = False,
            include_reasoning: bool = False,
            eu_locale: bool = False,
        ) -> tuple[Any, str]:
            if not run_id:
                return gr.update(visible=False), "_Choose a saved run first._"
            try:
                if fmt == "csv":
                    path = store.export_run_csv(
                        run_id,
                        include_text=include_text,
                        include_reasoning=include_reasoning,
                        eu_locale=eu_locale,
                    )
                elif fmt == "md":
                    path = store.export_run_markdown(run_id, include_transcript=include_text)
                else:
                    path = store.export_run_jsonl(run_id)
                return gr.update(value=path, visible=True), f"Ready to download ({fmt.upper()}): `{path}`"
            except Exception as exc:
                return gr.update(visible=False), f"Export failed: {exc}"

        def handle_compare_change(selected_ids: list[str] | None) -> tuple[Any, ...]:
            ids = selected_ids or []
            df, fig, c1, c2, c3 = build_comparison_outputs(ids, store)
            winner_html, radar_fig = build_comparison_extras(ids, store)
            return (
                winner_html,
                df,
                fig,
                radar_fig,
                gr.update(value=c1, visible=bool(c1)),
                gr.update(value=c2, visible=bool(c2)),
                gr.update(value=c3, visible=bool(c3)),
            )

        def handle_replay_select(run_id: str | None) -> tuple[Any, str]:
            if not run_id:
                return gr.update(minimum=0, maximum=1, value=0), render_turn_feed([])
            details = store.get_run_details(run_id)
            if not details or not details["turns"]:
                return gr.update(minimum=0, maximum=1, value=0), render_turn_feed([])
            parsed = [TurnRecord.model_validate(t) for t in details["turns"]]
            return gr.update(minimum=1, maximum=len(parsed), value=len(parsed)), render_turn_feed(parsed)

        def handle_replay_step(run_id: str | None, step: int) -> str:
            if not run_id:
                return render_turn_feed([])
            details = store.get_run_details(run_id)
            if not details or not details["turns"]:
                return render_turn_feed([])
            parsed = [TurnRecord.model_validate(t) for t in details["turns"]]
            return render_turn_feed(parsed[: max(0, int(step))])

        def handle_select_latest_two() -> list[str]:
            return [row["run_id"] for row in store.list_runs(limit=2)]

        def handle_save_preset(
            p_name: str,
            r_name: str,
            prob: str,
            crit: str,
            mode: str,
            workers_cap: int,
            rounds_per_iter: int,
            m_leader: str,
            m_w1: str,
            m_w2: str,
            m_chal: str,
            iters: int,
            budget: float,
            early_stop: bool,
        ) -> tuple[Any, str]:
            cleaned = (p_name or "").strip()
            if not cleaned:
                return gr.update(), "_Enter a Preset Name first._"
            store.save_preset(
                cleaned,
                {
                    "run_name": r_name,
                    "problem_statement": prob,
                    "success_criteria": crit,
                    "team_mode": mode,
                    "max_workers": int(workers_cap),
                    "discussion_rounds": int(rounds_per_iter),
                    "leader_model": m_leader,
                    "worker_1_model": m_w1,
                    "worker_2_model": m_w2,
                    "challenger_model": m_chal,
                    "max_iterations": int(iters),
                    "max_budget_usd": float(budget or 0.0),
                    "early_stopping": bool(early_stop),
                },
            )
            return gr.update(choices=store.list_presets(), value=cleaned), f"Saved preset `{cleaned}`."

        def handle_load_preset(p_name: str | None) -> tuple[Any, ...]:
            if not p_name:
                return (*([gr.update()] * 14), "_Select a preset to load._")
            data = store.get_preset(p_name)
            if not data:
                return (*([gr.update()] * 14), f"_Preset `{p_name}` not found._")
            return (
                data.get("run_name", gr.update()),
                data.get("problem_statement", gr.update()),
                data.get("success_criteria", gr.update()),
                data.get("team_mode", gr.update()),
                data.get("max_workers", gr.update()),
                data.get("discussion_rounds", gr.update()),
                data.get("leader_model", gr.update()),
                data.get("worker_1_model", gr.update()),
                data.get("worker_2_model", gr.update()),
                data.get("challenger_model", gr.update()),
                data.get("max_iterations", gr.update()),
                data.get("max_budget_usd", gr.update()),
                data.get("early_stopping", gr.update()),
                p_name,
                f"Loaded preset `{p_name}`.",
            )

        def handle_delete_preset(p_name: str | None) -> tuple[Any, str]:
            if not p_name:
                return gr.update(), "_Select a preset to delete._"
            store.delete_preset(p_name)
            return gr.update(choices=store.list_presets(), value=None), f"Deleted preset `{p_name}`."

        def handle_load_run_notes(run_id: str | None) -> tuple[str, str, str]:
            if not run_id:
                return "", "", ""
            details = store.get_run_details(run_id)
            if not details:
                return "", "", ""
            run_row = details["run"]
            return str(run_row.get("tags") or ""), str(run_row.get("notes") or ""), ""

        def handle_save_run_notes(
            run_id: str | None,
            tags: str,
            notes: str,
            selected_compare: list[str] | None,
        ) -> tuple[str, Any, Any, Any, Any, Any, Any, Any]:
            if not run_id:
                return (
                    "_Select a run above first._",
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                    gr.update(),
                )
            store.update_run_metadata(run_id, tags=tags, notes=notes)
            winner_html, df, fig, radar_fig, c1, c2, c3 = handle_compare_change(selected_compare)
            return f"Saved tags & notes for `{run_id}`.", winner_html, df, fig, radar_fig, c1, c2, c3

        sync_models_btn.click(
            fn=handle_sync_models,
            inputs=[model_filter, leader_model, worker_1_model, worker_2_model, challenger_model],
            outputs=[
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
                catalog_state,
                catalog_status,
            ],
        )
        model_filter.change(
            fn=handle_filter_models,
            inputs=[
                model_filter,
                catalog_state,
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
            ],
            outputs=[
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
                catalog_state,
                catalog_status,
            ],
        )
        start_btn.click(
            fn=handle_start,
            inputs=[
                session_id_state,
                run_name,
                problem_statement,
                success_criteria,
                team_mode,
                max_workers,
                discussion_rounds,
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
                max_iterations,
                max_budget_usd,
                repeat_runs,
                early_stopping,
                turn_filter,
            ],
            outputs=[
                sticky_header,
                status_banner,
                live_feed,
                blackboard_view,
                blackboard_diff,
                timeline_slider,
                kpi_html,
                tokens_plot,
                pulse_plot,
                agent_cost_plot,
                agent_latency_plot,
                agent_summary_table,
                iteration_summary_table,
                issue_tracker_table,
                turns_state,
                blackboards_state,
                compare_selector,
                export_run_selector,
                replay_run_selector,
                start_btn,
            ],
            show_progress="hidden",
        )
        theme_toggle.change(
            fn=None,
            inputs=[theme_toggle],
            outputs=[],
            js="(v) => { document.body.classList.toggle('ar-light-theme', !!v); }",
        )
        turn_filter.change(
            fn=handle_filter_turns,
            inputs=[turn_filter, turns_state],
            outputs=[live_feed],
        )
        stop_btn.click(fn=handle_stop, inputs=[session_id_state], outputs=[status_banner])
        hitl_btn.click(
            fn=handle_hitl,
            inputs=[session_id_state, hitl_input],
            outputs=[hitl_input, hitl_status],
        )
        timeline_slider.change(
            fn=handle_timeline,
            inputs=[timeline_slider, blackboards_state],
            outputs=[blackboard_view, blackboard_diff],
        )
        refresh_runs_btn.click(
            fn=handle_refresh_runs,
            inputs=[],
            outputs=[compare_selector, export_run_selector, replay_run_selector],
        )
        select_latest_btn.click(
            fn=handle_select_latest_two,
            inputs=[],
            outputs=[compare_selector],
        )
        clear_compare_btn.click(
            fn=lambda: [],
            inputs=[],
            outputs=[compare_selector],
        )
        compare_selector.change(
            fn=handle_compare_change,
            inputs=[compare_selector],
            outputs=[
                compare_winner_html,
                compare_table,
                compare_plot,
                compare_radar_plot,
                compare_col_1,
                compare_col_2,
                compare_col_3,
            ],
        )
        replay_run_selector.change(
            fn=handle_replay_select,
            inputs=[replay_run_selector],
            outputs=[replay_slider, replay_feed],
        )
        replay_slider.change(
            fn=handle_replay_step,
            inputs=[replay_run_selector, replay_slider],
            outputs=[replay_feed],
        )
        export_btn.click(
            fn=lambda rid, fmt, inc, reas, eu: handle_export(
                rid, fmt or "md", bool(inc), bool(reas), bool(eu)
            ),
            inputs=[
                export_run_selector,
                export_format,
                export_include_text,
                export_include_reasoning,
                export_eu_csv,
            ],
            outputs=[export_file, export_status],
        )
        save_preset_btn.click(
            fn=handle_save_preset,
            inputs=[
                preset_name_input,
                run_name,
                problem_statement,
                success_criteria,
                team_mode,
                max_workers,
                discussion_rounds,
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
                max_iterations,
                max_budget_usd,
                early_stopping,
            ],
            outputs=[preset_dropdown, preset_status],
        )
        load_preset_btn.click(
            fn=handle_load_preset,
            inputs=[preset_dropdown],
            outputs=[
                run_name,
                problem_statement,
                success_criteria,
                team_mode,
                max_workers,
                discussion_rounds,
                leader_model,
                worker_1_model,
                worker_2_model,
                challenger_model,
                max_iterations,
                max_budget_usd,
                early_stopping,
                preset_name_input,
                preset_status,
            ],
        )
        delete_preset_btn.click(
            fn=handle_delete_preset,
            inputs=[preset_dropdown],
            outputs=[preset_dropdown, preset_status],
        )
        export_run_selector.change(
            fn=handle_load_run_notes,
            inputs=[export_run_selector],
            outputs=[notes_tags_input, notes_body_input, notes_status],
        )
        save_notes_btn.click(
            fn=handle_save_run_notes,
            inputs=[export_run_selector, notes_tags_input, notes_body_input, compare_selector],
            outputs=[
                notes_status,
                compare_winner_html,
                compare_table,
                compare_plot,
                compare_radar_plot,
                compare_col_1,
                compare_col_2,
                compare_col_3,
            ],
        )

    return demo


def main() -> None:
    """Launch the Agent Room Gradio server."""
    demo = build_app()
    launch_kwargs: dict[str, Any] = {
        "server_name": "127.0.0.1",
        "server_port": 7860,
        "inbrowser": False,
    }
    launch_sig = inspect.signature(demo.launch)
    blocks_sig = inspect.signature(gr.Blocks.__init__)
    if "css" not in blocks_sig.parameters and "css" in launch_sig.parameters:
        launch_kwargs["css"] = CUSTOM_CSS
    if "theme" not in blocks_sig.parameters and "theme" in launch_sig.parameters:
        launch_kwargs["theme"] = _default_theme()
    demo.queue().launch(**launch_kwargs)


if __name__ == "__main__":
    main()
