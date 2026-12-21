"""Unit tests for P2 logic, metrics, context limits, and RunControl cleanup."""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic import ValidationError
import pytest

AGENT_ROOM_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_ROOM_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOM_DIR))

from config import MAX_BLACKBOARD_ITEMS
from engine import RunControl, _SummaryTracker
from model_catalog import filter_models, format_model_choices, parse_openrouter_models
from prompts import build_leader_synthesis_messages, format_sliding_window
from schemas import BlackboardState, RunConfig, TurnRecord
from ui.renderers import render_kpi_cards


def test_run_control_event_property_compatibility() -> None:
    ctrl = RunControl()
    assert ctrl.stop_requested is False
    ctrl.request_stop()
    assert ctrl.stop_requested is True
    ctrl.stop_requested = False
    assert ctrl.stop_requested is False


def test_summary_tracker_cost_estimate_budget_cap() -> None:
    cfg_capped = RunConfig(problem_statement="Test", max_iterations=5, max_budget_usd=0.05)
    t1 = _SummaryTracker(cfg_capped)
    t1.summary.completed_iterations = 1
    t1.record_turn(
        TurnRecord(
            run_id=cfg_capped.run_id,
            iteration=1,
            turn_index=0,
            agent_name="Leader",
            role="leader",
            model_id="m",
            raw_output="ok",
            cost_usd=0.02,
        )
    )
    assert t1.summary.estimated_final_cost_usd == pytest.approx(0.05)

    cfg_uncapped = RunConfig(problem_statement="Test", max_iterations=5, max_budget_usd=0.0)
    t2 = _SummaryTracker(cfg_uncapped)
    t2.summary.completed_iterations = 1
    t2.record_turn(
        TurnRecord(
            run_id=cfg_uncapped.run_id,
            iteration=1,
            turn_index=0,
            agent_name="Leader",
            role="leader",
            model_id="m",
            raw_output="ok",
            cost_usd=0.02,
        )
    )
    assert t2.summary.estimated_final_cost_usd == pytest.approx(0.10)

    kpi_html = render_kpi_cards(t1.snapshot())
    assert "Est. max: $0.0500" in kpi_html


def test_early_stop_max_severity_validation() -> None:
    cfg = RunConfig(problem_statement="Test")
    assert cfg.early_stop_max_severity == 2
    with pytest.raises(ValidationError):
        RunConfig(problem_statement="Test", early_stop_max_severity=6)


def test_sliding_window_truncates_long_turn_and_prompt_mentions_item_cap() -> None:
    long_text = "x" * 200
    window = format_sliding_window(
        [("Worker 1", "worker", long_text)],
        max_chars_per_turn=50,
    )
    assert "... [truncated]" in window
    assert "x" * 100 not in window

    msgs = build_leader_synthesis_messages(
        config=RunConfig(problem_statement="Test"),
        board=BlackboardState(iteration=0),
        current_turns=[],
        iteration=1,
        challenger_severity=3,
        challenger_verdict="REVISE",
    )
    assert f"at most {MAX_BLACKBOARD_ITEMS} concise items" in msgs[1]["content"]


def test_parse_openrouter_models_filters_batch_and_non_text_models() -> None:
    payload = {
        "data": [
            {
                "id": "mistralai/mistral-small-2603:batch",
                "name": "Mistral Small Batch",
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            },
            {
                "id": "vendor/image-only-gen",
                "name": "Image Generator",
                "architecture": {"input_modalities": ["text"], "output_modalities": ["image"]},
            },
            {
                "id": "mistralai/mistral-small-2603",
                "name": "Mistral Small Chat",
                "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
            },
            {
                "id": "google/gemini-2.5-flash",
                "name": "Gemini Flash",
                "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
            },
        ]
    }
    models = parse_openrouter_models(payload)
    assert [m.id for m in models] == [
        "mistralai/mistral-small-2603",
        "google/gemini-2.5-flash",
    ]
    searched = filter_models(models, mode="all", search_query="mistral")
    assert [m.id for m in searched] == ["mistralai/mistral-small-2603"]

    labels = dict((mid, lbl) for lbl, mid in format_model_choices(models))
    assert "[CHAT]" in labels["mistralai/mistral-small-2603"]
    assert "[VISION]" not in labels["mistralai/mistral-small-2603"]
    assert "[CHAT]" in labels["google/gemini-2.5-flash"]
    assert "[VISION]" in labels["google/gemini-2.5-flash"]
