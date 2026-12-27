"""Async Peer Discussion Room engine (Blind Opening -> Shuffled Round-Robin -> Neutral Summary)."""

from __future__ import annotations

import asyncio
import random
from typing import Any, AsyncGenerator

from openai import AsyncOpenAI

from config import DEFAULT_TEMPERATURE
from engine import RunControl
from llm_client import LLMCallResult, build_openrouter_client, call_openrouter
from parsers import parse_attribution_result
from peer_prompts import (
    build_attribution_check_messages,
    build_blind_opening_messages,
    build_chronicle_rollup_messages,
    build_chronicle_update_messages,
    build_neutral_summary_messages,
    build_round_robin_messages,
)
from schemas import (
    AttributionResult,
    PeerAgentConfig,
    PeerRunConfig,
    RoomEvent,
    RunStatus,
    RunSummary,
    TurnRecord,
)
from telemetry import TelemetryStore

_SUMMARY_TEMPERATURE = 0.3
_ERROR_TURN_INDEX = 999


class _PeerSummaryTracker:
    """Incrementally aggregates RunSummary metrics for Peer Discussion runs."""

    def __init__(self, config: PeerRunConfig) -> None:
        self.summary = RunSummary(
            run_id=config.run_id,
            room_mode="peer",
            status="running",
            max_iterations=config.num_rounds,
        )
        self._max_budget_usd = config.max_budget_usd
        self._llm_turn_count = 0
        self._latency_sum = 0.0
        self._tps_sum = 0.0
        self._tps_count = 0

    def record_turn(self, turn: TurnRecord, is_llm_call: bool = True) -> None:
        self.summary.total_cost_usd += turn.cost_usd
        self.summary.prompt_tokens += turn.prompt_tokens
        self.summary.completion_tokens += turn.completion_tokens
        self.summary.reasoning_tokens += turn.reasoning_tokens
        self.summary.cached_tokens += turn.cached_tokens
        self.summary.total_tokens = (
            self.summary.prompt_tokens + self.summary.completion_tokens
        )
        if is_llm_call:
            self._llm_turn_count += 1
            self._latency_sum += turn.latency_ms
            self.summary.avg_latency_ms = self._latency_sum / self._llm_turn_count
            if turn.tokens_per_sec > 0:
                self._tps_sum += turn.tokens_per_sec
                self._tps_count += 1
                self.summary.avg_tokens_per_sec = self._tps_sum / self._tps_count
        if self.summary.completed_iterations > 0:
            avg_cost = self.summary.total_cost_usd / self.summary.completed_iterations
            raw_est = avg_cost * self.summary.max_iterations
            self.summary.estimated_final_cost_usd = (
                min(raw_est, self._max_budget_usd) if self._max_budget_usd > 0 else raw_est
            )
        else:
            self.summary.estimated_final_cost_usd = self.summary.total_cost_usd

    def snapshot(self) -> RunSummary:
        return self.summary.model_copy(deep=True)


def _persist_peer_turn(
    store: TelemetryStore,
    config: PeerRunConfig,
    tracker: _PeerSummaryTracker,
    *,
    iteration: int,
    turn_index: int,
    agent_name: str,
    role: str,
    model_id: str,
    raw_output: str,
    phase: str | None = None,
    round_order_index: int | None = None,
    input_messages: list[dict[str, str]] | None = None,
    llm_result: LLMCallResult | None = None,
) -> TurnRecord:
    is_llm = llm_result is not None
    turn = TurnRecord(
        run_id=config.run_id,
        iteration=iteration,
        turn_index=turn_index,
        agent_name=agent_name,
        role=role,
        model_id=model_id,
        raw_output=raw_output,
        reasoning_content=llm_result.reasoning_content if llm_result else None,
        prompt_tokens=llm_result.prompt_tokens if llm_result else 0,
        completion_tokens=llm_result.completion_tokens if llm_result else 0,
        reasoning_tokens=llm_result.reasoning_tokens if llm_result else 0,
        cached_tokens=llm_result.cached_tokens if llm_result else 0,
        cost_usd=llm_result.cost_usd if llm_result else 0.0,
        latency_ms=llm_result.latency_ms if llm_result else 0.0,
        tokens_per_sec=llm_result.tokens_per_sec if llm_result else 0.0,
        phase=phase,
        round_order_index=round_order_index,
        provider=llm_result.provider if llm_result else None,
        finish_reason=llm_result.finish_reason if llm_result else None,
    )
    store.save_turn(turn, input_messages=input_messages)
    tracker.record_turn(turn, is_llm_call=is_llm)
    return turn


