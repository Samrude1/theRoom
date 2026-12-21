"""Gradio web interface for Agent Room (3 tabs: Live Room, Telemetry, Benchmark)."""

from __future__ import annotations

import html
import inspect
import json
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
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from config import (
    APP_TITLE,
    COMPARE_COLORS,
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
    ROLE_COLORS,
    SEVERITY_COLORS,
    VERDICT_COLORS,
)
from engine import RunControl, run_room
from schemas import BlackboardState, RunConfig, RunSummary, TurnRecord
from telemetry import TelemetryStore

# ---------------------------------------------------------------------------
# Thread-safe active RunControl registry (supports concurrent Stop & HITL)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# Styling (aligned with .agents/blueprint/STYLE_GUIDE.md)
# ---------------------------------------------------------------------------
CUSTOM_CSS = """
:root {
    --ar-bg-canvas: #0b1020;
    --ar-bg-surface: #111827;
    --ar-bg-elevated: #1f2937;
    --ar-border: #2b364d;
    --ar-text-primary: #f3f4f6;
    --ar-text-secondary: #9ca3af;
    --ar-accent: #38bdf8;
    --ar-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

.gradio-container {
    background: var(--ar-bg-canvas) !important;
    color: var(--ar-text-primary) !important;
    max-width: 1480px !important;
}

.ar-header {
    padding: 14px 20px;
    border: 1px solid var(--ar-border);
    border-radius: 10px;
    background: linear-gradient(135deg, #0f172a 0%, #111827 65%, #172036 100%);
    margin-bottom: 12px;
}

.ar-header h1 {
    margin: 0;
    font-size: 1.5rem;
    letter-spacing: -0.02em;
    color: var(--ar-text-primary);
}

.ar-header p {
    margin: 4px 0 0 0;
    color: var(--ar-text-secondary);
    font-size: 0.9rem;
}

.ar-feed {
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-height: 680px;
    overflow-y: auto;
    padding-right: 4px;
}

.ar-turn-card {
    background: var(--ar-bg-surface);
    border: 1px solid var(--ar-border);
    border-left: 4px solid var(--ar-accent);
    border-radius: 8px;
    padding: 12px 14px;
}

.ar-turn-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    font-size: 0.8rem;
    color: var(--ar-text-secondary);
}

.ar-role-pill {
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-weight: 600;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #0b1020;
}

.ar-agent-name {
    color: var(--ar-text-primary);
    font-weight: 600;
    font-size: 0.9rem;
}

.ar-chip {
    background: var(--ar-bg-elevated);
    border: 1px solid var(--ar-border);
    border-radius: 6px;
    padding: 1px 6px;
    font-family: var(--ar-mono);
    font-size: 0.72rem;
    color: var(--ar-text-primary);
}

.ar-turn-body {
    color: var(--ar-text-primary);
    font-size: 0.9rem;
    line-height: 1.55;
    white-space: pre-wrap;
    word-break: break-word;
}

.ar-reasoning {
    margin-top: 10px;
    border: 1px solid var(--ar-border);
    border-radius: 6px;
    background: var(--ar-bg-elevated);
    padding: 6px 10px;
}

.ar-reasoning summary {
    cursor: pointer;
    color: var(--ar-accent);
    font-size: 0.8rem;
    font-weight: 600;
}

.ar-reasoning pre {
    margin: 8px 0 2px 0;
    font-family: var(--ar-mono);
    font-size: 0.76rem;
    line-height: 1.45;
    color: #d1d5db;
    white-space: pre-wrap;
    word-break: break-word;
}

.ar-kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
    margin-bottom: 14px;
}

.ar-kpi-card {
    background: var(--ar-bg-surface);
    border: 1px solid var(--ar-border);
    border-radius: 10px;
    padding: 14px 16px;
}

.ar-kpi-label {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--ar-text-secondary);
}

.ar-kpi-value {
    font-size: 1.45rem;
    font-weight: 700;
    font-family: var(--ar-mono);
    color: var(--ar-text-primary);
    margin: 4px 0;
}

.ar-kpi-sub {
    font-size: 0.78rem;
    color: var(--ar-text-secondary);
}
"""

