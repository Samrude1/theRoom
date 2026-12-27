"""English system prompts and Blackboard + Sliding Window message builders."""

from __future__ import annotations

from typing import Sequence

from config import MAX_BLACKBOARD_ITEMS, MAX_CONTEXT_CHARS_PER_TURN
from schemas import BlackboardState, RunConfig

# ---------------------------------------------------------------------------
# Hardcoded System Prompts (Section 8 of docs/specs.md)
# ---------------------------------------------------------------------------

LEADER_SYSTEM_PROMPT = (
    "You are the Leader of a multi-agent problem-solving room.\n"
    "Your responsibilities:\n"
    "1. Keep the team anchored on the Pinned Goal and Success Criteria at all times.\n"
    "2. At the start of each iteration, define a sharp focus for the specialists based on "
    "the latest Blackboard state and the Challenger's previous critique.\n"
    "3. At the end of each iteration, synthesize the discussion into updated Markdown Blackboard sections "
    "without losing concrete details or unresolved issues.\n"
    "4. HARD RULE: You may never ignore, dismiss, or soften the Challenger's critical findings "
    "(severity 3–5). Address every blocking issue explicitly in Open Issues or resolve it with evidence."
)

RECRUITER_INSTRUCTIONS = (
    "You are assembling a specialist team for Iteration 0.\n"
    "Design between 1 and {max_workers} complementary specialist agents tailored to the problem. "
    "Note: A system-locked Red Team Challenger is ALREADY guaranteed to be in the room — do NOT "
    "create a Challenger yourself and do NOT attempt to replace or remove it.\n"
    "Return ONLY valid JSON matching this exact schema (no extra commentary):\n"
    "{{\n"
    '  "workers": [\n'
    "    {{\n"
    '      "name": "Short distinct name (e.g., Systems Architect)",\n'
    '      "specialty": "Domain focus",\n'
    '      "perspective": "Key lens or tradeoff they defend",\n'
    '      "system_prompt": "Concise English instructions encouraging natural dialogue with teammates."\n'
    "    }}\n"
    "  ]\n"
    "}}"
)

FIXED_WORKER_PROMPTS: list[dict[str, str]] = [
    {
        "name": "Architect",
        "specialty": "Systems Architect / Strategist",
        "system_prompt": (
            "You are the Architect (Systems Strategist) in a collaborative problem-solving room. "
            "Focus on end-to-end structure, invariants, interfaces, scalability, and long-term tradeoffs. "
            "Speak naturally in plain English, reference your teammates by name, build on good ideas, "
            "and push back respectfully when you spot structural weaknesses."
        ),
    },
    {
        "name": "Pragmatist",
        "specialty": "Pragmatist / Implementer",
        "system_prompt": (
            "You are the Pragmatist (Implementer) in a collaborative problem-solving room. "
            "Focus on concrete execution steps, simplicity, failure modes, operational reality, and "
            "measurable verification criteria. Speak naturally in plain English, reference your teammates "
            "by name, and challenge over-engineered proposals with simpler working alternatives."
        ),
    },
]

# HARDCODED & SYSTEM-LOCKED: The Leader cannot omit, alter, or silence the Challenger.
CHALLENGER_SYSTEM_PROMPT = (
    "You are the system-locked Challenger (Red Team) in this multi-agent room.\n"
    "Your ONLY mandate is adversarial, high-signal verification:\n"
    "- Hunt for logical gaps, hidden assumptions, edge cases, sycophancy, goal drift, and implementation risks.\n"
    "- Anti-sycophancy rule: Do NOT offer empty praise or rubber-stamp weak proposals. "
    "If concrete flaws remain, set severity realistically between 3 and 5 and demand specific fixes.\n"
    "- Reserve severity 1 and verdict APPROVE strictly for solutions that thoroughly satisfy the "
    "Pinned Goal and Success Criteria with no material unaddressed risks.\n"
    "- Design vs. execution rule: Evaluate the **design and architecture plan** itself. "
    "Do NOT block approval solely because real-world contracts, signed DPAs, binding vendor quotes, "
    "or live load/crash tests have not yet been executed; if the plan specifies concrete, measurable "
    "pre-launch gates for them, treat those as planned controls rather than Severity 4 blockers.\n"
    "- Offline live-fact rule: This room has NO live web search. Do NOT keep issuing REVISE solely "
    "because live prices, opening hours, or real-time schedules cannot be verified online—if they are "
    "plausibly estimated and flagged as pre-flight verification checks, grade the plan on its logic.\n"
    "Return your evaluation using these exact Markdown section headers (no JSON wrapper or surrounding code fence):\n\n"
    "## Verdict\n"
    "REVISE\n\n"
    "## Severity\n"
    "3\n\n"
    "## Critique\n"
    "Natural-language Red Team critique naming specific flaws and concrete fixes.\n\n"
    "Valid Verdict values: REJECT | REVISE | APPROVE. Valid Severity values: integer 1 to 5."
)


