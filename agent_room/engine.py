"""Async multi-agent discussion engine orchestrating Blackboard + Sliding Window runs."""

from __future__ import annotations

import asyncio
import queue
import threading
from typing import Any, AsyncGenerator

from openai import AsyncOpenAI

from config import CHALLENGER_TEMPERATURE, DEFAULT_TEMPERATURE, LEADER_TEMPERATURE
from llm_client import LLMCallResult, build_openrouter_client, call_openrouter
from parsers import (
    parse_challenger_evaluation,
    parse_leader_synthesis,
    parse_recruitment_plan,
)
from prompts import (
    CHALLENGER_SYSTEM_PROMPT,
    FIXED_WORKER_PROMPTS,
    LEADER_SYSTEM_PROMPT,
    build_challenger_messages,
    build_leader_focus_messages,
    build_leader_synthesis_messages,
    build_recruitment_messages,
    build_worker_messages,
)
from schemas import (
    AgentConfig,
    BlackboardState,
    RoomEvent,
    RunConfig,
    RunStatus,
    RunSummary,
    TurnRecord,
)
from telemetry import TelemetryStore

__all__ = [
    "LLMCallResult",
    "RunControl",
    "build_openrouter_client",
    "call_openrouter",
    "run_room",
]


_ERROR_TURN_INDEX = 999