_PLOTLY_LAYOUT_BASE: dict[str, Any] = {
    "paper_bgcolor": "#111827",
    "plot_bgcolor": "#0b1020",
    "font": {"color": "#f3f4f6", "family": "Inter, system-ui, sans-serif", "size": 12},
    "margin": {"l": 48, "r": 24, "t": 44, "b": 42},
    "legend": {"bgcolor": "rgba(17,24,39,0.7)", "bordercolor": "#2b364d", "borderwidth": 1},
}


# ---------------------------------------------------------------------------
# Rendering Helpers
# ---------------------------------------------------------------------------
def _escape_multiline(text: str) -> str:
    return html.escape(text or "")


def render_turn_feed(turns: list[TurnRecord]) -> str:
    """Render the live discussion feed as safe escaped HTML cards."""
    if not turns:
        return (
            '<div class="ar-turn-card" style="border-left-color:#64748b;">'
            '<div class="ar-turn-body">No turns yet. Configure a problem and click '
            "<strong>Start</strong> to launch the room.</div></div>"
        )

    cards: list[str] = ['<div class="ar-feed">']
    for turn in turns:
        color = ROLE_COLORS.get(turn.role, "#38bdf8")
        role_label = html.escape(turn.role.upper())
        name = html.escape(turn.agent_name)
        model = html.escape(turn.model_id)
        meta_bits = [
            f'<span class="ar-role-pill" style="background:{color};">{role_label}</span>',
            f'<span class="ar-agent-name">{name}</span>',
            f'<span class="ar-chip">{model}</span>',
            f'<span class="ar-chip">Iter {turn.iteration}</span>',
        ]
        if turn.cost_usd > 0 or turn.latency_ms > 0:
            meta_bits.append(f'<span class="ar-chip">${turn.cost_usd:.5f}</span>')
            meta_bits.append(f'<span class="ar-chip">{turn.latency_ms:.0f} ms</span>')
        if turn.tokens_per_sec > 0:
            meta_bits.append(f'<span class="ar-chip">{turn.tokens_per_sec:.1f} tok/s</span>')
        if turn.challenger_verdict and turn.challenger_severity is not None:
            v_color = VERDICT_COLORS.get(turn.challenger_verdict, "#f59e0b")
            s_color = SEVERITY_COLORS.get(turn.challenger_severity, "#f59e0b")
            meta_bits.append(
                f'<span class="ar-role-pill" style="background:{v_color};">'
                f"{html.escape(turn.challenger_verdict)}</span>"
            )
            meta_bits.append(
                f'<span class="ar-chip" style="border-color:{s_color};color:{s_color};">'
                f"Severity {turn.challenger_severity}/5</span>"
            )

        body_html = _escape_multiline(turn.raw_output)
        reasoning_html = ""
        if turn.reasoning_content:
            reasoning_html = (
                '<details class="ar-reasoning">'
                "<summary>Show reasoning chain</summary>"
                f"<pre>{_escape_multiline(turn.reasoning_content)}</pre>"
                "</details>"
            )

        cards.append(
            f'<div class="ar-turn-card" style="border-left-color:{color};">'
            f'<div class="ar-turn-meta">{"".join(meta_bits)}</div>'
            f'<div class="ar-turn-body">{body_html}</div>'
            f"{reasoning_html}"
            "</div>"
        )
    cards.append("</div>")
    return "\n".join(cards)


def render_blackboard_markdown(board: BlackboardState | dict[str, Any] | None) -> str:
    """Format a BlackboardState snapshot as readable Markdown."""
    if not board:
        return "_No Blackboard snapshot available yet._"
    if isinstance(board, dict):
        iteration = board.get("iteration", 0)
        solution = board.get("current_solution", "") or "_No solution drafted yet._"
        open_issues = board.get("open_issues", [])
        resolved = board.get("resolved_decisions", [])
        assumptions = board.get("key_assumptions", [])
    else:
        iteration = board.iteration
        solution = board.current_solution or "_No solution drafted yet._"
        open_issues = board.open_issues
        resolved = board.resolved_decisions
        assumptions = board.key_assumptions

    issues_md = "\n".join(f"- {item}" for item in open_issues) or "- _(none)_"
    resolved_md = "\n".join(f"- {item}" for item in resolved) or "- _(none)_"
    assumptions_md = "\n".join(f"- {item}" for item in assumptions) or "- _(none)_"

    return (
        f"## Blackboard Snapshot — Iteration {iteration}\n\n"
        f"### Current Solution\n{solution}\n\n"
        f"### Open Issues\n{issues_md}\n\n"
        f"### Resolved Decisions\n{resolved_md}\n\n"
        f"### Key Assumptions\n{assumptions_md}"
    )


