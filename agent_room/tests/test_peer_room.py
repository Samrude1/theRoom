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
    build_pulse_or_peer_chart,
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
    assert len(build_pulse_or_peer_chart(turn_objs).data) == 3
    assert len(build_agent_cost_chart(turn_objs).data) > 0
    assert len(build_agent_latency_chart(turn_objs).data) > 0
    assert not build_agent_summary_table(turn_objs).empty
    assert not build_iteration_summary_table(turn_objs).empty


def test_peer_anchored_sliding_window_and_word_target() -> None:
    from peer_prompts import build_round_robin_messages, format_peer_transcript

    turns = [
        (1, "Alpha", "R1 alpha thesis"),
        (1, "Beta", "R1 beta thesis"),
        (2, "Alpha", "R2 old detail"),
        (3, "Beta", "R3 old detail"),
        (4, "Alpha", "R4 recent detail"),
        (5, "Beta", "R5 latest detail"),
    ]
    windowed = format_peer_transcript(turns, context_window_rounds=2)
    assert "R1 alpha thesis" in windowed
    assert "R1 beta thesis" in windowed
    assert "R2 old detail" not in windowed
    assert "R3 old detail" not in windowed
    assert "Rounds 2–3 omitted" in windowed
    assert "R4 recent detail" in windowed
    assert "R5 latest detail" in windowed

    msgs = build_round_robin_messages(
        topic="Does free will exist?",
        context="",
        peer=PeerAgentConfig(name="Alpha", model_id="m/a"),
        all_peer_names=["Alpha", "Beta"],
        transcript_turns=turns,
        round_num=6,
        total_rounds=10,
        context_window_rounds=2,
        target_words_per_turn=200,
    )
    assert "~200 words" in msgs[0]["content"]
    assert "Rounds 2–3 omitted" in msgs[1]["content"]


def test_peer_mid_round_window_invariance() -> None:
    """Every speaker in Round 4 sees identical prior rounds (R1 pinned + R2, R3)."""
    from peer_prompts import format_peer_transcript

    base = [
        (1, "Alpha", "R1 alpha"),
        (1, "Beta", "R1 beta"),
        (2, "Alpha", "R2 alpha"),
        (3, "Beta", "R3 beta"),
    ]
    # First speaker of Round 4 sees only R1..R3
    first = format_peer_transcript(base, context_window_rounds=2, completed_before_round=4)
    # Second speaker of Round 4 sees R1..R3 + first turn of R4 (R2 must NOT drop!)
    after_t0 = base + [(4, "Alpha", "R4 alpha")]
    second = format_peer_transcript(after_t0, context_window_rounds=2, completed_before_round=4)
    for txt in (first, second):
        assert "R1 alpha" in txt
        assert "R2 alpha" in txt
        assert "R3 beta" in txt
        assert "omitted" not in txt
    assert "R4 alpha" in second

    # Round 5 drops R2 uniformly for ALL speakers in Round 5 (R1 pinned + R3, R4)
    r5_base = after_t0 + [(4, "Beta", "R4 beta")]
    r5_first = format_peer_transcript(r5_base, context_window_rounds=2, completed_before_round=5)
    r5_second = format_peer_transcript(
        r5_base + [(5, "Alpha", "R5 alpha")],
        context_window_rounds=2,
        completed_before_round=5,
    )
    for txt in (r5_first, r5_second):
        assert "R1 alpha" in txt
        assert "R2 alpha" not in txt
        assert "R3 beta" in txt
        assert "R4 beta" in txt
        assert "Round 2 omitted" in txt


