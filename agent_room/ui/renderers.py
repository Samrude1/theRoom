"""HTML and Markdown renderers for Agent Room feeds, Blackboards, and KPI cards."""

from __future__ import annotations

import difflib
import html
import re
from typing import Any

from markdown_it import MarkdownIt

from config import ROLE_COLORS, SEVERITY_COLORS, VERDICT_COLORS
from schemas import BlackboardState, RunSummary, TurnRecord


_FENCE_OPEN_RE = re.compile(r"^(\s*)(`{3,}|~{3,})")
_ATX_HEADING_RE = re.compile(r"^(\s*#{1,6})\s+(.+?)\s*#*\s*$")
_STANDALONE_BOLD_RE = re.compile(r"^\s*\*\*\s*(.+?)\s*\*\*\s*$")


def _build_markdown_renderer() -> MarkdownIt:
    md = MarkdownIt(
        "gfm-like",
        {"html": False, "linkify": False, "breaks": True},
    ).disable("image")
    md.validateLink = lambda url: url.strip().lower().startswith(
        ("http://", "https://", "mailto:")
    )

    def _render_link_open(self: Any, tokens: Any, idx: int, options: Any, env: Any) -> str:
        tokens[idx].attrSet("target", "_blank")
        tokens[idx].attrSet("rel", "noopener noreferrer")
        return self.renderToken(tokens, idx, options, env)

    md.add_render_rule("link_open", _render_link_open)
    return md


_MD_RENDERER = _build_markdown_renderer()


def _normalize_markdown(text: str) -> str:
    """Clean stray bold stars on headings and standalone bold lines outside code fences."""
    if not text:
        return ""
    lines = text.splitlines()
    out: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    for line in lines:
        if fence_char is not None:
            out.append(line)
            stripped = line.lstrip()
            if stripped.startswith(fence_char * fence_len) and stripped[fence_len:].strip() == "":
                fence_char = None
                fence_len = 0
            continue

        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            marker = fence_match.group(2)
            fence_char = marker[0]
            fence_len = len(marker)
            out.append(line)
            continue

        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match:
            prefix, title = heading_match.group(1), heading_match.group(2)
            title = re.sub(r"\*\*\s*(.+?)\s*\*\*", r"\1", title)
            title = re.sub(r"__\s*(.+?)\s*__", r"\1", title)
            title = title.strip()
            if title.startswith("**"):
                title = title[2:].lstrip()
            if title.endswith("**"):
                title = title[:-2].rstrip()
            out.append(f"{prefix} {title}")
            continue

        bold_match = _STANDALONE_BOLD_RE.match(line)
        if bold_match and "**" not in bold_match.group(1):
            inner = bold_match.group(1).strip()
            out.append(f"**{inner}**")
            continue

        out.append(line)

    return "\n".join(out)


def render_markdown_safe(text: str) -> str:
    """Render Markdown to sanitized HTML with images disabled and safe links only."""
    return _MD_RENDERER.render(_normalize_markdown(text or ""))


def _escape_multiline(text: str) -> str:
    return html.escape(text or "")


def format_duration_ms(ms: float) -> str:
    """Format milliseconds into readable ms / s / m s strings."""
    if ms <= 0:
        return "0 ms"
    if ms < 1000:
        return f"{ms:.0f} ms"
    seconds = ms / 1000.0
    if seconds < 90:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes}m {rest:02d}s"


def strip_pinned_goal(text: str) -> str:
    """Remove repeated Pinned Goal & Success Criteria sections from LLM solution text."""
    if not text:
        return ""
    lines = text.splitlines()
    out: list[str] = []
    skipping = False
    for line in lines:
        if re.match(r"^\s*#{1,6}\s*Pinned Goal", line, flags=re.IGNORECASE):
            skipping = True
            continue
        if skipping and re.match(r"^\s*#{1,6}\s+\S", line):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out).strip()


_RUNNING_CLOCK_SVG = (
    '<span class="ar-clock-wrap" aria-hidden="true">'
    '<svg class="ar-clock-svg" viewBox="0 0 24 24" fill="none" '
    'xmlns="http://www.w3.org/2000/svg">'
    '<circle class="ar-clock-face" cx="12" cy="12" r="9" stroke="currentColor" '
    'stroke-opacity="0.28" stroke-width="2" />'
    '<circle class="ar-clock-ring" cx="12" cy="12" r="9" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-dasharray="16 42" />'
    '<line class="ar-clock-hour" x1="12" y1="12" x2="12" y2="8.2" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" />'
    '<line class="ar-clock-minute" x1="12" y1="12" x2="12" y2="6.2" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />'
    '<circle cx="12" cy="12" r="1.2" fill="currentColor" />'
    "</svg>"
    "</span>"
)

