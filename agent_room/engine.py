"""Async multi-agent discussion engine and OpenRouter integration for Agent Room."""

from __future__ import annotations

import json
import queue
import re
import time
from dataclasses import dataclass
from typing import Any, AsyncGenerator

from openai import AsyncOpenAI

from config import (
    CHALLENGER_TEMPERATURE,
    DEFAULT_TEMPERATURE,
    DEFAULT_TIMEOUT_SECONDS,
    LEADER_TEMPERATURE,
    OPENROUTER_BASE_URL,
    OPENROUTER_HEADERS,
    get_openrouter_api_key,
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
    ChallengerEvaluation,
    LeaderSynthesis,
    RecruitmentPlan,
    RoomEvent,
    RunConfig,
    RunStatus,
    RunSummary,
    TurnRecord,
)
from telemetry import TelemetryStore


class RunControl:
    """Thread-safe runtime control handle for Stop and Human-in-the-Loop injection."""

    def __init__(self) -> None:
        self.stop_requested: bool = False
        self._human_queue: queue.Queue[str] = queue.Queue()

    def request_stop(self) -> None:
        """Signal the engine to stop gracefully at the next checkpoint."""
        self.stop_requested = True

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


@dataclass
class LLMCallResult:
    """Parsed output and atomic telemetry from a single OpenRouter call."""

    content: str
    reasoning_content: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    tokens_per_sec: float = 0.0
    error: str | None = None