def _check_halt(
    control: RunControl,
    tracker: _PeerSummaryTracker,
    config: PeerRunConfig,
) -> RunStatus | None:
    if control.stop_requested:
        return "stopped"
    if config.max_budget_usd > 0 and tracker.summary.total_cost_usd >= config.max_budget_usd:
        return "budget_reached"
    return None


def _active_event(
    tracker: _PeerSummaryTracker,
    *,
    agent_name: str,
    role: str,
    model_id: str,
    phase_label: str,
    iteration: int,
    max_iterations: int,
) -> RoomEvent:
    return RoomEvent(
        event_type="status",
        summary=tracker.snapshot(),
        message=f"Iteration {iteration}/{max_iterations}: {agent_name} — {phase_label}",
        meta={
            "active_agent": agent_name,
            "active_role": role,
            "active_model": model_id,
            "active_phase": phase_label,
            "active_label": "Thinking...",
            "iteration": iteration,
        },
    )


def _error_event(
    store: TelemetryStore,
    config: PeerRunConfig,
    tracker: _PeerSummaryTracker,
    *,
    iteration: int,
    turn_index: int,
    agent_name: str,
    model_id: str,
    message: str,
    phase: str | None = None,
    input_messages: list[dict[str, str]] | None = None,
    llm_result: LLMCallResult | None = None,
) -> RoomEvent:
    turn = _persist_peer_turn(
        store,
        config,
        tracker,
        iteration=iteration,
        turn_index=turn_index,
        agent_name=agent_name,
        role="error",
        model_id=model_id,
        raw_output=message,
        phase=phase,
        input_messages=input_messages,
        llm_result=llm_result,
    )
    return RoomEvent(
        event_type="turn",
        turn=turn,
        summary=tracker.snapshot(),
        message=message,
    )


async def _call_peer(
    client: AsyncOpenAI,
    config: PeerRunConfig,
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float,
    max_tokens_override: int | None = None,
) -> LLMCallResult:
    kwargs: dict[str, Any] = {"temperature": temperature}
    effective_max = (
        max_tokens_override if max_tokens_override is not None else config.max_output_tokens
    )
    if effective_max is not None:
        kwargs["max_tokens"] = effective_max
    if config.reasoning_profile is not None:
        kwargs["reasoning_profile"] = config.reasoning_profile
    effective_provider = config.provider_pinning_by_model.get(model_id) or config.provider_pinning
    if effective_provider is not None:
        kwargs["provider_pinning"] = effective_provider
    return await call_openrouter(client, model_id, messages, **kwargs)