def render_kpi_cards(summary: RunSummary | None) -> str:
    """Render live telemetry KPI cards as HTML."""
    if summary is None:
        summary = RunSummary(run_id="idle", status="running", max_iterations=0)

    sev_text = f"{summary.latest_severity}/5" if summary.latest_severity is not None else "—"
    verdict_text = summary.latest_verdict or "—"
    sev_color = (
        SEVERITY_COLORS.get(summary.latest_severity, "#9ca3af")
        if summary.latest_severity is not None
        else "#9ca3af"
    )
    iter_display = (
        f"{summary.current_iteration} / {summary.max_iterations}"
        if summary.max_iterations > 0
        else "0 / 0"
    )

    return f"""
<div class="ar-kpi-grid">
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Total Cost (USD)</div>
    <div class="ar-kpi-value">${summary.total_cost_usd:.4f}</div>
    <div class="ar-kpi-sub">Est. final: ${summary.estimated_final_cost_usd:.4f} · Status: {html.escape(summary.status)}</div>
  </div>
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Total Tokens</div>
    <div class="ar-kpi-value">{summary.total_tokens:,}</div>
    <div class="ar-kpi-sub">In: {summary.prompt_tokens:,} · Out: {summary.completion_tokens:,} · Reas: {summary.reasoning_tokens:,} · Cache: {summary.cached_tokens:,}</div>
  </div>
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Latency & Speed</div>
    <div class="ar-kpi-value">{summary.avg_latency_ms:.0f} ms</div>
    <div class="ar-kpi-sub">Avg speed: {summary.avg_tokens_per_sec:.1f} tok/s</div>
  </div>
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Iteration & Challenger</div>
    <div class="ar-kpi-value" style="color:{sev_color};">{iter_display}</div>
    <div class="ar-kpi-sub">Latest verdict: {html.escape(verdict_text)} · Severity: {sev_text}</div>
  </div>
</div>
"""


def _empty_figure(title: str, note: str = "No telemetry yet") -> go.Figure:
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
        **_PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_tokens_chart(turns: list[TurnRecord]) -> go.Figure:
    """Stacked bar chart of Input, Output, and Reasoning tokens per iteration."""
    llm_turns = [t for t in turns if t.role in {"leader", "worker", "challenger"}]
    if not llm_turns:
        return _empty_figure("Tokens per Iteration")

    df = pd.DataFrame([t.model_dump() for t in llm_turns])
    grouped = (
        df.groupby("iteration", as_index=False)[
            ["prompt_tokens", "completion_tokens", "reasoning_tokens"]
        ]
        .sum()
        .sort_values("iteration")
    )
    fig = go.Figure()
    fig.add_bar(
        x=grouped["iteration"],
        y=grouped["prompt_tokens"],
        name="Input",
        marker_color="#38bdf8",
    )
    fig.add_bar(
        x=grouped["iteration"],
        y=grouped["completion_tokens"],
        name="Output",
        marker_color="#a78bfa",
    )
    fig.add_bar(
        x=grouped["iteration"],
        y=grouped["reasoning_tokens"],
        name="Reasoning",
        marker_color="#f59e0b",
    )
    fig.update_layout(
        title="Tokens per Iteration",
        barmode="stack",
        xaxis_title="Iteration",
        yaxis_title="Tokens",
        xaxis={"dtick": 1, "gridcolor": "#1f2937"},
        yaxis={"gridcolor": "#1f2937"},
        **_PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_challenger_pulse_chart(turns: list[TurnRecord]) -> go.Figure:
    """Line chart tracking Challenger severity (1–5) across iterations."""
    chal_turns = [t for t in turns if t.challenger_severity is not None]
    if not chal_turns:
        return _empty_figure("Challenger Pulse (Severity 1–5)")

    x_vals = [t.iteration for t in chal_turns]
    y_vals = [t.challenger_severity for t in chal_turns]
    verdicts = [t.challenger_verdict or "" for t in chal_turns]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=y_vals,
            mode="lines+markers+text",
            name="Severity",
            text=verdicts,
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
        **_PLOTLY_LAYOUT_BASE,
    )
    return fig