_STATUS_LABELS: dict[str, str] = {
    "idle": "Idle",
    "completed": "Completed",
    "stopped": "Stopped",
    "budget_reached": "Budget Reached",
    "error": "Error",
}


def _clean_active_label(raw_label: str | None, fallback: str = "Processing") -> str:
    cleaned = (raw_label or "").strip().rstrip(".")
    return cleaned or fallback


def _animated_dots() -> str:
    return '<span class="ar-dots" aria-hidden="true"><span>.</span><span>.</span><span>.</span></span>'


def render_status_banner(
    message: str,
    *,
    state: str = "idle",
    active_step: dict[str, Any] | None = None,
) -> str:
    """Render the run status banner with an animated clock during active execution."""
    if state in ("running", "stopping"):
        default_label = "Stopping" if state == "stopping" else "Processing"
        label = _clean_active_label(
            str(active_step.get("active_label", "")) if active_step else "",
            fallback=default_label,
        )
        if active_step and state == "running":
            agent = html.escape(str(active_step.get("active_agent", "System")))
            phase = html.escape(str(active_step.get("active_phase", "Working")))
            model = html.escape(str(active_step.get("active_model", "")))
            subtitle = f"{agent} — {phase}" + (f" ({model})" if model else "")
        else:
            subtitle = html.escape(message or "")
        return (
            '<div class="ar-status-banner ar-status-running" role="status" aria-live="polite">'
            f"{_RUNNING_CLOCK_SVG}"
            '<div class="ar-status-text">'
            f'<div class="ar-status-title">{html.escape(label)}{_animated_dots()}</div>'
            f'<div class="ar-status-sub">{subtitle}</div>'
            "</div>"
            "</div>"
        )

    safe_state = state if state in _STATUS_LABELS else "idle"
    badge = _STATUS_LABELS[safe_state]
    safe_msg = html.escape(message or badge)
    return (
        f'<div class="ar-status-banner ar-status-{safe_state}" role="status">'
        f'<span class="ar-status-badge">{html.escape(badge)}</span>'
        f'<span class="ar-status-msg">{safe_msg}</span>'
        "</div>"
    )


