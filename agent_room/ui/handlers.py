"""Modular Gradio callback handlers extracted from ``app.py``."""

from __future__ import annotations

import html as _html
import logging
from typing import Any

import gradio as gr

_LOGGER = logging.getLogger(__name__)

from model_catalog import (
    OpenRouterModel,
    fetch_openrouter_models,
    filter_models,
    format_model_choices,
)
from schemas import BlackboardState, RunSummary, TurnRecord
from telemetry import TelemetryStore
from ui.charts import (
    build_agent_cost_chart,
    build_agent_latency_chart,
    build_agent_summary_table,
    build_benchmark_leaderboard_table,
    build_comparison_extras,
    build_comparison_outputs,
    build_issue_tracker_table,
    build_iteration_summary_table,
    build_pulse_or_peer_chart,
    build_repetition_chart,
    build_tokens_chart,
    format_run_choices,
)
from ui.renderers import (
    detect_run_warnings,
    render_blackboard_diff,
    render_blackboard_markdown,
    render_kpi_cards,
    render_saved_discussion_markdown,
    render_turn_feed,
    render_warnings_banner,
)

_FILTER_LABELS = {
    "all": "All",
    "cheap": "Cheap (≤$0.50/M)",
    "reasoning": "Reasoning",
    "free": "Free",
}


def dropdown_update_preserving_value(
    choices: list[tuple[str, str]],
    current_value: str | None,
) -> Any:
    """Update dropdown choices while preserving the user's currently selected value."""
    available = {val for _label, val in choices}
    if current_value and current_value not in available:
        return gr.update(
            choices=[(f"{current_value} (selected)", current_value), *choices],
            value=current_value,
        )
    return gr.update(choices=choices, value=current_value)


async def handle_sync_models_all(
    filter_mode: str,
    search_query: str,
    *current_values: str | None,
) -> tuple[Any, ...]:
    """Fetch live OpenRouter models and update an arbitrary list of role dropdowns."""
    n = len(current_values)
    try:
        models = await fetch_openrouter_models()
    except Exception as exc:
        return (
            *([gr.update()] * n),
            gr.update(),
            f"_Failed to sync OpenRouter models: {type(exc).__name__}: {exc}_",
        )
    if not models:
        return (
            *([gr.update()] * n),
            [],
            "_OpenRouter returned an empty model list._",
        )
    filtered = filter_models(models, mode=filter_mode, search_query=search_query)
    choices = format_model_choices(filtered)
    mode_label = _FILTER_LABELS.get(filter_mode, filter_mode)
    query_note = f", search: `{search_query.strip()}`" if (search_query or "").strip() else ""
    status_msg = (
        f"Synced live catalog — Showing **{len(filtered)}** of **{len(models)}** chat models "
        f"(filter: _{mode_label}_{query_note}; `:batch` & non-text models hidden)."
    )
    return (
        *(dropdown_update_preserving_value(choices, val) for val in current_values),
        [m.to_dict() for m in models],
        status_msg,
    )


async def handle_filter_models_all(
    filter_mode: str,
    raw_catalog: list[dict[str, Any]] | None,
    search_query: str,
    *current_values: str | None,
) -> tuple[Any, ...]:
    """Filter cached OpenRouter models for an arbitrary list of role dropdowns."""
    if not raw_catalog:
        return await handle_sync_models_all(filter_mode, search_query, *current_values)
    models = [OpenRouterModel.from_dict(item) for item in raw_catalog]
    filtered = filter_models(models, mode=filter_mode, search_query=search_query)
    choices = format_model_choices(filtered)
    mode_label = _FILTER_LABELS.get(filter_mode, filter_mode)
    query_note = f", search: `{search_query.strip()}`" if (search_query or "").strip() else ""
    status_msg = (
        f"Showing **{len(filtered)}** of **{len(models)}** chat models "
        f"(filter: _{mode_label}_{query_note}; `:batch` & non-text models hidden)."
    )
    return (
        *(dropdown_update_preserving_value(choices, val) for val in current_values),
        [m.to_dict() for m in models],
        status_msg,
    )


