"""Markdown end-of-run report builder (TL;DR first, deterministic, no LLM calls)."""

from __future__ import annotations

import re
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


def build_markdown_report(details: dict[str, Any], include_transcript: bool = False) -> str:
    """Build a Markdown report with a TL;DR at the top from `get_run_details` output."""
    run = details["run"]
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
        f"{_fmt_duration(call_time_ms)} of total model call time.",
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

    parts: list[str] = [
        f"# {name}",
        "",
        "## TL;DR",
        "",
        "\n".join(tldr),
        "",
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
                "<details>",
                f"<summary>Iter {t.get('iteration')} · {_cell(t.get('agent_name'))} "
                f"({_cell(t.get('role'))}, {_cell(t.get('model_id'))})</summary>",
                "",
                _demote_headings(str(t.get("raw_output", "")).strip(), levels=1),
                "",
                "</details>",
                "",
            ]

    return "\n".join(parts).rstrip() + "\n"
