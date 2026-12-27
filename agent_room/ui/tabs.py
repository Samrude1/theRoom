"""Modular Gradio tab layout builders extracted from ``app.py``."""

from __future__ import annotations

from typing import Any

import gradio as gr

from config import (
    DEFAULT_DISCUSSION_ROUNDS,
    DEFAULT_MAX_BUDGET_USD,
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_MAX_WORKERS,
    MAX_DISCUSSION_ROUNDS,
    MAX_ITERATIONS_LIMIT,
    MAX_WORKERS_LIMIT,
    MIN_WORKERS_LIMIT,
)
from telemetry import TelemetryStore
from ui.charts import (
    build_agent_cost_chart,
    build_agent_latency_chart,
    build_agent_summary_table,
    build_challenger_pulse_chart,
    build_issue_tracker_table,
    build_iteration_summary_table,
    build_repetition_chart,
    build_tokens_chart,
    empty_figure,
)
from ui.renderers import (
    render_blackboard_diff,
    render_blackboard_markdown,
    render_kpi_cards,
    render_peer_summary_markdown,
    render_status_banner,
    render_turn_feed,
    render_winner_banner,
)


def build_live_room_tab(store: TelemetryStore) -> dict[str, Any]:
    """Build Tab 1: Live Room (controls, presets, HITL, discussion feed, Blackboard)."""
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
                room_mode = gr.Radio(
                    label="Room Mode",
                    choices=[
                        ("Team Room (Leader / Workers / Challenger)", "team"),
                        ("Peer Discussion (Role-Free Personas)", "peer"),
                    ],
                    value="team",
                )
                team_config_group = gr.Group(visible=True)
                with team_config_group:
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

                gr.Markdown("#### Model Selection (sync live catalog or paste any OpenRouter model ID)")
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
                model_search = gr.Textbox(
                    label="Search Models",
                    placeholder="e.g., qwen, mistral, gemini, deepseek...",
                    lines=1,
                )
                catalog_status = gr.Markdown(
                    "_No models loaded yet — click **Sync OpenRouter Models** to load the live catalog, or paste any model ID._"
                )
                team_models_group = gr.Group(visible=True)
                with team_models_group:
                    leader_model = gr.Dropdown(
                        label="Leader Model",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    worker_1_model = gr.Dropdown(
                        label="Worker 1 Model",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    worker_2_model = gr.Dropdown(
                        label="Worker 2 Model",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    challenger_model = gr.Dropdown(
                        label="Challenger Model (System-Locked Red Team)",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )

                peer_config_group = gr.Group(visible=False)
                with peer_config_group:
                    gr.Markdown("#### Peer Personas (2 required, 3rd optional)")
                    with gr.Row():
                        peer_1_name = gr.Textbox(label="Peer 1 Name", value="Thinker A", scale=1)
                        peer_1_perspective = gr.Textbox(
                            label="Perspective (optional)",
                            placeholder="e.g., Pragmatic realist",
                            scale=2,
                        )
                    peer_1_model = gr.Dropdown(
                        label="Peer 1 Model",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    with gr.Row():
                        peer_2_name = gr.Textbox(label="Peer 2 Name", value="Thinker B", scale=1)
                        peer_2_perspective = gr.Textbox(
                            label="Perspective (optional)",
                            placeholder="e.g., Ethical skeptic",
                            scale=2,
                        )
                    peer_2_model = gr.Dropdown(
                        label="Peer 2 Model",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    with gr.Row():
                        peer_3_name = gr.Textbox(label="Peer 3 Name (optional)", value="Thinker C", scale=1)
                        peer_3_perspective = gr.Textbox(
                            label="Perspective (optional)",
                            placeholder="e.g., Systems optimist",
                            scale=2,
                        )
                    peer_3_model = gr.Dropdown(
                        label="Peer 3 Model (optional)",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    peer_summarizer_model = gr.Dropdown(
                        label="Neutral Summarizer Model (runs once after final round)",
                        choices=[],
                        value=None,
                        allow_custom_value=True,
                    )
                    with gr.Row():
                        peer_rounds = gr.Slider(
                            label="Peer Rounds (Round 1 = Blind Opening; >20 enables endurance mode)",
                            minimum=2,
                            maximum=100,
                            step=1,
                            value=5,
                            scale=2,
                        )
                        peer_seed = gr.Textbox(
                            label="Random Seed (optional)",
                            placeholder="blank = random",
                            scale=1,
                        )
                    peer_attribution_check = gr.Checkbox(
                        label="Enable Attribution Check (peers verify neutral summary accuracy)",
                        value=False,
                    )
                    with gr.Accordion("Endurance / Chronicle Settings (for >20 rounds)", open=False):
                        with gr.Row():
                            peer_chronicle_every_n = gr.Number(
                                label="Chronicle Every N Rounds (0 = off)",
                                value=0,
                                minimum=0,
                                maximum=50,
                                precision=0,
                            )
                            peer_chronicle_max_tokens = gr.Number(
                                label="Chronicle Max Tokens",
                                value=600,
                                minimum=100,
                                maximum=4096,
                                precision=0,
                            )
                        peer_chronicle_model = gr.Dropdown(
                            label="Chronicle Updater Model (blank = reuse Summarizer)",
                            choices=[],
                            value=None,
                            allow_custom_value=True,
                        )
                        peer_enable_rollup = gr.Checkbox(
                            label="Enable Final Evolution Rollup (1 call over saved chronicles)",
                            value=True,
                        )

                team_run_opts_group = gr.Group(visible=True)
                with team_run_opts_group:
                    with gr.Row():
                        max_iterations = gr.Slider(
                            label="Iterations",
                            minimum=1,
                            maximum=MAX_ITERATIONS_LIMIT,
                            step=1,
                            value=DEFAULT_MAX_ITERATIONS,
                        )
                        repeat_runs = gr.Slider(
                            label="Repeat Runs (Consistency)",
                            minimum=1,
                            maximum=5,
                            step=1,
                            value=1,
                        )
                    early_stopping = gr.Checkbox(
                        label="Early Stopping (Team Room only: APPROVE, severity <= 2, no open issues)",
                        value=False,
                    )
                    plateau_early_stop = gr.Number(
                        label="Plateau Early Stop (iters without severity drop; 0 = off)",
                        value=2,
                        minimum=0,
                        maximum=10,
                        precision=0,
                    )
                reasoning_effort = gr.Dropdown(
                    label="Reasoning Cap (reduces hidden thinking cost & latency)",
                    choices=[
                        ("Model Default", "default"),
                        ("Low Effort (effort=low)", "low"),
                        ("Medium Effort (effort=medium)", "medium"),
                        ("Max 2000 Reasoning Tokens", "cap_2000"),
                    ],
                    value="default",
                )
                max_budget_usd = gr.Number(
                    label="Budget Cap (USD)",
                    value=DEFAULT_MAX_BUDGET_USD,
                    minimum=0.0,
                    precision=4,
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
                                ("Peers", "peer"),
                                ("Summarizer", "summarizer"),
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
                    with gr.Tab("Peer Summary & Audit"):
                        peer_summary_view = gr.Markdown(
                            value=render_peer_summary_markdown(None)
                        )

    return {
        "preset_dropdown": preset_dropdown,
        "load_preset_btn": load_preset_btn,
        "delete_preset_btn": delete_preset_btn,
        "preset_name_input": preset_name_input,
        "save_preset_btn": save_preset_btn,
        "preset_status": preset_status,
        "run_name": run_name,
        "problem_statement": problem_statement,
        "success_criteria": success_criteria,
        "room_mode": room_mode,
        "team_config_group": team_config_group,
        "team_models_group": team_models_group,
        "team_run_opts_group": team_run_opts_group,
        "peer_config_group": peer_config_group,
        "peer_1_name": peer_1_name,
        "peer_1_perspective": peer_1_perspective,
        "peer_1_model": peer_1_model,
        "peer_2_name": peer_2_name,
        "peer_2_perspective": peer_2_perspective,
        "peer_2_model": peer_2_model,
        "peer_3_name": peer_3_name,
        "peer_3_perspective": peer_3_perspective,
        "peer_3_model": peer_3_model,
        "peer_summarizer_model": peer_summarizer_model,
        "peer_rounds": peer_rounds,
        "peer_seed": peer_seed,
        "peer_attribution_check": peer_attribution_check,
        "peer_chronicle_every_n": peer_chronicle_every_n,
        "peer_chronicle_max_tokens": peer_chronicle_max_tokens,
        "peer_chronicle_model": peer_chronicle_model,
        "peer_enable_rollup": peer_enable_rollup,
        "peer_summary_view": peer_summary_view,
        "team_mode": team_mode,
        "max_workers": max_workers,
        "discussion_rounds": discussion_rounds,
        "model_filter": model_filter,
        "model_search": model_search,
        "sync_models_btn": sync_models_btn,
        "catalog_status": catalog_status,
        "leader_model": leader_model,
        "worker_1_model": worker_1_model,
        "worker_2_model": worker_2_model,
        "challenger_model": challenger_model,
        "max_iterations": max_iterations,
        "max_budget_usd": max_budget_usd,
        "repeat_runs": repeat_runs,
        "early_stopping": early_stopping,
        "plateau_early_stop": plateau_early_stop,
        "reasoning_effort": reasoning_effort,
        "start_btn": start_btn,
        "stop_btn": stop_btn,
        "status_banner": status_banner,
        "hitl_input": hitl_input,
        "hitl_btn": hitl_btn,
        "hitl_status": hitl_status,
        "turn_filter": turn_filter,
        "live_feed": live_feed,
        "timeline_slider": timeline_slider,
        "blackboard_view": blackboard_view,
        "blackboard_diff": blackboard_diff,
    }


def build_telemetry_tab(initial_choices: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """Build Tab 2: Live Telemetry & Analytics."""
    with gr.Tab("Live Telemetry & Analytics"):
        with gr.Row():
            telemetry_run_selector = gr.Dropdown(
                label="Load Saved Run (leave empty for live run)",
                choices=initial_choices or [],
                scale=4,
            )
            load_telemetry_btn = gr.Button("Load Run Analytics", scale=1)
            generate_png_btn = gr.Button("Generate PNG Report", scale=1)
        telemetry_active_banner = gr.HTML(
            value='<div class="ar-chip" style="margin-bottom:8px;">Showing: <strong>Live Run</strong> (none loaded)</div>'
        )
        telemetry_png_file = gr.File(label="Download PNG Telemetry Report", visible=False)
        kpi_html = gr.HTML(value=render_kpi_cards(None))
        telemetry_warnings_html = gr.HTML(value="")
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
        with gr.Accordion("Looping & Repetition Analysis (TF-IDF Cosine)", open=False):
            repetition_plot = gr.Plot(value=build_repetition_chart([]), show_label=False)
        with gr.Accordion("Saved Discussion Rounds (Markdown Log)", open=True):
            with gr.Row():
                telemetry_agent_filter = gr.Dropdown(
                    label="View Agent Chat",
                    choices=["All Agents"],
                    value="All Agents",
                    scale=3,
                )
                download_discussion_md_btn = gr.Button(
                    "Download Full Discussion (.md)",
                    scale=1,
                )
            discussion_md_file = gr.File(
                label="Download Discussion Markdown",
                visible=False,
            )
            telemetry_md_log = gr.Markdown(
                value="_Select a saved run above to view every agent's discussion rounds in Markdown._"
            )

    return {
        "telemetry_run_selector": telemetry_run_selector,
        "load_telemetry_btn": load_telemetry_btn,
        "generate_png_btn": generate_png_btn,
        "telemetry_active_banner": telemetry_active_banner,
        "telemetry_png_file": telemetry_png_file,
        "kpi_html": kpi_html,
        "telemetry_warnings_html": telemetry_warnings_html,
        "tokens_plot": tokens_plot,
        "pulse_plot": pulse_plot,
        "agent_cost_plot": agent_cost_plot,
        "agent_latency_plot": agent_latency_plot,
        "agent_summary_table": agent_summary_table,
        "iteration_summary_table": iteration_summary_table,
        "issue_tracker_table": issue_tracker_table,
        "repetition_plot": repetition_plot,
        "telemetry_agent_filter": telemetry_agent_filter,
        "download_discussion_md_btn": download_discussion_md_btn,
        "discussion_md_file": discussion_md_file,
        "telemetry_md_log": telemetry_md_log,
    }


def build_compare_tab(initial_choices: list[tuple[str, str]]) -> dict[str, Any]:
    """Build Tab 3: Benchmark & Compare Runs (compare, export, notes, replay)."""
    with gr.Tab("Benchmark & Compare Runs"):
        run_mode_filter = gr.Radio(
            label="Filter Saved Runs by Room Mode",
            choices=[("All", "all"), ("Team", "team"), ("Peer", "peer")],
            value="all",
        )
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
                    ("Full Discussion Chat Log (MD)", "discussion_md"),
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
        with gr.Row():
            confirm_delete_chk = gr.Checkbox(
                label="Confirm delete selected run",
                value=False,
                scale=2,
            )
            delete_run_btn = gr.Button("Delete Selected Run", variant="stop", scale=1)
            delete_status = gr.Markdown("", scale=3)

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

        with gr.Accordion("Model Card Benchmark Leaderboard", open=False):
            refresh_leaderboard_btn = gr.Button("Refresh Leaderboard")
            leaderboard_table = gr.Dataframe(
                label="Per-Model Telemetry & Benchmark Scores",
                interactive=False,
            )

        with gr.Accordion("Benchmark Suite Launcher (agent_room_bench_v1)", open=False):
            with gr.Row():
                bench_preset = gr.Radio(
                    label="Matrix Preset",
                    choices=[
                        ("Homogenous A/B", "homogenous_ab"),
                        ("Mixed Seat Swap", "mixed_seat_swap"),
                    ],
                    value="homogenous_ab",
                    scale=2,
                )
                bench_repeats = gr.Radio(
                    label="Repeats",
                    choices=[("1x (Smoke)", 1), ("3x (Stable)", 3)],
                    value=1,
                    scale=1,
                )
                bench_budget = gr.Number(
                    label="Max Budget / Run (USD)",
                    value=0.25,
                    minimum=0.01,
                    precision=2,
                    scale=1,
                )
            bench_tests = gr.CheckboxGroup(
                label="Tests to Run",
                choices=["T1", "T2", "T3", "T4", "T5", "T6"],
                value=["T3", "T1", "T5"],
            )
            with gr.Row():
                bench_dry_run_btn = gr.Button("Preview Plan (Dry Run)")
                bench_run_btn = gr.Button("Run Selected Batch", variant="primary")
            bench_output = gr.Markdown("")
            gr.Markdown("#### Offline Blind Judge")
            with gr.Row():
                judge_run_selector = gr.Dropdown(
                    label="Saved Run to Judge",
                    choices=initial_choices,
                    scale=3,
                )
                judge_model_input = gr.Textbox(
                    label="Judge Model ID (blank = suite default)",
                    placeholder="google/gemini-2.5-flash-lite",
                    scale=2,
                )
                run_judge_btn = gr.Button("Run Blind Judge", scale=1)
            judge_output = gr.Markdown("")

    return {
        "compare_selector": compare_selector,
        "select_latest_btn": select_latest_btn,
        "clear_compare_btn": clear_compare_btn,
        "refresh_runs_btn": refresh_runs_btn,
        "compare_winner_html": compare_winner_html,
        "compare_table": compare_table,
        "compare_plot": compare_plot,
        "compare_radar_plot": compare_radar_plot,
        "compare_col_1": compare_col_1,
        "compare_col_2": compare_col_2,
        "compare_col_3": compare_col_3,
        "export_run_selector": export_run_selector,
        "export_format": export_format,
        "export_btn": export_btn,
        "export_include_text": export_include_text,
        "export_include_reasoning": export_include_reasoning,
        "export_eu_csv": export_eu_csv,
        "export_file": export_file,
        "export_status": export_status,
        "notes_tags_input": notes_tags_input,
        "notes_body_input": notes_body_input,
        "save_notes_btn": save_notes_btn,
        "notes_status": notes_status,
        "replay_run_selector": replay_run_selector,
        "replay_slider": replay_slider,
        "replay_feed": replay_feed,
        "refresh_leaderboard_btn": refresh_leaderboard_btn,
        "leaderboard_table": leaderboard_table,
        "run_mode_filter": run_mode_filter,
        "confirm_delete_chk": confirm_delete_chk,
        "delete_run_btn": delete_run_btn,
        "delete_status": delete_status,
        "bench_preset": bench_preset,
        "bench_repeats": bench_repeats,
        "bench_budget": bench_budget,
        "bench_tests": bench_tests,
        "bench_dry_run_btn": bench_dry_run_btn,
        "bench_run_btn": bench_run_btn,
        "bench_output": bench_output,
        "judge_run_selector": judge_run_selector,
        "judge_model_input": judge_model_input,
        "run_judge_btn": run_judge_btn,
        "judge_output": judge_output,
    }