def handle_timeline(selected_iter: int, bb_dict: dict[str, Any]) -> tuple[str, str]:
    """Render Blackboard Markdown and diff view for the selected timeline iteration."""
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
    """Re-render Live Discussion turns filtered by role or errors."""
    parsed = [TurnRecord.model_validate(item) for item in (raw_turns or [])]
    return render_turn_feed(parsed, role_filter=role_filter or "all")


def build_store_handlers(store: TelemetryStore) -> dict[str, Any]:
    """Create store-backed Gradio handlers bound to the given TelemetryStore."""

    def handle_load_telemetry_run(run_id: str | None) -> tuple[Any, ...]:
        empty_filter = gr.update(choices=["All Agents"], value="All Agents")
        empty_md = render_saved_discussion_markdown([])
        if not run_id:
            return (
                '<div class="ar-chip" style="margin-bottom:8px;">Showing: <strong>Live Run</strong> (none selected)</div>',
                render_kpi_cards(None),
                "",
                build_tokens_chart([]),
                build_pulse_or_peer_chart([]),
                build_agent_cost_chart([]),
                build_agent_latency_chart([]),
                build_agent_summary_table([]),
                build_iteration_summary_table([]),
                build_issue_tracker_table([]),
                build_repetition_chart([]),
                empty_filter,
                empty_md,
            )
        details = store.get_run_details(run_id)
        if not details:
            safe_id = _html.escape(str(run_id))
            return (
                f'<div class="ar-chip" style="margin-bottom:8px;">Run <code>{safe_id}</code> not found.</div>',
                render_kpi_cards(None),
                "",
                build_tokens_chart([]),
                build_pulse_or_peer_chart([]),
                build_agent_cost_chart([]),
                build_agent_latency_chart([]),
                build_agent_summary_table([]),
                build_iteration_summary_table([]),
                build_issue_tracker_table([]),
                build_repetition_chart([]),
                empty_filter,
                empty_md,
            )
        from report import _compute_wall_clock_ms

        run_row = details["run"]
        parsed_turns = [TurnRecord.model_validate(t) for t in details["turns"]]
        boards = [
            BlackboardState.model_validate(b["state"])
            for b in details["blackboards"]
            if b.get("state")
        ]
        llm_turns = [
            t
            for t in parsed_turns
            if t.role in {"leader", "worker", "challenger", "peer", "summarizer"}
        ]
        speeds = [t.tokens_per_sec for t in llm_turns if t.tokens_per_sec > 0]
        chal_turns = [t for t in parsed_turns if t.challenger_severity is not None]
        room_mode = "peer" if (
            str(run_row.get("room_mode") or "") == "peer"
            or str(run_row.get("team_mode") or "") == "peer"
            or any(t.role == "peer" for t in parsed_turns)
        ) else "team"
        wall_clock_ms = _compute_wall_clock_ms(run_row, details["turns"])
        summary = RunSummary(
            run_id=str(run_row.get("run_id", run_id)),
            room_mode=room_mode,  # type: ignore[arg-type]
            status=str(run_row.get("status", "completed")),  # type: ignore[arg-type]
            current_iteration=int(run_row.get("completed_iterations") or 0),
            max_iterations=int(run_row.get("max_iterations") or 0),
            completed_iterations=int(run_row.get("completed_iterations") or 0),
            total_cost_usd=float(run_row.get("total_cost_usd") or 0.0),
            prompt_tokens=sum(t.prompt_tokens for t in llm_turns),
            completion_tokens=sum(t.completion_tokens for t in llm_turns),
            reasoning_tokens=sum(t.reasoning_tokens for t in llm_turns),
            cached_tokens=sum(t.cached_tokens for t in llm_turns),
            total_tokens=int(run_row.get("total_tokens") or 0),
            avg_latency_ms=(
                sum(t.latency_ms for t in llm_turns) / len(llm_turns) if llm_turns else 0.0
            ),
            avg_tokens_per_sec=sum(speeds) / len(speeds) if speeds else 0.0,
            wall_clock_ms=wall_clock_ms,
            latest_severity=chal_turns[-1].challenger_severity if chal_turns else None,
            latest_verdict=(
                chal_turns[-1].challenger_verdict
                if chal_turns
                else run_row.get("final_verdict")
            ),
        )
        import html as _html
        r_name = _html.escape(str(run_row.get("name", run_id)))
        r_status = _html.escape(str(run_row.get("status", "?")))
        banner = (
            f'<div class="ar-chip" style="margin-bottom:8px;">'
            f'Showing: <strong>{r_name}</strong> '
            f'[<code>{_html.escape(str(run_id))}</code>] · {room_mode} · {r_status}'
            f'</div>'
        )
        agent_names = sorted({t.agent_name for t in parsed_turns if t.agent_name})
        warnings_html = render_warnings_banner(
            detect_run_warnings(parsed_turns, summary.total_cost_usd)
        )
        return (
            banner,
            render_kpi_cards(summary),
            warnings_html,
            build_tokens_chart(parsed_turns),
            build_pulse_or_peer_chart(parsed_turns),
            build_agent_cost_chart(parsed_turns),
            build_agent_latency_chart(parsed_turns),
            build_agent_summary_table(parsed_turns),
            build_iteration_summary_table(parsed_turns),
            build_issue_tracker_table(boards),
            build_repetition_chart(parsed_turns),
            gr.update(choices=["All Agents", *agent_names], value="All Agents"),
            render_saved_discussion_markdown(parsed_turns, agent_filter="All Agents"),
        )

    def handle_filter_saved_discussion(run_id: str | None, agent_filter: str | None) -> str:
        if not run_id:
            return render_saved_discussion_markdown([])
        details = store.get_run_details(run_id)
        if not details:
            return render_saved_discussion_markdown([])
        parsed_turns = [TurnRecord.model_validate(t) for t in details["turns"]]
        return render_saved_discussion_markdown(parsed_turns, agent_filter=agent_filter or "All Agents")

    def handle_download_discussion_md(run_id: str | None, agent_filter: str | None = None) -> Any:
        if not run_id:
            return gr.update(visible=False)
        try:
            md_path = store.export_run_discussion_markdown(
                run_id,
                agent_filter=agent_filter or "All Agents",
            )
            return gr.update(value=md_path, visible=True)
        except Exception as exc:
            _LOGGER.warning("Markdown discussion export failed for run %s: %s", run_id, exc)
            return gr.update(visible=False)

    def handle_generate_png_report(run_id: str | None) -> Any:
        if not run_id:
            return gr.update(visible=False)
        try:
            png_path = store.export_run_report_png(run_id)
            return gr.update(value=png_path, visible=True)
        except Exception as exc:
            _LOGGER.warning("PNG report generation failed for run %s: %s", run_id, exc)
            return gr.update(visible=False)

    def handle_refresh_runs(mode_filter: str = "all") -> tuple[Any, Any, Any, Any, Any]:
        choices = format_run_choices(store, room_mode_filter=mode_filter or "all")
        return (
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
        )

    def handle_delete_run(
        run_id: str | None,
        confirmed: bool,
        mode_filter: str = "all",
    ) -> tuple[Any, ...]:
        if not run_id:
            return (*([gr.update()] * 5), False, "_Select a run under Export Run Data first._")
        if not confirmed:
            return (*([gr.update()] * 5), False, "_Check **Confirm delete selected run** first._")
        deleted = store.delete_run(run_id)
        choices = format_run_choices(store, room_mode_filter=mode_filter or "all")
        msg = (
            f"Deleted run `{run_id}` and all its child telemetry records."
            if deleted
            else f"_Run `{run_id}` was not found._"
        )
        return (
            gr.update(choices=choices, value=[]),
            gr.update(choices=choices, value=None),
            gr.update(choices=choices, value=None),
            gr.update(choices=choices, value=None),
            gr.update(choices=choices, value=None),
            False,
            msg,
        )

    def handle_bench_dry_run(
        preset: str,
        tests: list[str] | None,
        repeats: int,
        budget: float,
    ) -> str:
        from bench_runner import build_plan, load_suite

        selected = ",".join(tests or []) or "all"
        try:
            suite = load_suite()
            plan = build_plan(
                suite,
                preset=preset or "homogenous_ab",
                tests=selected,
                repeats=int(repeats or 1),
                max_budget_usd=float(budget or 0.25),
            )
        except Exception as exc:
            return f"_Plan error: {exc}_"
        total_calls = sum(item["est_max_calls"] for item in plan)
        cap = sum(item["max_budget_usd"] for item in plan)
        lines = [
            f"**DRY RUN:** {len(plan)} run(s), max ~{total_calls} calls, budget ceiling **${cap:.2f}**",
            "",
            *[
                f"- `{it['test_id']}` | `{it['matrix_label']}` | seed `{it['random_seed']}` | "
                f"`{it['room_mode']}` | calls≤`{it['est_max_calls']}` | hash `{it['prompt_hash'][:10]}`"
                for it in plan
            ],
        ]
        return "\n".join(lines)

    async def handle_bench_run_batch(
        preset: str,
        tests: list[str] | None,
        repeats: int,
        budget: float,
    ) -> tuple[str, Any, Any, Any, Any, Any, Any]:
        from bench_runner import build_plan, load_suite, run_suite_async

        selected = ",".join(tests or []) or "all"
        try:
            suite = load_suite()
            plan = build_plan(
                suite,
                preset=preset or "homogenous_ab",
                tests=selected,
                repeats=int(repeats or 1),
                max_budget_usd=float(budget or 0.25),
            )
            results = await run_suite_async(plan, store)
        except Exception as exc:
            return (f"_Batch error: {type(exc).__name__}: {exc}_", *([gr.update()] * 6))
        lines = ["**Batch Completed:**", ""]
        for r in results:
            lines.append(
                f"- `[{r['status']}]` **{r['test_id']}** | `{r['matrix_label']}` | "
                f"`{r['run_id']}` | `${r['cost_usd']:.4f}` | trunc={r['truncations']} | {r['score']}"
            )
        choices = format_run_choices(store)
        lb = build_benchmark_leaderboard_table(store)
        return (
            "\n".join(lines),
            lb,
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
            gr.update(choices=choices),
        )

    async def handle_run_blind_judge(
        run_id: str | None,
        judge_model: str | None,
    ) -> tuple[str, Any]:
        import json as _json
        from bench_rescore import rescore_blind_judge
        from bench_runner import load_suite

        if not run_id:
            return "_Select a saved run to judge first._", gr.update()
        try:
            suite = load_suite()
            model_override = (judge_model or "").strip() or None
            out = await rescore_blind_judge(store, run_id, suite, judge_model_id=model_override)
        except Exception as exc:
            return f"_Blind judge error: {type(exc).__name__}: {exc}_", gr.update()
        lb = build_benchmark_leaderboard_table(store)
        return f"```json\n{_json.dumps(out, indent=2)}\n```", lb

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
            elif fmt == "discussion_md":
                path = store.export_run_discussion_markdown(run_id, agent_filter="All Agents")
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

    def handle_refresh_leaderboard() -> Any:
        return build_benchmark_leaderboard_table(store)

    return {
        "handle_load_telemetry_run": handle_load_telemetry_run,
        "handle_filter_saved_discussion": handle_filter_saved_discussion,
        "handle_download_discussion_md": handle_download_discussion_md,
        "handle_generate_png_report": handle_generate_png_report,
        "handle_refresh_leaderboard": handle_refresh_leaderboard,
        "handle_refresh_runs": handle_refresh_runs,
        "handle_delete_run": handle_delete_run,
        "handle_bench_dry_run": handle_bench_dry_run,
        "handle_bench_run_batch": handle_bench_run_batch,
        "handle_run_blind_judge": handle_run_blind_judge,
        "handle_export": handle_export,
        "handle_compare_change": handle_compare_change,
        "handle_replay_select": handle_replay_select,
        "handle_replay_step": handle_replay_step,
        "handle_select_latest_two": handle_select_latest_two,
        "handle_save_preset": handle_save_preset,
        "handle_load_preset": handle_load_preset,
        "handle_delete_preset": handle_delete_preset,
        "handle_load_run_notes": handle_load_run_notes,
        "handle_save_run_notes": handle_save_run_notes,
    }
