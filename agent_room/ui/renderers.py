"""HTML and Markdown renderers for Agent Room feeds, Blackboards, and KPI cards."""

from __future__ import annotations

import html
from typing import Any

from config import ROLE_COLORS, SEVERITY_COLORS, VERDICT_COLORS
from schemas import BlackboardState, RunSummary, TurnRecord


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
        meta_bits = [
            f'<span class="ar-role-pill" style="background:{color};">{html.escape(turn.role.upper())}</span>',
            f'<span class="ar-agent-name">{html.escape(turn.agent_name)}</span>',
            f'<span class="ar-chip">{html.escape(turn.model_id)}</span>',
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
            f'<div class="ar-turn-body">{_escape_multiline(turn.raw_output)}</div>'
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
