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

from config import APP_TITLE
from engine import RunControl, run_room
from peer_engine import run_peer_room
from ui.handlers import (
    build_store_handlers,
    handle_filter_models_all,
    handle_filter_turns,
    handle_sync_models_all,
    handle_timeline,
)
from ui.tabs import build_compare_tab, build_live_room_tab, build_telemetry_tab
from schemas import (
    BlackboardState,
    PeerAgentConfig,
    PeerRunConfig,
    RunConfig,
    RunSummary,
    TurnRecord,
)
from telemetry import TelemetryStore
from ui import (
    CUSTOM_CSS,
    build_agent_cost_chart,
    build_agent_latency_chart,
    build_agent_summary_table,
    build_comparison_outputs,
    build_issue_tracker_table,
    build_iteration_summary_table,
    build_pulse_or_peer_chart,
    build_tokens_chart,
    format_run_choices,
    render_blackboard_diff,
    render_blackboard_markdown,
    render_kpi_cards,
    render_peer_summary_markdown,
    render_run_header,
    render_status_banner,
    render_turn_feed,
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

        gr.HTML(
            """
            <div class="ar-header">
              <h1>Agent Room — Multi-Agent Discussion &amp; Benchmark Lab</h1>
              <p>Observe emergent model dynamics, enforce a locked Red Team Challenger, and capture atomic OpenRouter telemetry in SQLite.</p>
            </div>
            """
        )

        sticky_header_kwargs: dict[str, Any] = {"value": render_run_header(None)}
        if "js_on_load" in inspect.signature(gr.HTML.__init__).parameters:
            sticky_header_kwargs["js_on_load"] = _ELAPSED_TIMER_JS
        sticky_header = gr.HTML(**sticky_header_kwargs)

        with gr.Tabs():
            t1 = build_live_room_tab(store)
            t2 = build_telemetry_tab(initial_choices)
            t3 = build_compare_tab(initial_choices)

        preset_dropdown = t1["preset_dropdown"]
        load_preset_btn = t1["load_preset_btn"]
        delete_preset_btn = t1["delete_preset_btn"]
        preset_name_input = t1["preset_name_input"]
        save_preset_btn = t1["save_preset_btn"]
        preset_status = t1["preset_status"]
        run_name = t1["run_name"]
        problem_statement = t1["problem_statement"]
        success_criteria = t1["success_criteria"]
        room_mode = t1["room_mode"]
        team_config_group = t1["team_config_group"]
        team_models_group = t1["team_models_group"]
        team_run_opts_group = t1["team_run_opts_group"]
        peer_config_group = t1["peer_config_group"]
        peer_1_name = t1["peer_1_name"]
        peer_1_perspective = t1["peer_1_perspective"]
        peer_1_model = t1["peer_1_model"]
        peer_2_name = t1["peer_2_name"]
        peer_2_perspective = t1["peer_2_perspective"]
        peer_2_model = t1["peer_2_model"]
        peer_3_name = t1["peer_3_name"]
        peer_3_perspective = t1["peer_3_perspective"]
        peer_3_model = t1["peer_3_model"]
        peer_summarizer_model = t1["peer_summarizer_model"]
        peer_rounds = t1["peer_rounds"]
        peer_seed = t1["peer_seed"]
        peer_attribution_check = t1["peer_attribution_check"]
        peer_chronicle_every_n = t1["peer_chronicle_every_n"]
        peer_chronicle_max_tokens = t1["peer_chronicle_max_tokens"]
        peer_chronicle_model = t1["peer_chronicle_model"]
        peer_enable_rollup = t1["peer_enable_rollup"]
        peer_summary_view = t1["peer_summary_view"]
        team_mode = t1["team_mode"]
        max_workers = t1["max_workers"]
        discussion_rounds = t1["discussion_rounds"]
        model_filter = t1["model_filter"]
        model_search = t1["model_search"]
        sync_models_btn = t1["sync_models_btn"]
        catalog_status = t1["catalog_status"]
        leader_model = t1["leader_model"]
        worker_1_model = t1["worker_1_model"]
        worker_2_model = t1["worker_2_model"]
        challenger_model = t1["challenger_model"]
        max_iterations = t1["max_iterations"]
        max_budget_usd = t1["max_budget_usd"]
        repeat_runs = t1["repeat_runs"]
        early_stopping = t1["early_stopping"]
        plateau_early_stop = t1["plateau_early_stop"]
        reasoning_effort = t1["reasoning_effort"]
        start_btn = t1["start_btn"]
        stop_btn = t1["stop_btn"]
        status_banner = t1["status_banner"]
        hitl_input = t1["hitl_input"]
        hitl_btn = t1["hitl_btn"]
        hitl_status = t1["hitl_status"]
        turn_filter = t1["turn_filter"]
        live_feed = t1["live_feed"]
        timeline_slider = t1["timeline_slider"]
        blackboard_view = t1["blackboard_view"]
        blackboard_diff = t1["blackboard_diff"]

        telemetry_run_selector = t2["telemetry_run_selector"]
        load_telemetry_btn = t2["load_telemetry_btn"]
        generate_png_btn = t2["generate_png_btn"]
        telemetry_active_banner = t2["telemetry_active_banner"]
        telemetry_png_file = t2["telemetry_png_file"]
        kpi_html = t2["kpi_html"]
        telemetry_warnings_html = t2["telemetry_warnings_html"]
        tokens_plot = t2["tokens_plot"]
        pulse_plot = t2["pulse_plot"]
        agent_cost_plot = t2["agent_cost_plot"]
        agent_latency_plot = t2["agent_latency_plot"]
        agent_summary_table = t2["agent_summary_table"]
        iteration_summary_table = t2["iteration_summary_table"]
        issue_tracker_table = t2["issue_tracker_table"]
        repetition_plot = t2["repetition_plot"]
        telemetry_agent_filter = t2["telemetry_agent_filter"]
        download_discussion_md_btn = t2["download_discussion_md_btn"]
        discussion_md_file = t2["discussion_md_file"]
        telemetry_md_log = t2["telemetry_md_log"]

        compare_selector = t3["compare_selector"]
        select_latest_btn = t3["select_latest_btn"]
        clear_compare_btn = t3["clear_compare_btn"]
        refresh_runs_btn = t3["refresh_runs_btn"]
        compare_winner_html = t3["compare_winner_html"]
        compare_table = t3["compare_table"]
        compare_plot = t3["compare_plot"]
        compare_radar_plot = t3["compare_radar_plot"]
        compare_col_1 = t3["compare_col_1"]
        compare_col_2 = t3["compare_col_2"]
        compare_col_3 = t3["compare_col_3"]
        export_run_selector = t3["export_run_selector"]
        export_format = t3["export_format"]
        export_btn = t3["export_btn"]
        export_include_text = t3["export_include_text"]
        export_include_reasoning = t3["export_include_reasoning"]
        export_eu_csv = t3["export_eu_csv"]
        export_file = t3["export_file"]
        export_status = t3["export_status"]
        notes_tags_input = t3["notes_tags_input"]
        notes_body_input = t3["notes_body_input"]
        save_notes_btn = t3["save_notes_btn"]
        notes_status = t3["notes_status"]
        replay_run_selector = t3["replay_run_selector"]
        replay_slider = t3["replay_slider"]
        replay_feed = t3["replay_feed"]
        refresh_leaderboard_btn = t3["refresh_leaderboard_btn"]
        leaderboard_table = t3["leaderboard_table"]
        run_mode_filter = t3["run_mode_filter"]
        confirm_delete_chk = t3["confirm_delete_chk"]
        delete_run_btn = t3["delete_run_btn"]
        delete_status = t3["delete_status"]
        bench_preset = t3["bench_preset"]
        bench_repeats = t3["bench_repeats"]
        bench_budget = t3["bench_budget"]
        bench_tests = t3["bench_tests"]
        bench_dry_run_btn = t3["bench_dry_run_btn"]
        bench_run_btn = t3["bench_run_btn"]
        bench_output = t3["bench_output"]
        judge_run_selector = t3["judge_run_selector"]
        judge_model_input = t3["judge_model_input"]
        run_judge_btn = t3["run_judge_btn"]
        judge_output = t3["judge_output"]

        def _parse_reasoning_profile(choice: str | None) -> dict[str, Any] | None:
            if choice == "low":
                return {"effort": "low", "exclude": False}
            if choice == "medium":
                return {"effort": "medium", "exclude": False}
            if choice == "cap_2000":
                return {"max_tokens": 2000, "exclude": False}
            return None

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
            plateau_rounds: int = 0,
            reasoning_choice: str = "default",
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
                    build_pulse_or_peer_chart([]),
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

            leader_id = (m_leader or "").strip()
            worker_1_id = (m_w1 or "").strip()
            worker_2_id = (m_w2 or "").strip()
            challenger_id = (m_chal or "").strip()
            missing_roles = [
                label
                for label, val in (
                    ("Leader", leader_id),
                    ("Worker 1", worker_1_id),
                    ("Worker 2", worker_2_id),
                    ("Challenger", challenger_id),
                )
                if not val
            ]
            if missing_roles:
                yield (
                    render_run_header(None),
                    render_status_banner(
                        "Please select or paste a model ID for: "
                        + ", ".join(missing_roles)
                        + " (click Sync OpenRouter Models first).",
                        state="error",
                    ),
                    render_turn_feed([], role_filter=active_filter or "all"),
                    render_blackboard_markdown(None),
                    render_blackboard_diff(None, None),
                    gr.update(minimum=0, maximum=1, value=0),
                    render_kpi_cards(None),
                    build_tokens_chart([]),
                    build_pulse_or_peer_chart([]),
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
                "active_model": leader_id,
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
                build_pulse_or_peer_chart([]),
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
                    p_stop = int(plateau_rounds or 0)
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
                        plateau_early_stop_rounds=p_stop if p_stop >= 2 else None,
                        reasoning_profile=_parse_reasoning_profile(reasoning_choice),
                        leader_model=leader_id,
                        worker_models=[worker_1_id, worker_2_id],
                        challenger_model=challenger_id,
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
                            build_pulse_or_peer_chart(turns),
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

        handlers = build_store_handlers(store)
        handle_load_telemetry_run = handlers["handle_load_telemetry_run"]
        handle_filter_saved_discussion = handlers["handle_filter_saved_discussion"]
        handle_download_discussion_md = handlers["handle_download_discussion_md"]
        handle_generate_png_report = handlers["handle_generate_png_report"]
        handle_refresh_leaderboard = handlers["handle_refresh_leaderboard"]
        handle_refresh_runs = handlers["handle_refresh_runs"]
        handle_delete_run = handlers["handle_delete_run"]
        handle_bench_dry_run = handlers["handle_bench_dry_run"]
        handle_bench_run_batch = handlers["handle_bench_run_batch"]
        handle_run_blind_judge = handlers["handle_run_blind_judge"]
        handle_export = handlers["handle_export"]
        handle_compare_change = handlers["handle_compare_change"]
        handle_replay_select = handlers["handle_replay_select"]
        handle_replay_step = handlers["handle_replay_step"]
        handle_select_latest_two = handlers["handle_select_latest_two"]
        handle_save_preset = handlers["handle_save_preset"]
        handle_load_preset = handlers["handle_load_preset"]
        handle_delete_preset = handlers["handle_delete_preset"]
        handle_load_run_notes = handlers["handle_load_run_notes"]
        handle_save_run_notes = handlers["handle_save_run_notes"]

        def handle_room_mode_change(selected_mode: str) -> tuple[Any, Any, Any, Any]:
            is_peer = selected_mode == "peer"
            return (
                gr.update(visible=not is_peer),
                gr.update(visible=not is_peer),
                gr.update(visible=not is_peer),
                gr.update(visible=is_peer),
            )

        async def handle_start_dispatch(
            selected_room_mode: str,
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
            p1_name: str,
            p1_persp: str,
            p1_model: str,
            p2_name: str,
            p2_persp: str,
            p2_model: str,
            p3_name: str,
            p3_persp: str,
            p3_model: str,
            p_sum_model: str,
            p_rounds: int,
            p_seed_raw: str,
            p_attr_check: bool,
            p_chr_every_n: int = 0,
            p_chr_max_tokens: int = 600,
            p_chr_model: str | None = None,
            p_chr_rollup: bool = True,
            plateau_rounds: int = 0,
            reasoning_choice: str = "default",
        ) -> AsyncGenerator[tuple[Any, ...], None]:
            if selected_room_mode != "peer":
                async for out in handle_start(
                    session_id,
                    name,
                    problem,
                    criteria,
                    mode,
                    workers_cap,
                    rounds_per_iter,
                    m_leader,
                    m_w1,
                    m_w2,
                    m_chal,
                    iters,
                    budget,
                    repeats,
                    early_stop,
                    active_filter,
                    plateau_rounds,
                    reasoning_choice,
                ):
                    yield (*out, gr.update())
                return

            topic_text = (problem or "").strip()
            p1_mid = (p1_model or "").strip()
            p2_mid = (p2_model or "").strip()
            p3_mid = (p3_model or "").strip()
            sum_mid = (p_sum_model or "").strip()
            missing: list[str] = []
            if not topic_text:
                missing.append("Topic (Problem Statement)")
            if not p1_mid:
                missing.append("Peer 1 Model")
            if not p2_mid:
                missing.append("Peer 2 Model")
            if not sum_mid:
                missing.append("Neutral Summarizer Model")
            if missing:
                yield (
                    render_run_header(None),
                    render_status_banner(
                        "Peer Discussion requires: " + ", ".join(missing) + ".",
                        state="error",
                    ),
                    render_turn_feed([], role_filter=active_filter or "all"),
                    render_blackboard_markdown(None),
                    render_blackboard_diff(None, None),
                    gr.update(minimum=0, maximum=1, value=0),
                    render_kpi_cards(None),
                    build_tokens_chart([]),
                    build_pulse_or_peer_chart([]),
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
                    render_peer_summary_markdown(None),
                )
                return

            parsed_seed: int | None = None
            if (p_seed_raw or "").strip():
                try:
                    parsed_seed = int(p_seed_raw.strip())
                except ValueError:
                    parsed_seed = None

            peers = [
                PeerAgentConfig(
                    name=(p1_name or "Thinker A").strip() or "Thinker A",
                    model_id=p1_mid,
                    perspective=(p1_persp or "").strip(),
                ),
                PeerAgentConfig(
                    name=(p2_name or "Thinker B").strip() or "Thinker B",
                    model_id=p2_mid,
                    perspective=(p2_persp or "").strip(),
                ),
            ]
            if p3_mid:
                peers.append(
                    PeerAgentConfig(
                        name=(p3_name or "Thinker C").strip() or "Thinker C",
                        model_id=p3_mid,
                        perspective=(p3_persp or "").strip(),
                    )
                )

            chr_n = int(p_chr_every_n or 0)
            cfg = PeerRunConfig(
                name=(name or "Untitled Peer Discussion").strip(),
                topic=topic_text,
                context=(criteria or "").strip(),
                peers=peers,
                num_rounds=int(p_rounds or 5),
                random_seed=parsed_seed,
                summarizer_model_id=sum_mid,
                enable_attribution_check=bool(p_attr_check),
                chronicle_every_n_rounds=chr_n if chr_n >= 2 else None,
                chronicle_model_id=(p_chr_model or "").strip() or None,
                chronicle_max_tokens=int(p_chr_max_tokens or 600),
                enable_final_chronicle_rollup=bool(p_chr_rollup) if chr_n >= 2 else False,
                reasoning_profile=_parse_reasoning_profile(reasoning_choice),
                max_budget_usd=float(budget or 0.0),
            )
            control = RunControl()
            _register_control(session_id, control)
            turns: list[TurnRecord] = []
            run_start_ts = time.monotonic()
            role_filter = active_filter or "all"
            summary_md = ""
            attributions: list[dict[str, Any]] = []
            active_step: dict[str, Any] | None = None

            try:
                async for event in run_peer_room(cfg, control, store=store):
                    if event.turn is not None:
                        turns.append(event.turn)
                    if event.event_type == "status" and event.meta.get("active_agent"):
                        active_step = dict(event.meta)
                    elif event.event_type in {"turn", "run_finished"}:
                        active_step = None
                    if event.meta.get("peer_summary_md"):
                        summary_md = str(event.meta["peer_summary_md"])
                    if event.meta.get("attributions") is not None:
                        attributions = list(event.meta["attributions"])

                    is_done = event.event_type == "run_finished"
                    state_str = event.summary.status if is_done else "running"
                    choices_update = gr.update(choices=format_run_choices(store)) if is_done else gr.update()
                    btn_update = (
                        gr.update(interactive=True, value="Start")
                        if is_done
                        else gr.update(interactive=False, value="Processing...")
                    )
                    yield (
                        render_run_header(
                            event.summary,
                            run_name=cfg.name,
                            elapsed_s=time.monotonic() - run_start_ts,
                            max_budget_usd=cfg.max_budget_usd,
                        ),
                        render_status_banner(
                            event.message,
                            state=state_str,
                            active_step=active_step,
                        ),
                        render_turn_feed(turns, active_step=active_step, role_filter=role_filter),
                        render_blackboard_markdown(None),
                        render_blackboard_diff(None, None),
                        gr.update(minimum=0, maximum=1, value=0),
                        render_kpi_cards(event.summary),
                        build_tokens_chart(turns),
                        build_pulse_or_peer_chart(turns),
                        build_agent_cost_chart(turns),
                        build_agent_latency_chart(turns),
                        build_agent_summary_table(turns),
                        build_iteration_summary_table(turns),
                        build_issue_tracker_table([]),
                        [t.model_dump() for t in turns],
                        {},
                        choices_update,
                        choices_update,
                        choices_update,
                        btn_update,
                        render_peer_summary_markdown(summary_md, attributions),
                    )
            finally:
                _clear_control(session_id, control)

        room_mode.change(
            fn=handle_room_mode_change,
            inputs=[room_mode],
            outputs=[
                team_config_group,
                team_models_group,
                team_run_opts_group,
                peer_config_group,
            ],
        )

        _all_model_dropdowns = [
            leader_model,
            worker_1_model,
            worker_2_model,
            challenger_model,
            peer_1_model,
            peer_2_model,
            peer_3_model,
            peer_summarizer_model,
            peer_chronicle_model,
        ]
        _filter_outputs = [*_all_model_dropdowns, catalog_state, catalog_status]
        sync_models_btn.click(
            fn=handle_sync_models_all,
            inputs=[model_filter, model_search, *_all_model_dropdowns],
            outputs=_filter_outputs,
        )
        _filter_inputs = [model_filter, catalog_state, model_search, *_all_model_dropdowns]
        model_filter.change(
            fn=handle_filter_models_all,
            inputs=_filter_inputs,
            outputs=_filter_outputs,
        )
        model_search.submit(
            fn=handle_filter_models_all,
            inputs=_filter_inputs,
            outputs=_filter_outputs,
        )
        model_search.change(
            fn=handle_filter_models_all,
            inputs=_filter_inputs,
            outputs=_filter_outputs,
        )
        def _sync_latest_telemetry_selector() -> tuple[Any, str]:
            import html as _html

            choices = format_run_choices(store)
            latest_runs = store.list_runs(limit=1)
            if not latest_runs:
                return (
                    gr.update(choices=choices),
                    '<div class="ar-chip" style="margin-bottom:8px;">Showing: <strong>Live Run</strong> (none saved)</div>',
                )
            row = latest_runs[0]
            rid = str(row.get("run_id", ""))
            r_name = _html.escape(str(row.get("name", rid)))
            r_mode = _html.escape(str(row.get("room_mode") or row.get("team_mode") or "team"))
            r_status = _html.escape(str(row.get("status", "completed")))
            banner = (
                f'<div class="ar-chip" style="margin-bottom:8px;">'
                f'Showing: <strong>{r_name}</strong> '
                f'[<code>{_html.escape(rid)}</code>] · {r_mode} · {r_status}'
                f'</div>'
            )
            return gr.update(choices=choices, value=rid), banner

        start_btn.click(
            fn=handle_start_dispatch,
            inputs=[
                room_mode,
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
                peer_1_name,
                peer_1_perspective,
                peer_1_model,
                peer_2_name,
                peer_2_perspective,
                peer_2_model,
                peer_3_name,
                peer_3_perspective,
                peer_3_model,
                peer_summarizer_model,
                peer_rounds,
                peer_seed,
                peer_attribution_check,
                peer_chronicle_every_n,
                peer_chronicle_max_tokens,
                peer_chronicle_model,
                peer_enable_rollup,
                plateau_early_stop,
                reasoning_effort,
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
                peer_summary_view,
            ],
            show_progress="hidden",
        ).then(
            fn=_sync_latest_telemetry_selector,
            inputs=[],
            outputs=[telemetry_run_selector, telemetry_active_banner],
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
        _telemetry_outputs = [
            telemetry_active_banner,
            kpi_html,
            telemetry_warnings_html,
            tokens_plot,
            pulse_plot,
            agent_cost_plot,
            agent_latency_plot,
            agent_summary_table,
            iteration_summary_table,
            issue_tracker_table,
            repetition_plot,
            telemetry_agent_filter,
            telemetry_md_log,
        ]
        load_telemetry_btn.click(
            fn=handle_load_telemetry_run,
            inputs=[telemetry_run_selector],
            outputs=_telemetry_outputs,
        )
        telemetry_run_selector.change(
            fn=handle_load_telemetry_run,
            inputs=[telemetry_run_selector],
            outputs=_telemetry_outputs,
        )
        telemetry_agent_filter.change(
            fn=handle_filter_saved_discussion,
            inputs=[telemetry_run_selector, telemetry_agent_filter],
            outputs=[telemetry_md_log],
        )
        download_discussion_md_btn.click(
            fn=handle_download_discussion_md,
            inputs=[telemetry_run_selector, telemetry_agent_filter],
            outputs=[discussion_md_file],
        )
        generate_png_btn.click(
            fn=handle_generate_png_report,
            inputs=[telemetry_run_selector],
            outputs=[telemetry_png_file],
        )
        _all_run_selectors = [
            compare_selector,
            export_run_selector,
            replay_run_selector,
            telemetry_run_selector,
            judge_run_selector,
        ]
        refresh_runs_btn.click(
            fn=handle_refresh_runs,
            inputs=[run_mode_filter],
            outputs=_all_run_selectors,
        )
        run_mode_filter.change(
            fn=handle_refresh_runs,
            inputs=[run_mode_filter],
            outputs=_all_run_selectors,
        )
        delete_run_btn.click(
            fn=handle_delete_run,
            inputs=[export_run_selector, confirm_delete_chk, run_mode_filter],
            outputs=[*_all_run_selectors, confirm_delete_chk, delete_status],
        )
        bench_dry_run_btn.click(
            fn=handle_bench_dry_run,
            inputs=[bench_preset, bench_tests, bench_repeats, bench_budget],
            outputs=[bench_output],
        )
        bench_run_btn.click(
            fn=handle_bench_run_batch,
            inputs=[bench_preset, bench_tests, bench_repeats, bench_budget],
            outputs=[bench_output, leaderboard_table, *_all_run_selectors],
        )
        run_judge_btn.click(
            fn=handle_run_blind_judge,
            inputs=[judge_run_selector, judge_model_input],
            outputs=[judge_output, leaderboard_table],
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
        refresh_leaderboard_btn.click(
            fn=handle_refresh_leaderboard,
            inputs=[],
            outputs=[leaderboard_table],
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