def test_tokens_chart_mutually_exclusive_and_peer_markdown_report(tmp_path: Path) -> None:
    from report import build_markdown_report
    from schemas import TurnRecord
    from ui.charts import build_peer_verbosity_chart

    turns = [
        TurnRecord(
            run_id="r1",
            iteration=1,
            turn_index=0,
            agent_name="Thinker A",
            role="peer",
            model_id="org/model-a",
            raw_output="Opening A",
            prompt_tokens=100,
            cached_tokens=20,
            completion_tokens=80,
            reasoning_tokens=30,
            cost_usd=0.000111111,
            latency_ms=1000.0,
            tokens_per_sec=80.0,
            phase="blind_opening",
            round_order_index=0,
            provider="TestProv",
            finish_reason="stop",
        ),
        TurnRecord(
            run_id="r1",
            iteration=1,
            turn_index=1,
            agent_name="Summarizer",
            role="summarizer",
            model_id="org/scribe",
            raw_output="Summary",
            prompt_tokens=200,
            cached_tokens=0,
            completion_tokens=50,
            reasoning_tokens=0,
            cost_usd=0.000222222,
            latency_ms=500.0,
            tokens_per_sec=100.0,
            phase="summary",
            provider="TestProv",
            finish_reason="stop",
        ),
    ]
    fig = build_tokens_chart(turns)
    # Sum of all stacked bars must equal prompt_tokens + completion_tokens (no double counting).
    total_plotted = sum(float(v) for trace in fig.data for v in trace.y)
    assert total_plotted == (100 + 80) + (200 + 50)
    # Summary stage must be separated from R1.
    stages = list(fig.data[0].x)
    assert stages == ["R1", "Summary"]

    # Peer verbosity chart appends short model name and splits visible vs reasoning.
    pfig = build_peer_verbosity_chart(turns)
    names = [tr.name for tr in pfig.data]
    assert any("Thinker A (model-a) · visible" == n for n in names)
    assert any("Thinker A (model-a) · reasoning" == n for n in names)

    # Peer Markdown report contains Topic, 5-section summary, seed, no Team placeholders.
    store = TelemetryStore(db_path=tmp_path / "md.db", exports_dir=tmp_path / "exports")
    cfg = PeerRunConfig(
        run_id="peer_md_1",
        name="Moon Base",
        topic="Should humanity build a permanent Moon base?",
        context="Focus on 2030-2045.",
        peers=[
            PeerAgentConfig(name="Thinker A", model_id="org/model-a"),
            PeerAgentConfig(name="Thinker B", model_id="org/model-b"),
        ],
        num_rounds=2,
        random_seed=99,
        summarizer_model_id="org/scribe",
    )
    store.save_peer_run(cfg, status="completed")
    for t in turns:
        t.run_id = cfg.run_id
        store.save_turn(t)
    store.save_peer_summary(
        cfg.run_id,
        summary_md="## 1. Core of the Discussion\nLunar base trade-offs.",
        summarizer_model_id="org/scribe",
        attribution_results=[{"agent_name": "Thinker A", "accurate": True, "note": None}],
    )
    details = store.get_run_details(cfg.run_id)
    assert details is not None
    md = build_markdown_report(details)
    assert "Should humanity build a permanent Moon base?" in md
    assert "Focus on 2030-2045." in md
    assert "Lunar base trade-offs." in md
    assert "`99`" in md
    assert "Wall-clock duration" in md
    assert "| Summary |" in md
    assert "No Challenger evaluation" not in md
    assert "Leader |" not in md
    assert "Open Issues" not in md

    # CSV export uses 9-decimal precision, derived token columns, and omits Challenger columns.
    csv_path = Path(store.export_run_csv(cfg.run_id))
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert "challenger_severity" not in rows[0]
    assert "uncached_prompt_tokens" in rows[0]
    assert "visible_output_tokens" in rows[0]
    assert "total_tokens" in rows[0]
    assert rows[0]["provider"] == "TestProv"
    assert rows[0]["finish_reason"] == "stop"
    assert rows[0]["random_seed"] == "99"
    assert float(rows[0]["cost_usd"]) == pytest.approx(0.000111111, abs=1e-9)
    assert float(rows[-1]["cum_cost_usd"]) == pytest.approx(0.000333333, abs=1e-9)


