"""Markdown end-of-run report builder (TL;DR first, deterministic, no LLM calls)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

_LLM_ROLES = {"leader", "worker", "challenger", "peer", "summarizer"}
_STATUS_ICONS = {
    "completed": "✅",
    "stopped": "⏹️",
    "budget_reached": "💰",
    "error": "❌",
    "running": "⏳",
}


def _cell(value: Any) -> str:
    """Make a value safe for a Markdown table cell."""
    return str(value if value is not None else "—").replace("|", "\\|").replace("\n", " ").strip()


def _fmt_duration(ms: float) -> str:
    seconds = ms / 1000.0
    if seconds < 1:
        return f"{ms:.0f} ms"
    if seconds < 90:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes}m {rest:02d}s"


def _short_model(model_id: str) -> str:
    return model_id.split("/", 1)[-1] if model_id else "—"


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- _(none)_"


def _issue_severity(text: str) -> int:
    match = re.match(r"\s*Severity\s+(\d)\s*/\s*5", text, flags=re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _strip_pinned_goal(solution: str) -> str:
    """Drop a repeated 'Pinned Goal' section that models sometimes copy into the solution."""
    lines = solution.splitlines()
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


def _demote_headings(text: str, levels: int = 2) -> str:
    """Shift headings down so the embedded solution nests under the report structure."""
    result: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence:
            m = re.match(r"^(#{1,6})(\s+.*)$", line)
            if m:
                line = "#" * min(6, len(m.group(1)) + levels) + m.group(2)
        result.append(line)
    return "\n".join(result)


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _compute_wall_clock_ms(run: dict[str, Any], turns: list[dict[str, Any]]) -> float:
    """Compute elapsed wall-clock milliseconds from run creation (or earliest turn start) to last turn end."""
    end_times = [dt for t in turns if (dt := _parse_iso(t.get("timestamp"))) is not None]
    if not end_times:
        return 0.0
    max_end = max(end_times)
    created = _parse_iso(run.get("created_at"))
    if created is not None and max_end >= created:
        return (max_end - created).total_seconds() * 1000.0
    start_candidates: list[float] = []
    for t in turns:
        dt = _parse_iso(t.get("timestamp"))
        if dt is not None:
            lat_s = float(t.get("latency_ms") or 0.0) / 1000.0
            start_candidates.append(dt.timestamp() - max(0.0, lat_s))
    if not start_candidates:
        return 0.0
    return max(0.0, (max_end.timestamp() - min(start_candidates)) * 1000.0)


def _display_stage(turn: dict[str, Any]) -> tuple[int, str]:
    """Return ``(sort_order, label)`` separating Chronicle, Rollup, Summary & Attribution."""
    phase = str(turn.get("phase") or "")
    it = int(turn.get("iteration") or 0)
    if phase == "chronicle":
        return (it * 10 + 1, f"Chr R{it}")
    if phase == "chronicle_rollup":
        return (10_000, "Rollup")
    if phase == "summary":
        return (10_000, "Summary")
    if phase == "attribution_check":
        return (20_000, "Attribution")
    return (it * 10, f"R{it}")


def _build_peer_markdown_report(
    details: dict[str, Any],
    *,
    include_transcript: bool = False,
    chart_image_name: str | None = None,
) -> str:
    """Build a dedicated Peer Discussion Room Markdown report with zero Team-mode leakage."""
    run = details["run"]
    turns: list[dict[str, Any]] = details["turns"]
    cfg: dict[str, Any] = run.get("config") or {}
    peer_summary: dict[str, Any] | None = details.get("peer_summary")

    status = str(run.get("status", "?"))
    name = str(run.get("name", run.get("run_id", "Peer Discussion")))
    llm_turns = [t for t in turns if t.get("role") in _LLM_ROLES]
    total_cost = float(run.get("total_cost_usd") or 0.0)
    total_tokens = int(run.get("total_tokens") or 0)
    done_rounds = int(run.get("completed_iterations") or 0)
    max_rounds = int(run.get("max_iterations") or cfg.get("num_rounds") or 0)
    parse_failures = int(run.get("parse_failures") or 0)
    call_time_ms = sum(float(t.get("latency_ms") or 0.0) for t in llm_turns)
    wall_clock_ms = _compute_wall_clock_ms(run, turns)

    total_prompt = sum(int(t.get("prompt_tokens") or 0) for t in llm_turns)
    total_completion = sum(int(t.get("completion_tokens") or 0) for t in llm_turns)
    total_reasoning = sum(int(t.get("reasoning_tokens") or 0) for t in llm_turns)
    total_cached = sum(int(t.get("cached_tokens") or 0) for t in llm_turns)
    reas_share = (total_reasoning / total_completion * 100.0) if total_completion > 0 else 0.0
    cache_share = (total_cached / total_prompt * 100.0) if total_prompt > 0 else 0.0

    topic = str(run.get("problem_statement") or cfg.get("topic") or "").strip()
    context = str(run.get("success_criteria") or cfg.get("context") or "").strip()
    peers_cfg = cfg.get("peers") or []
    peers_label = (
        ", ".join(
            f"**{_cell(p.get('name', 'Peer'))}** (`{_cell(p.get('model_id', ''))}`)"
            for p in peers_cfg
        )
        if peers_cfg
        else "—"
    )
    summarizer_model = str(
        (peer_summary or {}).get("summarizer_model_id") or cfg.get("summarizer_model_id") or "—"
    )
    random_seed = cfg.get("random_seed")
    ctx_window = cfg.get("context_window_rounds")
    ctx_label = "Full transcript" if ctx_window is None else f"Pinned R1 + last {ctx_window} completed"

    attributions: list[dict[str, Any]] = (peer_summary or {}).get("attributions") or []
    summary_md = str((peer_summary or {}).get("summary_md") or "").strip()

    slowest = max(llm_turns, key=lambda t: float(t.get("latency_ms") or 0.0), default=None)
    icon = _STATUS_ICONS.get(status, "")

    tldr = [
        f"- **Outcome:** {icon} `{status}` after {done_rounds}/{max_rounds} peer rounds ({len(llm_turns)} LLM calls).",
        f"- **Cost and size:** ${total_cost:.4f}, {total_tokens:,} tokens "
        f"({total_prompt:,} in · {total_completion:,} out · {reas_share:.1f}% reasoning · {cache_share:.1f}% cache hit).",
        f"- **Timing:** {_fmt_duration(wall_clock_ms)} wall-clock · {_fmt_duration(call_time_ms)} summed model call time.",
    ]
    if slowest is not None and float(slowest.get("latency_ms") or 0.0) > 0:
        tldr.append(
            f"- **Slowest call:** {slowest.get('agent_name')} (`{slowest.get('model_id')}`), "
            f"{_display_stage(slowest)[1]}, {_fmt_duration(float(slowest['latency_ms']))}."
        )
    if attributions:
        flagged = [a for a in attributions if not a.get("accurate", True)]
        if flagged:
            tldr.append(
                f"- **Attribution audit:** ⚠️ {len(flagged)}/{len(attributions)} peer(s) flagged inaccuracies."
            )
        else:
            tldr.append(
                f"- **Attribution audit:** ✅ All {len(attributions)} peer(s) confirmed accuracy."
            )
    if parse_failures > 0:
        tldr.append(f"- **Parse warnings:** {parse_failures} attribution parse failure(s).")
    from ui.renderers import detect_run_warnings

    for warn in detect_run_warnings(turns, total_cost):
        tldr.append(f"- **Warning:** ⚠️ {warn}")

    parts: list[str] = [
        f"# {name}",
        "",
        "## TL;DR",
        "",
        "\n".join(tldr),
        "",
    ]
    if chart_image_name:
        parts += [f"![Telemetry Charts]({chart_image_name})", ""]

    parts += [
        "---",
        "",
        "## Run Overview",
        "",
        "| Field | Value |",
        "| :-- | :-- |",
        f"| Run ID | `{_cell(run.get('run_id'))}` |",
        f"| Created | {_cell(run.get('created_at'))} |",
        "| Mode | peer |",
        f"| Peers | {peers_label} |",
        f"| Summarizer | `{_cell(summarizer_model)}` |",
        f"| Random seed | `{random_seed}` |" if random_seed is not None else "| Random seed | — |",
        f"| Context window | {ctx_label} |",
        f"| Wall-clock duration | {_fmt_duration(wall_clock_ms)} |",
        f"| Summed model call time | {_fmt_duration(call_time_ms)} |",
        f"| Budget cap | ${float(cfg.get('max_budget_usd') or 0.0):.2f} |",
        "",
        "### Topic",
        "",
        topic or "_Not recorded._",
        "",
    ]
    if context:
        parts += ["### Context & Constraints", "", context, ""]

    parts += [
        "## Neutral Summary",
        "",
        _demote_headings(summary_md, levels=1) if summary_md else "_No summary was generated._",
        "",
    ]

    if attributions:
        parts += ["### Attribution Audit", ""]
        for attr in attributions:
            a_name = str(attr.get("agent_name", "Peer"))
            accurate = bool(attr.get("accurate", True))
            note = str(attr.get("note") or "").strip()
            badge = "✅ Accurate" if accurate else "⚠️ Flagged"
            detail = f" — {note}" if note else ""
            parts.append(f"- **{a_name}:** {badge}{detail}")
        parts.append("")

    # Shuffled speaking orders (Rounds 2..N).
    raw_orders = run.get("round_orders_json")
    if raw_orders:
        try:
            round_orders = json.loads(raw_orders) if isinstance(raw_orders, str) else raw_orders
        except json.JSONDecodeError:
            round_orders = {}
        if isinstance(round_orders, dict) and round_orders:
            parts += ["## Shuffled Speaking Orders", ""]
            for r_key in sorted(round_orders.keys(), key=lambda x: int(x) if str(x).isdigit() else 999):
                order_list = round_orders[r_key]
                parts.append(f"- **Round {r_key}:** " + " → ".join(str(x) for x in order_list))
            parts.append("")

    # Per-stage table (Summary and Attribution separated from final Peer round).
    by_stage: dict[tuple[int, str], dict[str, Any]] = {}
    for t in llm_turns:
        key = _display_stage(t)
        row = by_stage.setdefault(
            key,
            {
                "phase": str(t.get("phase") or t.get("role") or ""),
                "tokens": 0,
                "vis": 0,
                "reas": 0,
                "cached": 0,
                "cost": 0.0,
                "ms": 0.0,
                "order": [],
            },
        )
        p_tok = int(t.get("prompt_tokens") or 0)
        c_tok = int(t.get("completion_tokens") or 0)
        r_tok = int(t.get("reasoning_tokens") or 0)
        ca_tok = int(t.get("cached_tokens") or 0)
        row["tokens"] += p_tok + c_tok
        row["vis"] += max(0, c_tok - r_tok)
        row["reas"] += r_tok
        row["cached"] += ca_tok
        row["cost"] += float(t.get("cost_usd") or 0.0)
        row["ms"] += float(t.get("latency_ms") or 0.0)
        row["order"].append(str(t.get("agent_name") or ""))

    if by_stage:
        parts += [
            "## Stages",
            "",
            "| Stage | Phase | Tokens | Visible out | Reasoning | Cached | Cost | Call time | Order |",
            "| :-- | :-- | --: | --: | --: | --: | --: | --: | :-- |",
        ]
        for (_ord, label), r in sorted(by_stage.items(), key=lambda kv: kv[0][0]):
            order_str = " → ".join(r["order"]) if r["phase"] in {"blind_opening", "round_robin"} else "—"
            parts.append(
                f"| {label} | {_cell(r['phase'])} | {r['tokens']:,} | {r['vis']:,} | "
                f"{r['reas']:,} | {r['cached']:,} | ${r['cost']:.4f} | "
                f"{_fmt_duration(r['ms'])} | {_cell(order_str)} |"
            )
        parts.append("")

    # Per-agent table.
    by_agent: dict[tuple[str, str], dict[str, Any]] = {}
    for t in llm_turns:
        key = (str(t.get("agent_name")), str(t.get("model_id")))
        a = by_agent.setdefault(
            key, {"calls": 0, "tin": 0, "tout": 0, "tre": 0, "tca": 0, "cost": 0.0, "ms": 0.0}
        )
        a["calls"] += 1
        a["tin"] += int(t.get("prompt_tokens") or 0)
        a["tout"] += int(t.get("completion_tokens") or 0)
        a["tre"] += int(t.get("reasoning_tokens") or 0)
        a["tca"] += int(t.get("cached_tokens") or 0)
        a["cost"] += float(t.get("cost_usd") or 0.0)
        a["ms"] += float(t.get("latency_ms") or 0.0)
    if by_agent:
        parts += [
            "## Agents and Models",
            "",
            "| Agent | Model | Calls | Tokens in | Visible out | Reasoning | Cached | Cost | Share | Avg latency |",
            "| :-- | :-- | --: | --: | --: | --: | --: | --: | --: | --: |",
        ]
        for (agent, model), a in sorted(by_agent.items(), key=lambda kv: kv[1]["cost"], reverse=True):
            share = (a["cost"] / total_cost * 100) if total_cost > 0 else 0.0
            vis_out = max(0, a["tout"] - a["tre"])
            parts.append(
                f"| {_cell(agent)} | `{_cell(_short_model(model))}` | {a['calls']} | {a['tin']:,} | "
                f"{vis_out:,} | {a['tre']:,} | {a['tca']:,} | ${a['cost']:.4f} | {share:.0f}% | "
                f"{_fmt_duration(a['ms'] / a['calls'])} |"
            )
        parts.append("")

    if include_transcript:
        parts += ["## Appendix: Full Discussion Transcript", ""]
        for t in turns:
            stage_label = _display_stage(t)[1]
            parts += [
                f"### {stage_label} · {_cell(t.get('agent_name'))} "
                f"({_cell(t.get('phase') or t.get('role'))}, `{_cell(t.get('model_id'))}`)",
                "",
                _demote_headings(str(t.get("raw_output", "")).strip(), levels=1),
                "",
                "---",
                "",
            ]

    return "\n".join(parts).rstrip() + "\n"


def build_markdown_report(
    details: dict[str, Any],
    include_transcript: bool = False,
    chart_image_name: str | None = None,
) -> str:
    """Build a Markdown report with a TL;DR at the top from `get_run_details` output."""
    run = details["run"]
    if str(run.get("room_mode") or "") == "peer" or str(run.get("team_mode") or "") == "peer":
        return _build_peer_markdown_report(
            details,
            include_transcript=include_transcript,
            chart_image_name=chart_image_name,
        )

    turns: list[dict[str, Any]] = details["turns"]
    boards: list[dict[str, Any]] = details["blackboards"]
    cfg: dict[str, Any] = run.get("config") or {}

    status = str(run.get("status", "?"))
    name = str(run.get("name", run.get("run_id", "Run")))
    llm_turns = [t for t in turns if t.get("role") in _LLM_ROLES]
    total_cost = float(run.get("total_cost_usd") or 0.0)
    total_tokens = int(run.get("total_tokens") or 0)
    done_iters = int(run.get("completed_iterations") or 0)
    max_iters = int(run.get("max_iterations") or cfg.get("max_iterations") or 0)
    parse_failures = int(run.get("parse_failures") or 0)
    call_time_ms = sum(float(t.get("latency_ms") or 0.0) for t in llm_turns)
    wall_clock_ms = _compute_wall_clock_ms(run, turns)

    chal = [t for t in turns if t.get("challenger_severity") is not None]
    sev_trail = [int(t["challenger_severity"]) for t in chal]
    last_verdict = (chal[-1].get("challenger_verdict") if chal else None) or run.get("final_verdict") or "—"

    final_state = boards[-1]["state"] if boards else {}
    open_issues = [str(x) for x in final_state.get("open_issues", [])]
    resolved = [str(x) for x in final_state.get("resolved_decisions", [])]
    assumptions = [str(x) for x in final_state.get("key_assumptions", [])]
    solution = _strip_pinned_goal(str(final_state.get("current_solution", "") or ""))

    # ---- TL;DR -----------------------------------------------------------
    icon = _STATUS_ICONS.get(status, "")
    if sev_trail:
        trend = " → ".join(str(s) for s in sev_trail)
        if len(sev_trail) > 1 and sev_trail[-1] < sev_trail[0]:
            direction = "improved"
        elif len(sev_trail) > 1 and sev_trail[-1] > sev_trail[0]:
            direction = "got worse"
        else:
            direction = "did not change"
        severity_line = (
            f"Challenger verdict **{last_verdict}**, severity {trend} (/5), which {direction} over the run."
        )
    else:
        severity_line = "No Challenger evaluation was recorded."

    top_issues = sorted(open_issues, key=_issue_severity, reverse=True)[:3]
    top_sev = _issue_severity(top_issues[0]) if top_issues else 0
    slowest = max(llm_turns, key=lambda t: float(t.get("latency_ms") or 0.0), default=None)

    tldr = [
        f"- **Outcome:** {icon} `{status}` after {done_iters}/{max_iters} iterations. {severity_line}",
        f"- **Cost and size:** ${total_cost:.4f}, {total_tokens:,} tokens, "
        f"{_fmt_duration(wall_clock_ms)} wall-clock ({_fmt_duration(call_time_ms)} of total model call time).",
        f"- **Open issues at the end:** {len(open_issues)}"
        + (f" (highest severity {top_sev}/5)." if top_sev > 0 else "."),
    ]
    if top_issues:
        tldr.append("- **Top open issues:**\n" + "\n".join(f"  - {i}" for i in top_issues))
    if slowest is not None and float(slowest.get("latency_ms") or 0.0) > 0:
        tldr.append(
            f"- **Slowest call:** {slowest.get('agent_name')} (`{slowest.get('model_id')}`), "
            f"iteration {slowest.get('iteration')}, {_fmt_duration(float(slowest['latency_ms']))}."
        )
    if parse_failures > 0:
        tldr.append(
            f"- **Parse warnings:** {parse_failures} structured output parse failure(s) "
            "(previous Blackboard retained on synthesis fallback)."
        )
    from ui.renderers import detect_run_warnings

    for warn in detect_run_warnings(turns, total_cost):
        tldr.append(f"- **Warning:** ⚠️ {warn}")

    parts: list[str] = [
        f"# {name}",
        "",
        "## TL;DR",
        "",
        "\n".join(tldr),
        "",
        *([f"![Telemetry Charts]({chart_image_name})", ""] if chart_image_name else []),
        "---",
        "",
        "## Run Overview",
        "",
        "| Field | Value |",
        "| :-- | :-- |",
        f"| Run ID | `{_cell(run.get('run_id'))}` |",
        f"| Created | {_cell(run.get('created_at'))} |",
        f"| Mode | {_cell(run.get('team_mode'))} |",
        f"| Leader | `{_cell(cfg.get('leader_model'))}` |",
        f"| Workers | {', '.join(f'`{_cell(m)}`' for m in cfg.get('worker_models', []) or []) or '—'} |",
        f"| Challenger | `{_cell(cfg.get('challenger_model'))}` |",
        f"| Budget cap | ${float(cfg.get('max_budget_usd') or 0.0):.2f} |",
        "",
        "### Problem Statement",
        "",
        str(cfg.get("problem_statement", "") or "_Not recorded._"),
        "",
        "### Success Criteria",
        "",
        str(cfg.get("success_criteria", "") or "_Not specified._"),
        "",
        "## Final Solution",
        "",
        _demote_headings(solution) if solution else "_No solution was drafted._",
        "",
        "## Open Issues",
        "",
        _bullets(open_issues),
        "",
        "## Resolved Decisions",
        "",
        _bullets(resolved),
        "",
        "## Key Assumptions",
        "",
        _bullets(assumptions),
        "",
    ]

    # ---- Per-iteration table ---------------------------------------------
    by_iter: dict[int, dict[str, Any]] = {}
    for t in llm_turns:
        it = int(t.get("iteration") or 0)
        row = by_iter.setdefault(it, {"tokens": 0, "cost": 0.0, "ms": 0.0, "sev": None, "verdict": None})
        row["tokens"] += int(t.get("prompt_tokens") or 0) + int(t.get("completion_tokens") or 0)
        row["cost"] += float(t.get("cost_usd") or 0.0)
        row["ms"] += float(t.get("latency_ms") or 0.0)
        if t.get("challenger_severity") is not None:
            row["sev"] = t["challenger_severity"]
            row["verdict"] = t.get("challenger_verdict")
    if by_iter:
        parts += [
            "## Iterations",
            "",
            "| Iter | Tokens | Cost | Call time | Severity | Verdict |",
            "| --: | --: | --: | --: | --: | :-- |",
        ]
        for it in sorted(by_iter):
            r = by_iter[it]
            sev = f"{r['sev']}/5" if r["sev"] is not None else "—"
            parts.append(
                f"| {it} | {r['tokens']:,} | ${r['cost']:.4f} | {_fmt_duration(r['ms'])} | {sev} | {_cell(r['verdict'])} |"
            )
        parts.append("")

    # ---- Per-agent table -------------------------------------------------
    by_agent: dict[tuple[str, str], dict[str, Any]] = {}
    for t in llm_turns:
        key = (str(t.get("agent_name")), str(t.get("model_id")))
        a = by_agent.setdefault(key, {"calls": 0, "tin": 0, "tout": 0, "tre": 0, "cost": 0.0, "ms": 0.0})
        a["calls"] += 1
        a["tin"] += int(t.get("prompt_tokens") or 0)
        a["tout"] += int(t.get("completion_tokens") or 0)
        a["tre"] += int(t.get("reasoning_tokens") or 0)
        a["cost"] += float(t.get("cost_usd") or 0.0)
        a["ms"] += float(t.get("latency_ms") or 0.0)
    if by_agent:
        parts += [
            "## Agents and Models",
            "",
            "| Agent | Model | Calls | Tokens in | Tokens out | Reasoning | Cost | Share | Avg latency |",
            "| :-- | :-- | --: | --: | --: | --: | --: | --: | --: |",
        ]
        for (agent, model), a in sorted(by_agent.items(), key=lambda kv: kv[1]["cost"], reverse=True):
            share = (a["cost"] / total_cost * 100) if total_cost > 0 else 0.0
            parts.append(
                f"| {_cell(agent)} | `{_cell(_short_model(model))}` | {a['calls']} | {a['tin']:,} | "
                f"{a['tout']:,} | {a['tre']:,} | ${a['cost']:.4f} | {share:.0f}% | "
                f"{_fmt_duration(a['ms'] / a['calls'])} |"
            )
        parts.append("")

    # ---- Challenger history ----------------------------------------------
    if chal:
        parts += ["## Challenger History", ""]
        for t in chal:
            parts += [
                f"### Iteration {t.get('iteration')}: {t.get('challenger_verdict')} (severity {t.get('challenger_severity')}/5)",
                "",
                str(t.get("raw_output", "")).strip(),
                "",
            ]

    # ---- Optional full transcript ----------------------------------------
    if include_transcript:
        parts += ["## Appendix: Full Discussion Transcript", ""]
        for t in turns:
            parts += [
                f"### Iter {t.get('iteration')} · {_cell(t.get('agent_name'))} "
                f"({_cell(t.get('role'))}, `{_cell(t.get('model_id'))}`)",
                "",
                _demote_headings(str(t.get("raw_output", "")).strip(), levels=1),
                "",
                "---",
                "",
            ]

    return "\n".join(parts).rstrip() + "\n"
