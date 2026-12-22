"""Plotly telemetry charts and multi-run comparison helpers for Agent Room."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from config import COMPARE_COLORS, ROLE_COLORS, SEVERITY_COLORS
from schemas import TurnRecord
from telemetry import TelemetryStore

from .renderers import (
    format_duration_ms,
    render_compare_blackboard_html,
    render_winner_banner,
)
from .styles import PLOTLY_LAYOUT_BASE

_LLM_ROLES = {"leader", "worker", "challenger", "peer", "summarizer"}
_COMPARE_COLUMNS = [
    "Run Name",
    "Score",
    "Tags",
    "Leader",
    "Workers",
    "Challenger",
    "Mode",
    "Iters",
    "Cost ($)",
    "Cost / Sev ↓",
    "Tokens",
    "Avg tok/s",
    "Verdict",
    "Status",
]
_AGENT_SUMMARY_COLUMNS = [
    "Agent",
    "Role",
    "Model",
    "Tier",
    "Calls",
    "In Tokens",
    "Out Tokens",
    "Reasoning",
    "Cost ($)",
    "Share (%)",
    "Avg Latency",
    "Avg tok/s",
]
_ITERATION_SUMMARY_COLUMNS = [
    "Iter",
    "Tokens",
    "Cost ($)",
    "Cost Δ",
    "Call Time",
    "Slowest Call",
    "Severity",
    "Severity Δ",
    "Verdict",
]
_ISSUE_TRACKER_COLUMNS = [
    "Issue",
    "Opened Iter",
    "Resolved Iter",
    "Status",
]


def _short_model_name(model_id: str) -> str:
    return model_id.split("/", 1)[-1] if model_id else "—"


def empty_figure(title: str, note: str = "Start a run in Live Room to populate telemetry") -> go.Figure:
    """Return a styled empty Plotly placeholder figure."""
    fig = go.Figure()
    fig.add_annotation(
        text=note,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
        font={"color": "#9ca3af", "size": 14},
    )
    fig.update_layout(
        title=title,
        xaxis={"visible": False},
        yaxis={"visible": False},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def _display_stage(turn: TurnRecord) -> tuple[int, Any]:
    """Return ``(sort_order, label)`` separating Summary & Attribution from peer rounds."""
    phase = turn.phase or ""
    if phase == "summary":
        return (10_000, "Summary")
    if phase == "attribution_check":
        return (20_000, "Attribution")
    if turn.role == "peer" or phase in {"blind_opening", "round_robin"}:
        return (turn.iteration, f"R{turn.iteration}")
    return (turn.iteration, int(turn.iteration))


def build_tokens_chart(turns: list[TurnRecord]) -> go.Figure:
    """Stacked bar chart of mutually exclusive token segments per stage/iteration."""
    llm_turns = [t for t in turns if t.role in _LLM_ROLES]
    if not llm_turns:
        return empty_figure("Tokens per Iteration")

    rows: list[dict[str, Any]] = []
    for t in llm_turns:
        sort_order, label = _display_stage(t)
        uncached_in = max(0, t.prompt_tokens - t.cached_tokens)
        visible_out = max(0, t.completion_tokens - t.reasoning_tokens)
        rows.append(
            {
                "sort_order": sort_order,
                "stage": label,
                "uncached_input": uncached_in,
                "cached_tokens": t.cached_tokens,
                "visible_output": visible_out,
                "reasoning_tokens": t.reasoning_tokens,
            }
        )
    df = pd.DataFrame(rows)
    grouped = (
        df.groupby(["sort_order", "stage"], as_index=False)[
            ["uncached_input", "cached_tokens", "visible_output", "reasoning_tokens"]
        ]
        .sum()
        .sort_values("sort_order")
    )
    fig = go.Figure()
    series = [
        ("uncached_input", "Uncached Input", "#38bdf8"),
        ("visible_output", "Visible Output", "#a78bfa"),
    ]
    if grouped["cached_tokens"].sum() > 0:
        series.insert(1, ("cached_tokens", "Cached Input", "#22c55e"))
    if grouped["reasoning_tokens"].sum() > 0:
        series.append(("reasoning_tokens", "Reasoning", "#f59e0b"))
    for col, label, color in series:
        fig.add_bar(x=grouped["stage"], y=grouped[col], name=label, marker_color=color)

    is_peer = any(t.role == "peer" for t in llm_turns)
    layout = {
        **PLOTLY_LAYOUT_BASE,
        "legend": {**PLOTLY_LAYOUT_BASE["legend"], "traceorder": "reversed"},
    }
    fig.update_layout(
        title="Tokens per Stage" if is_peer else "Tokens per Iteration",
        barmode="stack",
        xaxis_title="Stage" if is_peer else "Iteration",
        yaxis_title="Tokens",
        xaxis={"type": "category", "gridcolor": "#1f2937"},
        yaxis={"gridcolor": "#1f2937"},
        **layout,
    )
    return fig


def build_challenger_pulse_chart(turns: list[TurnRecord]) -> go.Figure:
    """Line chart tracking Challenger severity (1–5) across iterations."""
    chal_turns = [t for t in turns if t.challenger_severity is not None]
    if not chal_turns:
        return empty_figure("Challenger Pulse (Severity 1–5)")

    y_vals = [t.challenger_severity for t in chal_turns]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[t.iteration for t in chal_turns],
            y=y_vals,
            mode="lines+markers+text",
            name="Severity",
            text=[t.challenger_verdict or "" for t in chal_turns],
            textposition="top center",
            line={"color": "#fb7185", "width": 3},
            marker={
                "size": 10,
                "color": [SEVERITY_COLORS.get(int(s or 3), "#f59e0b") for s in y_vals],
                "line": {"color": "#f3f4f6", "width": 1},
            },
        )
    )
    fig.add_hrect(
        y0=0.5,
        y1=1.35,
        fillcolor="rgba(34, 197, 94, 0.09)",
        line_width=0,
        annotation_text="Approve zone (≤1)",
        annotation_position="bottom right",
        annotation_font={"color": "#4ade80", "size": 11},
    )
    fig.add_hline(y=1, line_dash="dash", line_color="rgba(34, 197, 94, 0.5)", line_width=1)
    fig.update_layout(
        title="Challenger Pulse (Severity 1–5)",
        xaxis_title="Iteration",
        yaxis_title="Severity",
        xaxis={"dtick": 1, "gridcolor": "#1f2937"},
        yaxis={"range": [0.5, 5.5], "dtick": 1, "gridcolor": "#1f2937"},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_peer_verbosity_chart(turns: list[TurnRecord]) -> go.Figure:
    """Line+marker chart splitting visible output (solid) vs. reasoning (dotted) per Peer round."""
    peer_turns = [t for t in turns if t.role == "peer" and t.phase != "attribution_check"]
    if not peer_turns:
        return empty_figure("Peer Visible Output vs. Reasoning")

    fig = go.Figure()
    by_agent: dict[str, list[TurnRecord]] = {}
    for t in peer_turns:
        by_agent.setdefault(t.agent_name, []).append(t)

    for idx, (agent_name, agent_turns) in enumerate(sorted(by_agent.items())):
        ordered = sorted(agent_turns, key=lambda t: (t.iteration, t.turn_index))
        color = COMPARE_COLORS[idx % len(COMPARE_COLORS)]
        short_model = _short_model_name(ordered[0].model_id)
        label = f"{agent_name} ({short_model})"
        xs = [t.iteration for t in ordered]
        vis_vals = [max(0, t.completion_tokens - t.reasoning_tokens) for t in ordered]
        reas_vals = [t.reasoning_tokens for t in ordered]
        fig.add_trace(
            go.Scatter(
                x=xs,
                y=vis_vals,
                mode="lines+markers",
                name=f"{label} · visible",
                legendgroup=label,
                line={"color": color, "width": 2.5},
                marker={"size": 8, "symbol": "circle"},
                customdata=[
                    [
                        t.model_id,
                        t.phase or "",
                        t.reasoning_tokens,
                        t.cost_usd,
                        t.latency_ms / 1000.0,
                    ]
                    for t in ordered
                ],
                hovertemplate=(
                    "<b>%{fullData.name}</b> (Round %{x})<br>"
                    "Model: %{customdata[0]}<br>"
                    "Phase: %{customdata[1]}<br>"
                    "Visible output: %{y:,} tokens<br>"
                    "Reasoning: %{customdata[2]:,} tokens<br>"
                    "Cost: $%{customdata[3]:.5f}<br>"
                    "Latency: %{customdata[4]:.2f} s<extra></extra>"
                ),
            )
        )
        if sum(reas_vals) > 0:
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=reas_vals,
                    mode="lines+markers",
                    name=f"{label} · reasoning",
                    legendgroup=label,
                    line={"color": color, "width": 2.0, "dash": "dot"},
                    marker={"size": 7, "symbol": "x"},
                    hovertemplate=(
                        "<b>%{fullData.name}</b> (Round %{x})<br>"
                        "Reasoning: %{y:,} tokens<extra></extra>"
                    ),
                )
            )

    fig.update_layout(
        title="Peer Activity: Visible Output vs. Reasoning per Round",
        xaxis_title="Round",
        yaxis_title="Tokens",
        xaxis={"dtick": 1, "gridcolor": "#1f2937"},
        yaxis={"gridcolor": "#1f2937"},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_pulse_or_peer_chart(turns: list[TurnRecord]) -> go.Figure:
    """Show Challenger Pulse for Team runs, or Peer Output Tokens chart for Peer runs."""
    if any(t.challenger_severity is not None for t in turns):
        return build_challenger_pulse_chart(turns)
    if any(t.role == "peer" for t in turns):
        return build_peer_verbosity_chart(turns)
    return empty_figure("Challenger Pulse / Peer Activity")


def _group_agent_metrics(turns: list[TurnRecord]) -> pd.DataFrame:
    llm_turns = [t for t in turns if t.role in _LLM_ROLES]
    if not llm_turns:
        return pd.DataFrame()
    df = pd.DataFrame([t.model_dump() for t in llm_turns])
    grouped = (
        df.groupby(["agent_name", "role", "model_id"], as_index=False)
        .agg(
            calls=("turn_index", "count"),
            prompt_tokens=("prompt_tokens", "sum"),
            completion_tokens=("completion_tokens", "sum"),
            reasoning_tokens=("reasoning_tokens", "sum"),
            cost_usd=("cost_usd", "sum"),
            avg_latency_ms=("latency_ms", "mean"),
            avg_tps=("tokens_per_sec", "mean"),
        )
    )
    grouped["avg_latency_s"] = grouped["avg_latency_ms"] / 1000.0
    grouped["short_model"] = grouped["model_id"].map(_short_model_name)
    grouped["color"] = grouped["role"].map(lambda r: ROLE_COLORS.get(r, "#38bdf8"))
    return grouped


def _build_agent_bar_chart(
    turns: list[TurnRecord],
    *,
    title: str,
    x_col: str,
    x_title: str,
    extra_col: str,
    hovertemplate: str,
) -> go.Figure:
    """Shared horizontal bar chart builder for per-agent metrics."""
    grouped = _group_agent_metrics(turns)
    if grouped.empty:
        return empty_figure(title)

    grouped = grouped.sort_values(x_col, ascending=True)
    fig = go.Figure(
        go.Bar(
            x=grouped[x_col],
            y=grouped["agent_name"],
            orientation="h",
            marker_color=grouped["color"],
            customdata=grouped[["model_id", extra_col]].values,
            hovertemplate=hovertemplate,
        )
    )
    fig.update_layout(
        title=title,
        xaxis_title=x_title,
        yaxis_title="",
        xaxis={"gridcolor": "#1f2937"},
        yaxis={"gridcolor": "#1f2937"},
        showlegend=False,
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_agent_cost_chart(turns: list[TurnRecord]) -> go.Figure:
    """Horizontal bar chart showing USD cost per agent, colored by role."""
    return _build_agent_bar_chart(
        turns,
        title="Total Cost per Agent (USD)",
        x_col="cost_usd",
        x_title="USD",
        extra_col="calls",
        hovertemplate=(
            "<b>%{y}</b><br>Model: %{customdata[0]}<br>"
            "Cost: $%{x:.4f}<br>Calls: %{customdata[1]}<extra></extra>"
        ),
    )


def build_agent_latency_chart(turns: list[TurnRecord]) -> go.Figure:
    """Horizontal bar chart showing average latency (seconds) per agent, colored by role."""
    return _build_agent_bar_chart(
        turns,
        title="Avg Latency per Agent (s)",
        x_col="avg_latency_s",
        x_title="Seconds",
        extra_col="avg_tps",
        hovertemplate=(
            "<b>%{y}</b><br>Model: %{customdata[0]}<br>"
            "Avg latency: %{x:.2f} s<br>Avg speed: %{customdata[1]:.1f} tok/s<extra></extra>"
        ),
    )


def build_agent_cost_latency_chart(turns: list[TurnRecord]) -> go.Figure:
    """Combined dual horizontal bar subplot (kept for backwards compatibility)."""
    grouped = _group_agent_metrics(turns)
    if grouped.empty:
        return empty_figure("Cost & Latency per Agent / Model")

    grouped = grouped.sort_values("cost_usd", ascending=True)
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Total Cost (USD)", "Avg Latency (s)"),
        horizontal_spacing=0.16,
    )
    fig.add_bar(
        x=grouped["cost_usd"],
        y=grouped["agent_name"],
        orientation="h",
        marker_color=grouped["color"],
        customdata=grouped["model_id"],
        hovertemplate="<b>%{y}</b> (%{customdata})<br>Cost: $%{x:.4f}<extra></extra>",
        row=1,
        col=1,
    )
    fig.add_bar(
        x=grouped["avg_latency_s"],
        y=grouped["agent_name"],
        orientation="h",
        marker_color=grouped["color"],
        customdata=grouped["model_id"],
        hovertemplate="<b>%{y}</b> (%{customdata})<br>Avg: %{x:.2f} s<extra></extra>",
        row=1,
        col=2,
    )
    fig.update_layout(
        title="Cost & Latency per Agent / Model",
        showlegend=False,
        **PLOTLY_LAYOUT_BASE,
    )
    fig.update_xaxes(gridcolor="#1f2937")
    return fig


def build_agent_summary_table(turns: list[TurnRecord]) -> pd.DataFrame:
    """Build per-agent telemetry breakdown table."""
    grouped = _group_agent_metrics(turns)
    if grouped.empty:
        return pd.DataFrame(columns=_AGENT_SUMMARY_COLUMNS)

    total_cost = float(grouped["cost_usd"].sum())
    grouped = grouped.sort_values("cost_usd", ascending=False)
    rows: list[dict[str, Any]] = []
    for _, r in grouped.iterrows():
        share = (float(r["cost_usd"]) / total_cost * 100.0) if total_cost > 0 else 0.0
        tier_parts: list[str] = []
        if float(r["cost_usd"]) == 0.0 and int(r["calls"]) > 0:
            tier_parts.append("Free")
        if int(r["reasoning_tokens"]) > 0:
            tier_parts.append("Reasoning")
        rows.append(
            {
                "Agent": r["agent_name"],
                "Role": str(r["role"]).title(),
                "Model": r["short_model"],
                "Tier": ", ".join(tier_parts) or "Standard",
                "Calls": int(r["calls"]),
                "In Tokens": int(r["prompt_tokens"]),
                "Out Tokens": int(r["completion_tokens"]),
                "Reasoning": int(r["reasoning_tokens"]),
                "Cost ($)": round(float(r["cost_usd"]), 4),
                "Share (%)": round(share, 1),
                "Avg Latency": format_duration_ms(float(r["avg_latency_ms"])),
                "Avg tok/s": round(float(r["avg_tps"]), 1),
            }
        )
    return pd.DataFrame(rows)


def build_issue_tracker_table(blackboards: list[Any]) -> pd.DataFrame:
    """Track each open issue across Blackboard snapshots (opened vs. resolved iteration)."""
    if not blackboards:
        return pd.DataFrame(columns=_ISSUE_TRACKER_COLUMNS)

    ordered: list[tuple[int, list[str]]] = []
    for bb in blackboards:
        if isinstance(bb, dict):
            state = bb.get("state", bb)
            it = int(bb.get("iteration", state.get("iteration", 0)))
            issues = [str(x).strip() for x in (state.get("open_issues", []) or []) if str(x).strip()]
        else:
            it = int(bb.iteration)
            issues = [str(x).strip() for x in (bb.open_issues or []) if str(x).strip()]
        if it > 0:
            ordered.append((it, issues))

    if not ordered:
        return pd.DataFrame(columns=_ISSUE_TRACKER_COLUMNS)

    ordered.sort(key=lambda item: item[0])
    tracked: dict[str, dict[str, Any]] = {}
    for it, issues in ordered:
        current_set = set(issues)
        for issue in issues:
            if issue not in tracked:
                tracked[issue] = {"opened": it, "resolved": None}
            elif tracked[issue]["resolved"] is not None:
                tracked[issue]["resolved"] = None
        for issue, info in tracked.items():
            if issue not in current_set and info["resolved"] is None:
                info["resolved"] = it

    rows: list[dict[str, Any]] = []
    for issue, info in tracked.items():
        resolved = info["resolved"]
        rows.append(
            {
                "Issue": issue,
                "Opened Iter": info["opened"],
                "Resolved Iter": resolved if resolved is not None else "—",
                "Status": "Resolved" if resolved is not None else "Open",
            }
        )
    return pd.DataFrame(rows)


def build_iteration_summary_table(turns: list[TurnRecord]) -> pd.DataFrame:
    """Build per-stage/iteration breakdown separating Summary & Attribution from final Peer round."""
    llm_turns = [t for t in turns if t.role in _LLM_ROLES and t.iteration > 0]
    if not llm_turns:
        return pd.DataFrame(columns=_ITERATION_SUMMARY_COLUMNS)

    by_stage: dict[tuple[int, str], list[TurnRecord]] = {}
    for t in llm_turns:
        by_stage.setdefault(_display_stage(t), []).append(t)

    rows: list[dict[str, Any]] = []
    prev_cost: float | None = None
    prev_sev: int | None = None
    for (_sort_order, label), group in sorted(by_stage.items(), key=lambda kv: kv[0][0]):
        tokens = sum(t.prompt_tokens + t.completion_tokens for t in group)
        cost = sum(t.cost_usd for t in group)
        total_ms = sum(t.latency_ms for t in group)
        slowest = max(group, key=lambda t: t.latency_ms)
        chal = next((t for t in reversed(group) if t.challenger_severity is not None), None)
        sev = chal.challenger_severity if chal else None
        verdict = (chal.challenger_verdict if chal else None) or "—"

        cost_delta = "—" if prev_cost is None else f"{cost - prev_cost:+.4f}"
        sev_delta = "—" if (prev_sev is None or sev is None) else f"{sev - prev_sev:+d}"
        rows.append(
            {
                "Iter": label,
                "Tokens": tokens,
                "Cost ($)": round(cost, 4),
                "Cost Δ": cost_delta,
                "Call Time": format_duration_ms(total_ms),
                "Slowest Call": f"{slowest.agent_name} ({format_duration_ms(slowest.latency_ms)})",
                "Severity": f"{sev}/5" if sev is not None else "—",
                "Severity Δ": sev_delta,
                "Verdict": verdict,
            }
        )
        prev_cost = cost
        if sev is not None:
            prev_sev = sev
    return pd.DataFrame(rows)


def _extract_role_models(run_row: dict[str, Any]) -> tuple[str, str, str]:
    try:
        cfg = json.loads(run_row.get("config_json", "{}"))
    except json.JSONDecodeError:
        return "—", "—", "—"
    leader = _short_model_name(str(cfg.get("leader_model", "")))
    workers = ", ".join(
        _short_model_name(str(m)) for m in (cfg.get("worker_models", []) or []) if m
    ) or "—"
    challenger = _short_model_name(str(cfg.get("challenger_model", "")))
    return leader, workers, challenger


def format_run_choices(store: TelemetryStore) -> list[tuple[str, str]]:
    """Return dropdown (label, run_id) pairs ordered newest first."""
    choices: list[tuple[str, str]] = []
    for row in store.list_runs():
        created = str(row.get("created_at", ""))[:16].replace("T", " ")
        label = (
            f"{row.get('name', 'Untitled')} | {row.get('team_mode', '?')} | "
            f"${float(row.get('total_cost_usd', 0.0)):.4f} | {row.get('status', '?')} ({created})"
        )
        choices.append((label, str(row["run_id"])))
    return choices


def _cumulative_costs_by_iteration(turns: list[dict[str, Any]]) -> tuple[list[int], list[float]]:
    iter_costs: dict[int, float] = {}
    for turn in turns:
        it = int(turn.get("iteration", 0))
        iter_costs[it] = iter_costs.get(it, 0.0) + float(turn.get("cost_usd", 0.0) or 0.0)
    xs = sorted(iter_costs.keys())
    ys: list[float] = []
    running = 0.0
    for it in xs:
        running += iter_costs[it]
        ys.append(running)
    return xs, ys


def _summarize_run_for_compare(
    run_id: str,
    run_row: dict[str, Any],
    turns: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute a single comparison-table row dict for a saved run."""
    speeds = [
        float(t.get("tokens_per_sec", 0.0) or 0.0)
        for t in turns
        if (t.get("tokens_per_sec") or 0) > 0
    ]
    leader_m, workers_m, chal_m = _extract_role_models(run_row)
    total_cost = float(run_row.get("total_cost_usd", 0.0))
    total_tokens = int(run_row.get("total_tokens", 0))
    avg_tps = round(sum(speeds) / len(speeds), 1) if speeds else 0.0
    sev_vals = [
        int(t["challenger_severity"])
        for t in turns
        if t.get("challenger_severity") is not None
    ]
    final_sev = sev_vals[-1] if sev_vals else 5
    if len(sev_vals) >= 2 and sev_vals[0] > sev_vals[-1]:
        cost_per_sev = f"${total_cost / (sev_vals[0] - sev_vals[-1]):.4f}"
    else:
        cost_per_sev = "—"
    return {
        "Run Name": run_row.get("name", run_id),
        "Score": 0.0,
        "Tags": run_row.get("tags") or "—",
        "Leader": leader_m,
        "Workers": workers_m,
        "Challenger": chal_m,
        "Mode": run_row.get("team_mode", "?"),
        "Iters": f"{run_row.get('completed_iterations', 0)}/{run_row.get('max_iterations', 0)}",
        "Cost ($)": round(total_cost, 4),
        "Cost / Sev ↓": cost_per_sev,
        "Tokens": total_tokens,
        "Avg tok/s": avg_tps,
        "Verdict": run_row.get("final_verdict") or "—",
        "Status": run_row.get("status", "?"),
        "_final_sev": final_sev,
    }


