"""Gradio web interface for Agent Room (3 tabs: Live Room, Telemetry, Benchmark)."""

from __future__ import annotations

import inspect
import sys
import threading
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
    build_agent_cost_latency_chart,
    build_challenger_pulse_chart,
    build_comparison_outputs,
    build_tokens_chart,
    empty_figure,
    format_run_choices,
    render_blackboard_markdown,
    render_kpi_cards,
    render_turn_feed,
)

__all__ = [
    "build_app",
    "build_comparison_outputs",
    "main",
    "render_blackboard_markdown",
    "render_kpi_cards",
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

        with gr.Tabs():
            # Tab 1: Live Room (Control & Discussion)
            with gr.Tab("Live Room"):
                with gr.Row():
                    with gr.Column(scale=4):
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
                        early_stopping = gr.Checkbox(
                            label="Early Stopping (stop if Challenger returns APPROVE and severity <= 1)",
                            value=False,
                        )

                        with gr.Row():
                            start_btn = gr.Button("Start", variant="primary")
                            stop_btn = gr.Button("Stop / Abort", variant="stop")

                        status_banner = gr.Markdown("**Status:** Idle")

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

            # Tab 2: Live Telemetry & Analytics
            with gr.Tab("Live Telemetry & Analytics"):
                kpi_html = gr.HTML(value=render_kpi_cards(None))
                with gr.Row():
                    tokens_plot = gr.Plot(value=build_tokens_chart([]))
                    pulse_plot = gr.Plot(value=build_challenger_pulse_chart([]))
                agent_cost_plot = gr.Plot(value=build_agent_cost_latency_chart([]))

            # Tab 3: Benchmark & Compare Runs
            with gr.Tab("Benchmark & Compare Runs"):
                with gr.Row():
                    compare_selector = gr.Dropdown(
                        label="Select Saved Runs to Compare (2–3 recommended)",
                        choices=initial_choices,
                        multiselect=True,
                        scale=5,
                    )
                    refresh_runs_btn = gr.Button("Refresh Runs", scale=1)

                compare_table = gr.Dataframe(label="Comparison Table", interactive=False)
                compare_plot = gr.Plot(
                    value=empty_figure(
                        "Run Comparison: Severity & Cumulative Cost",
                        "Select 1–3 runs to compare",
                    )
                )

                gr.Markdown("### Final Blackboard Solutions (Side-by-Side)")
                with gr.Row():
                    compare_col_1 = gr.Markdown("_Select a run to inspect its final Blackboard._")
                    compare_col_2 = gr.Markdown("_Select a second run to compare._")
                    compare_col_3 = gr.Markdown("_Select a third run to compare._")

                gr.Markdown("### Raw Data Export")
                with gr.Row():
                    export_run_selector = gr.Dropdown(
                        label="Run to Export",
                        choices=initial_choices,
                        scale=4,
                    )
                    export_include_text = gr.Checkbox(
                        label="Include message text in CSV",
                        value=False,
                        scale=2,
                    )
                    export_csv_btn = gr.Button("Export CSV", scale=1)
                    export_jsonl_btn = gr.Button("Export JSONL", scale=1)
                export_file = gr.File(label="Download Export")
                export_status = gr.Markdown("")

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
            early_stop: bool,
        ) -> AsyncGenerator[tuple[Any, ...], None]:
            if not (problem or "").strip():
                yield (
                    "**Status:** Please enter a Problem Statement before starting.",
                    render_turn_feed([]),
                    render_blackboard_markdown(None),
                    gr.update(minimum=0, maximum=1, value=0),
                    render_kpi_cards(None),
                    build_tokens_chart([]),
                    build_challenger_pulse_chart([]),
                    build_agent_cost_latency_chart([]),
                    [],
                    {},
                    gr.update(),
                    gr.update(),
                )
                return

            config = RunConfig(
                name=(name or "Untitled Benchmark Run").strip(),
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

            control = RunControl()
            _register_control(session_id, control)

            turns: list[TurnRecord] = []
            bb_map: dict[int, BlackboardState] = {}
            latest_bb: BlackboardState | None = None
            max_iter_seen = 0
            last_summary: RunSummary | None = None

            try:
                async for event in run_room(config=config, control=control, store=store):
                    last_summary = event.summary
                    if event.turn is not None:
                        turns.append(event.turn)
                    if event.blackboard is not None:
                        bb_map[event.blackboard.iteration] = event.blackboard
                        latest_bb = event.blackboard
                        max_iter_seen = max(max_iter_seen, event.blackboard.iteration)

                    choices_update = (
                        gr.update(choices=format_run_choices(store))
                        if event.event_type == "run_finished"
                        else gr.update()
                    )
                    yield (
                        f"**Status:** {event.message}",
                        render_turn_feed(turns),
                        render_blackboard_markdown(latest_bb),
                        gr.update(minimum=0, maximum=max(1, max_iter_seen), value=max_iter_seen),
                        render_kpi_cards(last_summary),
                        build_tokens_chart(turns),
                        build_challenger_pulse_chart(turns),
                        build_agent_cost_latency_chart(turns),
                        [t.model_dump() for t in turns],
                        {str(k): v.model_dump() for k, v in bb_map.items()},
                        choices_update,
                        choices_update,
                    )
            finally:
                _clear_control(session_id, control)

        def handle_stop(session_id: str) -> str:
            control = _get_control(session_id)
            if control is None:
                return "**Status:** No active run to stop."
            control.request_stop()
            return "**Status:** Stop requested — halting gracefully after the current call..."

        def handle_hitl(session_id: str, message: str) -> tuple[str, str]:
            cleaned = (message or "").strip()
            if not cleaned:
                return "", "_Enter a message before injecting._"
            control = _get_control(session_id)
            if control is None:
                return message, "_No active run. Start a run first to inject guidance._"
            control.push_human_message(cleaned)
            return "", f"_Queued for next checkpoint: {cleaned}_"

        def handle_timeline(selected_iter: int, bb_dict: dict[str, Any]) -> str:
            if not bb_dict:
                return render_blackboard_markdown(None)
            key = str(int(selected_iter))
            if key in bb_dict:
                return render_blackboard_markdown(bb_dict[key])
            keys = sorted(int(k) for k in bb_dict.keys())
            nearest = max((k for k in keys if k <= int(selected_iter)), default=keys[0])
            return render_blackboard_markdown(bb_dict[str(nearest)])

        def handle_refresh_runs() -> tuple[Any, Any]:
            choices = format_run_choices(store)
            return gr.update(choices=choices), gr.update(choices=choices)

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

        def handle_export(run_id: str | None, fmt: str, include_text: bool = False) -> tuple[str | None, str]:
            if not run_id:
                return None, "_Select a run to export._"
            try:
                path = (
                    store.export_run_csv(run_id, include_text=include_text)
                    if fmt == "csv"
                    else store.export_run_jsonl(run_id)
                )
                return path, f"Exported {fmt.upper()}: `{path}`"
            except Exception as exc:
                return None, f"Export failed: {exc}"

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
                early_stopping,
            ],
            outputs=[
                status_banner,
                live_feed,
                blackboard_view,
                timeline_slider,
                kpi_html,
                tokens_plot,
                pulse_plot,
                agent_cost_plot,
                turns_state,
                blackboards_state,
                compare_selector,
                export_run_selector,
            ],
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
            outputs=[blackboard_view],
        )
        refresh_runs_btn.click(
            fn=handle_refresh_runs,
            inputs=[],
            outputs=[compare_selector, export_run_selector],
        )
        compare_selector.change(
            fn=lambda ids: build_comparison_outputs(ids or [], store),
            inputs=[compare_selector],
            outputs=[compare_table, compare_plot, compare_col_1, compare_col_2, compare_col_3],
        )
        export_csv_btn.click(
            fn=lambda rid, inc: handle_export(rid, "csv", bool(inc)),
            inputs=[export_run_selector, export_include_text],
            outputs=[export_file, export_status],
        )
        export_jsonl_btn.click(
            fn=lambda rid: handle_export(rid, "jsonl"),
            inputs=[export_run_selector],
            outputs=[export_file, export_status],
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