def render_turn_feed(
    turns: list[TurnRecord],
    active_step: dict[str, Any] | None = None,
    role_filter: str = "all",
) -> str:
    """Render the live discussion feed as safe HTML cards with optional filter and active card."""
    filtered_turns = (
        [t for t in turns if t.role == role_filter]
        if role_filter and role_filter != "all"
        else turns
    )
    if not filtered_turns and not active_step:
        empty_msg = (
            f"No turns matching filter <strong>{html.escape(role_filter)}</strong>."
            if turns and role_filter != "all"
            else "No turns yet. Configure a problem and click <strong>Start</strong> to launch the room."
        )
        return (
            '<div class="ar-turn-card" style="border-left-color:#64748b;">'
            f'<div class="ar-turn-body">{empty_msg}</div></div>'
        )

    cards: list[str] = [
        '<div class="ar-feed-toolbar">'
        f'<span class="ar-feed-count">{len(filtered_turns)} turn(s)</span>'
        '<a href="#ar-feed-bottom" class="ar-jump-btn">Jump to latest ↓</a>'
        "</div>",
        '<div class="ar-feed">',
    ]
    for turn in filtered_turns:
        color = ROLE_COLORS.get(turn.role, "#38bdf8")
        meta_bits = [
            f'<span class="ar-role-pill" style="background:{color};">{html.escape(turn.role.upper())}</span>',
            f'<span class="ar-agent-name">{html.escape(turn.agent_name)}</span>',
            f'<span class="ar-chip">{html.escape(turn.model_id)}</span>',
            f'<span class="ar-chip">Iter {turn.iteration}</span>',
        ]
        if turn.phase:
            phase_labels = {
                "blind_opening": "Blind Opening",
                "round_robin": f"Round {turn.iteration} [Order {(turn.round_order_index or 0) + 1}]",
                "summary": "Neutral Summary",
                "attribution_check": "Attribution Check",
            }
            p_label = phase_labels.get(turn.phase, turn.phase)
            meta_bits.append(f'<span class="ar-chip">{html.escape(p_label)}</span>')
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

        raw_text = turn.raw_output or ""
        if turn.role == "error":
            body_html = (
                '<div class="ar-error-box">'
                '<div class="ar-error-title">Call / Engine Error</div>'
                f'<div class="ar-turn-body">{render_markdown_safe(raw_text)}</div>'
                "</div>"
            )
            card_cls = "ar-turn-card ar-error-card"
        elif len(raw_text) > 1400:
            words = len(raw_text.split())
            preview = raw_text[:450].rsplit(" ", 1)[0] + "..."
            body_html = (
                f'<div class="ar-turn-body">{render_markdown_safe(preview)}</div>'
                '<details class="ar-turn-expand">'
                f"<summary>Show full response ({words:,} words)</summary>"
                f'<div class="ar-turn-body">{render_markdown_safe(raw_text)}</div>'
                "</details>"
            )
            card_cls = "ar-turn-card"
        else:
            body_html = f'<div class="ar-turn-body">{render_markdown_safe(raw_text)}</div>'
            card_cls = "ar-turn-card"

        cards.append(
            f'<div class="{card_cls}" style="border-left-color:{color};">'
            f'<div class="ar-turn-meta">{"".join(meta_bits)}</div>'
            f"{body_html}"
            f"{reasoning_html}"
            "</div>"
        )
    if active_step:
        active_role = str(active_step.get("active_role", "system"))
        active_color = ROLE_COLORS.get(active_role, "#38bdf8")
        active_agent = html.escape(str(active_step.get("active_agent", "System")))
        active_model = html.escape(str(active_step.get("active_model", "")))
        active_iter = int(active_step.get("iteration", 0) or 0)
        active_phase = html.escape(str(active_step.get("active_phase", "Working")))
        active_label = _clean_active_label(
            str(active_step.get("active_label", "")),
            fallback="Thinking",
        )
        active_meta = [
            f'<span class="ar-role-pill" style="background:{active_color};">{html.escape(active_role.upper())}</span>',
            f'<span class="ar-agent-name">{active_agent}</span>',
        ]
        if active_model:
            active_meta.append(f'<span class="ar-chip">{active_model}</span>')
        active_meta.append(f'<span class="ar-chip">Iter {active_iter}</span>')
        cards.append(
            f'<div class="ar-turn-card ar-thinking-card" style="border-left-color:{active_color};">'
            f'<div class="ar-turn-meta">{"".join(active_meta)}</div>'
            '<div class="ar-thinking-body">'
            f"{_RUNNING_CLOCK_SVG}"
            '<div class="ar-thinking-text">'
            f'<span class="ar-thinking-label">{html.escape(active_label)}{_animated_dots()}</span>'
            f'<span class="ar-thinking-phase">{active_phase}</span>'
            "</div>"
            "</div>"
            "</div>"
        )
    cards.append('<div id="ar-feed-bottom"></div>')
    cards.append("</div>")
    return "\n".join(cards)


