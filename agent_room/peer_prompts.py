"""Prompts for the Peer Discussion Room mode (Blind Opening, Round-Robin, Summarizer, Attribution)."""

from __future__ import annotations

from typing import Sequence

from config import MAX_CONTEXT_CHARS_PER_TURN
from schemas import PeerAgentConfig


def _truncate(text: str, max_chars: int = MAX_CONTEXT_CHARS_PER_TURN) -> str:
    cleaned = text.strip()
    if max_chars <= 0 or len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[:max_chars].rstrip()}\n... [truncated]"


def _format_topic_block(topic: str, context: str = "") -> str:
    parts = [f"## TOPIC\n{topic.strip()}"]
    if context.strip():
        parts.append(f"## CONTEXT & CONSTRAINTS\n{context.strip()}")
    return "\n\n".join(parts)


def format_peer_transcript(
    turns: Sequence[tuple[int, str, str]],
    max_chars_per_turn: int = MAX_CONTEXT_CHARS_PER_TURN,
    context_window_rounds: int | None = None,
    completed_before_round: int | None = None,
    chronicle_text: str | None = None,
    chronicle_through_round: int | None = None,
) -> str:
    """Format ``(round_num, agent_name, text)`` entries with an optional anchored sliding window.

    When ``context_window_rounds`` is set, Round 1 (Blind Openings) is always kept pinned
    alongside the most recent ``context_window_rounds`` *completed* rounds. Passing
    ``completed_before_round=round_num`` ensures every speaker in Round ``round_num`` sees
    the exact same prior-round history (plus earlier turns from the current round) rather
    than dropping an older round mid-round. When ``chronicle_text`` is provided, it is
    inserted between pinned Round 1 and the recent sliding window.
    """
    if not turns:
        return "(No messages yet.)"

    round_nums = sorted({r for r, _n, _t in turns})
    if completed_before_round is not None:
        prior_rounds = [r for r in round_nums if r < completed_before_round]
        current_rounds = {r for r in round_nums if r >= completed_before_round}
    else:
        prior_rounds = round_nums
        current_rounds = set()

    omitted_rounds: list[int] = []
    if context_window_rounds is not None and len(prior_rounds) > context_window_rounds + 1:
        recent_cutoff = prior_rounds[-context_window_rounds]
        keep_prior = {1} | {r for r in prior_rounds if r >= recent_cutoff}
        keep_rounds = keep_prior | current_rounds
        omitted_rounds = [r for r in prior_rounds if r not in keep_prior]
    else:
        keep_rounds = set(round_nums)

    lines: list[str] = []
    inserted_omission = False
    for round_num, agent_name, text in turns:
        if round_num not in keep_rounds:
            if not inserted_omission and omitted_rounds:
                if chronicle_text and chronicle_text.strip():
                    through_lbl = f"R{chronicle_through_round}" if chronicle_through_round else f"R{omitted_rounds[-1]}"
                    lines.append(
                        f"### [CHRONICLE THROUGH {through_lbl}]\n{chronicle_text.strip()}"
                    )
                else:
                    lo, hi = omitted_rounds[0], omitted_rounds[-1]
                    span = f"Round {lo}" if lo == hi else f"Rounds {lo}–{hi}"
                    lines.append(
                        f"_({span} omitted via anchored sliding window to bound token growth.)_"
                    )
                inserted_omission = True
            continue
        label = "Round 1 — Blind Opening" if round_num == 1 else f"Round {round_num}"
        lines.append(f"### [{label}] {agent_name}\n{_truncate(text, max_chars_per_turn)}")
    return "\n\n".join(lines)


