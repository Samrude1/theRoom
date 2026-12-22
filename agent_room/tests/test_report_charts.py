"""Tests for automated CSV-driven Matplotlib telemetry report charts."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

AGENT_ROOM_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_ROOM_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_ROOM_DIR))

from report_charts import (
    generate_comparison_chart,
    generate_run_charts,
    prepare_telemetry_df,
)


def _write_sample_csv(path: Path, run_id: str, include_challenger: bool = False) -> Path:
    cols = [
        "run_id", "timestamp", "iteration", "turn_index", "phase", "round_order_index",
        "agent_name", "role", "model_short", "model_id", "prompt_tokens",
        "completion_tokens", "reasoning_tokens", "cached_tokens", "cost_usd",
        "cum_cost_usd", "latency_s", "latency_ms", "tokens_per_sec",
        "challenger_severity", "challenger_verdict",
    ]
    rows = [
        [run_id, "2026-12-21T18:32:37+00:00", 1, 0, "blind_opening", 0, "Thinker A", "peer", "model-a", "org/model-a", 120, 100, 0, 0, 0.0001, 0.0001, 2.0, 2000, 50.0, 3 if include_challenger else "", "REVISE" if include_challenger else ""],
        [run_id, "2026-12-21T18:32:37.2+00:00", 1, 1, "blind_opening", 1, "Thinker B", "peer", "model-b", "org/model-b", 130, 200, 120, 0, 0.0002, 0.0003, 2.2, 2200, 90.9, "", ""],
        [run_id, "2026-12-21T18:32:41+00:00", 2, 0, "round_robin", 0, "Thinker A", "peer", "model-a", "org/model-a", 500, 120, 0, 100, 0.0003, 0.0006, 2.1, 2100, 57.1, 2 if include_challenger else "", "APPROVE" if include_challenger else ""],
        [run_id, "2026-12-21T18:32:48+00:00", 2, 1, "round_robin", 1, "Thinker B", "peer", "model-b", "org/model-b", 400, 180, 100, 0, 0.0004, 0.0010, 6.5, 6500, 27.7, "", ""],
        [run_id, "2026-12-21T18:32:53+00:00", 2, 2, "summary", "", "Summarizer", "summarizer", "scribe", "org/scribe", 800, 200, 0, 0, 0.0005, 0.0015, 4.0, 4000, 50.0, "", ""],
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(cols)
        writer.writerows(rows)
    return path


def test_prepare_telemetry_df_and_generate_charts(tmp_path: Path) -> None:
    peer_csv = _write_sample_csv(tmp_path / "run_peer.csv", "peer1", include_challenger=False)
    team_csv = _write_sample_csv(tmp_path / "run_team.csv", "team1", include_challenger=True)

    df = prepare_telemetry_df(peer_csv)
    assert int(df["uncached_prompt_tokens"].sum()) == (120 + 130 + 400 + 400 + 800)
    assert int(df["visible_output_tokens"].sum()) == (100 + 80 + 120 + 80 + 200)
    assert int(df["total_tokens"].sum()) == int((df["prompt_tokens"] + df["completion_tokens"]).sum())
    assert "Summary" in set(df["display_phase"])
    assert "R2" in set(df["display_phase"])
    assert "Thinker A (model-a)" in set(df["agent_label"])

    png_out = Path(generate_run_charts(peer_csv, title="Moon Base"))
    assert png_out.exists()
    assert png_out.stat().st_size > 10_000

    team_svg = Path(generate_run_charts(team_csv, fmt="svg", title="Team Run"))
    assert team_svg.exists()
    assert team_svg.stat().st_size > 5_000

    comp_png = Path(
        generate_comparison_chart(
            [peer_csv, team_csv],
            labels=["Peer", "Team"],
            out_path=tmp_path / "comparison.png",
        )
    )
    assert comp_png.exists()
    assert comp_png.stat().st_size > 10_000