def render_run_header(
    summary: RunSummary | None,
    *,
    run_name: str = "",
    elapsed_s: float = 0.0,
    max_budget_usd: float = 0.0,
) -> str:
    """Render a compact sticky status + elapsed + budget bar above the tabs."""
    if summary is None:
        return (
            '<div class="ar-sticky-bar">'
            '<span class="ar-sticky-name">No active run</span>'
            '<span class="ar-status-badge">Idle</span>'
            "</div>"
        )

    status = summary.status
    is_running = status == "running"
    badge_html = (
        f'<span class="ar-sticky-running">{_RUNNING_CLOCK_SVG}<span>Running</span></span>'
        if is_running
        else f'<span class="ar-status-badge">{html.escape(_STATUS_LABELS.get(status, status.title()))}</span>'
    )
    elapsed_str = format_duration_ms(elapsed_s * 1000.0) if elapsed_s > 0 else "0.0 s"
    elapsed_attrs = (
        f' data-running="1" data-base-sec="{elapsed_s:.3f}"'
        if is_running
        else ""
    )
    budget_pct = (
        min(100, int(round((summary.total_cost_usd / max_budget_usd) * 100)))
        if max_budget_usd > 0
        else 0
    )
    budget_color = "#ef4444" if budget_pct >= 100 else ("#f59e0b" if budget_pct >= 80 else "#38bdf8")
    budget_html = (
        f'<div class="ar-budget-wrap" title="Budget used: {budget_pct}%">'
        f'<span>${summary.total_cost_usd:.4f} / ${max_budget_usd:.2f}</span>'
        '<div class="ar-budget-track">'
        f'<div class="ar-budget-fill" style="width:{budget_pct}%;background:{budget_color};"></div>'
        "</div>"
        "</div>"
        if max_budget_usd > 0
        else f'<span class="ar-chip">${summary.total_cost_usd:.4f}</span>'
    )
    safe_name = html.escape(run_name or summary.run_id)
    return (
        '<div class="ar-sticky-bar">'
        f'<span class="ar-sticky-name">{safe_name}</span>'
        f"{badge_html}"
        f'<span class="ar-chip">Iter {summary.current_iteration}/{summary.max_iterations}</span>'
        f'<span class="ar-chip ar-elapsed-chip"{elapsed_attrs}>Elapsed: {html.escape(elapsed_str)}</span>'
        f"{budget_html}"
        "</div>"
    )


def render_blackboard_diff(
    prev_board: BlackboardState | dict[str, Any] | None,
    curr_board: BlackboardState | dict[str, Any] | None,
) -> str:
    """Render a compact diff between two Blackboard snapshots."""
    if not curr_board or not prev_board:
        return "_Select Iteration 1 or higher to view changes from the previous snapshot._"

    def _get(b: BlackboardState | dict[str, Any], key: str, default: Any = "") -> Any:
        return b.get(key, default) if isinstance(b, dict) else getattr(b, key, default)

    curr_iter = _get(curr_board, "iteration", 0)
    prev_iter = _get(prev_board, "iteration", 0)
    prev_sol = str(_get(prev_board, "current_solution", "") or "").splitlines()
    curr_sol = str(_get(curr_board, "current_solution", "") or "").splitlines()
    diff_lines = list(
        difflib.unified_diff(
            prev_sol,
            curr_sol,
            fromfile=f"Iter {prev_iter}",
            tofile=f"Iter {curr_iter}",
            lineterm="",
            n=1,
        )
    )
    prev_issues = set(_get(prev_board, "open_issues", []) or [])
    curr_issues = set(_get(curr_board, "open_issues", []) or [])
    added_issues = sorted(curr_issues - prev_issues)
    resolved_issues = sorted(prev_issues - curr_issues)

    parts = [f"#### Changes: Iteration {prev_iter} → {curr_iter}"]
    if resolved_issues:
        parts.append("**Closed Issues:**\n" + "\n".join(f"- ~~{x}~~" for x in resolved_issues))
    if added_issues:
        parts.append("**New Open Issues:**\n" + "\n".join(f"- {x}" for x in added_issues))
    if diff_lines:
        snippet = "\n".join(diff_lines[:60])
        if len(diff_lines) > 60:
            snippet += f"\n... ({len(diff_lines) - 60} more lines)"
        parts.append(f"```diff\n{snippet}\n```")
    elif not resolved_issues and not added_issues:
        parts.append("_No solution or issue changes detected._")
    return "\n\n".join(parts)


def render_winner_banner(
    scored_runs: list[dict[str, Any]],
) -> str:
    """Render a weighted benchmark Winner card when 2+ runs are compared."""
    if len(scored_runs) < 2:
        return (
            '<div class="ar-status-banner ar-status-idle">'
            '<span class="ar-status-badge">Benchmark</span>'
            '<span class="ar-status-msg">Select 2–3 saved runs above to compute a weighted Winner score (Cost 40% · Quality 35% · Speed 25%).</span>'
            "</div>"
        )
    winner = max(scored_runs, key=lambda r: r["score"])
    return (
        '<div class="ar-status-banner ar-status-completed">'
        '<span class="ar-status-badge">Winner</span>'
        f'<span class="ar-status-msg"><strong>{html.escape(str(winner["name"]))}</strong> '
        f'leads with score <strong>{winner["score"]:.1f}/100</strong> '
        f'(Cost: ${winner["cost"]:.4f} · Final Severity: {winner["severity_label"]} · '
        f'Avg Speed: {winner["tps"]:.1f} tok/s)</span>'
        "</div>"
    )