def _score_comparison_rows(rows_data: list[dict[str, Any]]) -> None:
    """Populate weighted Score (0–100) and mark the winning run with a trophy."""
    if not rows_data:
        return
    max_cost = max((r["Cost ($)"] for r in rows_data), default=0.0) or 1.0
    max_tps = max((r["Avg tok/s"] for r in rows_data), default=0.0) or 1.0
    for r in rows_data:
        cost_score = (1.0 - (r["Cost ($)"] / max_cost) * 0.85) * 100.0
        qual_score = ((6 - r["_final_sev"]) / 5.0) * 100.0
        speed_score = (r["Avg tok/s"] / max_tps) * 100.0
        r["Score"] = round(0.40 * cost_score + 0.35 * qual_score + 0.25 * speed_score, 1)
    if len(rows_data) >= 2:
        best_idx = max(range(len(rows_data)), key=lambda i: rows_data[i]["Score"])
        rows_data[best_idx]["Run Name"] = f"🏆 {rows_data[best_idx]['Run Name']}"
    for r in rows_data:
        r.pop("_final_sev", None)


def _style_comparison_figure(fig: go.Figure) -> None:
    """Apply consistent dark-lab legend and axis styling to the comparison subplots."""
    compare_layout = {
        **PLOTLY_LAYOUT_BASE,
        "margin": {"l": 48, "r": 24, "t": 44, "b": 72},
        "legend": {
            "orientation": "h",
            "y": -0.22,
            "x": 0.5,
            "xanchor": "center",
            "bgcolor": "rgba(17,24,39,0.7)",
            "bordercolor": "#2b364d",
            "borderwidth": 1,
        },
    }
    fig.update_layout(title="Run Comparison: Severity & Cumulative Cost", **compare_layout)
    fig.update_xaxes(
        title_text="Iteration",
        dtick=1,
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
    )
    fig.update_yaxes(
        title_text="Severity (1–5)",
        range=[0.5, 5.5],
        dtick=1,
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="USD",
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
        row=1,
        col=2,
    )