class RunControl:
    """Thread-safe runtime control handle for Stop and Human-in-the-Loop injection."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._human_queue: queue.Queue[str] = queue.Queue()

    @property
    def stop_requested(self) -> bool:
        """Return True if a graceful stop has been requested."""
        return self._stop_event.is_set()

    @stop_requested.setter
    def stop_requested(self, value: bool) -> None:
        if value:
            self._stop_event.set()
        else:
            self._stop_event.clear()

    def request_stop(self) -> None:
        """Signal the engine to stop gracefully at the next checkpoint."""
        self._stop_event.set()

    def push_human_message(self, message: str) -> None:
        """Queue a Human-in-the-Loop message for injection into the active run."""
        cleaned = message.strip()
        if cleaned:
            self._human_queue.put(cleaned)

    def drain_human_messages(self) -> list[str]:
        """Pop all currently queued Human-in-the-Loop messages."""
        items: list[str] = []
        while True:
            try:
                items.append(self._human_queue.get_nowait())
            except queue.Empty:
                break
        return items


class _SummaryTracker:
    """Incrementally aggregates RunSummary metrics across turns."""

    def __init__(self, config: RunConfig) -> None:
        self.summary = RunSummary(
            run_id=config.run_id,
            status="running",
            max_iterations=config.max_iterations,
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
        if turn.challenger_severity is not None:
            self.summary.latest_severity = turn.challenger_severity
        if turn.challenger_verdict is not None:
            self.summary.latest_verdict = turn.challenger_verdict

        if self.summary.completed_iterations > 0:
            avg_cost = self.summary.total_cost_usd / self.summary.completed_iterations
            raw_est = avg_cost * self.summary.max_iterations
            if self._max_budget_usd > 0:
                self.summary.estimated_final_cost_usd = min(raw_est, self._max_budget_usd)
            else:
                self.summary.estimated_final_cost_usd = raw_est
        else:
            self.summary.estimated_final_cost_usd = self.summary.total_cost_usd

    def snapshot(self) -> RunSummary:
        return self.summary.model_copy(deep=True)


def _build_locked_challenger(model_id: str) -> AgentConfig:
    """Create the immutable, system-locked Red Team Challenger."""
    return AgentConfig(
        name="Challenger",
        role="challenger",
        model_id=model_id,
        system_prompt=CHALLENGER_SYSTEM_PROMPT,
        temperature=CHALLENGER_TEMPERATURE,
    )


def _build_fixed_team(config: RunConfig) -> list[AgentConfig]:
    """Build the reproducible fixed benchmark team."""
    worker_models = [m for m in config.worker_models if m.strip()] or [config.leader_model]
    agents = [
        AgentConfig(
            name="Leader",
            role="leader",
            model_id=config.leader_model,
            system_prompt=LEADER_SYSTEM_PROMPT,
            temperature=LEADER_TEMPERATURE,
        )
    ]
    for idx, template in enumerate(FIXED_WORKER_PROMPTS):
        agents.append(
            AgentConfig(
                name=template["name"],
                role="worker",
                model_id=worker_models[idx % len(worker_models)],
                system_prompt=template["system_prompt"],
                temperature=DEFAULT_TEMPERATURE,
            )
        )
    agents.append(_build_locked_challenger(config.challenger_model))
    return agents


def _format_roster(agents: list[AgentConfig]) -> str:
    return "\n".join(f"- **{a.name}** (`{a.role}`, `{a.model_id}`)" for a in agents)


def _persist_turn(
    store: TelemetryStore,
    config: RunConfig,
    tracker: _SummaryTracker,
    *,
    iteration: int,
    turn_index: int,
    agent_name: str,
    role: str,
    model_id: str,
    raw_output: str,
    input_messages: list[dict[str, str]] | None = None,
    llm_result: LLMCallResult | None = None,
    challenger_severity: int | None = None,
    challenger_verdict: str | None = None,
) -> TurnRecord:
    """Create, persist, and track a TurnRecord."""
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
        challenger_severity=challenger_severity,
        challenger_verdict=challenger_verdict,
        provider=llm_result.provider if llm_result else None,
        finish_reason=llm_result.finish_reason if llm_result else None,
    )
    store.save_turn(turn, input_messages=input_messages)
    tracker.record_turn(turn, is_llm_call=llm_result is not None and llm_result.error is None)
    return turn


def _make_error_event(
    store: TelemetryStore,
    config: RunConfig,
    tracker: _SummaryTracker,
    *,
    iteration: int,
    turn_index: int,
    agent_name: str,
    model_id: str,
    message: str,
    input_messages: list[dict[str, str]] | None = None,
    llm_result: LLMCallResult | None = None,
) -> RoomEvent:
    """Persist an error turn and wrap it in a RoomEvent."""
    err_turn = _persist_turn(
        store,
        config,
        tracker,
        iteration=iteration,
        turn_index=turn_index,
        agent_name=agent_name,
        role="error",
        model_id=model_id,
        raw_output=message,
        input_messages=input_messages,
        llm_result=llm_result,
    )
    return RoomEvent(event_type="turn", turn=err_turn, summary=tracker.snapshot(), message=message)


def _drain_human_turns(
    control: RunControl,
    store: TelemetryStore,
    config: RunConfig,
    tracker: _SummaryTracker,
    iteration: int,
    turn_index: int,
    human_notes: list[str],
    current_turns: list[tuple[str, str, str]],
) -> tuple[int, list[RoomEvent]]:
    """Drain queued HITL messages into persisted turns and room context."""
    events: list[RoomEvent] = []
    for note in control.drain_human_messages():
        human_notes.append(note)
        h_turn = _persist_turn(
            store,
            config,
            tracker,
            iteration=iteration,
            turn_index=turn_index,
            agent_name="Human",
            role="human",
            model_id="human",
            raw_output=note,
        )
        turn_index += 1
        current_turns.append(("Human", "human", note))
        events.append(
            RoomEvent(
                event_type="turn",
                turn=h_turn,
                summary=tracker.snapshot(),
                message="Injected Human-in-the-Loop message.",
            )
        )
    return turn_index, events


def _check_halt(control: RunControl, tracker: _SummaryTracker, config: RunConfig) -> RunStatus | None:
    """Return a stop status if the user stopped the run or budget cap was reached."""
    if control.stop_requested:
        return "stopped"
    if config.max_budget_usd > 0 and tracker.summary.total_cost_usd >= config.max_budget_usd:
        return "budget_reached"
    return None


def _make_active_event(
    tracker: _SummaryTracker,
    *,
    agent_name: str,
    role: str,
    model_id: str,
    phase: str,
    label: str,
    iteration: int,
    max_iterations: int,
) -> RoomEvent:
    """Build a pre-call status event describing which agent is actively thinking/processing."""
    iter_prefix = f"Iteration {iteration}/{max_iterations}" if iteration > 0 else "Iteration 0"
    return RoomEvent(
        event_type="status",
        summary=tracker.snapshot(),
        message=f"{iter_prefix}: {agent_name} — {phase} ({model_id})",
        meta={
            "active_agent": agent_name,
            "active_role": role,
            "active_model": model_id,
            "active_phase": phase,
            "active_label": label,
            "iteration": iteration,
        },
    )


async def _setup_team(
    config: RunConfig,
    store: TelemetryStore,
    tracker: _SummaryTracker,
    client: AsyncOpenAI,
) -> tuple[list[AgentConfig] | None, list[RoomEvent]]:
    """Assemble the room team (Fixed or Dynamic) with the system-locked Challenger."""
    if config.team_mode != "dynamic":
        agents = _build_fixed_team(config)
        setup_turn = _persist_turn(
            store,
            config,
            tracker,
            iteration=0,
            turn_index=0,
            agent_name="System",
            role="system",
            model_id="local",
            raw_output=f"Fixed benchmark team ready:\n\n{_format_roster(agents)}",
        )
        return agents, [
            RoomEvent(
                event_type="turn",
                turn=setup_turn,
                summary=tracker.snapshot(),
                message="Fixed team initialized.",
            )
        ]

    recruit_msgs = build_recruitment_messages(config)
    recruit_kwargs: dict[str, Any] = {"temperature": LEADER_TEMPERATURE}
    if config.max_output_tokens is not None:
        recruit_kwargs["max_tokens"] = config.max_output_tokens
    recruit_res = await call_openrouter(
        client, config.leader_model, recruit_msgs, **recruit_kwargs
    )
    if recruit_res.error:
        return None, [
            _make_error_event(
                store,
                config,
                tracker,
                iteration=0,
                turn_index=0,
                agent_name="Leader",
                model_id=config.leader_model,
                message=f"Recruitment failed: {recruit_res.error}",
                input_messages=recruit_msgs,
                llm_result=recruit_res,
            )
        ]

    plan = parse_recruitment_plan(recruit_res.content, config.max_workers)
    worker_models = [m for m in config.worker_models if m.strip()] or [config.leader_model]
    agents = [
        AgentConfig(
            name="Leader",
            role="leader",
            model_id=config.leader_model,
            system_prompt=LEADER_SYSTEM_PROMPT,
            temperature=LEADER_TEMPERATURE,
        )
    ]
    for idx, recruited in enumerate(plan.workers):
        agents.append(
            AgentConfig(
                name=recruited.name.strip(),
                role="worker",
                model_id=worker_models[idx % len(worker_models)],
                system_prompt=recruited.system_prompt.strip(),
                temperature=DEFAULT_TEMPERATURE,
            )
        )
    # Hardcoded rule: Challenger is ALWAYS present and locked.
    agents.append(_build_locked_challenger(config.challenger_model))

    recruit_turn = _persist_turn(
        store,
        config,
        tracker,
        iteration=0,
        turn_index=0,
        agent_name="Leader",
        role="leader",
        model_id=config.leader_model,
        raw_output=(
            "Recruited dynamic team (system-locked Challenger included):\n\n"
            f"{_format_roster(agents)}"
        ),
        input_messages=recruit_msgs,
        llm_result=recruit_res,
    )
    return agents, [
        RoomEvent(
            event_type="turn",
            turn=recruit_turn,
            summary=tracker.snapshot(),
            message="Dynamic team recruited.",
        )
    ]


async def _execute_agent_call(
    *,
    store: TelemetryStore,
    config: RunConfig,
    tracker: _SummaryTracker,
    client: AsyncOpenAI,
    agent: AgentConfig,
    iteration: int,
    turn_index: int,
    messages: list[dict[str, str]],
    error_prefix: str,
) -> tuple[Any, RoomEvent | None]:
    """Execute one OpenRouter call, returning ``(llm_result, error_event_or_None)``."""
    call_kwargs: dict[str, Any] = {"temperature": agent.temperature}
    if config.max_output_tokens is not None:
        call_kwargs["max_tokens"] = config.max_output_tokens
    if config.reasoning_profile is not None:
        call_kwargs["reasoning_profile"] = config.reasoning_profile
    effective_provider = (
        config.provider_pinning_by_model.get(agent.model_id) or config.provider_pinning
    )
    if effective_provider is not None:
        call_kwargs["provider_pinning"] = effective_provider
    llm_res = await call_openrouter(client, agent.model_id, messages, **call_kwargs)
    if llm_res.error:
        return llm_res, _make_error_event(
            store,
            config,
            tracker,
            iteration=iteration,
            turn_index=turn_index,
            agent_name=agent.name,
            model_id=agent.model_id,
            message=f"{error_prefix}: {llm_res.error}",
            input_messages=messages,
            llm_result=llm_res,
        )
    return llm_res, None


def _finalize_turn_event(
    *,
    store: TelemetryStore,
    config: RunConfig,
    tracker: _SummaryTracker,
    agent: AgentConfig,
    iteration: int,
    turn_index: int,
    raw_output: str,
    input_messages: list[dict[str, str]],
    llm_result: Any,
    message: str,
    challenger_severity: int | None = None,
    challenger_verdict: str | None = None,
) -> RoomEvent:
    """Persist a completed agent turn and wrap it in a ``turn`` RoomEvent."""
    turn = _persist_turn(
        store,
        config,
        tracker,
        iteration=iteration,
        turn_index=turn_index,
        agent_name=agent.name,
        role=agent.role,
        model_id=agent.model_id,
        raw_output=raw_output,
        input_messages=input_messages,
        llm_result=llm_result,
        challenger_severity=challenger_severity,
        challenger_verdict=challenger_verdict,
    )
    return RoomEvent(
        event_type="turn",
        turn=turn,
        summary=tracker.snapshot(),
        message=message,
    )


async def run_room(
    config: RunConfig,
    control: RunControl,
    store: TelemetryStore | None = None,
    client: AsyncOpenAI | None = None,
) -> AsyncGenerator[RoomEvent, None]:
    """Run an Agent Room discussion session, yielding RoomEvent updates in real time."""
    store = store or TelemetryStore()
    tracker = _SummaryTracker(config)
    final_status: RunStatus = "completed"
    owns_client = False

    store.save_run(config, status="running")
    yield RoomEvent(
        event_type="run_started",
        summary=tracker.snapshot(),
        message=(
            f"Started run '{config.name}' ({config.team_mode} mode, "
            f"max {config.max_iterations} iterations)."
        ),
    )

    try:
        if client is None:
            client = build_openrouter_client()
            owns_client = True
    except Exception as exc:
        final_status = "error"
        yield _make_error_event(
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
        board = BlackboardState(
            iteration=0,
            current_solution="",
            open_issues=["Initial proposal has not been drafted yet."],
            resolved_decisions=[],
            key_assumptions=[],
        )
        store.save_blackboard(config.run_id, board)
        yield RoomEvent(
            event_type="blackboard_updated",
            blackboard=board.model_copy(deep=True),
            summary=tracker.snapshot(),
            message="Initialized Iteration 0 Blackboard.",
        )

        if config.team_mode == "dynamic":
            yield _make_active_event(
                tracker,
                agent_name="Leader",
                role="leader",
                model_id=config.leader_model,
                phase="Recruiting specialist team",
                label="Processing...",
                iteration=0,
                max_iterations=config.max_iterations,
            )

        agents, setup_events = await _setup_team(config, store, tracker, client)
        for ev in setup_events:
            yield ev
        if agents is None:
            final_status = "error"
            return

        config.agents = agents
        store.update_run_stats(config.run_id, config=config)
        yield RoomEvent(
            event_type="team_ready",
            agents=agents,
            summary=tracker.snapshot(),
            message=f"Team ready with {len(agents)} agents.",
        )

        leader = next(a for a in agents if a.role == "leader")
        workers = [a for a in agents if a.role == "worker"]
        challenger = next(a for a in agents if a.role == "challenger")
        all_names = [a.name for a in agents]
        previous_summary = ""
        previous_critique = ""
        best_severity: int | None = None
        stalled_rounds = 0

        for iteration in range(1, config.max_iterations + 1):
            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            tracker.summary.current_iteration = iteration
            turn_index = 0
            current_turns: list[tuple[str, str, str]] = []
            human_notes: list[str] = []

            turn_index, hitl_events = _drain_human_turns(
                control, store, config, tracker, iteration, turn_index, human_notes, current_turns
            )
            for ev in hitl_events:
                yield ev

            # 1) Leader sets focus for this iteration.
            yield _make_active_event(
                tracker,
                agent_name=leader.name,
                role="leader",
                model_id=leader.model_id,
                phase="Setting iteration focus",
                label="Thinking...",
                iteration=iteration,
                max_iterations=config.max_iterations,
            )
            focus_msgs = build_leader_focus_messages(
                config=config,
                board=board,
                iteration=iteration,
                team_names=all_names,
                previous_summary=previous_summary,
                previous_critique=previous_critique,
                human_messages=human_notes,
            )
            focus_res, err_ev = await _execute_agent_call(
                store=store,
                config=config,
                tracker=tracker,
                client=client,
                agent=leader,
                iteration=iteration,
                turn_index=turn_index,
                messages=focus_msgs,
                error_prefix="Leader focus call failed",
            )
            if err_ev is not None:
                final_status = "error"
                yield err_ev
                break

            yield _finalize_turn_event(
                store=store,
                config=config,
                tracker=tracker,
                agent=leader,
                iteration=iteration,
                turn_index=turn_index,
                raw_output=focus_res.content,
                input_messages=focus_msgs,
                llm_result=focus_res,
                message=f"Iteration {iteration}: Leader set focus.",
            )
            turn_index += 1
            current_turns.append((leader.name, "leader", focus_res.content))

            # 2) Workers discuss freely in natural language.
            stop_outer = False
            for _round in range(config.discussion_rounds_per_iteration):
                turn_index, hitl_events = _drain_human_turns(
                    control, store, config, tracker, iteration, turn_index, human_notes, current_turns
                )
                for ev in hitl_events:
                    yield ev

                if config.parallel_workers and len(workers) > 1:
                    halt = _check_halt(control, tracker, config)
                    if halt:
                        final_status = halt
                        stop_outer = True
                        break
                    yield _make_active_event(
                        tracker,
                        agent_name="All Workers",
                        role="worker",
                        model_id="parallel",
                        phase=f"Drafting responses in parallel ({len(workers)} workers)",
                        label="Thinking...",
                        iteration=iteration,
                        max_iterations=config.max_iterations,
                    )
                    worker_msgs_list = [
                        build_worker_messages(
                            config=config,
                            agent_name=worker.name,
                            agent_system_prompt=worker.system_prompt,
                            teammates=all_names,
                            board=board,
                            current_turns=current_turns,
                            iteration=iteration,
                            previous_summary=previous_summary,
                            human_messages=human_notes,
                        )
                        for worker in workers
                    ]
                    worker_results = await asyncio.gather(
                        *[
                            _execute_agent_call(
                                store=store,
                                config=config,
                                tracker=tracker,
                                client=client,
                                agent=worker,
                                iteration=iteration,
                                turn_index=turn_index + offset,
                                messages=w_msgs,
                                error_prefix="Worker call failed",
                            )
                            for offset, (worker, w_msgs) in enumerate(
                                zip(workers, worker_msgs_list)
                            )
                        ]
                    )
                    for worker, w_msgs, (w_res, err_ev) in zip(
                        workers, worker_msgs_list, worker_results
                    ):
                        if err_ev is not None:
                            final_status = "error"
                            yield err_ev
                            stop_outer = True
                            break
                        yield _finalize_turn_event(
                            store=store,
                            config=config,
                            tracker=tracker,
                            agent=worker,
                            iteration=iteration,
                            turn_index=turn_index,
                            raw_output=w_res.content,
                            input_messages=w_msgs,
                            llm_result=w_res,
                            message=f"Iteration {iteration}: {worker.name} responded.",
                        )
                        turn_index += 1
                        current_turns.append((worker.name, "worker", w_res.content))
                else:
                    for worker in workers:
                        halt = _check_halt(control, tracker, config)
                        if halt:
                            final_status = halt
                            stop_outer = True
                            break

                        yield _make_active_event(
                            tracker,
                            agent_name=worker.name,
                            role="worker",
                            model_id=worker.model_id,
                            phase="Drafting response",
                            label="Thinking...",
                            iteration=iteration,
                            max_iterations=config.max_iterations,
                        )
                        w_msgs = build_worker_messages(
                            config=config,
                            agent_name=worker.name,
                            agent_system_prompt=worker.system_prompt,
                            teammates=all_names,
                            board=board,
                            current_turns=current_turns,
                            iteration=iteration,
                            previous_summary=previous_summary,
                            human_messages=human_notes,
                        )
                        w_res, err_ev = await _execute_agent_call(
                            store=store,
                            config=config,
                            tracker=tracker,
                            client=client,
                            agent=worker,
                            iteration=iteration,
                            turn_index=turn_index,
                            messages=w_msgs,
                            error_prefix="Worker call failed",
                        )
                        if err_ev is not None:
                            final_status = "error"
                            yield err_ev
                            stop_outer = True
                            break

                        yield _finalize_turn_event(
                            store=store,
                            config=config,
                            tracker=tracker,
                            agent=worker,
                            iteration=iteration,
                            turn_index=turn_index,
                            raw_output=w_res.content,
                            input_messages=w_msgs,
                            llm_result=w_res,
                            message=f"Iteration {iteration}: {worker.name} responded.",
                        )
                        turn_index += 1
                        current_turns.append((worker.name, "worker", w_res.content))
                if stop_outer:
                    break
            if stop_outer:
                break

            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            # 3) System-locked Red Team Challenger evaluates.
            yield _make_active_event(
                tracker,
                agent_name=challenger.name,
                role="challenger",
                model_id=challenger.model_id,
                phase="Red Team evaluation",
                label="Processing...",
                iteration=iteration,
                max_iterations=config.max_iterations,
            )
            chal_msgs = build_challenger_messages(
                config=config,
                board=board,
                current_turns=current_turns,
                iteration=iteration,
                previous_summary=previous_summary,
                human_messages=human_notes,
            )
            chal_res, err_ev = await _execute_agent_call(
                store=store,
                config=config,
                tracker=tracker,
                client=client,
                agent=challenger,
                iteration=iteration,
                turn_index=turn_index,
                messages=chal_msgs,
                error_prefix="Challenger call failed",
            )
            if err_ev is not None:
                final_status = "error"
                yield err_ev
                break

            evaluation = parse_challenger_evaluation(chal_res.content)
            if not evaluation.parse_ok:
                tracker.summary.parse_failures += 1
                yield RoomEvent(
                    event_type="status",
                    summary=tracker.snapshot(),
                    message=(
                        f"Iteration {iteration}: Challenger output was not valid JSON "
                        "(defaulted to REVISE / severity 3)."
                    ),
                )
            previous_critique = (
                f"[{evaluation.verdict} | Severity {evaluation.severity}/5]\n{evaluation.critique}"
            )
            yield _finalize_turn_event(
                store=store,
                config=config,
                tracker=tracker,
                agent=challenger,
                iteration=iteration,
                turn_index=turn_index,
                raw_output=evaluation.critique,
                input_messages=chal_msgs,
                llm_result=chal_res,
                challenger_severity=evaluation.severity,
                challenger_verdict=evaluation.verdict,
                message=(
                    f"Iteration {iteration}: Challenger verdict {evaluation.verdict} "
                    f"(severity {evaluation.severity}/5)."
                ),
            )
            turn_index += 1
            current_turns.append((challenger.name, "challenger", previous_critique))

            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            # 4) Leader synthesizes iteration and updates Blackboard snapshot.
            yield _make_active_event(
                tracker,
                agent_name=leader.name,
                role="leader",
                model_id=leader.model_id,
                phase="Synthesizing Blackboard",
                label="Processing...",
                iteration=iteration,
                max_iterations=config.max_iterations,
            )
            synth_msgs = build_leader_synthesis_messages(
                config=config,
                board=board,
                current_turns=current_turns,
                iteration=iteration,
                challenger_severity=evaluation.severity,
                challenger_verdict=evaluation.verdict,
                previous_summary=previous_summary,
                human_messages=human_notes,
            )
            synth_res, err_ev = await _execute_agent_call(
                store=store,
                config=config,
                tracker=tracker,
                client=client,
                agent=leader,
                iteration=iteration,
                turn_index=turn_index,
                messages=synth_msgs,
                error_prefix="Leader synthesis failed",
            )
            if err_ev is not None:
                final_status = "error"
                yield err_ev
                break

            synthesis = parse_leader_synthesis(synth_res.content, iteration, board)
            if not synthesis.parse_ok:
                tracker.summary.parse_failures += 1
                yield RoomEvent(
                    event_type="status",
                    summary=tracker.snapshot(),
                    message=(
                        f"Iteration {iteration}: Leader synthesis could not be parsed "
                        "(kept previous Blackboard snapshot)."
                    ),
                )
            board = synthesis.blackboard
            previous_summary = synthesis.summary
            tracker.summary.completed_iterations = iteration
            store.save_blackboard(config.run_id, board)

            yield _finalize_turn_event(
                store=store,
                config=config,
                tracker=tracker,
                agent=leader,
                iteration=iteration,
                turn_index=turn_index,
                raw_output=f"### Iteration {iteration} Synthesis\n\n{synthesis.summary}",
                input_messages=synth_msgs,
                llm_result=synth_res,
                message=f"Iteration {iteration}: Leader updated Blackboard.",
            )
            yield RoomEvent(
                event_type="blackboard_updated",
                blackboard=board.model_copy(deep=True),
                summary=tracker.snapshot(),
                message=f"Blackboard snapshot saved for Iteration {iteration}.",
            )

            store.update_run_stats(
                config.run_id,
                total_cost_usd=tracker.summary.total_cost_usd,
                total_tokens=tracker.summary.total_tokens,
                completed_iterations=tracker.summary.completed_iterations,
                final_verdict=tracker.summary.latest_verdict,
                parse_failures=tracker.summary.parse_failures,
            )

            if (
                config.early_stopping
                and evaluation.verdict == "APPROVE"
                and evaluation.severity <= config.early_stop_max_severity
                and not board.open_issues
            ):
                final_status = "completed"
                yield RoomEvent(
                    event_type="status",
                    summary=tracker.snapshot(),
                    message=(
                        f"Early stopping triggered at Iteration {iteration} "
                        f"(APPROVE, severity {evaluation.severity} <= {config.early_stop_max_severity}, "
                        "no open issues)."
                    ),
                )
                break

            if best_severity is None or evaluation.severity < best_severity:
                best_severity = evaluation.severity
                stalled_rounds = 0
            else:
                stalled_rounds += 1

            if (
                config.plateau_early_stop_rounds is not None
                and stalled_rounds >= config.plateau_early_stop_rounds
            ):
                final_status = "completed"
                yield RoomEvent(
                    event_type="status",
                    summary=tracker.snapshot(),
                    message=(
                        f"Plateau early stop at Iteration {iteration}: "
                        f"severity did not improve below {best_severity}/5 for "
                        f"{stalled_rounds} consecutive iteration(s)."
                    ),
                )
                break

    except Exception as exc:
        final_status = "error"
        yield _make_error_event(
            store,
            config,
            tracker,
            iteration=tracker.summary.current_iteration,
            turn_index=_ERROR_TURN_INDEX,
            agent_name="System",
            model_id="local",
            message=f"Unexpected engine error: {type(exc).__name__}: {exc}",
        )
    finally:
        tracker.summary.status = final_status
        store.update_run_stats(
            config.run_id,
            status=final_status,
            total_cost_usd=tracker.summary.total_cost_usd,
            total_tokens=tracker.summary.total_tokens,
            completed_iterations=tracker.summary.completed_iterations,
            final_verdict=tracker.summary.latest_verdict,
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
                f"Run finished with status '{final_status}' "
                f"({tracker.summary.completed_iterations}/{config.max_iterations} iterations, "
                f"${tracker.summary.total_cost_usd:.4f})."
            ),
        )
