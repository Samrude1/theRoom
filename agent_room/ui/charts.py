"""Plotly telemetry charts and multi-run comparison helpers for Agent Room."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from config import COMPARE_COLORS, SEVERITY_COLORS
from schemas import TurnRecord
from telemetry import TelemetryStore

from .renderers import render_blackboard_markdown
from .styles import PLOTLY_LAYOUT_BASE

_LLM_ROLES = {"leader", "worker", "challenger"}
_COMPARE_COLUMNS = [
    "Run Name",
    "Models",
    "Mode",
    "Iterations",
    "Total Cost ($)",
    "Total Tokens",
    "Avg tok/s",
    "Final Verdict",
    "Status",
]


def empty_figure(title: str, note: str = "No telemetry yet") -> go.Figure:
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


def build_tokens_chart(turns: list[TurnRecord]) -> go.Figure:
    """Stacked bar chart of Input, Output, and Reasoning tokens per iteration."""
    llm_turns = [t for t in turns if t.role in _LLM_ROLES]
    if not llm_turns:
        return empty_figure("Tokens per Iteration")

    df = pd.DataFrame([t.model_dump() for t in llm_turns])
    grouped = (
        df.groupby("iteration", as_index=False)[
            ["prompt_tokens", "completion_tokens", "reasoning_tokens"]
        ]
        .sum()
        .sort_values("iteration")
    )
    fig = go.Figure()
    for col, label, color in (
        ("prompt_tokens", "Input", "#38bdf8"),
        ("completion_tokens", "Output", "#a78bfa"),
        ("reasoning_tokens", "Reasoning", "#f59e0b"),
    ):
        fig.add_bar(x=grouped["iteration"], y=grouped[col], name=label, marker_color=color)

    fig.update_layout(
        title="Tokens per Iteration",
        barmode="stack",
        xaxis_title="Iteration",
        yaxis_title="Tokens",
        xaxis={"dtick": 1, "gridcolor": "#1f2937"},
        yaxis={"gridcolor": "#1f2937"},
        **PLOTLY_LAYOUT_BASE,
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
    fig.update_layout(
        title="Challenger Pulse (Severity 1–5)",
        xaxis_title="Iteration",
        yaxis_title="Severity",
        xaxis={"dtick": 1, "gridcolor": "#1f2937"},
        yaxis={"range": [0.5, 5.5], "dtick": 1, "gridcolor": "#1f2937"},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_agent_cost_latency_chart(turns: list[TurnRecord]) -> go.Figure:
    """Dual subplot showing USD cost and average latency per agent / model."""
    llm_turns = [t for t in turns if t.role in _LLM_ROLES]
    if not llm_turns:
        return empty_figure("Cost & Latency per Agent / Model")

    df = pd.DataFrame([t.model_dump() for t in llm_turns])
    df["label"] = df["agent_name"] + "<br>(" + df["model_id"] + ")"
    grouped = (
        df.groupby("label", as_index=False)
        .agg(cost_usd=("cost_usd", "sum"), avg_latency_ms=("latency_ms", "mean"))
        .sort_values("cost_usd", ascending=False)
    )
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Total Cost (USD)", "Avg Latency (ms)"),
        horizontal_spacing=0.14,
    )
    fig.add_bar(x=grouped["label"], y=grouped["cost_usd"], marker_color="#38bdf8", row=1, col=1)
    fig.add_bar(
        x=grouped["label"], y=grouped["avg_latency_ms"], marker_color="#a78bfa", row=1, col=2
    )
    fig.update_layout(
        title="Cost & Latency per Agent / Model",
        showlegend=False,
        **PLOTLY_LAYOUT_BASE,
    )
    fig.update_yaxes(gridcolor="#1f2937")
    return fig


def _extract_model_summary(run_row: dict[str, Any]) -> str:
    try:
        cfg = json.loads(run_row.get("config_json", "{}"))
    except json.JSONDecodeError:
        return "—"
    models: list[str] = []
    if cfg.get("leader_model"):
        models.append(str(cfg["leader_model"]))
    for m in cfg.get("worker_models", []) or []:
        if m and str(m) not in models:
            models.append(str(m))
    if cfg.get("challenger_model") and str(cfg["challenger_model"]) not in models:
        models.append(str(cfg["challenger_model"]))
    return ", ".join(models) if models else "—"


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

        speeds = [
            float(t.get("tokens_per_sec", 0.0) or 0.0)
            for t in turns
            if (t.get("tokens_per_sec") or 0) > 0
        ]
        rows_data.append(
            {
                "Run Name": run_row.get("name", run_id),
                "Models": _extract_model_summary(run_row),
                "Mode": run_row.get("team_mode", "?"),
                "Iterations": f"{run_row.get('completed_iterations', 0)}/{run_row.get('max_iterations', 0)}",
                "Total Cost ($)": round(float(run_row.get("total_cost_usd", 0.0)), 5),
                "Total Tokens": int(run_row.get("total_tokens", 0)),
                "Avg tok/s": round(sum(speeds) / len(speeds), 1) if speeds else 0.0,
                "Final Verdict": run_row.get("final_verdict") or "—",
                "Status": run_row.get("status", "?"),
            }
        )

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
            f"### {label}\n"
            f"**Status:** `{run_row.get('status')}` · "
            f"**Cost:** `${float(run_row.get('total_cost_usd', 0.0)):.4f}`\n\n"
            + render_blackboard_markdown(final_bb)
        )

    while len(col_markdowns) < 3:
        col_markdowns.append("_No run selected for this slot._")

    fig.update_layout(title="Run Comparison: Severity & Cumulative Cost", **PLOTLY_LAYOUT_BASE)
    fig.update_xaxes(title_text="Iteration", dtick=1, gridcolor="#1f2937")
    fig.update_yaxes(
        title_text="Severity (1–5)", range=[0.5, 5.5], dtick=1, gridcolor="#1f2937", row=1, col=1
    )
    fig.update_yaxes(title_text="USD", gridcolor="#1f2937", row=1, col=2)

    df = pd.DataFrame(rows_data) if rows_data else empty_df
    return df, fig, col_markdowns[0], col_markdowns[1], col_markdowns[2]