def test_sqlite_migration_adds_provider_and_finish_reason(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(
            """
            CREATE TABLE runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                name TEXT NOT NULL,
                problem_statement TEXT NOT NULL,
                success_criteria TEXT DEFAULT '',
                team_mode TEXT NOT NULL,
                max_iterations INTEGER NOT NULL,
                max_budget_usd REAL NOT NULL,
                config_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                total_cost_usd REAL NOT NULL DEFAULT 0.0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                completed_iterations INTEGER NOT NULL DEFAULT 0,
                final_verdict TEXT
            );
            CREATE TABLE turns (
                id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                iteration INTEGER NOT NULL,
                turn_index INTEGER NOT NULL,
                agent_name TEXT NOT NULL,
                role TEXT NOT NULL,
                model_id TEXT NOT NULL,
                raw_output TEXT NOT NULL,
                reasoning_content TEXT,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                reasoning_tokens INTEGER NOT NULL DEFAULT 0,
                cached_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd REAL NOT NULL DEFAULT 0.0,
                latency_ms REAL NOT NULL DEFAULT 0.0,
                tokens_per_sec REAL NOT NULL DEFAULT 0.0,
                challenger_severity INTEGER,
                challenger_verdict TEXT,
                input_messages_json TEXT NOT NULL DEFAULT '[]'
            );
            """
        )
    TelemetryStore(db_path=db_path, exports_dir=tmp_path / "exports")
    with sqlite3.connect(str(db_path)) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(turns)").fetchall()}
    assert "provider" in cols
    assert "finish_reason" in cols
    assert "phase" in cols
    assert "round_order_index" in cols


@pytest.mark.asyncio
async def test_peer_rolling_chronicle_and_final_rollup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_peer_prompts: list[str] = []
    seen_max_tokens: list[int | None] = []

    async def fake_call(
        _client: Any,
        model_id: str,
        messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> LLMCallResult:
        sys_txt = messages[0]["content"]
        user_txt = messages[1]["content"]
        seen_max_tokens.append(kwargs.get("max_tokens"))
        if "compact rolling chronicle" in sys_txt:
            return LLMCallResult(
                content="### Timeline & State\nPinned facts kept.\n\n### Binding Rules / Agreements\nRule A.",
                prompt_tokens=30,
                completion_tokens=20,
                cost_usd=0.0001,
                latency_ms=40.0,
            )
        if "synthesizing rolling chronicle snapshots" in sys_txt:
            return LLMCallResult(
                content="## Evolution Summary (R1–R4)\nStable progression across checkpoints.",
                prompt_tokens=40,
                completion_tokens=25,
                cost_usd=0.0001,
                latency_ms=50.0,
            )
        seen_peer_prompts.append(user_txt)
        return LLMCallResult(
            content=f"Peer response from {model_id}.",
            prompt_tokens=20,
            completion_tokens=10,
            cost_usd=0.0001,
            latency_ms=30.0,
        )

    monkeypatch.setattr(peer_engine, "call_openrouter", fake_call)
    store = TelemetryStore(db_path=tmp_path / "chr.db", exports_dir=tmp_path / "exports")
    cfg = PeerRunConfig(
        name="Chronicle Endurance Test",
        topic="Test 100-round rolling chronicle architecture",
        peers=[
            PeerAgentConfig(name="Alpha", model_id="m/a"),
            PeerAgentConfig(name="Beta", model_id="m/b"),
        ],
        num_rounds=4,
        context_window_rounds=1,
        chronicle_every_n_rounds=2,
        chronicle_model_id="google/gemini-2.5-flash-lite",
        chronicle_max_tokens=600,
        enable_summary=False,
        enable_final_chronicle_rollup=True,
        summarizer_model_id="google/gemini-2.5-flash-lite",
    )
    events = [
        ev async for ev in peer_engine.run_peer_room(cfg, RunControl(), store=store, client=object())  # type: ignore[arg-type]
    ]
    assert events[-1].summary.status == "completed"
    assert events[-1].summary.completed_iterations == 4

    # Verify chronicle snapshots persisted at R2 and R4.
    chrons = store.get_chronicles(cfg.run_id)
    assert [c["through_round"] for c in chrons] == [2, 4]
    assert 600 in seen_max_tokens

    # Verify [CHRONICLE THROUGH R2] was injected into Round 4 peer turns (after R2 dropped out of window).
    assert any("[CHRONICLE THROUGH R2]" in p for p in seen_peer_prompts)

    # Verify final rollup saved as peer_summary.
    summary = store.get_peer_summary(cfg.run_id)
    assert summary is not None
    assert "Evolution Summary (R1–R4)" in summary["summary_md"]

    # Verify chart keeps Chr R2, Chr R4, and Rollup as separate bars.
    turn_objs = [ev.turn for ev in events if ev.turn is not None]
    fig = build_tokens_chart(turn_objs)
    stages = list(fig.data[0].x)
    assert "Chr R2" in stages
    assert "Chr R4" in stages
    assert "Rollup" in stages


def test_render_saved_discussion_markdown_and_agent_filter() -> None:
    from schemas import TurnRecord
    from ui.renderers import render_saved_discussion_markdown

    turns = [
        TurnRecord(
            run_id="r1",
            iteration=1,
            turn_index=0,
            agent_name="Thinker A",
            role="peer",
            model_id="org/a",
            raw_output="Alpha says build ISRU early.",
            reasoning_content="Internal thought A",
            prompt_tokens=10,
            completion_tokens=15,
            cost_usd=0.0001,
            latency_ms=250.0,
            phase="blind_opening",
        ),
        TurnRecord(
            run_id="r1",
            iteration=1,
            turn_index=1,
            agent_name="Thinker B",
            role="peer",
            model_id="org/b",
            raw_output="Beta says validate first.",
            prompt_tokens=10,
            completion_tokens=12,
            cost_usd=0.0001,
            latency_ms=200.0,
            phase="blind_opening",
        ),
    ]
    full_md = render_saved_discussion_markdown(turns, "All Agents")
    assert "## Full Discussion Log (2 turn(s))" in full_md
    assert "Alpha says build ISRU early." in full_md
    assert "Beta says validate first." in full_md
    assert "Internal thought A" in full_md

    only_a = render_saved_discussion_markdown(turns, "Thinker A")
    assert "## Agent Chat Log — Thinker A (1 turn(s))" in only_a
    assert "Alpha says build ISRU early." in only_a
    assert "Beta says validate first." not in only_a


@pytest.mark.asyncio
async def test_free_length_mode_and_per_model_provider_pinning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from peer_prompts import build_round_robin_messages

    msgs = build_round_robin_messages(
        topic="Compare approaches",
        context="",
        peer=PeerAgentConfig(name="Alpha", model_id="qwen/qwen3.8-flash-next"),
        all_peer_names=["Alpha", "Beta"],
        transcript_turns=[(1, "Alpha", "A1"), (1, "Beta", "B1")],
        round_num=2,
        total_rounds=3,
        target_words_per_turn=None,
    )
    assert "2–4 short paragraphs" in msgs[0]["content"]
    assert "aim for ~" not in msgs[0]["content"]

    seen_providers: dict[str, Any] = {}

    async def fake_call(
        _client: Any,
        model_id: str,
        _messages: list[dict[str, str]],
        **kwargs: Any,
    ) -> LLMCallResult:
        seen_providers[model_id] = kwargs.get("provider_pinning")
        return LLMCallResult(content="ok", prompt_tokens=10, completion_tokens=5, cost_usd=0.0001, latency_ms=20.0)

    monkeypatch.setattr(peer_engine, "call_openrouter", fake_call)
    store = TelemetryStore(db_path=tmp_path / "pp.db", exports_dir=tmp_path / "exports")
    cfg = PeerRunConfig(
        name="Pin Test",
        topic="Test pinning",
        peers=[
            PeerAgentConfig(name="A", model_id="qwen/test"),
            PeerAgentConfig(name="B", model_id="mistralai/test"),
        ],
        num_rounds=1,
        enable_summary=False,
        summarizer_model_id="m/scribe",
        target_words_per_turn=None,
        provider_pinning_by_model={
            "qwen/test": {"order": ["Cohere"], "allow_fallbacks": False},
            "mistralai/test": {"order": ["Mistral"], "allow_fallbacks": False},
        },
    )
    _ = [ev async for ev in peer_engine.run_peer_room(cfg, RunControl(), store=store, client=object())]  # type: ignore[arg-type]
    assert seen_providers["qwen/test"] == {"order": ["Cohere"], "allow_fallbacks": False}
    assert seen_providers["mistralai/test"] == {"order": ["Mistral"], "allow_fallbacks": False}
