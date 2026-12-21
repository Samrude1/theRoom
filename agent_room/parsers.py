"""Robust JSON extraction and structured output parsers with safe fallbacks."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from prompts import FIXED_WORKER_PROMPTS
from schemas import (
    AttributionResult,
    BlackboardState,
    ChallengerEvaluation,
    LeaderSynthesis,
    RecruitedWorker,
    RecruitmentPlan,
)

_PARSE_ERRORS = (ValidationError, ValueError, TypeError)
_VALID_VERDICTS = {"REJECT", "REVISE", "APPROVE"}


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the outermost JSON object from raw model output (handling code fences)."""
    if not text:
        return None
    cleaned = text.strip()
    fenced = re.search(
        r"```(?:json)?\s*(\{.*?\})\s*```",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    candidate = fenced.group(1) if fenced else cleaned
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(candidate[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def parse_recruitment_plan(raw_output: str, max_workers: int) -> RecruitmentPlan:
    """Parse dynamic recruitment JSON safely with a fallback team."""
    data = extract_json_object(raw_output)
    if data:
        try:
            plan = RecruitmentPlan.model_validate(data)
            filtered = [
                w
                for w in plan.workers
                if w.name.strip()
                and "challenger" not in w.name.lower()
                and "red team" not in w.name.lower()
            ]
            if filtered:
                return RecruitmentPlan(workers=filtered[:max_workers])
        except _PARSE_ERRORS:
            pass

    fallback_workers = [
        RecruitedWorker(
            name=tpl["name"],
            specialty=tpl["specialty"],
            perspective=tpl["specialty"],
            system_prompt=tpl["system_prompt"],
        )
        for tpl in FIXED_WORKER_PROMPTS[: max(1, max_workers)]
    ]
    return RecruitmentPlan(workers=fallback_workers)


_CHAL_HEADER_RE = re.compile(
    r"^\s*#{1,3}\s*(Verdict|Severity|Critique)\s*:?\s*(.*)$",
    flags=re.IGNORECASE,
)


def _parse_markdown_challenger(raw_output: str) -> ChallengerEvaluation | None:
    """Parse Markdown section-header Challenger evaluation into a ChallengerEvaluation."""
    cleaned = raw_output.strip()
    if not cleaned:
        return None
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in cleaned.splitlines():
        match = _CHAL_HEADER_RE.match(line)
        if match:
            current_key = match.group(1).lower()
            sections.setdefault(current_key, [])
            inline = match.group(2).strip()
            if inline:
                sections[current_key].append(inline)
            continue
        if current_key is not None:
            sections[current_key].append(line)

    if "verdict" not in sections and "severity" not in sections:
        return None

    verdict_raw = " ".join(sections.get("verdict", [])).upper()
    verdict_match = re.search(r"\b(REJECT|REVISE|APPROVE)\b", verdict_raw)
    if not verdict_match:
        return None
    verdict = verdict_match.group(1)

    sev_raw = " ".join(sections.get("severity", []))
    sev_match = re.search(r"\b([1-5])\b", sev_raw)
    if not sev_match:
        return None
    severity = int(sev_match.group(1))

    critique = "\n".join(sections.get("critique", [])).strip() or cleaned
    return ChallengerEvaluation(
        critique=critique,
        severity=severity,
        verdict=verdict,  # type: ignore[arg-type]
        parse_ok=True,
    )


def parse_challenger_evaluation(raw_output: str) -> ChallengerEvaluation:
    """Parse Challenger output (JSON or Markdown headers); default to REVISE / severity 3."""
    data = extract_json_object(raw_output)
    if data:
        try:
            severity = max(1, min(5, int(data.get("severity", 3))))
            verdict = str(data.get("verdict", "REVISE")).upper().strip()
            if verdict not in _VALID_VERDICTS:
                verdict = "REVISE"
            critique = str(data.get("critique", "")).strip() or raw_output.strip()
            return ChallengerEvaluation(
                critique=critique,
                severity=severity,
                verdict=verdict,  # type: ignore[arg-type]
                parse_ok=True,
            )
        except _PARSE_ERRORS:
            pass

    md_eval = _parse_markdown_challenger(raw_output)
    if md_eval is not None:
        return md_eval

    return ChallengerEvaluation(
        critique=raw_output.strip() or "Challenger returned no structured critique.",
        severity=3,
        verdict="REVISE",
        parse_ok=False,
    )


def _extract_fallback_summary(raw_output: str, iteration: int) -> str:
    """Return a clean human-readable fallback summary when synthesis JSON is broken."""
    cleaned = raw_output.strip()
    if not cleaned:
        return f"⚠️ Structured synthesis JSON was empty for iteration {iteration} (previous Blackboard kept)."

    # If JSON was truncated mid-stream, try to recover the readable "summary" field.
    match = re.search(r'"summary"\s*:\s*"((?:\\.|[^"\\])*)"', cleaned, flags=re.DOTALL)
    if match:
        try:
            recovered = json.loads(f'"{match.group(1)}"').strip()
        except json.JSONDecodeError:
            recovered = match.group(1).strip()
        if recovered:
            return (
                f"⚠️ _Structured synthesis JSON was incomplete/malformed "
                f"(previous Blackboard kept)._\n\n{recovered}"
            )

    # Avoid dumping raw/truncated JSON braces into the Live Discussion card.
    if cleaned.startswith(("```", "{")):
        return (
            f"⚠️ Structured synthesis JSON for iteration {iteration} was malformed or truncated "
            "(previous Blackboard kept)."
        )
    return (
        f"⚠️ _Structured synthesis JSON was malformed (previous Blackboard kept)._\n\n"
        f"{cleaned[:600]}"
    )


_SYNTHESIS_SECTION_MAP = {
    "summary": "summary",
    "current solution": "current_solution",
    "open issues": "open_issues",
    "resolved decisions": "resolved_decisions",
    "key assumptions": "key_assumptions",
}
_SYNTHESIS_HEADER_RE = re.compile(
    r"^\s*#{1,3}\s*(Summary|Current Solution|Open Issues|Resolved Decisions|Key Assumptions)\s*:?\s*$",
    flags=re.IGNORECASE,
)


def _parse_markdown_bullets(block: str) -> list[str]:
    items: list[str] = []
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", line).strip()
        if not line or line.lower() in {"(none)", "_(none)_", "none", "n/a", "-"}:
            continue
        items.append(line)
    return items


def _parse_markdown_synthesis(
    raw_output: str,
    iteration: int,
    previous_board: BlackboardState,
) -> LeaderSynthesis | None:
    """Parse Markdown section-header synthesis output into a LeaderSynthesis."""
    cleaned = raw_output.strip()
    if not cleaned:
        return None
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in cleaned.splitlines():
        match = _SYNTHESIS_HEADER_RE.match(line)
        if match:
            current_key = _SYNTHESIS_SECTION_MAP[match.group(1).lower()]
            sections.setdefault(current_key, [])
            continue
        if current_key is not None:
            sections[current_key].append(line)

    if not sections or ("summary" not in sections and "current_solution" not in sections):
        return None

    summary_text = "\n".join(sections.get("summary", [])).strip()
    solution_text = "\n".join(sections.get("current_solution", [])).strip()
    open_issues = (
        _parse_markdown_bullets("\n".join(sections["open_issues"]))
        if "open_issues" in sections
        else list(previous_board.open_issues)
    )
    resolved_decisions = (
        _parse_markdown_bullets("\n".join(sections["resolved_decisions"]))
        if "resolved_decisions" in sections
        else list(previous_board.resolved_decisions)
    )
    key_assumptions = (
        _parse_markdown_bullets("\n".join(sections["key_assumptions"]))
        if "key_assumptions" in sections
        else list(previous_board.key_assumptions)
    )

    bb = BlackboardState(
        iteration=iteration,
        current_solution=solution_text or previous_board.current_solution,
        open_issues=open_issues,
        resolved_decisions=resolved_decisions,
        key_assumptions=key_assumptions,
    )
    return LeaderSynthesis(
        summary=summary_text or f"Completed synthesis for iteration {iteration}.",
        blackboard=bb,
        parse_ok=True,
    )


def parse_leader_synthesis(
    raw_output: str,
    iteration: int,
    previous_board: BlackboardState,
) -> LeaderSynthesis:
    """Parse Leader synthesis (JSON or Markdown sections), preserving previous state on failure."""
    data = extract_json_object(raw_output)
    if data:
        try:
            bb_raw = data.get("blackboard", data)
            if isinstance(bb_raw, dict):
                bb = BlackboardState(
                    iteration=iteration,
                    current_solution=str(
                        bb_raw.get("current_solution", previous_board.current_solution)
                    ),
                    open_issues=[
                        str(x) for x in bb_raw.get("open_issues", previous_board.open_issues)
                    ],
                    resolved_decisions=[
                        str(x)
                        for x in bb_raw.get(
                            "resolved_decisions", previous_board.resolved_decisions
                        )
                    ],
                    key_assumptions=[
                        str(x)
                        for x in bb_raw.get("key_assumptions", previous_board.key_assumptions)
                    ],
                )
                summary = (
                    str(data.get("summary", "")).strip()
                    or f"Completed synthesis for iteration {iteration}."
                )
                return LeaderSynthesis(summary=summary, blackboard=bb, parse_ok=True)
        except _PARSE_ERRORS:
            pass

    md_parsed = _parse_markdown_synthesis(raw_output, iteration, previous_board)
    if md_parsed is not None:
        return md_parsed

    fallback_bb = previous_board.model_copy(update={"iteration": iteration})
    return LeaderSynthesis(
        summary=_extract_fallback_summary(raw_output, iteration),
        blackboard=fallback_bb,
        parse_ok=False,
    )


def parse_attribution_result(agent_name: str, raw_output: str) -> AttributionResult:
    """Parse optional Peer attribution check JSON cleanly with a safe fallback."""
    data = extract_json_object(raw_output)
    if data is not None and "accurate" in data:
        raw_acc = data.get("accurate")
        if isinstance(raw_acc, bool):
            accurate = raw_acc
        elif isinstance(raw_acc, str):
            accurate = raw_acc.strip().lower() in {"true", "yes", "1"}
        else:
            accurate = bool(raw_acc)
        raw_note = data.get("note")
        note = str(raw_note).strip() if raw_note not in (None, "", "null") else None
        return AttributionResult(
            agent_name=agent_name,
            accurate=accurate,
            note=note if not accurate or note else None,
            parse_ok=True,
        )
    return AttributionResult(
        agent_name=agent_name,
        accurate=True,
        note=(raw_output.strip()[:240] or "Attribution output could not be parsed."),
        parse_ok=False,
    )