def build_blind_opening_messages(
    topic: str,
    context: str,
    peer: PeerAgentConfig,
    system_override: str | None = None,
) -> list[dict[str, str]]:
    """Build Round 1 blind opening prompt (strictly zero mention of other participants)."""
    if system_override and system_override.strip():
        return [
            {"role": "system", "content": system_override.strip()},
            {"role": "user", "content": _format_topic_block(topic, context)},
        ]
    perspective_note = (
        f"\nYour personal perspective / lens: {peer.perspective.strip()}"
        if peer.perspective.strip()
        else ""
    )
    system_prompt = (
        f"You are {peer.name}, an independent thinker participating in a role-free discussion."
        f"{perspective_note}\n"
        "Give a clear, honest, concrete initial position grounded in explicit reasoning. "
        "Do not hedge unnecessarily or try to guess what others might say."
    )
    user_prompt = (
        f"{_format_topic_block(topic, context)}\n\n---\n\n"
        "Share your independent opening position on this topic in clear, concise Markdown "
        "(around 2–4 short paragraphs or focused bullets)."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_round_robin_messages(
    topic: str,
    context: str,
    peer: PeerAgentConfig,
    all_peer_names: Sequence[str],
    transcript_turns: Sequence[tuple[int, str, str]],
    round_num: int,
    total_rounds: int,
    context_window_rounds: int | None = 2,
    target_words_per_turn: int | None = 250,
    chronicle_text: str | None = None,
    chronicle_through_round: int | None = None,
    language: str = "en",
) -> list[dict[str, str]]:
    """Build Round 2..N peer prompt encouraging honest engagement without forced consensus."""
    others = [name for name in all_peer_names if name != peer.name]
    perspective_note = (
        f"\nYour personal perspective / lens: {peer.perspective.strip()}"
        if peer.perspective.strip()
        else ""
    )
    length_rule = (
        f"- Length: aim for ~{target_words_per_turn} words. Make one sharp, substantive point and do not re-summarize earlier rounds."
        if target_words_per_turn is not None
        else "- Length: keep it concise and focused (2–4 short paragraphs). Make one sharp, substantive point and do not re-summarize earlier rounds."
    )
    system_prompt = (
        f"You are {peer.name}, one of several equal peers in an open discussion."
        f"{perspective_note}\n"
        "Rules for honest dialogue:\n"
        "- Engage directly with specific claims made by other participants (by name).\n"
        "- Anti-sycophancy: avoid empty flattery or polite agreement purely for harmony.\n"
        "- Consensus is NOT required or rewarded. It is completely valid to disagree all the way to the end.\n"
        "- If you remain unconvinced, say so clearly and explain why. If an argument genuinely changed your view, explain exactly what shifted it.\n"
        f"{length_rule}"
    )
    lang_label = "Finnish" if (language or "en").strip().lower() == "fi" else "English"
    user_prompt = (
        f"{_format_topic_block(topic, context)}\n\n---\n\n"
        f"## DISCUSSION SO FAR\n"
        f"{format_peer_transcript(transcript_turns, context_window_rounds=context_window_rounds, completed_before_round=round_num, chronicle_text=chronicle_text, chronicle_through_round=chronicle_through_round)}\n\n---\n\n"
        f"It is **Round {round_num} of {total_rounds}**. You are **{peer.name}**.\n"
        f"Other participants: {', '.join(others)}.\n"
        f"Respond directly to the discussion above in natural {lang_label}."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_neutral_summary_messages(
    topic: str,
    context: str,
    peers: Sequence[PeerAgentConfig],
    transcript_turns: Sequence[tuple[int, str, str]],
) -> list[dict[str, str]]:
    """Build the separate neutral third-person scribe prompt enforcing the 5-section template."""
    roster = "\n".join(f"- **{p.name}** (`{p.model_id}`)" for p in peers)
    system_prompt = (
        "You are a strictly neutral third-person scribe summarizing a peer discussion.\n"
        "Rules:\n"
        "- Treat all participants symmetrically; do NOT pick a winner or take sides.\n"
        "- Do NOT invent a compromise or claim 'overall, the agents reached agreement' unless the transcript truly supports it.\n"
        "- Base every claim strictly on what participants explicitly wrote; zero speculation.\n"
        "- Preserve the exact scope of each claim (for example, do not conflate partial ISRU such as water/oxygen with full self-sufficiency), include every participant's stance on each major disagreement where stated, and retain concrete technical reasons, numbers, and constraints mentioned.\n"
        "- Follow the exact 5 Markdown section headers requested."
    )
    user_prompt = (
        f"{_format_topic_block(topic, context)}\n\n"
        f"## PARTICIPANTS\n{roster}\n\n"
        f"## FULL TRANSCRIPT\n{format_peer_transcript(transcript_turns)}\n\n---\n\n"
        "Write a neutral summary using **these exact 5 Markdown sections**:\n\n"
        "## 1. Core of the Discussion\n"
        "Brief (2–3 sentence) overview of the topic and the main directions the conversation branched into.\n\n"
        "## 2. Shared Views\n"
        'Points where participants clearly aligned. (If none, state explicitly: "No clear shared position.")\n\n'
        "## 3. Key Points of Disagreement\n"
        "Grouped by theme:\n"
        "- **[Theme]:** [Agent/Model X] argues ... vs. [Agent/Model Y] disagrees because ...\n\n"
        "## 4. Per-Agent Positions and Shifts\n"
        "- **[Agent Name (model_id)]:** Initial stance (Round 1) → Final stance (final round). Note whether the agent held firm, refined its position, or changed its mind (and what triggered the shift, if visible).\n\n"
        "## 5. Open Questions & Edge Cases\n"
        "Important issues, trade-offs, or counterarguments raised during discussion that remained unresolved."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_attribution_check_messages(
    peer: PeerAgentConfig,
    summary_md: str,
    own_turns: Sequence[tuple[int, str]],
) -> list[dict[str, str]]:
    """Build optional fidelity-audit prompt checking Sections 3 & 4 for one peer."""
    own_block = "\n\n".join(
        f"### Round {round_num}\n{_truncate(text)}" for round_num, text in own_turns
    )
    system_prompt = (
        f"You are {peer.name}. Perform a narrow accuracy check on a neutral summary.\n"
        "Evaluate ONLY whether Section 3 (Key Points of Disagreement) and Section 4 "
        "(Per-Agent Positions and Shifts) accurately represent YOUR own stated positions.\n"
        "Ignore whether you agree with other agents' opinions.\n"
        'Return ONLY valid JSON: {"accurate": true, "note": null} '
        'or {"accurate": false, "note": "1-2 sentence correction explaining what was misrepresented."}'
    )
    user_prompt = (
        f"## YOUR STATEMENTS\n{own_block}\n\n---\n\n"
        f"## SUMMARY TO AUDIT\n{summary_md.strip()}\n\n---\n\n"
        "Return ONLY the JSON object."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_chronicle_update_messages(
    topic: str,
    context: str,
    previous_chronicle: str,
    recent_turns: Sequence[tuple[int, str, str]],
    from_round: int,
    to_round: int,
) -> list[dict[str, str]]:
    """Build compact rolling chronicle updater prompt (visible outputs only, max 500 words)."""
    system_prompt = (
        "You maintain a strictly factual, compact rolling chronicle (max 500 words) of an ongoing "
        "multi-agent debate/simulation. Preserve exact numbers, dates, deadlines, agreed rules, "
        "unresolved disagreements, and each agent's current position or shift. Never invent events "
        "that were not stated in the transcript. Format with 4 short sections: "
        "`Timeline & State`, `Binding Rules / Agreements`, `Open Conflicts`, and `Per-Agent Positions`."
    )
    prev_block = previous_chronicle.strip() or "(None yet — this is the first chronicle checkpoint.)"
    recent_block = "\n\n".join(
        f"### [Round {r}] {name}\n{_truncate(text)}" for r, name, text in recent_turns
    )
    user_prompt = (
        f"{_format_topic_block(topic, context)}\n\n"
        f"## PREVIOUS CHRONICLE\n{prev_block}\n\n"
        f"## NEW VISIBLE TURNS (Rounds {from_round}–{to_round})\n{recent_block}\n\n---\n\n"
        f"Update the rolling chronicle through **Round {to_round}** (max 500 words)."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_chronicle_rollup_messages(
    topic: str,
    context: str,
    peers: Sequence[PeerAgentConfig],
    chronicle_snapshots: Sequence[tuple[int, str]],
) -> list[dict[str, str]]:
    """Build final end-of-run rollup prompt synthesizing all saved chronicle snapshots."""
    roster = "\n".join(f"- **{p.name}** (`{p.model_id}`)" for p in peers)
    snaps_block = "\n\n".join(
        f"### Snapshot through Round {r}\n{text.strip()}" for r, text in chronicle_snapshots
    )
    last_round = chronicle_snapshots[-1][0] if chronicle_snapshots else 0
    system_prompt = (
        "You are a neutral third-person scribe synthesizing rolling chronicle snapshots from a "
        "long multi-agent peer discussion into a clear, factual final report. Preserve exact "
        "numbers, dates, rules, position shifts, and unresolved conflicts. Do not invent facts."
    )
    user_prompt = (
        f"{_format_topic_block(topic, context)}\n\n"
        f"## PARTICIPANTS\n{roster}\n\n"
        f"## CHRONICLE SNAPSHOTS\n{snaps_block}\n\n---\n\n"
        f"Write a concise Markdown report starting with `## Evolution Summary (R1–R{last_round})`, "
        "covering: key turning points, final binding agreements/rules, persistent conflicts, "
        "per-agent evolution, and any rule drift or constraint violations observed."
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