def build_agent_cost_latency_chart(turns: list[TurnRecord]) -> go.Figure:
    """Dual subplot showing USD cost and average latency per agent / model."""
    llm_turns = [t for t in turns if t.role in {"leader", "worker", "challenger"}]
    if not llm_turns:
        return _empty_figure("Cost & Latency per Agent / Model")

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
    fig.add_bar(
        x=grouped["label"],
        y=grouped["cost_usd"],
        name="Cost (USD)",
        marker_color="#38bdf8",
        row=1,
        col=1,
    )
    fig.add_bar(
        x=grouped["label"],
        y=grouped["avg_latency_ms"],
        name="Avg Latency (ms)",
        marker_color="#a78bfa",
        row=1,
        col=2,
    )
    fig.update_layout(
        title="Cost & Latency per Agent / Model",
        showlegend=False,
        **_PLOTLY_LAYOUT_BASE,
    )
    fig.update_yaxes(gridcolor="#1f2937")
    return fig


# ---------------------------------------------------------------------------
# Benchmark & Comparison Helpers
# ---------------------------------------------------------------------------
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


def build_comparison_outputs(
    selected_run_ids: list[str],
    store: TelemetryStore,
) -> tuple[pd.DataFrame, go.Figure, str, str, str]:
    """Build comparison table, combined severity/cost chart, and 3 Markdown columns."""
    empty_df = pd.DataFrame(
        columns=[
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
    )
    if not selected_run_ids:
        return (
            empty_df,
            _empty_figure("Run Comparison: Severity & Cumulative Cost", "Select 1–3 runs to compare"),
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

        speeds = [float(t.get("tokens_per_sec", 0.0) or 0.0) for t in turns if (t.get("tokens_per_sec") or 0) > 0]
        avg_tps = sum(speeds) / len(speeds) if speeds else 0.0

        rows_data.append(
            {
                "Run Name": run_row.get("name", run_id),
                "Models": _extract_model_summary(run_row),
                "Mode": run_row.get("team_mode", "?"),
                "Iterations": f"{run_row.get('completed_iterations', 0)}/{run_row.get('max_iterations', 0)}",
                "Total Cost ($)": round(float(run_row.get("total_cost_usd", 0.0)), 5),
                "Total Tokens": int(run_row.get("total_tokens", 0)),
                "Avg tok/s": round(avg_tps, 1),
                "Final Verdict": run_row.get("final_verdict") or "—",
                "Status": run_row.get("status", "?"),
            }
        )

        # Severity curve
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

        # Cumulative cost by iteration
        iter_costs: dict[int, float] = {}
        for t in turns:
            it = int(t.get("iteration", 0))
            iter_costs[it] = iter_costs.get(it, 0.0) + float(t.get("cost_usd", 0.0) or 0.0)
        if iter_costs:
            xs = sorted(iter_costs.keys())
            ys: list[float] = []
            running = 0.0
            for it in xs:
                running += iter_costs[it]
                ys.append(running)
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ys,
                    mode="lines+markers",
                    name=label,
                    legendgroup=label,
                    showlegend=False,
                    line={"color": color, "width": 2.5, "dash": "solid"},
                ),
                row=1,
                col=2,
            )

        final_bb = blackboards[-1]["state"] if blackboards else None
        col_markdowns.append(
            f"### {label}\n"
            f"**Status:** `{run_row.get('status')}` · **Cost:** `${float(run_row.get('total_cost_usd', 0.0)):.4f}`\n\n"
            + render_blackboard_markdown(final_bb)
        )

    while len(col_markdowns) < 3:
        col_markdowns.append("_No run selected for this slot._")

    fig.update_layout(
        title="Run Comparison: Severity & Cumulative Cost",
        **_PLOTLY_LAYOUT_BASE,
    )
    fig.update_xaxes(title_text="Iteration", dtick=1, gridcolor="#1f2937")
    fig.update_yaxes(title_text="Severity (1–5)", range=[0.5, 5.5], dtick=1, gridcolor="#1f2937", row=1, col=1)
    fig.update_yaxes(title_text="USD", gridcolor="#1f2937", row=1, col=2)

    df = pd.DataFrame(rows_data) if rows_data else empty_df
    return df, fig, col_markdowns[0], col_markdowns[1], col_markdowns[2]