def _get_attr_or_extra(obj: Any, key: str, default: Any = None) -> Any:
    """Safely read an attribute from a Pydantic/OpenAI object or its model_extra/dict."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    val = getattr(obj, key, None)
    if val is not None:
        return val
    extra = getattr(obj, "model_extra", None)
    if isinstance(extra, dict) and key in extra:
        return extra[key]
    return default


def _extract_reasoning_content(message: Any) -> str | None:
    """Extract separate reasoning chain without mixing it into the visible output."""
    for key in ("reasoning_content", "reasoning"):
        val = _get_attr_or_extra(message, key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Extract the outermost JSON object from raw model output (handling code fences)."""
    if not text:
        return None
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    candidate = fenced.group(1) if fenced else cleaned
    try:
        parsed = json.loads(candidate)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = candidate.find("{")
    end = candidate.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(candidate[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def build_openrouter_client(api_key: str | None = None) -> AsyncOpenAI:
    """Create an AsyncOpenAI client pointed at OpenRouter."""
    key = (api_key or get_openrouter_api_key()).strip()
    if not key:
        raise ValueError(
            "OPENROUTER_API_KEY is missing. Copy agent_room/.env.example to agent_room/.env "
            "and set your OpenRouter API key."
        )
    return AsyncOpenAI(
        api_key=key,
        base_url=OPENROUTER_BASE_URL,
        default_headers=OPENROUTER_HEADERS,
    )


async def call_openrouter(
    client: AsyncOpenAI,
    model_id: str,
    messages: list[dict[str, str]],
    temperature: float = DEFAULT_TEMPERATURE,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> LLMCallResult:
    """Execute one OpenRouter chat completion and parse usage accounting telemetry."""
    start = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=model_id,
            messages=messages,  # type: ignore[arg-type]
            temperature=temperature,
            timeout=timeout,
            extra_body={"usage": {"include": True}},
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - start) * 1000.0
        return LLMCallResult(
            content="",
            latency_ms=latency_ms,
            error=f"{type(exc).__name__}: {exc}",
        )

    latency_ms = (time.perf_counter() - start) * 1000.0
    choice = response.choices[0] if getattr(response, "choices", None) else None
    message = getattr(choice, "message", None)
    raw_content = getattr(message, "content", "") or ""
    if isinstance(raw_content, list):
        raw_content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in raw_content
        )
    reasoning_content = _extract_reasoning_content(message)

    usage = getattr(response, "usage", None)
    prompt_tokens = int(_get_attr_or_extra(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(_get_attr_or_extra(usage, "completion_tokens", 0) or 0)

    comp_details = _get_attr_or_extra(usage, "completion_tokens_details")
    reasoning_tokens = int(_get_attr_or_extra(comp_details, "reasoning_tokens", 0) or 0)

    prompt_details = _get_attr_or_extra(usage, "prompt_tokens_details")
    cached_tokens = int(_get_attr_or_extra(prompt_details, "cached_tokens", 0) or 0)

    raw_cost = _get_attr_or_extra(usage, "cost", 0.0)
    try:
        cost_usd = float(raw_cost or 0.0)
    except (TypeError, ValueError):
        cost_usd = 0.0

    tokens_per_sec = (
        completion_tokens / (latency_ms / 1000.0)
        if latency_ms > 0 and completion_tokens > 0
        else 0.0
    )

    return LLMCallResult(
        content=str(raw_content).strip(),
        reasoning_content=reasoning_content,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reasoning_tokens=reasoning_tokens,
        cached_tokens=cached_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        tokens_per_sec=tokens_per_sec,
    )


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
    agents: list[AgentConfig] = [
        AgentConfig(
            name="Leader",
            role="leader",
            model_id=config.leader_model,
            system_prompt=LEADER_SYSTEM_PROMPT,
            temperature=LEADER_TEMPERATURE,
        )
    ]
    for idx, template in enumerate(FIXED_WORKER_PROMPTS):
        model_id = worker_models[idx % len(worker_models)]
        agents.append(
            AgentConfig(
                name=template["name"],
                role="worker",
                model_id=model_id,
                system_prompt=template["system_prompt"],
                temperature=DEFAULT_TEMPERATURE,
            )
        )
    # Hardcoded rule: always append the locked Challenger.
    agents.append(_build_locked_challenger(config.challenger_model))
    return agents


def _parse_recruitment_plan(raw_output: str, max_workers: int) -> RecruitmentPlan:
    """Parse dynamic recruitment JSON safely with a fallback team."""
    data = _extract_json_object(raw_output)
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
        except Exception:
            pass

    # Fallback: use the fixed worker templates capped by max_workers.
    from schemas import RecruitedWorker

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


def _parse_challenger_evaluation(raw_output: str) -> ChallengerEvaluation:
    """Parse Challenger JSON safely; default conservatively to REVISE / severity 3."""
    data = _extract_json_object(raw_output)
    if data:
        try:
            severity = int(data.get("severity", 3))
            severity = max(1, min(5, severity))
            verdict = str(data.get("verdict", "REVISE")).upper().strip()
            if verdict not in {"REJECT", "REVISE", "APPROVE"}:
                verdict = "REVISE"
            critique = str(data.get("critique", "")).strip() or raw_output.strip()
            return ChallengerEvaluation(critique=critique, severity=severity, verdict=verdict)  # type: ignore[arg-type]
        except Exception:
            pass
    return ChallengerEvaluation(
        critique=raw_output.strip() or "Challenger returned no structured critique.",
        severity=3,
        verdict="REVISE",
    )


def _parse_leader_synthesis(
    raw_output: str,
    iteration: int,
    previous_board: BlackboardState,
) -> LeaderSynthesis:
    """Parse Leader synthesis JSON safely, preserving previous state on failure."""
    data = _extract_json_object(raw_output)
    if data:
        try:
            bb_raw = data.get("blackboard", data)
            if isinstance(bb_raw, dict):
                bb = BlackboardState(
                    iteration=iteration,
                    current_solution=str(bb_raw.get("current_solution", previous_board.current_solution)),
                    open_issues=[str(x) for x in bb_raw.get("open_issues", previous_board.open_issues)],
                    resolved_decisions=[
                        str(x) for x in bb_raw.get("resolved_decisions", previous_board.resolved_decisions)
                    ],
                    key_assumptions=[
                        str(x) for x in bb_raw.get("key_assumptions", previous_board.key_assumptions)
                    ],
                )
                summary = str(data.get("summary", "")).strip() or f"Completed synthesis for iteration {iteration}."
                return LeaderSynthesis(summary=summary, blackboard=bb)
        except Exception:
            pass

    fallback_bb = previous_board.model_copy(
        update={
            "iteration": iteration,
            "current_solution": raw_output.strip() or previous_board.current_solution,
        }
    )
    return LeaderSynthesis(
        summary=raw_output.strip()[:600] or f"Completed iteration {iteration} (unstructured synthesis).",
        blackboard=fallback_bb,
    )


class _SummaryTracker:
    """Incrementally aggregates RunSummary metrics across turns."""

    def __init__(self, config: RunConfig) -> None:
        self.summary = RunSummary(
            run_id=config.run_id,
            status="running",
            max_iterations=config.max_iterations,
        )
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
            avg_cost_per_iter = self.summary.total_cost_usd / self.summary.completed_iterations
            self.summary.estimated_final_cost_usd = avg_cost_per_iter * self.summary.max_iterations
        else:
            self.summary.estimated_final_cost_usd = self.summary.total_cost_usd

    def snapshot(self) -> RunSummary:
        return self.summary.model_copy(deep=True)


def _persist_and_build_turn(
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
    )
    store.save_turn(turn, input_messages=input_messages)
    tracker.record_turn(turn, is_llm_call=llm_result is not None and llm_result.error is None)
    return turn


def _check_halt(control: RunControl, tracker: _SummaryTracker, config: RunConfig) -> RunStatus | None:
    """Return a stop status if the user stopped the run or budget cap was reached."""
    if control.stop_requested:
        return "stopped"
    if config.max_budget_usd > 0 and tracker.summary.total_cost_usd >= config.max_budget_usd:
        return "budget_reached"
    return None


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

    # Save initial run row before connecting so errors are recorded cleanly.
    store.save_run(config, status="running")
    yield RoomEvent(
        event_type="run_started",
        summary=tracker.snapshot(),
        message=f"Started run '{config.name}' ({config.team_mode} mode, max {config.max_iterations} iterations).",
    )

    try:
        if client is None:
            client = build_openrouter_client()
            owns_client = True
    except Exception as exc:
        final_status = "error"
        tracker.summary.status = final_status
        err_turn = _persist_and_build_turn(
            store,
            config,
            tracker,
            iteration=0,
            turn_index=0,
            agent_name="System",
            role="error",
            model_id="local",
            raw_output=f"Initialization error: {exc}",
        )
        store.update_run_stats(config.run_id, status=final_status)
        yield RoomEvent(
            event_type="turn",
            turn=err_turn,
            summary=tracker.snapshot(),
            message=str(exc),
        )
        yield RoomEvent(
            event_type="run_finished",
            summary=tracker.snapshot(),
            message=f"Run ended with error: {exc}",
        )
        return

    try:
        # ------------------------------------------------------------------
        # Iteration 0: Team Setup & Initial Blackboard Snapshot
        # ------------------------------------------------------------------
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

        turn_index = 0
        if config.team_mode == "dynamic":
            recruit_msgs = build_recruitment_messages(config)
            recruit_res = await call_openrouter(
                client,
                config.leader_model,
                recruit_msgs,
                temperature=LEADER_TEMPERATURE,
            )
            if recruit_res.error:
                final_status = "error"
                err_turn = _persist_and_build_turn(
                    store,
                    config,
                    tracker,
                    iteration=0,
                    turn_index=turn_index,
                    agent_name="Leader",
                    role="error",
                    model_id=config.leader_model,
                    raw_output=f"Recruitment failed: {recruit_res.error}",
                    input_messages=recruit_msgs,
                    llm_result=recruit_res,
                )
                yield RoomEvent(
                    event_type="turn",
                    turn=err_turn,
                    summary=tracker.snapshot(),
                    message=recruit_res.error,
                )
                return

            plan = _parse_recruitment_plan(recruit_res.content, config.max_workers)
            worker_models = [m for m in config.worker_models if m.strip()] or [config.leader_model]
            agents: list[AgentConfig] = [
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

            roster_md = "\n".join(
                f"- **{a.name}** (`{a.role}`, `{a.model_id}`)"
                for a in agents
            )
            recruit_turn = _persist_and_build_turn(
                store,
                config,
                tracker,
                iteration=0,
                turn_index=turn_index,
                agent_name="Leader",
                role="leader",
                model_id=config.leader_model,
                raw_output=f"Recruited dynamic team (system-locked Challenger included):\n\n{roster_md}",
                input_messages=recruit_msgs,
                llm_result=recruit_res,
            )
            turn_index += 1
            yield RoomEvent(
                event_type="turn",
                turn=recruit_turn,
                summary=tracker.snapshot(),
                message="Dynamic team recruited.",
            )
        else:
            agents = _build_fixed_team(config)
            roster_md = "\n".join(
                f"- **{a.name}** (`{a.role}`, `{a.model_id}`)"
                for a in agents
            )
            setup_turn = _persist_and_build_turn(
                store,
                config,
                tracker,
                iteration=0,
                turn_index=turn_index,
                agent_name="System",
                role="system",
                model_id="local",
                raw_output=f"Fixed benchmark team ready:\n\n{roster_md}",
            )
            turn_index += 1
            yield RoomEvent(
                event_type="turn",
                turn=setup_turn,
                summary=tracker.snapshot(),
                message="Fixed team initialized.",
            )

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

        # ------------------------------------------------------------------
        # Main Loop: Iterations 1 .. max_iterations
        # ------------------------------------------------------------------
        for iteration in range(1, config.max_iterations + 1):
            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            tracker.summary.current_iteration = iteration
            turn_index = 0
            current_turns: list[tuple[str, str, str]] = []
            human_notes = control.drain_human_messages()
            for note in human_notes:
                h_turn = _persist_and_build_turn(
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
                yield RoomEvent(
                    event_type="turn",
                    turn=h_turn,
                    summary=tracker.snapshot(),
                    message="Injected Human-in-the-Loop message.",
                )

            # 1) Leader sets focus for this iteration
            focus_msgs = build_leader_focus_messages(
                config=config,
                board=board,
                iteration=iteration,
                team_names=all_names,
                previous_summary=previous_summary,
                previous_critique=previous_critique,
                human_messages=human_notes,
            )
            focus_res = await call_openrouter(
                client, leader.model_id, focus_msgs, temperature=leader.temperature
            )
            if focus_res.error:
                final_status = "error"
                err_turn = _persist_and_build_turn(
                    store,
                    config,
                    tracker,
                    iteration=iteration,
                    turn_index=turn_index,
                    agent_name=leader.name,
                    role="error",
                    model_id=leader.model_id,
                    raw_output=f"Leader focus call failed: {focus_res.error}",
                    input_messages=focus_msgs,
                    llm_result=focus_res,
                )
                yield RoomEvent(event_type="turn", turn=err_turn, summary=tracker.snapshot(), message=focus_res.error)
                break

            focus_turn = _persist_and_build_turn(
                store,
                config,
                tracker,
                iteration=iteration,
                turn_index=turn_index,
                agent_name=leader.name,
                role="leader",
                model_id=leader.model_id,
                raw_output=focus_res.content,
                input_messages=focus_msgs,
                llm_result=focus_res,
            )
            turn_index += 1
            current_turns.append((leader.name, "leader", focus_res.content))
            yield RoomEvent(
                event_type="turn",
                turn=focus_turn,
                summary=tracker.snapshot(),
                message=f"Iteration {iteration}: Leader set focus.",
            )

            # 2) Workers discuss freely in natural language
            halted_mid_iter = False
            for _round in range(config.discussion_rounds_per_iteration):
                extra_notes = control.drain_human_messages()
                for note in extra_notes:
                    human_notes.append(note)
                    h_turn = _persist_and_build_turn(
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
                    yield RoomEvent(event_type="turn", turn=h_turn, summary=tracker.snapshot())

                for worker in workers:
                    halt = _check_halt(control, tracker, config)
                    if halt:
                        final_status = halt
                        halted_mid_iter = True
                        break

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
                    w_res = await call_openrouter(
                        client, worker.model_id, w_msgs, temperature=worker.temperature
                    )
                    if w_res.error:
                        final_status = "error"
                        err_turn = _persist_and_build_turn(
                            store,
                            config,
                            tracker,
                            iteration=iteration,
                            turn_index=turn_index,
                            agent_name=worker.name,
                            role="error",
                            model_id=worker.model_id,
                            raw_output=f"Worker call failed: {w_res.error}",
                            input_messages=w_msgs,
                            llm_result=w_res,
                        )
                        yield RoomEvent(
                            event_type="turn",
                            turn=err_turn,
                            summary=tracker.snapshot(),
                            message=w_res.error,
                        )
                        halted_mid_iter = True
                        break

                    w_turn = _persist_and_build_turn(
                        store,
                        config,
                        tracker,
                        iteration=iteration,
                        turn_index=turn_index,
                        agent_name=worker.name,
                        role="worker",
                        model_id=worker.model_id,
                        raw_output=w_res.content,
                        input_messages=w_msgs,
                        llm_result=w_res,
                    )
                    turn_index += 1
                    current_turns.append((worker.name, "worker", w_res.content))
                    yield RoomEvent(
                        event_type="turn",
                        turn=w_turn,
                        summary=tracker.snapshot(),
                        message=f"Iteration {iteration}: {worker.name} responded.",
                    )
                if halted_mid_iter:
                    break
            if halted_mid_iter:
                break

            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            # 3) Locked Red Team Challenger evaluates
            chal_msgs = build_challenger_messages(
                config=config,
                board=board,
                current_turns=current_turns,
                iteration=iteration,
                previous_summary=previous_summary,
                human_messages=human_notes,
            )
            chal_res = await call_openrouter(
                client, challenger.model_id, chal_msgs, temperature=challenger.temperature
            )
            if chal_res.error:
                final_status = "error"
                err_turn = _persist_and_build_turn(
                    store,
                    config,
                    tracker,
                    iteration=iteration,
                    turn_index=turn_index,
                    agent_name=challenger.name,
                    role="error",
                    model_id=challenger.model_id,
                    raw_output=f"Challenger call failed: {chal_res.error}",
                    input_messages=chal_msgs,
                    llm_result=chal_res,
                )
                yield RoomEvent(event_type="turn", turn=err_turn, summary=tracker.snapshot(), message=chal_res.error)
                break

            evaluation = _parse_challenger_evaluation(chal_res.content)
            previous_critique = f"[{evaluation.verdict} | Severity {evaluation.severity}/5]\n{evaluation.critique}"
            chal_turn = _persist_and_build_turn(
                store,
                config,
                tracker,
                iteration=iteration,
                turn_index=turn_index,
                agent_name=challenger.name,
                role="challenger",
                model_id=challenger.model_id,
                raw_output=evaluation.critique,
                input_messages=chal_msgs,
                llm_result=chal_res,
                challenger_severity=evaluation.severity,
                challenger_verdict=evaluation.verdict,
            )
            turn_index += 1
            current_turns.append((challenger.name, "challenger", previous_critique))
            yield RoomEvent(
                event_type="turn",
                turn=chal_turn,
                summary=tracker.snapshot(),
                message=f"Iteration {iteration}: Challenger verdict {evaluation.verdict} (severity {evaluation.severity}/5).",
            )

            halt = _check_halt(control, tracker, config)
            if halt:
                final_status = halt
                break

            # 4) Leader synthesizes iteration and updates Blackboard snapshot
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
            synth_res = await call_openrouter(
                client, leader.model_id, synth_msgs, temperature=leader.temperature
            )
            if synth_res.error:
                final_status = "error"
                err_turn = _persist_and_build_turn(
                    store,
                    config,
                    tracker,
                    iteration=iteration,
                    turn_index=turn_index,
                    agent_name=leader.name,
                    role="error",
                    model_id=leader.model_id,
                    raw_output=f"Leader synthesis failed: {synth_res.error}",
                    input_messages=synth_msgs,
                    llm_result=synth_res,
                )
                yield RoomEvent(event_type="turn", turn=err_turn, summary=tracker.snapshot(), message=synth_res.error)
                break

            synthesis = _parse_leader_synthesis(synth_res.content, iteration, board)
            board = synthesis.blackboard
            previous_summary = synthesis.summary
            tracker.summary.completed_iterations = iteration
            store.save_blackboard(config.run_id, board)

            synth_turn = _persist_and_build_turn(
                store,
                config,
                tracker,
                iteration=iteration,
                turn_index=turn_index,
                agent_name=leader.name,
                role="leader",
                model_id=leader.model_id,
                raw_output=f"**Iteration {iteration} Synthesis**\n\n{synthesis.summary}",
                input_messages=synth_msgs,
                llm_result=synth_res,
            )
            yield RoomEvent(
                event_type="turn",
                turn=synth_turn,
                summary=tracker.snapshot(),
                message=f"Iteration {iteration}: Leader updated Blackboard.",
            )
            yield RoomEvent(
                event_type="blackboard_updated",
                blackboard=board.model_copy(deep=True),
                summary=tracker.snapshot(),
                message=f"Blackboard snapshot saved for Iteration {iteration}.",
            )

            # Live progress persistence in SQLite
            store.update_run_stats(
                config.run_id,
                total_cost_usd=tracker.summary.total_cost_usd,
                total_tokens=tracker.summary.total_tokens,
                completed_iterations=tracker.summary.completed_iterations,
                final_verdict=tracker.summary.latest_verdict,
            )

            # Optional Early Stopping
            if (
                config.early_stopping
                and evaluation.verdict == "APPROVE"
                and evaluation.severity <= 1
            ):
                final_status = "completed"
                yield RoomEvent(
                    event_type="status",
                    summary=tracker.snapshot(),
                    message=f"Early stopping triggered at Iteration {iteration} (APPROVE, severity 1).",
                )
                break

    except Exception as exc:
        final_status = "error"
        err_turn = _persist_and_build_turn(
            store,
            config,
            tracker,
            iteration=tracker.summary.current_iteration,
            turn_index=999,
            agent_name="System",
            role="error",
            model_id="local",
            raw_output=f"Unexpected engine error: {type(exc).__name__}: {exc}",
        )
        yield RoomEvent(event_type="turn", turn=err_turn, summary=tracker.snapshot(), message=str(exc))
    finally:
        tracker.summary.status = final_status
        store.update_run_stats(
            config.run_id,
            status=final_status,
            total_cost_usd=tracker.summary.total_cost_usd,
            total_tokens=tracker.summary.total_tokens,
            completed_iterations=tracker.summary.completed_iterations,
            final_verdict=tracker.summary.latest_verdict,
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