def render_peer_summary_markdown(
    summary_md: str | None,
    attributions: list[dict[str, Any]] | None = None,
) -> str:
    """Render Peer Discussion neutral 5-section summary + optional attribution audit."""
    if not (summary_md or "").strip():
        return (
            "_No Peer Discussion summary yet. Switch **Room Mode** to **Peer Discussion**, "
            "configure 2–3 peers and a Summarizer model, and click **Start**._"
        )
    parts = [summary_md.strip()]
    if attributions:
        parts.append("\n---\n\n### Attribution Audit")
        for attr in attributions:
            name = str(attr.get("agent_name", "Peer"))
            accurate = bool(attr.get("accurate", True))
            note = str(attr.get("note") or "").strip()
            badge = "✅ Accurate" if accurate else "⚠️ Flagged"
            detail = f" — {note}" if note else ""
            parts.append(f"- **{name}**: {badge}{detail}")
    return "\n\n".join(parts)


def render_saved_discussion_markdown(
    turns: list[TurnRecord],
    agent_filter: str = "All Agents",
) -> str:
    """Render saved discussion rounds in clean Markdown, optionally filtered to one agent."""
    if not turns:
        return "_Select a saved run above to view every agent's discussion rounds in Markdown._"

    cleaned_filter = (agent_filter or "All Agents").strip()
    if cleaned_filter and cleaned_filter != "All Agents":
        selected = [t for t in turns if t.agent_name == cleaned_filter]
        if not selected:
            return f"_No turns recorded for **{cleaned_filter}**._"
        header = f"## Agent Chat Log — {cleaned_filter} ({len(selected)} turn(s))"
    else:
        selected = turns
        header = f"## Full Discussion Log ({len(selected)} turn(s))"

    blocks: list[str] = [header]
    for t in selected:
        phase = t.phase or t.role
        if phase == "chronicle":
            stage = f"Chronicle R{t.iteration}"
        elif phase == "chronicle_rollup":
            stage = "Chronicle Rollup"
        elif phase == "summary":
            stage = "Neutral Summary"
        elif phase == "attribution_check":
            stage = "Attribution Check"
        elif t.role == "peer":
            stage = f"Round {t.iteration}"
        else:
            stage = f"Iteration {t.iteration}"

        meta = [f"`{t.role}`", f"`{t.model_id}`"]
        if t.prompt_tokens or t.completion_tokens:
            meta.append(f"{t.prompt_tokens + t.completion_tokens:,} tok")
        if t.cost_usd > 0:
            meta.append(f"${t.cost_usd:.5f}")
        if t.latency_ms > 0:
            meta.append(format_duration_ms(t.latency_ms))
        if t.challenger_verdict and t.challenger_severity is not None:
            meta.append(f"**{t.challenger_verdict} ({t.challenger_severity}/5)**")

        body = (t.raw_output or "").strip() or "_(empty response)_"
        block = f"### {stage} · {t.agent_name}\n{' · '.join(meta)}\n\n{body}"
        if t.reasoning_content:
            safe_reason = t.reasoning_content.strip()
            block += (
                "\n\n<details>\n<summary>Show reasoning chain</summary>\n\n"
                f"```text\n{safe_reason}\n```\n\n</details>"
            )
        blocks.append(block)

    return "\n\n---\n\n".join(blocks)


def render_blackboard_markdown(board: BlackboardState | dict[str, Any] | None) -> str:
    """Format a BlackboardState snapshot as readable Markdown."""
    if not board:
        return (
            "### No Blackboard Snapshot Yet\n"
            "_Start a run in **Live Room** to watch the Leader synthesize the shared Blackboard after each iteration._"
        )
    if isinstance(board, dict):
        iteration = board.get("iteration", 0)
        raw_solution = board.get("current_solution", "")
        open_issues = board.get("open_issues", [])
        resolved = board.get("resolved_decisions", [])
        assumptions = board.get("key_assumptions", [])
    else:
        iteration = board.iteration
        raw_solution = board.current_solution
        open_issues = board.open_issues
        resolved = board.resolved_decisions
        assumptions = board.key_assumptions

    raw_cleaned = strip_pinned_goal(raw_solution) if raw_solution else ""
    solution = _normalize_markdown(raw_cleaned) if raw_cleaned else "_No solution drafted yet._"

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