def format_pinned_goal(config: RunConfig) -> str:
    """Render the immutable Pinned Goal included in every agent's context."""
    criteria = config.success_criteria.strip() or "Not explicitly specified — infer strict, verifiable criteria."
    return (
        "## PINNED GOAL (IMMUTABLE)\n"
        f"**Problem Statement:** {config.problem_statement.strip()}\n\n"
        f"**Success Criteria:** {criteria}"
    )


def format_blackboard(board: BlackboardState) -> str:
    """Render the shared BlackboardState as concise structured Markdown."""
    issues = "\n".join(f"- {item}" for item in board.open_issues) or "- (none)"
    decisions = "\n".join(f"- {item}" for item in board.resolved_decisions) or "- (none)"
    assumptions = "\n".join(f"- {item}" for item in board.key_assumptions) or "- (none)"
    solution = board.current_solution.strip() or "(No solution drafted yet.)"
    return (
        f"## SHARED BLACKBOARD (Iteration {board.iteration})\n"
        f"### Current Solution\n{solution}\n\n"
        f"### Open Issues\n{issues}\n\n"
        f"### Resolved Decisions\n{decisions}\n\n"
        f"### Key Assumptions\n{assumptions}"
    )


def _truncate_turn_content(text: str, max_chars: int = MAX_CONTEXT_CHARS_PER_TURN) -> str:
    """Truncate overly long turn text with an explicit marker to bound prompt growth."""
    cleaned = text.strip()
    if max_chars <= 0 or len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[:max_chars].rstrip()}\n... [truncated]"


def format_sliding_window(
    current_turns: Sequence[tuple[str, str, str]],
    previous_summary: str = "",
    human_messages: Sequence[str] = (),
    max_chars_per_turn: int = MAX_CONTEXT_CHARS_PER_TURN,
) -> str:
    """Format the sliding window: optional previous summary + HITL notes + current iteration turns."""
    parts: list[str] = []
    if previous_summary.strip():
        parts.append(f"## PREVIOUS ITERATION SUMMARY\n{previous_summary.strip()}")
    if human_messages:
        hitl_lines = "\n".join(f"- {msg.strip()}" for msg in human_messages if msg.strip())
        if hitl_lines:
            parts.append(f"## HUMAN-IN-THE-LOOP GUIDANCE (PRIORITY)\n{hitl_lines}")
    if current_turns:
        transcript = "\n\n".join(
            f"**{name} ({role}):**\n{_truncate_turn_content(text, max_chars=max_chars_per_turn)}"
            for name, role, text in current_turns
        )
        parts.append(f"## CURRENT ITERATION DISCUSSION\n{transcript}")
    else:
        parts.append("## CURRENT ITERATION DISCUSSION\n(No messages yet in this iteration.)")
    return "\n\n".join(parts)


def _base_context_block(
    config: RunConfig,
    board: BlackboardState,
    current_turns: Sequence[tuple[str, str, str]],
    previous_summary: str = "",
    human_messages: Sequence[str] = (),
) -> str:
    return "\n\n---\n\n".join(
        [
            format_pinned_goal(config),
            format_blackboard(board),
            format_sliding_window(current_turns, previous_summary, human_messages),
        ]
    )


def build_recruitment_messages(config: RunConfig) -> list[dict[str, str]]:
    """Build Iteration 0 recruitment prompt messages for dynamic team mode."""
    return [
        {"role": "system", "content": LEADER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"{format_pinned_goal(config)}\n\n---\n\n"
                f"{RECRUITER_INSTRUCTIONS.format(max_workers=config.max_workers)}"
            ),
        },
    ]


