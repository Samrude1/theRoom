"""Unit tests for P1 reliability & benchmark-validity improvements."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError, AuthenticationError
from pydantic import ValidationError

AGENT_ROOM_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_ROOM_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOM_DIR))

from llm_client import call_openrouter
from parsers import parse_challenger_evaluation, parse_leader_synthesis
from report import build_markdown_report
from schemas import BlackboardState, RunConfig


def _fake_response(
    content: str = "ok",
    *,
    finish_reason: str = "stop",
    reasoning_tokens: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content, reasoning_content=None),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=10,
            completion_tokens=5,
            cost=0.001,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning_tokens),
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
    )


class _StubCompletions:
    def __init__(self, outcomes: list[object]) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[dict[str, object]] = []

    async def create(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        item = self._outcomes.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _stub_client(outcomes: list[object]) -> tuple[SimpleNamespace, _StubCompletions]:
    completions = _StubCompletions(outcomes)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


@pytest.mark.asyncio
async def test_call_openrouter_retries_transient_then_succeeds() -> None:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    client, stub = _stub_client(
        [
            APIConnectionError(request=req),
            APIConnectionError(request=req),
            _fake_response("recovered"),
        ]
    )
    res = await call_openrouter(
        client,  # type: ignore[arg-type]
        "google/gemini-2.5-flash",
        [{"role": "user", "content": "hi"}],
        max_retries=3,
        base_delay_seconds=0.0,
    )
    assert res.error is None
    assert res.content == "recovered"
    assert res.retries == 2
    assert len(stub.calls) == 3


@pytest.mark.asyncio
async def test_call_openrouter_does_not_retry_auth_error() -> None:
    req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    resp = httpx.Response(status_code=401, request=req)
    client, stub = _stub_client([AuthenticationError("bad key", response=resp, body=None)])
    res = await call_openrouter(
        client,  # type: ignore[arg-type]
        "google/gemini-2.5-flash",
        [{"role": "user", "content": "hi"}],
        max_retries=3,
        base_delay_seconds=0.0,
    )
    assert res.error is not None
    assert "AuthenticationError" in res.error
    assert res.retries == 0
    assert len(stub.calls) == 1


@pytest.mark.asyncio
async def test_call_openrouter_empty_completion_retries_once_then_errors() -> None:
    # Transient empty stop responses retry once.
    client, stub = _stub_client(
        [
            _fake_response("   ", finish_reason="stop", reasoning_tokens=0),
            _fake_response("", finish_reason="stop", reasoning_tokens=0),
        ]
    )
    res = await call_openrouter(
        client,  # type: ignore[arg-type]
        "google/gemini-2.5-flash",
        [{"role": "user", "content": "hi"}],
        max_retries=3,
        base_delay_seconds=0.0,
    )
    assert res.error is not None
    assert "EmptyResponse" in res.error
    assert res.retries == 1
    assert len(stub.calls) == 2

    # Truncated empty length responses (runaway reasoning loops) fail fast with zero retries.
    client2, stub2 = _stub_client(
        [
            _fake_response("", finish_reason="length", reasoning_tokens=131072),
            _fake_response("never called", finish_reason="stop", reasoning_tokens=0),
        ]
    )
    res2 = await call_openrouter(
        client2,  # type: ignore[arg-type]
        "deepseek/deepseek-v4-flash-vision-exp",
        [{"role": "user", "content": "hi"}],
        max_retries=3,
        base_delay_seconds=0.0,
    )
    assert res2.error is not None
    assert "EmptyResponse" in res2.error
    assert "finish_reason=length" in res2.error
    assert "reasoning_tokens=131072" in res2.error
    assert res2.retries == 0
    assert len(stub2.calls) == 1


@pytest.mark.asyncio
async def test_call_openrouter_passes_max_tokens_only_when_set() -> None:
    client, stub = _stub_client([_fake_response("a"), _fake_response("b")])
    await call_openrouter(
        client,  # type: ignore[arg-type]
        "google/gemini-2.5-flash",
        [{"role": "user", "content": "hi"}],
    )
    await call_openrouter(
        client,  # type: ignore[arg-type]
        "google/gemini-2.5-flash",
        [{"role": "user", "content": "hi"}],
        max_tokens=256,
    )
    assert "max_tokens" not in stub.calls[0]
    assert stub.calls[1]["max_tokens"] == 256

    cfg = RunConfig(problem_statement="Test", max_output_tokens=512)
    assert cfg.max_output_tokens == 512
    with pytest.raises(ValidationError):
        RunConfig(problem_statement="Test", max_output_tokens=0)


def test_parsers_flag_malformed_json_and_preserve_blackboard() -> None:
    bad_chal = parse_challenger_evaluation("not json at all")
    assert bad_chal.parse_ok is False
    assert bad_chal.verdict == "REVISE"
    assert bad_chal.severity == 3

    prev = BlackboardState(
        iteration=1,
        current_solution="Keep this valid solution.",
        open_issues=["Issue A"],
    )
    bad_synth = parse_leader_synthesis("unstructured prose dump", iteration=2, previous_board=prev)
    assert bad_synth.parse_ok is False
    assert bad_synth.blackboard.iteration == 2
    assert bad_synth.blackboard.current_solution == "Keep this valid solution."
    assert bad_synth.blackboard.open_issues == ["Issue A"]

    truncated_json = '```json\n{\n  "summary": "Recovered summary text.",\n  "blackboard"'
    trunc_synth = parse_leader_synthesis(truncated_json, iteration=2, previous_board=prev)
    assert trunc_synth.parse_ok is False
    assert "Recovered summary text." in trunc_synth.summary
    assert "```json" not in trunc_synth.summary
    assert trunc_synth.blackboard.current_solution == "Keep this valid solution."

    md_output = (
        "## Summary\nConsolidated the plan after Challenger review.\n\n"
        "## Current Solution\n### Architecture\nUse Redis token bucket.\n\n"
        "## Open Issues\n- Handle Redis failover\n\n"
        "## Resolved Decisions\n- Adopt sliding window counters\n\n"
        "## Key Assumptions\n- (none)\n"
    )
    md_synth = parse_leader_synthesis(md_output, iteration=2, previous_board=prev)
    assert md_synth.parse_ok is True
    assert md_synth.summary == "Consolidated the plan after Challenger review."
    assert "Use Redis token bucket." in md_synth.blackboard.current_solution
    assert md_synth.blackboard.open_issues == ["Handle Redis failover"]
    assert md_synth.blackboard.resolved_decisions == ["Adopt sliding window counters"]
    assert md_synth.blackboard.key_assumptions == []

    md_chal = parse_challenger_evaluation(
        "## Verdict\nREVISE\n\n## Severity\n4\n\n## Critique\nMissing Redis failover plan."
    )
    assert md_chal.parse_ok is True
    assert md_chal.verdict == "REVISE"
    assert md_chal.severity == 4
    assert md_chal.critique == "Missing Redis failover plan."

    report_md = build_markdown_report(
        {
            "run": {
                "run_id": "abc123",
                "name": "Parse Warn Test",
                "status": "completed",
                "completed_iterations": 2,
                "max_iterations": 2,
                "total_cost_usd": 0.01,
                "total_tokens": 100,
                "parse_failures": 2,
            },
            "turns": [],
            "blackboards": [{"iteration": 2, "state": prev.model_dump()}],
        }
    )
    assert "Parse warnings:** 2 structured output parse failure(s)" in report_md
