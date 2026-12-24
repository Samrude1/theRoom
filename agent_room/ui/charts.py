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
    """Return ``(sort_order, label)`` separating Chronicle, Rollup, Summary & Attribution."""
    phase = turn.phase or ""
    if phase == "chronicle":
        return (turn.iteration * 10 + 1, f"Chr R{turn.iteration}")
    if phase == "chronicle_rollup":
        return (10_000, "Rollup")
    if phase == "summary":
        return (10_000, "Summary")
    if phase == "attribution_check":
        return (20_000, "Attribution")
    if turn.role == "peer" or phase in {"blind_opening", "round_robin"}:
        return (turn.iteration * 10, f"R{turn.iteration}")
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


from .compare_charts import (
    build_benchmark_leaderboard_table,
    build_comparison_extras,
    build_comparison_outputs,
)


def build_repetition_chart(turns: list[TurnRecord]) -> go.Figure:
    """Line chart tracking per-turn max TF-IDF cosine similarity (looping detection)."""
    from bench_scoring import compute_turn_repetition_series

    series = compute_turn_repetition_series([t.model_dump() for t in turns])
    if len(series) < 2:
        return empty_figure(
            "Repetition / Looping Index (TF-IDF Cosine)",
            "Load a Peer run with 2+ turns to measure repetition",
        )
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=[s["label"] for s in series],
            y=[s["max_similarity"] for s in series],
            mode="lines+markers",
            name="Max Similarity vs Prior",
            line={"color": "#f59e0b", "width": 2.2},
            marker={"size": 7},
            customdata=[[s["agent_name"]] for s in series],
            hovertemplate="<b>%{x}</b> (%{customdata[0]})<br>Max TF-IDF similarity: %{y:.3f}<extra></extra>",
        )
    )
    fig.add_hline(
        y=0.60,
        line_dash="dash",
        line_color="#fb7185",
        line_width=1.2,
        annotation_text="High repetition threshold (0.60)",
        annotation_position="top right",
        annotation_font={"color": "#fb7185", "size": 10},
    )
    fig.update_layout(
        title="Repetition / Looping Index (TF-IDF Cosine vs. Prior Turns)",
        xaxis_title="Turn",
        yaxis_title="Max Cosine Similarity",
        xaxis={"type": "category", "gridcolor": "#1f2937"},
        yaxis={"range": [0.0, 1.02], "gridcolor": "#1f2937"},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def format_run_choices(
    store: TelemetryStore,
    room_mode_filter: str = "all",
) -> list[tuple[str, str]]:
    """Return dropdown (label, run_id) pairs ordered newest first, optionally filtered by mode."""
    mode_filter = (room_mode_filter or "all").strip().lower()
    choices: list[tuple[str, str]] = []
    for row in store.list_runs():
        r_mode = str(row.get("room_mode") or row.get("team_mode") or "team").lower()
        is_peer = r_mode == "peer" or str(row.get("team_mode") or "").lower() == "peer"
        if mode_filter == "peer" and not is_peer:
            continue
        if mode_filter == "team" and is_peer:
            continue
        created = str(row.get("created_at", ""))[:16].replace("T", " ")
        label = (
            f"{row.get('name', 'Untitled')} | {row.get('team_mode', '?')} | "
            f"${float(row.get('total_cost_usd', 0.0)):.4f} | {row.get('status', '?')} ({created})"
        )
        choices.append((label, str(row["run_id"])))
    return choices