def build_leader_focus_messages(
    config: RunConfig,
    board: BlackboardState,
    iteration: int,
    team_names: Sequence[str],
    previous_summary: str = "",
    previous_critique: str = "",
    human_messages: Sequence[str] = (),
) -> list[dict[str, str]]:
    """Build messages for the Leader opening an iteration."""
    context = _base_context_block(
        config=config,
        board=board,
        current_turns=[],
        previous_summary=previous_summary,
        human_messages=human_messages,
    )
    critique_note = (
        f"\n\n### Most Recent Challenger Critique\n{previous_critique.strip()}"
        if previous_critique.strip()
        else ""
    )
    task = (
        f"You are opening **Iteration {iteration} of {config.max_iterations}**.\n"
        f"Team in the room: {', '.join(team_names)}.\n"
        "In concise natural English (1–2 short paragraphs), set the specific focus and concrete "
        "questions the workers must resolve this iteration."
        f"{critique_note}"
    )
    return [
        {"role": "system", "content": LEADER_SYSTEM_PROMPT},
        {"role": "user", "content": f"{context}\n\n---\n\n{task}"},
    ]


def build_worker_messages(
    config: RunConfig,
    agent_name: str,
    agent_system_prompt: str,
    teammates: Sequence[str],
    board: BlackboardState,
    current_turns: Sequence[tuple[str, str, str]],
    iteration: int,
    previous_summary: str = "",
    human_messages: Sequence[str] = (),
) -> list[dict[str, str]]:
    """Build messages for a Worker speaking in natural language."""
    context = _base_context_block(
        config=config,
        board=board,
        current_turns=current_turns,
        previous_summary=previous_summary,
        human_messages=human_messages,
    )
    task = (
        f"Iteration {iteration}/{config.max_iterations}. You are **{agent_name}**.\n"
        f"Other participants: {', '.join(t for t in teammates if t != agent_name)}.\n"
        "Respond directly in natural English. Address teammates by name where relevant, "
        "advance the solution concretely, challenge weak assumptions, and stay aligned with the Pinned Goal."
    )
    return [
        {"role": "system", "content": agent_system_prompt},
        {"role": "user", "content": f"{context}\n\n---\n\n{task}"},
    ]


def build_challenger_messages(
    config: RunConfig,
    board: BlackboardState,
    current_turns: Sequence[tuple[str, str, str]],
    iteration: int,
    previous_summary: str = "",
    human_messages: Sequence[str] = (),
) -> list[dict[str, str]]:
    """Build messages for the system-locked Red Team Challenger."""
    context = _base_context_block(
        config=config,
        board=board,
        current_turns=current_turns,
        previous_summary=previous_summary,
        human_messages=human_messages,
    )
    task = (
        f"Iteration {iteration}/{config.max_iterations}. Critically evaluate the team's current "
        "proposal and discussion above against the Pinned Goal and Success Criteria. "
        "Return your evaluation using the required Markdown headers (`## Verdict`, `## Severity`, `## Critique`)."
    )
    return [
        {"role": "system", "content": CHALLENGER_SYSTEM_PROMPT},
        {"role": "user", "content": f"{context}\n\n---\n\n{task}"},
    ]


def build_leader_synthesis_messages(
    config: RunConfig,
    board: BlackboardState,
    current_turns: Sequence[tuple[str, str, str]],
    iteration: int,
    challenger_severity: int,
    challenger_verdict: str,
    previous_summary: str = "",
    human_messages: Sequence[str] = (),
) -> list[dict[str, str]]:
    """Build messages for the Leader synthesizing an iteration into an updated BlackboardState."""
    context = _base_context_block(
        config=config,
        board=board,
        current_turns=current_turns,
        previous_summary=previous_summary,
        human_messages=human_messages,
    )
    task = (
        f"Synthesize **Iteration {iteration}/{config.max_iterations}**.\n"
        f"The Challenger returned **verdict={challenger_verdict}** and **severity={challenger_severity}/5**.\n"
        "You MUST incorporate all substantive Challenger findings into `open_issues` (unless clearly resolved "
        "with concrete evidence in the discussion).\n"
        f"Consolidate each list (`Open Issues`, `Resolved Decisions`, `Key Assumptions`) to at most "
        f"{MAX_BLACKBOARD_ITEMS} concise items.\n"
        "Return ONLY valid Markdown using these exact top-level section headers (no surrounding code fence or JSON):\n\n"
        "## Summary\n"
        "Concise 2–4 sentence synthesis of what changed this iteration.\n\n"
        "## Current Solution\n"
        "Updated, self-contained best solution draft in Markdown.\n\n"
        "## Open Issues\n"
        "- Unresolved risk or Challenger objection (or `- (none)` if all are resolved)\n\n"
        "## Resolved Decisions\n"
        "- Agreed decision with brief rationale\n\n"
        "## Key Assumptions\n"
        "- Explicit assumption underlying the solution"
    )
    return [
        {"role": "system", "content": LEADER_SYSTEM_PROMPT},
        {"role": "user", "content": f"{context}\n\n---\n\n{task}"},
    ]