def build_comparison_outputs(
    selected_run_ids: list[str],
    store: TelemetryStore,
) -> tuple[pd.DataFrame, go.Figure, str, str, str]:
    """Build comparison table, combined severity/cost chart, and 3 Markdown columns."""
    empty_df = pd.DataFrame(columns=_COMPARE_COLUMNS)
    if not selected_run_ids:
        return (
            empty_df,
            empty_figure("Run Comparison: Severity & Cumulative Cost", "Select 1–3 runs to compare"),
            "_Select a run to inspect its final Blackboard._",
            "_Select a second run to compare._",
            "_Select a third run to compare._",
        )

    rows_data: list[dict[str, Any]] = []
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Challenger Severity Curve", "Cumulative Cost (USD)"),
        horizontal_spacing=0.12,
    )
    col_markdowns: list[str] = []

    for idx, run_id in enumerate(selected_run_ids[:3]):
        details = store.get_run_details(run_id)
        if not details:
            continue
        run_row = details["run"]
        turns = details["turns"]
        blackboards = details["blackboards"]
        color = COMPARE_COLORS[idx % len(COMPARE_COLORS)]
        label = f"{run_row.get('name', run_id)} ({run_id[:6]})"

        rows_data.append(_summarize_run_for_compare(run_id, run_row, turns))

        chal_x = [t["iteration"] for t in turns if t.get("challenger_severity") is not None]
        chal_y = [t["challenger_severity"] for t in turns if t.get("challenger_severity") is not None]
        if chal_x:
            fig.add_trace(
                go.Scatter(
                    x=chal_x,
                    y=chal_y,
                    mode="lines+markers",
                    name=label,
                    legendgroup=label,
                    line={"color": color, "width": 2.5},
                ),
                row=1,
                col=1,
            )

        xs, ys = _cumulative_costs_by_iteration(turns)
        if xs:
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ys,
                    mode="lines+markers",
                    name=label,
                    legendgroup=label,
                    showlegend=False,
                    line={"color": color, "width": 2.5},
                ),
                row=1,
                col=2,
            )

        final_bb = blackboards[-1]["state"] if blackboards else None
        col_markdowns.append(
            render_compare_blackboard_html(
                title=label,
                status=str(run_row.get("status", "?")),
                total_cost_usd=float(run_row.get("total_cost_usd", 0.0)),
                board=final_bb,
            )
        )

    while len(col_markdowns) < 3:
        col_markdowns.append("")

    _style_comparison_figure(fig)
    _score_comparison_rows(rows_data)
    df = pd.DataFrame(rows_data) if rows_data else empty_df
    return df, fig, col_markdowns[0], col_markdowns[1], col_markdowns[2]