def render_compare_blackboard_html(
    title: str,
    status: str,
    total_cost_usd: float,
    board: BlackboardState | dict[str, Any] | None,
) -> str:
    """Render a compact, scrollable HTML card for Compare Runs side-by-side Blackboards."""
    bb_md = render_blackboard_markdown(board)
    body_html = render_markdown_safe(bb_md)
    safe_title = html.escape(title)
    safe_status = html.escape(status)
    return (
        '<div class="ar-compare-card">'
        '<div class="ar-compare-card-head">'
        f'<div class="ar-compare-card-title">{safe_title}</div>'
        '<div class="ar-compare-card-meta">'
        f'<span class="ar-chip">{safe_status}</span>'
        f'<span class="ar-chip">${total_cost_usd:.4f}</span>'
        "</div>"
        "</div>"
        f'<div class="ar-turn-body ar-compare-card-body">{body_html}</div>'
        "</div>"
    )


def render_compare_peer_summary_html(
    title: str,
    status: str,
    total_cost_usd: float,
    peer_summary: dict[str, Any] | None,
) -> str:
    """Render a compact, scrollable HTML card for Compare Runs side-by-side Peer summaries."""
    summary_md = str((peer_summary or {}).get("summary_md") or "").strip()
    attributions = (peer_summary or {}).get("attributions") or []
    if not summary_md:
        body_md = "_No Peer Summary or Chronicle Rollup saved for this run._"
    else:
        body_md = summary_md
        if attributions:
            flagged = sum(1 for a in attributions if not a.get("accurate", True))
            badge_line = (
                f"**Attribution Audit:** ⚠️ {flagged}/{len(attributions)} flagged"
                if flagged
                else f"**Attribution Audit:** ✅ {len(attributions)}/{len(attributions)} accurate"
            )
            body_md = f"{badge_line}\n\n---\n\n{body_md}"
    body_html = render_markdown_safe(body_md)
    safe_title = html.escape(title)
    safe_status = html.escape(status)
    return (
        '<div class="ar-compare-card">'
        '<div class="ar-compare-card-head">'
        f'<div class="ar-compare-card-title">{safe_title}</div>'
        '<div class="ar-compare-card-meta">'
        '<span class="ar-chip">peer</span>'
        f'<span class="ar-chip">{safe_status}</span>'
        f'<span class="ar-chip">${total_cost_usd:.4f}</span>'
        "</div>"
        "</div>"
        f'<div class="ar-turn-body ar-compare-card-body">{body_html}</div>'
        "</div>"
    )


def detect_run_warnings(
    turns: list[Any],
    total_cost_usd: float = 0.0,
) -> list[str]:
    """Detect reasoning-heavy models (>60%), cost dominance (>50%), and length truncations."""
    if not turns:
        return []

    def _get(obj: Any, key: str, default: Any = None) -> Any:
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    llm_roles = {"leader", "worker", "challenger", "peer", "summarizer"}
    llm_turns = [t for t in turns if _get(t, "role") in llm_roles]
    if not llm_turns:
        return []

    by_agent: dict[str, dict[str, Any]] = {}
    trunc_count = 0
    for t in llm_turns:
        name = str(_get(t, "agent_name") or "Agent")
        model = str(_get(t, "model_id") or "")
        short_m = model.split("/", 1)[-1] if model else ""
        acc = by_agent.setdefault(name, {"model": short_m, "cost": 0.0, "comp": 0, "reas": 0})
        acc["cost"] += float(_get(t, "cost_usd") or 0.0)
        acc["comp"] += int(_get(t, "completion_tokens") or 0)
        acc["reas"] += int(_get(t, "reasoning_tokens") or 0)
        if str(_get(t, "finish_reason") or "") == "length":
            trunc_count += 1

    eff_total = total_cost_usd if total_cost_usd > 0 else sum(a["cost"] for a in by_agent.values())
    warnings: list[str] = []
    for name, acc in sorted(by_agent.items()):
        if acc["comp"] >= 200 and (acc["reas"] / acc["comp"]) > 0.60:
            pct = acc["reas"] / acc["comp"] * 100.0
            lbl = f"{name} ({acc['model']})" if acc["model"] else name
            warnings.append(f"High reasoning share: {lbl} spent {pct:.1f}% of output tokens reasoning.")
        if len(by_agent) >= 2 and eff_total > 0 and (acc["cost"] / eff_total) > 0.50:
            share = acc["cost"] / eff_total * 100.0
            lbl = f"{name} ({acc['model']})" if acc["model"] else name
            warnings.append(f"Cost dominance: {lbl} used {share:.0f}% (${acc['cost']:.4f}) of run cost.")
    if trunc_count > 0:
        warnings.append(f"Truncated outputs: {trunc_count} call(s) hit finish_reason='length'.")
    return warnings


