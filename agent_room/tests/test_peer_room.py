"""Unit & integration tests for Peer Discussion Room (Phase 3 & 5)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any

import pytest

AGENT_ROOM_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_ROOM_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOM_DIR))

import peer_engine
from engine import RunControl
from llm_client import LLMCallResult
from schemas import PeerAgentConfig, PeerRunConfig
from telemetry import TelemetryStore
from ui.charts import (
    build_agent_cost_chart,
    build_agent_latency_chart,
    build_agent_summary_table,
    build_iteration_summary_table,
    build_tokens_chart,
)


@pytest.mark.asyncio
async def test_peer_room_blind_opening_shuffled_orders_summary_and_attribution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_calls: list[dict[str, Any]] = []

    async def fake_call_openrouter(
        _client: Any,
        model_id: str,
        messages: list[dict[str, str]],
        **_kwargs: Any,
    ) -> LLMCallResult:
        sys_text = messages[0]["content"]
        user_text = messages[1]["content"]
        recorded_calls.append(
            {"model_id": model_id, "sys": sys_text, "user": user_text}
        )
        if "strictly neutral third-person scribe" in sys_text:
            content = (
                "## 1. Core of the Discussion\nDebated AI regulation.\n\n"
                "## 2. Shared Views\nNo clear shared position.\n\n"
                "## 3. Key Points of Disagreement\n- **Speed vs safety:** Alpha vs Beta.\n\n"
                "## 4. Per-Agent Positions and Shifts\n- **Alpha:** Held firm.\n\n"
                "## 5. Open Questions & Edge Cases\n- Enforcement.\n"
            )
        elif "narrow accuracy check" in sys_text:
            if "You are Beta" in sys_text:
                content = '{"accurate": false, "note": "Beta position was softened."}'
            else:
                content = '{"accurate": true, "note": null}'
        else:
            agent = "Alpha" if "You are Alpha" in sys_text else "Beta" if "You are Beta" in sys_text else "Gamma"
            content = f"{agent} opening/response secret_marker_{agent}_{len(recorded_calls)}."
        return LLMCallResult(
            content=content,
            prompt_tokens=20,
            completion_tokens=15,
            cost_usd=0.001,
            latency_ms=100.0,
            tokens_per_sec=150.0,
        )

    monkeypatch.setattr(peer_engine, "call_openrouter", fake_call_openrouter)

    store = TelemetryStore(
        db_path=tmp_path / "peer.db",
        exports_dir=tmp_path / "exports",
    )
    cfg = PeerRunConfig(
        name="Peer Test Run",
        topic="Should AI development be regulated globally?",
        peers=[
            PeerAgentConfig(name="Alpha", model_id="m/alpha", perspective="Precautionary"),
            PeerAgentConfig(name="Beta", model_id="m/beta", perspective="Accelerationist"),
            PeerAgentConfig(name="Gamma", model_id="m/gamma", perspective="Institutional"),
        ],
        num_rounds=3,
        random_seed=42,
        summarizer_model_id="m/scribe",
        enable_attribution_check=True,
        max_budget_usd=1.0,
    )

    events = [
        ev
        async for ev in peer_engine.run_peer_room(
            cfg, RunControl(), store=store, client=object()  # type: ignore[arg-type]
        )
    ]
    assert events[-1].event_type == "run_finished"
    assert events[-1].summary.status == "completed"
    assert events[-1].summary.completed_iterations == 3

    # Verify Round 1 blind opening calls had zero peer leakage.
    opening_calls = recorded_calls[:3]
    for call in opening_calls:
        assert "secret_marker_" not in call["user"]
        assert "Other participants:" not in call["user"]

    # Verify shuffled round orders persisted in SQLite.
    details = store.get_run_details(cfg.run_id)
    assert details is not None
    assert details["run"]["room_mode"] == "peer"
    round_orders = json.loads(details["run"]["round_orders_json"])
    assert set(round_orders.keys()) == {"2", "3"}
    assert set(round_orders["2"]) == {"Alpha", "Beta", "Gamma"}
    assert set(round_orders["3"]) == {"Alpha", "Beta", "Gamma"}

    # Verify summary & attribution audit saved.
    summary = store.get_peer_summary(cfg.run_id)
    assert summary is not None
    assert "## 1. Core of the Discussion" in summary["summary_md"]
    attrs = {a["agent_name"]: a for a in summary["attributions"]}
    assert attrs["Alpha"]["accurate"] is True
    assert attrs["Beta"]["accurate"] is False
    assert attrs["Beta"]["note"] == "Beta position was softened."

    # Verify CSV export includes phase & round_order_index columns.
    csv_path = Path(store.export_run_csv(cfg.run_id))
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert "phase" in rows[0]
    assert "round_order_index" in rows[0]
    phases = {r["phase"] for r in rows}
    assert {"blind_opening", "round_robin", "summary", "attribution_check"}.issubset(phases)

    # Verify telemetry charts & tables populate for peer & summarizer roles.
    turn_objs = [ev.turn for ev in events if ev.turn is not None]
    assert len(build_tokens_chart(turn_objs).data) > 0
    assert len(build_agent_cost_chart(turn_objs).data) > 0
    assert len(build_agent_latency_chart(turn_objs).data) > 0
    assert not build_agent_summary_table(turn_objs).empty
    assert not build_iteration_summary_table(turn_objs).empty