def build_comparison_extras(
    selected_run_ids: list[str],
    store: TelemetryStore,
) -> tuple[str, go.Figure]:
    """Build weighted Winner banner HTML and Radar comparison chart."""
    if not selected_run_ids:
        return (
            render_winner_banner([]),
            empty_figure("Multi-Metric Radar Comparison", "Select 1–3 runs to compare"),
        )

    runs_meta: list[dict[str, Any]] = []
    for idx, run_id in enumerate(selected_run_ids[:3]):
        details = store.get_run_details(run_id)
        if not details:
            continue
        run_row = details["run"]
        turns = details["turns"]
        speeds = [
            float(t.get("tokens_per_sec", 0.0) or 0.0)
            for t in turns
            if (t.get("tokens_per_sec") or 0) > 0
        ]
        sevs = [int(t["challenger_severity"]) for t in turns if t.get("challenger_severity") is not None]
        final_sev = sevs[-1] if sevs else 5
        runs_meta.append(
            {
                "name": str(run_row.get("name", run_id)),
                "label": f"{run_row.get('name', run_id)} ({run_id[:6]})",
                "color": COMPARE_COLORS[idx % len(COMPARE_COLORS)],
                "cost": float(run_row.get("total_cost_usd", 0.0)),
                "tokens": int(run_row.get("total_tokens", 0)),
                "tps": sum(speeds) / len(speeds) if speeds else 0.0,
                "final_sev": final_sev,
                "severity_label": f"{sevs[-1]}/5" if sevs else "—",
            }
        )

    if not runs_meta:
        return render_winner_banner([]), empty_figure("Multi-Metric Radar Comparison")

    max_cost = max((r["cost"] for r in runs_meta), default=0.0) or 1.0
    max_tps = max((r["tps"] for r in runs_meta), default=0.0) or 1.0
    max_tok = max((r["tokens"] for r in runs_meta), default=0) or 1

    categories = ["Cost Efficiency", "Quality (1/Sev)", "Speed (tok/s)", "Token Efficiency"]
    fig = go.Figure()
    for r in runs_meta:
        c_eff = (1.0 - (r["cost"] / max_cost) * 0.85) * 100.0
        q_eff = ((6 - r["final_sev"]) / 5.0) * 100.0
        s_eff = (r["tps"] / max_tps) * 100.0
        t_eff = (1.0 - (r["tokens"] / max_tok) * 0.85) * 100.0
        r["score"] = round(0.40 * c_eff + 0.35 * q_eff + 0.25 * s_eff, 1)

        vals = [c_eff, q_eff, s_eff, t_eff, c_eff]
        fig.add_trace(
            go.Scatterpolar(
                r=vals,
                theta=[*categories, categories[0]],
                fill="toself",
                name=r["label"],
                line={"color": r["color"], "width": 2},
            )
        )

    fig.update_layout(
        title="Multi-Metric Radar Comparison (0–100)",
        polar={
            "bgcolor": "#0b1020",
            "radialaxis": {"visible": True, "range": [0, 100], "gridcolor": "#1f2937"},
            "angularaxis": {"gridcolor": "#1f2937"},
        },
        **PLOTLY_LAYOUT_BASE,
    )
    return render_winner_banner(runs_meta), fig