def render_warnings_banner(warnings: list[str]) -> str:
    """Render a compact amber warning strip when run warnings exist, else empty string."""
    if not warnings:
        return ""
    items = " · ".join(html.escape(w) for w in warnings)
    return (
        '<div class="ar-status-banner" style="border-color:#f59e0b;background:rgba(245,158,11,0.10);margin:6px 0;" '
        'role="status">'
        '<span class="ar-status-badge" style="background:#f59e0b;color:#0b1120;">Warnings</span>'
        f'<span class="ar-status-msg">{items}</span>'
        "</div>"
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
    progress_pct = (
        min(100, max(0, int(round(summary.current_iteration / summary.max_iterations * 100))))
        if summary.max_iterations > 0
        else 0
    )
    is_finished = summary.status in {"completed", "stopped", "budget_reached", "error"}
    status_label = _STATUS_LABELS.get(summary.status, summary.status.title())
    cost_sub = (
        f'<span class="ar-kpi-pill ar-kpi-pill-{html.escape(summary.status)}">'
        f"{html.escape(status_label)}</span>"
        if is_finished
        else f"Est. max: ${summary.estimated_final_cost_usd:.4f} · {html.escape(status_label)}"
    )
    latency_display = format_duration_ms(summary.avg_latency_ms)
    if summary.room_mode == "peer":
        reas_pct = (
            summary.reasoning_tokens / summary.completion_tokens * 100.0
            if summary.completion_tokens > 0
            else 0.0
        )
        cache_pct = (
            summary.cached_tokens / summary.prompt_tokens * 100.0
            if summary.prompt_tokens > 0
            else 0.0
        )
        wall_str = format_duration_ms(summary.wall_clock_ms) if summary.wall_clock_ms > 0 else "—"
        fourth_card = f"""  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Round & Peer Mix</div>
    <div class="ar-kpi-value" style="color:#38bdf8;">{iter_display}</div>
    <div class="ar-kpi-progress"><div class="ar-kpi-progress-fill" style="width:{progress_pct}%;background:#38bdf8;"></div></div>
    <div class="ar-kpi-sub">Reas share: {reas_pct:.1f}% · Cache hit: {cache_pct:.1f}% · Wall-clock: {html.escape(wall_str)}</div>
  </div>"""
    else:
        fourth_card = f"""  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Iteration & Challenger</div>
    <div class="ar-kpi-value" style="color:{sev_color};">{iter_display}</div>
    <div class="ar-kpi-progress"><div class="ar-kpi-progress-fill" style="width:{progress_pct}%;background:{sev_color};"></div></div>
    <div class="ar-kpi-sub">Latest verdict: {html.escape(verdict_text)} · Severity: {sev_text}</div>
  </div>"""

    return f"""
<div class="ar-kpi-grid">
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Total Cost (USD)</div>
    <div class="ar-kpi-value">${summary.total_cost_usd:.4f}</div>
    <div class="ar-kpi-sub">{cost_sub}</div>
  </div>
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Total Tokens</div>
    <div class="ar-kpi-value">{summary.total_tokens:,}</div>
    <div class="ar-kpi-sub">In: {summary.prompt_tokens:,} · Out: {summary.completion_tokens:,} · Reas (in Out): {summary.reasoning_tokens:,} · Cache: {summary.cached_tokens:,}</div>
  </div>
  <div class="ar-kpi-card">
    <div class="ar-kpi-label">Avg Latency & Speed</div>
    <div class="ar-kpi-value">{html.escape(latency_display)}</div>
    <div class="ar-kpi-sub">Avg speed: {summary.avg_tokens_per_sec:.1f} tok/s</div>
  </div>
{fourth_card}
</div>
"""