async def run_peer_room(
    config: PeerRunConfig,
    control: RunControl,
    store: TelemetryStore | None = None,
    client: AsyncOpenAI | None = None,
) -> AsyncGenerator[RoomEvent, None]:
    """Execute a role-free Peer Discussion Room run with live RoomEvent streaming."""
    store = store or TelemetryStore()
    tracker = _PeerSummaryTracker(config)
    final_status: RunStatus = "completed"
    owns_client = False

    seed = config.random_seed if config.random_seed is not None else random.randint(1, 2**31 - 1)
    config.random_seed = seed
    rng = random.Random(seed)
    round_orders: dict[str, list[str]] = {}
    all_peer_names = [p.name for p in config.peers]
    transcript_turns: list[tuple[int, str, str]] = []
    per_peer_turns: dict[str, list[tuple[int, str]]] = {p.name: [] for p in config.peers}
    chronicle_snapshots: list[tuple[int, str]] = []
    current_chronicle = ""
    current_chronicle_round: int | None = None
    chronicle_model = config.chronicle_model_id or config.summarizer_model_id
    # Auto-disable single-shot summary & attribution check on >20 round endurance runs.
    run_single_shot_summary = config.enable_summary and config.num_rounds <= 20
    run_attribution_check = config.enable_attribution_check and config.num_rounds <= 20

    store.save_peer_run(config, status="running")
    yield RoomEvent(
        event_type="run_started",
        summary=tracker.snapshot(),
        message=(
            f"Started peer discussion '{config.name}' "
            f"({len(config.peers)} peers, {config.num_rounds} rounds, seed={seed})."
        ),
    )

    try:
        if client is None:
            client = build_openrouter_client()
            owns_client = True
    except Exception as exc:
        final_status = "error"
        yield _error_event(
            store,
            config,
            tracker,
            iteration=0,
            turn_index=0,
            agent_name="System",
            model_id="local",
            message=f"Initialization error: {exc}",
        )
        tracker.summary.status = final_status
        store.update_run_stats(config.run_id, status=final_status)
        yield RoomEvent(
            event_type="run_finished",
            summary=tracker.snapshot(),
            message=f"Run ended with error: {exc}",
        )
        return

    try:
        # Phase 1: Blind Opening (Round 1) — all peers called in parallel with zero leakage.
        tracker.summary.current_iteration = 1
        yield _active_event(
            tracker,
            agent_name="All Peers",
            role="peer",
            model_id="parallel",
            phase_label="Blind Opening (Round 1)",
            iteration=1,
            max_iterations=config.num_rounds,
        )
        opening_msgs = [
            build_blind_opening_messages(
                config.topic,
                config.context,
                peer,
                system_override=config.system_override,
            )
            for peer in config.peers
        ]
        opening_results = await asyncio.gather(
            *[
                _call_peer(client, config, peer.model_id, msgs, peer.temperature)
                for peer, msgs in zip(config.peers, opening_msgs)
            ]
        )
        for idx, (peer, msgs, res) in enumerate(zip(config.peers, opening_msgs, opening_results)):
            if res.error:
                final_status = "error"
                yield _error_event(
                    store,
                    config,
                    tracker,
                    iteration=1,
                    turn_index=idx,
                    agent_name=peer.name,
                    model_id=peer.model_id,
                    message=f"Blind opening failed for {peer.name}: {res.error}",
                    phase="blind_opening",
                    input_messages=msgs,
                    llm_result=res,
                )
                return

            turn = _persist_peer_turn(
                store,
                config,
                tracker,
                iteration=1,
                turn_index=idx,
                agent_name=peer.name,
                role="peer",
                model_id=peer.model_id,
                raw_output=res.content,
                phase="blind_opening",
                round_order_index=idx,
                input_messages=msgs,
                llm_result=res,
            )
            transcript_turns.append((1, peer.name, res.content))
            per_peer_turns[peer.name].append((1, res.content))
            yield RoomEvent(
                event_type="turn",
                turn=turn,
                summary=tracker.snapshot(),
                message=f"Round 1 (Blind Opening): {peer.name} responded.",
            )
        tracker.summary.completed_iterations = 1

        # Phase 2: Randomized Round-Robin (Rounds 2..N).
        for round_num in range(2, config.num_rounds + 1):
            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            tracker.summary.current_iteration = round_num
            order: list[PeerAgentConfig] = list(config.peers)
            rng.shuffle(order)
            round_orders[str(round_num)] = [p.name for p in order]
            store.update_peer_round_orders(config.run_id, round_orders)

            aborted = False
            for order_idx, peer in enumerate(order):
                halt = _check_halt(control, tracker, config)
                if halt:
                    final_status = halt
                    aborted = True
                    break

                yield _active_event(
                    tracker,
                    agent_name=peer.name,
                    role="peer",
                    model_id=peer.model_id,
                    phase_label=f"Round {round_num} [Order {order_idx + 1}/{len(order)}]",
                    iteration=round_num,
                    max_iterations=config.num_rounds,
                )
                msgs = build_round_robin_messages(
                    topic=config.topic,
                    context=config.context,
                    peer=peer,
                    all_peer_names=all_peer_names,
                    transcript_turns=transcript_turns,
                    round_num=round_num,
                    total_rounds=config.num_rounds,
                    context_window_rounds=config.context_window_rounds,
                    target_words_per_turn=config.target_words_per_turn,
                    chronicle_text=current_chronicle or None,
                    chronicle_through_round=current_chronicle_round,
                    language=config.language,
                )
                res = await _call_peer(client, config, peer.model_id, msgs, peer.temperature)
                if res.error:
                    final_status = "error"
                    yield _error_event(
                        store,
                        config,
                        tracker,
                        iteration=round_num,
                        turn_index=order_idx,
                        agent_name=peer.name,
                        model_id=peer.model_id,
                        message=f"Peer turn failed for {peer.name}: {res.error}",
                        phase="round_robin",
                        input_messages=msgs,
                        llm_result=res,
                    )
                    aborted = True
                    break

                turn = _persist_peer_turn(
                    store,
                    config,
                    tracker,
                    iteration=round_num,
                    turn_index=order_idx,
                    agent_name=peer.name,
                    role="peer",
                    model_id=peer.model_id,
                    raw_output=res.content,
                    phase="round_robin",
                    round_order_index=order_idx,
                    input_messages=msgs,
                    llm_result=res,
                )
                transcript_turns.append((round_num, peer.name, res.content))
                per_peer_turns[peer.name].append((round_num, res.content))
                yield RoomEvent(
                    event_type="turn",
                    turn=turn,
                    summary=tracker.snapshot(),
                    message=f"Round {round_num} [{order_idx + 1}/{len(order)}]: {peer.name} responded.",
                )

            if aborted:
                break
            tracker.summary.completed_iterations = round_num
            # Checkpoint aggregate stats after every completed round.
            store.update_run_stats(
                config.run_id,
                total_cost_usd=tracker.summary.total_cost_usd,
                total_tokens=tracker.summary.total_tokens,
                completed_iterations=tracker.summary.completed_iterations,
                parse_failures=tracker.summary.parse_failures,
            )

            # Rolling chronicle update every N rounds (visible outputs only, never reasoning).
            every_n = config.chronicle_every_n_rounds
            if every_n and round_num % every_n == 0:
                from_round = max(1, round_num - every_n + 1)
                recent_slice = [
                    entry for entry in transcript_turns if from_round <= entry[0] <= round_num
                ]
                yield _active_event(
                    tracker,
                    agent_name="Chronicle",
                    role="summarizer",
                    model_id=chronicle_model,
                    phase_label=f"Updating chronicle (R{from_round}–R{round_num})",
                    iteration=round_num,
                    max_iterations=config.num_rounds,
                )
                chr_msgs = build_chronicle_update_messages(
                    topic=config.topic,
                    context=config.context,
                    previous_chronicle=current_chronicle,
                    recent_turns=recent_slice,
                    from_round=from_round,
                    to_round=round_num,
                )
                chr_res = await _call_peer(
                    client,
                    config,
                    chronicle_model,
                    chr_msgs,
                    _SUMMARY_TEMPERATURE,
                    max_tokens_override=config.chronicle_max_tokens,
                )
                if chr_res.error:
                    yield _error_event(
                        store,
                        config,
                        tracker,
                        iteration=round_num,
                        turn_index=len(config.peers) + 10,
                        agent_name="Chronicle",
                        model_id=chronicle_model,
                        message=f"Chronicle update failed at R{round_num}: {chr_res.error}",
                        phase="chronicle",
                        input_messages=chr_msgs,
                        llm_result=chr_res,
                    )
                else:
                    current_chronicle = chr_res.content
                    current_chronicle_round = round_num
                    chronicle_snapshots.append((round_num, current_chronicle))
                    store.save_chronicle(
                        config.run_id,
                        through_round=round_num,
                        chronicle_md=current_chronicle,
                        model_id=chronicle_model,
                    )
                    chr_turn = _persist_peer_turn(
                        store,
                        config,
                        tracker,
                        iteration=round_num,
                        turn_index=len(config.peers) + 10,
                        agent_name="Chronicle",
                        role="summarizer",
                        model_id=chronicle_model,
                        raw_output=current_chronicle,
                        phase="chronicle",
                        input_messages=chr_msgs,
                        llm_result=chr_res,
                    )
                    yield RoomEvent(
                        event_type="turn",
                        turn=chr_turn,
                        summary=tracker.snapshot(),
                        message=f"Chronicle snapshot saved through Round {round_num}.",
                    )

        # Phase 3A: Final Chronicle Rollup (for long-horizon runs with snapshots).
        if (
            final_status == "completed"
            and config.enable_final_chronicle_rollup
            and chronicle_snapshots
        ):
            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
            else:
                yield _active_event(
                    tracker,
                    agent_name="Chronicle",
                    role="summarizer",
                    model_id=chronicle_model,
                    phase_label=f"Synthesizing final evolution rollup ({len(chronicle_snapshots)} snapshots)",
                    iteration=config.num_rounds,
                    max_iterations=config.num_rounds,
                )
                roll_msgs = build_chronicle_rollup_messages(
                    topic=config.topic,
                    context=config.context,
                    peers=config.peers,
                    chronicle_snapshots=chronicle_snapshots,
                )
                roll_res = await _call_peer(
                    client,
                    config,
                    chronicle_model,
                    roll_msgs,
                    _SUMMARY_TEMPERATURE,
                )
                if roll_res.error:
                    final_status = "error"
                    yield _error_event(
                        store,
                        config,
                        tracker,
                        iteration=config.num_rounds,
                        turn_index=len(config.peers) + 20,
                        agent_name="Chronicle",
                        model_id=chronicle_model,
                        message=f"Chronicle rollup failed: {roll_res.error}",
                        phase="chronicle_rollup",
                        input_messages=roll_msgs,
                        llm_result=roll_res,
                    )
                else:
                    rollup_md = roll_res.content
                    roll_turn = _persist_peer_turn(
                        store,
                        config,
                        tracker,
                        iteration=config.num_rounds,
                        turn_index=len(config.peers) + 20,
                        agent_name="Chronicle",
                        role="summarizer",
                        model_id=chronicle_model,
                        raw_output=rollup_md,
                        phase="chronicle_rollup",
                        input_messages=roll_msgs,
                        llm_result=roll_res,
                    )
                    store.save_peer_summary(
                        config.run_id,
                        summary_md=rollup_md,
                        summarizer_model_id=chronicle_model,
                    )
                    yield RoomEvent(
                        event_type="turn",
                        turn=roll_turn,
                        summary=tracker.snapshot(),
                        message="Final chronicle evolution rollup completed.",
                        meta={"peer_summary_md": rollup_md},
                    )

        # Phase 3B: Separate Neutral Summarizer (auto-disabled when num_rounds > 20).
        if final_status == "completed" and run_single_shot_summary:
            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
            else:
                yield _active_event(
                    tracker,
                    agent_name="Summarizer",
                    role="summarizer",
                    model_id=config.summarizer_model_id,
                    phase_label="Writing neutral 5-section summary",
                    iteration=config.num_rounds,
                    max_iterations=config.num_rounds,
                )
                sum_msgs = build_neutral_summary_messages(
                    topic=config.topic,
                    context=config.context,
                    peers=config.peers,
                    transcript_turns=transcript_turns,
                )
                sum_res = await _call_peer(
                    client,
                    config,
                    config.summarizer_model_id,
                    sum_msgs,
                    _SUMMARY_TEMPERATURE,
                )
                if sum_res.error:
                    final_status = "error"
                    yield _error_event(
                        store,
                        config,
                        tracker,
                        iteration=config.num_rounds,
                        turn_index=len(config.peers),
                        agent_name="Summarizer",
                        model_id=config.summarizer_model_id,
                        message=f"Summarizer call failed: {sum_res.error}",
                        phase="summary",
                        input_messages=sum_msgs,
                        llm_result=sum_res,
                    )
                else:
                    summary_md = sum_res.content
                    sum_turn = _persist_peer_turn(
                        store,
                        config,
                        tracker,
                        iteration=config.num_rounds,
                        turn_index=len(config.peers),
                        agent_name="Summarizer",
                        role="summarizer",
                        model_id=config.summarizer_model_id,
                        raw_output=summary_md,
                        phase="summary",
                        input_messages=sum_msgs,
                        llm_result=sum_res,
                    )
                    store.save_peer_summary(
                        config.run_id,
                        summary_md=summary_md,
                        summarizer_model_id=config.summarizer_model_id,
                    )
                    yield RoomEvent(
                        event_type="turn",
                        turn=sum_turn,
                        summary=tracker.snapshot(),
                        message="Neutral 5-section summary completed.",
                        meta={"peer_summary_md": summary_md},
                    )

                    # Phase 4 (optional): Parallel Attribution Check (auto-disabled when num_rounds > 20).
                    if run_attribution_check:
                        yield _active_event(
                            tracker,
                            agent_name="All Peers",
                            role="peer",
                            model_id="parallel",
                            phase_label="Attribution Check",
                            iteration=config.num_rounds,
                            max_iterations=config.num_rounds,
                        )
                        attr_msgs = [
                            build_attribution_check_messages(
                                peer, summary_md, per_peer_turns[peer.name]
                            )
                            for peer in config.peers
                        ]
                        attr_calls = await asyncio.gather(
                            *[
                                _call_peer(
                                    client,
                                    config,
                                    peer.model_id,
                                    msgs,
                                    DEFAULT_TEMPERATURE,
                                )
                                for peer, msgs in zip(config.peers, attr_msgs)
                            ]
                        )
                        attr_results: list[AttributionResult] = []
                        for idx, (peer, msgs, res) in enumerate(
                            zip(config.peers, attr_msgs, attr_calls)
                        ):
                            if res.error:
                                tracker.summary.parse_failures += 1
                                attr = AttributionResult(
                                    agent_name=peer.name,
                                    accurate=True,
                                    note=f"Attribution call failed: {res.error}",
                                    parse_ok=False,
                                )
                            else:
                                attr = parse_attribution_result(peer.name, res.content)
                                if not attr.parse_ok:
                                    tracker.summary.parse_failures += 1
                            attr_results.append(attr)
                            label = "accurate" if attr.accurate else f"FLAGGED: {attr.note or ''}"
                            turn = _persist_peer_turn(
                                store,
                                config,
                                tracker,
                                iteration=config.num_rounds,
                                turn_index=len(config.peers) + 1 + idx,
                                agent_name=peer.name,
                                role="peer",
                                model_id=peer.model_id,
                                raw_output=f"Attribution check: **{label}**",
                                phase="attribution_check",
                                round_order_index=idx,
                                input_messages=msgs,
                                llm_result=res if not res.error else None,
                            )
                            yield RoomEvent(
                                event_type="turn",
                                turn=turn,
                                summary=tracker.snapshot(),
                                message=f"Attribution check ({peer.name}): {label}",
                            )
                        store.save_peer_summary(
                            config.run_id,
                            summary_md=summary_md,
                            summarizer_model_id=config.summarizer_model_id,
                            attribution_results=[a.model_dump() for a in attr_results],
                        )
                        yield RoomEvent(
                            event_type="status",
                            summary=tracker.snapshot(),
                            message="Attribution audit completed.",
                            meta={
                                "peer_summary_md": summary_md,
                                "attributions": [a.model_dump() for a in attr_results],
                            },
                        )

    except Exception as exc:
        final_status = "error"
        yield _error_event(
            store,
            config,
            tracker,
            iteration=tracker.summary.current_iteration,
            turn_index=_ERROR_TURN_INDEX,
            agent_name="System",
            model_id="local",
            message=f"Unexpected peer engine error: {type(exc).__name__}: {exc}",
        )
    finally:
        tracker.summary.status = final_status
        store.update_run_stats(
            config.run_id,
            status=final_status,
            total_cost_usd=tracker.summary.total_cost_usd,
            total_tokens=tracker.summary.total_tokens,
            completed_iterations=tracker.summary.completed_iterations,
            parse_failures=tracker.summary.parse_failures,
        )
        if owns_client and client is not None:
            try:
                await client.close()
            except Exception:
                pass
        yield RoomEvent(
            event_type="run_finished",
            summary=tracker.snapshot(),
            message=(
                f"Peer discussion finished with status '{final_status}' "
                f"({tracker.summary.completed_iterations}/{config.num_rounds} rounds, "
                f"${tracker.summary.total_cost_usd:.4f})."
            ),
        )
