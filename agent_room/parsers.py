"""Robust JSON extraction and structured output parsers with safe fallbacks."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from prompts import FIXED_WORKER_PROMPTS
from schemas import (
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


def parse_challenger_evaluation(raw_output: str) -> ChallengerEvaluation:
    """Parse Challenger JSON safely; default conservatively to REVISE / severity 3."""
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


def parse_leader_synthesis(
    raw_output: str,
    iteration: int,
    previous_board: BlackboardState,
) -> LeaderSynthesis:
    """Parse Leader synthesis JSON safely, preserving previous state on failure."""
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

    fallback_bb = previous_board.model_copy(update={"iteration": iteration})
    return LeaderSynthesis(
        summary=_extract_fallback_summary(raw_output, iteration),
        blackboard=fallback_bb,
        parse_ok=False,
    )
