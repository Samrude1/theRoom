"""Modular Gradio callback handlers extracted from ``app.py``."""

from __future__ import annotations

from typing import Any

import gradio as gr

from model_catalog import (
    OpenRouterModel,
    fetch_openrouter_models,
    filter_models,
    format_model_choices,
)
from schemas import TurnRecord
from telemetry import TelemetryStore
from ui.charts import (
    build_comparison_extras,
    build_comparison_outputs,
    format_run_choices,
)
from ui.renderers import (
    render_blackboard_diff,
    render_blackboard_markdown,
    render_turn_feed,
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


def apply_catalog_filter(
    models: list[OpenRouterModel],
    filter_mode: str,
    cur_leader: str,
    cur_w1: str,
    cur_w2: str,
    cur_chal: str,
    status_prefix: str = "",
    search_query: str = "",
) -> tuple[Any, ...]:
    """Filter an OpenRouter model catalog and build dropdown updates."""
    filtered = filter_models(models, mode=filter_mode, search_query=search_query)
    choices = format_model_choices(filtered)
    mode_label = _FILTER_LABELS.get(filter_mode, filter_mode)
    query_note = f", search: `{search_query.strip()}`" if (search_query or "").strip() else ""
    status_msg = (
        f"{status_prefix}Showing **{len(filtered)}** of **{len(models)}** chat models "
        f"(filter: _{mode_label}_{query_note}; `:batch` & non-text models hidden)."
    )
    return (
        dropdown_update_preserving_value(choices, cur_leader),
        dropdown_update_preserving_value(choices, cur_w1),
        dropdown_update_preserving_value(choices, cur_w2),
        dropdown_update_preserving_value(choices, cur_chal),
        [m.to_dict() for m in models],
        status_msg,
    )


async def handle_sync_models(
    filter_mode: str,
    cur_leader: str,
    cur_w1: str,
    cur_w2: str,
    cur_chal: str,
    search_query: str = "",
) -> tuple[Any, ...]:
    """Fetch the live OpenRouter model catalog and apply the active filter."""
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
    return apply_catalog_filter(
        models,
        filter_mode,
        cur_leader,
        cur_w1,
        cur_w2,
        cur_chal,
        status_prefix="Synced live catalog — ",
        search_query=search_query,
    )


async def handle_filter_models(
    filter_mode: str,
    raw_catalog: list[dict[str, Any]] | None,
    cur_leader: str,
    cur_w1: str,
    cur_w2: str,
    cur_chal: str,
    search_query: str = "",
) -> tuple[Any, ...]:
    """Filter the cached OpenRouter model list, syncing first if empty."""
    if not raw_catalog:
        return await handle_sync_models(
            filter_mode, cur_leader, cur_w1, cur_w2, cur_chal, search_query
        )
    models = [OpenRouterModel.from_dict(item) for item in raw_catalog]
    return apply_catalog_filter(
        models, filter_mode, cur_leader, cur_w1, cur_w2, cur_chal, search_query=search_query
    )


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

    def handle_refresh_runs() -> tuple[Any, Any, Any]:
        choices = format_run_choices(store)
        return gr.update(choices=choices), gr.update(choices=choices), gr.update(choices=choices)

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

    return {
        "handle_refresh_runs": handle_refresh_runs,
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