# ---------------------------------------------------------------------------
# Gradio App Builder
# ---------------------------------------------------------------------------
def build_app(store: TelemetryStore | None = None) -> gr.Blocks:
    """Build and return the Agent Room Gradio Blocks application."""
    store = store or TelemetryStore()
    initial_choices = format_run_choices(store)

    blocks_kwargs: dict[str, Any] = {"title": APP_TITLE}
    blocks_sig = inspect.signature(gr.Blocks.__init__)
    if "css" in blocks_sig.parameters:
        blocks_kwargs["css"] = CUSTOM_CSS
    if "theme" in blocks_sig.parameters:
        blocks_kwargs["theme"] = gr.themes.Base(
            primary_hue="sky",
            secondary_hue="violet",
            neutral_hue="slate",
        )

    with gr.Blocks(**blocks_kwargs) as demo:
        session_id_state = gr.State(value=lambda: uuid4().hex)
        turns_state = gr.State(value=[])
        blackboards_state = gr.State(value={})

        gr.HTML(
            """
            <div class="ar-header">
              <h1>Agent Room — Multi-Agent Discussion &amp; Benchmark Lab</h1>
              <p>Observe emergent model dynamics, enforce a locked Red Team Challenger, and capture atomic OpenRouter telemetry in SQLite.</p>
            </div>
            """
        )

        with gr.Tabs():
            # ==============================================================
            # Tab 1: Live Room (Control & Discussion)
            # ==============================================================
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

                        gr.Markdown("#### Model Selection (choose preset or type any OpenRouter ID)")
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
                                blackboard_view = gr.Markdown(
                                    value=render_blackboard_markdown(None)
                                )

            # ==============================================================
            # Tab 2: Live Telemetry & Analytics
            # ==============================================================
            with gr.Tab("Live Telemetry & Analytics"):
                kpi_html = gr.HTML(value=render_kpi_cards(None))
                with gr.Row():
                    tokens_plot = gr.Plot(value=build_tokens_chart([]))
                    pulse_plot = gr.Plot(value=build_challenger_pulse_chart([]))
                agent_cost_plot = gr.Plot(value=build_agent_cost_latency_chart([]))

            # ==============================================================
            # Tab 3: Benchmark & Compare Runs
            # ==============================================================
            with gr.Tab("Benchmark & Compare Runs"):
                with gr.Row():
                    compare_selector = gr.Dropdown(
                        label="Select Saved Runs to Compare (2–3 recommended)",
                        choices=initial_choices,
                        multiselect=True,
                        scale=5,
                    )
                    refresh_runs_btn = gr.Button("Refresh Runs", scale=1)

                compare_table = gr.Dataframe(
                    label="Comparison Table",
                    interactive=False,
                )
                compare_plot = gr.Plot(
                    value=_empty_figure(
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

        # ------------------------------------------------------------------
        # Event Handlers
        # ------------------------------------------------------------------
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

        def handle_compare(selected_ids: list[str] | None) -> tuple[Any, ...]:
            return build_comparison_outputs(selected_ids or [], store)

        def handle_export_csv(run_id: str | None, include_text: bool) -> tuple[str | None, str]:
            if not run_id:
                return None, "_Select a run to export._"
            try:
                path = store.export_run_csv(run_id, include_text=bool(include_text))
                return path, f"Exported CSV: `{path}`"
            except Exception as exc:
                return None, f"Export failed: {exc}"

        def handle_export_jsonl(run_id: str | None) -> tuple[str | None, str]:
            if not run_id:
                return None, "_Select a run to export._"
            try:
                path = store.export_run_jsonl(run_id)
                return path, f"Exported JSONL: `{path}`"
            except Exception as exc:
                return None, f"Export failed: {exc}"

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
            fn=handle_compare,
            inputs=[compare_selector],
            outputs=[compare_table, compare_plot, compare_col_1, compare_col_2, compare_col_3],
        )
        export_csv_btn.click(
            fn=handle_export_csv,
            inputs=[export_run_selector, export_include_text],
            outputs=[export_file, export_status],
        )
        export_jsonl_btn.click(
            fn=handle_export_jsonl,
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
        launch_kwargs["theme"] = gr.themes.Base(
            primary_hue="sky",
            secondary_hue="violet",
            neutral_hue="slate",
        )
    demo.queue().launch(**launch_kwargs)


if __name__ == "__main__":
    main()