_LEADERBOARD_COLUMNS = [
    "Model",
    "Calls",
    "p50 Lat (s)",
    "p95 Lat (s)",
    "Weighted tok/s",
    "$/1k Visible",
    "Reasoning %",
    "Cache Hit %",
    "Trunc %",
    "T3 Pass %",
    "T4 Survival %",
    "T4 Rep Index",
    "Judge Avg",
]


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(len(ordered) - 1, lo + 1)
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def build_benchmark_leaderboard_table(store: TelemetryStore) -> pd.DataFrame:
    """Aggregate per-model latency, efficiency, truncation, and bench_scores into a leaderboard."""
    runs = store.list_runs(limit=500)
    if not runs:
        return pd.DataFrame(columns=_LEADERBOARD_COLUMNS)

    by_model: dict[str, dict[str, Any]] = {}
    for run in runs:
        details = store.get_run_details(str(run["run_id"]))
        if not details:
            continue
        for t in details["turns"]:
            if t.get("role") not in _LLM_ROLES:
                continue
            mid = str(t.get("model_id") or "")
            if not mid:
                continue
            acc = by_model.setdefault(
                mid,
                {
                    "lats": [],
                    "cost": 0.0,
                    "prompt": 0,
                    "cached": 0,
                    "comp": 0,
                    "reas": 0,
                    "trunc": 0,
                    "calls": 0,
                    "t3": [],
                    "t4_surv": [],
                    "t4_rep": [],
                    "judge": [],
                },
            )
            acc["calls"] += 1
            lat_s = float(t.get("latency_ms") or 0.0) / 1000.0
            acc["lats"].append(lat_s)
            acc["cost"] += float(t.get("cost_usd") or 0.0)
            acc["prompt"] += int(t.get("prompt_tokens") or 0)
            acc["cached"] += int(t.get("cached_tokens") or 0)
            acc["comp"] += int(t.get("completion_tokens") or 0)
            acc["reas"] += int(t.get("reasoning_tokens") or 0)
            if str(t.get("finish_reason") or "") == "length":
                acc["trunc"] += 1

    for sc in store.list_bench_scores():
        mid = str(sc.get("model_id") or "")
        if not mid or mid not in by_model:
            continue
        m = sc.get("metrics") or {}
        st = sc.get("scorer_type")
        tid = str(sc.get("test_id") or "")
        if st == "deterministic" and tid.startswith("T3_"):
            if "pass_rate_pct" in m:
                by_model[mid]["t3"].append(float(m["pass_rate_pct"]))
        elif st == "deterministic" and tid.startswith("T4_"):
            if "pinned_fact_survival_pct" in m:
                by_model[mid]["t4_surv"].append(float(m["pinned_fact_survival_pct"]))
            if "mean_max_repetition" in m:
                by_model[mid]["t4_rep"].append(float(m["mean_max_repetition"]))
        elif st == "blind_judge":
            scores_map = (m.get("judgment") or {}).get("scores") or {}
            vals = [
                float(v)
                for agent_scores in scores_map.values()
                if isinstance(agent_scores, dict)
                for v in agent_scores.values()
                if isinstance(v, (int, float))
            ]
            if vals:
                by_model[mid]["judge"].append(sum(vals) / len(vals))

    rows: list[dict[str, Any]] = []
    for mid, acc in sorted(by_model.items()):
        total_lat = sum(acc["lats"])
        vis = max(0, acc["comp"] - acc["reas"])
        rows.append(
            {
                "Model": _short_model_name(mid),
                "Calls": acc["calls"],
                "p50 Lat (s)": round(_pct(acc["lats"], 50), 2),
                "p95 Lat (s)": round(_pct(acc["lats"], 95), 2),
                "Weighted tok/s": round(acc["comp"] / total_lat, 1) if total_lat > 0 else 0.0,
                "$/1k Visible": round(acc["cost"] / vis * 1000.0, 5) if vis > 0 else 0.0,
                "Reasoning %": round(acc["reas"] / acc["comp"] * 100.0, 1) if acc["comp"] > 0 else 0.0,
                "Cache Hit %": round(acc["cached"] / acc["prompt"] * 100.0, 1) if acc["prompt"] > 0 else 0.0,
                "Trunc %": round(acc["trunc"] / acc["calls"] * 100.0, 1) if acc["calls"] > 0 else 0.0,
                "T3 Pass %": round(sum(acc["t3"]) / len(acc["t3"]), 1) if acc["t3"] else "—",
                "T4 Survival %": round(sum(acc["t4_surv"]) / len(acc["t4_surv"]), 1) if acc["t4_surv"] else "—",
                "T4 Rep Index": round(sum(acc["t4_rep"]) / len(acc["t4_rep"]), 3) if acc["t4_rep"] else "—",
                "Judge Avg": round(sum(acc["judge"]) / len(acc["judge"]), 2) if acc["judge"] else "—",
            }
        )
    return pd.DataFrame(rows)
