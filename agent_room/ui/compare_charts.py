"""Multi-run comparison charts, winner scoring, radar plot, and benchmark leaderboard."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from config import COMPARE_COLORS
from telemetry import TelemetryStore

from .renderers import (
    render_compare_blackboard_html,
    render_compare_peer_summary_html,
    render_winner_banner,
)
from .styles import PLOTLY_LAYOUT_BASE

_LLM_ROLES = ("leader", "worker", "challenger", "peer", "summarizer")
_COMPARE_COLUMNS = [
    "Run Name",
    "Score",
    "Tags",
    "Leader",
    "Workers",
    "Challenger",
    "Mode",
    "Iters",
    "Cost ($)",
    "Cost / Sev ↓",
    "Tokens",
    "Avg tok/s",
    "Verdict",
    "Status",
]
_LEADERBOARD_COLUMNS = [
    "Model",
    "Calls",
    "p50 Lat (s)",
    "p95 Lat (s)",
    "Weighted tok/s",
    "$/1k Visible",
    "Reasoning %",
    "Cache Hit %",
    "Trunc %",
    "T3 Pass %",
    "T4 Survival %",
    "T4 Rep Index",
    "Judge Avg",
]


def _short_model_name(model_id: str) -> str:
    return model_id.split("/", 1)[-1] if model_id else "—"


def _empty_figure(title: str, note: str = "Select 1–3 runs to compare") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=note,
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
        font={"color": "#9ca3af", "size": 14},
    )
    fig.update_layout(
        title=title,
        xaxis={"visible": False},
        yaxis={"visible": False},
        **PLOTLY_LAYOUT_BASE,
    )
    return fig


def _extract_role_models(run_row: dict[str, Any]) -> tuple[str, str, str]:
    try:
        cfg = json.loads(run_row.get("config_json", "{}"))
    except json.JSONDecodeError:
        return "—", "—", "—"
    leader = _short_model_name(str(cfg.get("leader_model", "")))
    workers = ", ".join(
        _short_model_name(str(m)) for m in (cfg.get("worker_models", []) or []) if m
    ) or "—"
    challenger = _short_model_name(str(cfg.get("challenger_model", "")))
    return leader, workers, challenger


def _cumulative_costs_by_iteration(turns: list[dict[str, Any]]) -> tuple[list[int], list[float]]:
    iter_costs: dict[int, float] = {}
    for turn in turns:
        it = int(turn.get("iteration", 0))
        iter_costs[it] = iter_costs.get(it, 0.0) + float(turn.get("cost_usd", 0.0) or 0.0)
    xs = sorted(iter_costs.keys())
    ys: list[float] = []
    running = 0.0
    for it in xs:
        running += iter_costs[it]
        ys.append(running)
    return xs, ys


def _summarize_run_for_compare(
    run_id: str,
    run_row: dict[str, Any],
    turns: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute a single comparison-table row dict for a saved run."""
    speeds = [
        float(t.get("tokens_per_sec", 0.0) or 0.0)
        for t in turns
        if (t.get("tokens_per_sec") or 0) > 0
    ]
    leader_m, workers_m, chal_m = _extract_role_models(run_row)
    total_cost = float(run_row.get("total_cost_usd", 0.0))
    total_tokens = int(run_row.get("total_tokens", 0))
    avg_tps = round(sum(speeds) / len(speeds), 1) if speeds else 0.0
    sev_vals = [
        int(t["challenger_severity"])
        for t in turns
        if t.get("challenger_severity") is not None
    ]
    final_sev = sev_vals[-1] if sev_vals else 5
    if len(sev_vals) >= 2 and sev_vals[0] > sev_vals[-1]:
        cost_per_sev = f"${total_cost / (sev_vals[0] - sev_vals[-1]):.4f}"
    else:
        cost_per_sev = "—"
    return {
        "Run Name": run_row.get("name", run_id),
        "Score": 0.0,
        "Tags": run_row.get("tags") or "—",
        "Leader": leader_m,
        "Workers": workers_m,
        "Challenger": chal_m,
        "Mode": run_row.get("team_mode", "?"),
        "Iters": f"{run_row.get('completed_iterations', 0)}/{run_row.get('max_iterations', 0)}",
        "Cost ($)": round(total_cost, 4),
        "Cost / Sev ↓": cost_per_sev,
        "Tokens": total_tokens,
        "Avg tok/s": avg_tps,
        "Verdict": run_row.get("final_verdict") or "—",
        "Status": run_row.get("status", "?"),
        "_final_sev": final_sev,
    }


def _score_comparison_rows(rows_data: list[dict[str, Any]]) -> None:
    """Populate weighted Score (0–100) and mark the winning run with a trophy."""
    if not rows_data:
        return
    max_cost = max((r["Cost ($)"] for r in rows_data), default=0.0) or 1.0
    max_tps = max((r["Avg tok/s"] for r in rows_data), default=0.0) or 1.0
    for r in rows_data:
        cost_score = (1.0 - (r["Cost ($)"] / max_cost) * 0.85) * 100.0
        qual_score = ((6 - r["_final_sev"]) / 5.0) * 100.0
        speed_score = (r["Avg tok/s"] / max_tps) * 100.0
        r["Score"] = round(0.40 * cost_score + 0.35 * qual_score + 0.25 * speed_score, 1)
    if len(rows_data) >= 2:
        best_idx = max(range(len(rows_data)), key=lambda i: rows_data[i]["Score"])
        rows_data[best_idx]["Run Name"] = f"🏆 {rows_data[best_idx]['Run Name']}"
    for r in rows_data:
        r.pop("_final_sev", None)


def _style_comparison_figure(fig: go.Figure) -> None:
    compare_layout = {
        **PLOTLY_LAYOUT_BASE,
        "margin": {"l": 48, "r": 24, "t": 44, "b": 72},
        "legend": {
            "orientation": "h",
            "y": -0.22,
            "x": 0.5,
            "xanchor": "center",
            "bgcolor": "rgba(17,24,39,0.7)",
            "bordercolor": "#2b364d",
            "borderwidth": 1,
        },
    }
    fig.update_layout(title="Run Comparison: Severity & Cumulative Cost", **compare_layout)
    fig.update_xaxes(
        title_text="Iteration",
        dtick=1,
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
    )
    fig.update_yaxes(
        title_text="Severity (1–5)",
        range=[0.5, 5.5],
        dtick=1,
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="USD",
        gridcolor="#1f2937",
        zerolinecolor="#2b364d",
        linecolor="#2b364d",
        row=1,
        col=2,
    )


def build_comparison_outputs(
    selected_run_ids: list[str],
    store: TelemetryStore,
) -> tuple[pd.DataFrame, go.Figure, str, str, str]:
    """Build comparison table, combined severity/cost chart, and 3 Markdown columns."""
    empty_df = pd.DataFrame(columns=_COMPARE_COLUMNS)
    if not selected_run_ids:
        return (
            empty_df,
            _empty_figure("Run Comparison: Severity & Cumulative Cost"),
            "_Select a run to inspect its final Blackboard._",
            "_Select a second run to compare._",
            "_Select a third run to compare._",
        )

    rows_data: list[dict[str, Any]] = []
    fig = make_subplots(
        rows=1,
        cols=2,
        subplot_titles=("Challenger Severity Curve", "Cumulative Cost (USD)"),
        horizontal_spacing=0.12,
    )
    col_markdowns: list[str] = []

    for idx, run_id in enumerate(selected_run_ids[:3]):
        details = store.get_run_details(run_id)
        if not details:
            continue
        run_row = details["run"]
        turns = details["turns"]
        blackboards = details["blackboards"]
        color = COMPARE_COLORS[idx % len(COMPARE_COLORS)]
        label = f"{run_row.get('name', run_id)} ({run_id[:6]})"

        rows_data.append(_summarize_run_for_compare(run_id, run_row, turns))

        chal_x = [t["iteration"] for t in turns if t.get("challenger_severity") is not None]
        chal_y = [t["challenger_severity"] for t in turns if t.get("challenger_severity") is not None]
        if chal_x:
            fig.add_trace(
                go.Scatter(
                    x=chal_x,
                    y=chal_y,
                    mode="lines+markers",
                    name=label,
                    legendgroup=label,
                    line={"color": color, "width": 2.5},
                ),
                row=1,
                col=1,
            )

        xs, ys = _cumulative_costs_by_iteration(turns)
        if xs:
            fig.add_trace(
                go.Scatter(
                    x=xs,
                    y=ys,
                    mode="lines+markers",
                    name=label,
                    legendgroup=label,
                    showlegend=False,
                    line={"color": color, "width": 2.5},
                ),
                row=1,
                col=2,
            )

        is_peer_run = (
            str(run_row.get("room_mode") or "") == "peer"
            or str(run_row.get("team_mode") or "") == "peer"
        )
        if is_peer_run:
            col_markdowns.append(
                render_compare_peer_summary_html(
                    title=label,
                    status=str(run_row.get("status", "?")),
                    total_cost_usd=float(run_row.get("total_cost_usd", 0.0)),
                    peer_summary=details.get("peer_summary"),
                )
            )
        else:
            final_bb = blackboards[-1]["state"] if blackboards else None
            col_markdowns.append(
                render_compare_blackboard_html(
                    title=label,
                    status=str(run_row.get("status", "?")),
                    total_cost_usd=float(run_row.get("total_cost_usd", 0.0)),
                    board=final_bb,
                )
            )

    while len(col_markdowns) < 3:
        col_markdowns.append("")

    _style_comparison_figure(fig)
    _score_comparison_rows(rows_data)
    df = pd.DataFrame(rows_data) if rows_data else empty_df
    return df, fig, col_markdowns[0], col_markdowns[1], col_markdowns[2]


def build_comparison_extras(
    selected_run_ids: list[str],
    store: TelemetryStore,
) -> tuple[str, go.Figure]:
    """Build weighted Winner banner HTML and Radar comparison chart."""
    if not selected_run_ids:
        return (
            render_winner_banner([]),
            _empty_figure("Multi-Metric Radar Comparison"),
        )

    runs_meta: list[dict[str, Any]] = []
    for idx, run_id in enumerate(selected_run_ids[:3]):
        details = store.get_run_details(run_id)
        if not details:
            continue
        run_row = details["run"]
        turns = details["turns"]
        speeds = [
            float(t.get("tokens_per_sec", 0.0) or 0.0)
            for t in turns
            if (t.get("tokens_per_sec") or 0) > 0
        ]
        sevs = [int(t["challenger_severity"]) for t in turns if t.get("challenger_severity") is not None]
        final_sev = sevs[-1] if sevs else 5
        runs_meta.append(
            {
                "name": str(run_row.get("name", run_id)),
                "label": f"{run_row.get('name', run_id)} ({run_id[:6]})",
                "color": COMPARE_COLORS[idx % len(COMPARE_COLORS)],
                "cost": float(run_row.get("total_cost_usd", 0.0)),
                "tokens": int(run_row.get("total_tokens", 0)),
                "tps": sum(speeds) / len(speeds) if speeds else 0.0,
                "final_sev": final_sev,
                "severity_label": f"{sevs[-1]}/5" if sevs else "—",
            }
        )

    if not runs_meta:
        return render_winner_banner([]), _empty_figure("Multi-Metric Radar Comparison", "No matching runs")

    max_cost = max((r["cost"] for r in runs_meta), default=0.0) or 1.0
    max_tps = max((r["tps"] for r in runs_meta), default=0.0) or 1.0
    max_tok = max((r["tokens"] for r in runs_meta), default=0) or 1

    categories = ["Cost Efficiency", "Quality (1/Sev)", "Speed (tok/s)", "Token Efficiency"]
    fig = go.Figure()
    for r in runs_meta:
        c_eff = (1.0 - (r["cost"] / max_cost) * 0.85) * 100.0
        q_eff = ((6 - r["final_sev"]) / 5.0) * 100.0
        s_eff = (r["tps"] / max_tps) * 100.0
        t_eff = (1.0 - (r["tokens"] / max_tok) * 0.85) * 100.0
        r["score"] = round(0.40 * c_eff + 0.35 * q_eff + 0.25 * s_eff, 1)

        vals = [c_eff, q_eff, s_eff, t_eff, c_eff]
        fig.add_trace(
            go.Scatterpolar(
                r=vals,
                theta=[*categories, categories[0]],
                fill="toself",
                name=r["label"],
                line={"color": r["color"], "width": 2},
            )
        )

    fig.update_layout(
        title="Multi-Metric Radar Comparison (0–100)",
        polar={
            "bgcolor": "#0b1020",
            "radialaxis": {"visible": True, "range": [0, 100], "gridcolor": "#1f2937"},
            "angularaxis": {"gridcolor": "#1f2937"},
        },
        **PLOTLY_LAYOUT_BASE,
    )
    return render_winner_banner(runs_meta), fig


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(len(ordered) - 1, lo + 1)
    frac = idx - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def build_benchmark_leaderboard_table(store: TelemetryStore) -> pd.DataFrame:
    """Aggregate per-model telemetry and bench_scores using a single SQL query (no N+1)."""
    turn_rows = store.get_model_telemetry_turns(roles=_LLM_ROLES)
    if not turn_rows:
        return pd.DataFrame(columns=_LEADERBOARD_COLUMNS)

    by_model: dict[str, dict[str, Any]] = {}
    for t in turn_rows:
        mid = str(t.get("model_id") or "")
        if not mid:
            continue
        acc = by_model.setdefault(
            mid,
            {
                "lats": [],
                "cost": 0.0,
                "prompt": 0,
                "cached": 0,
                "comp": 0,
                "reas": 0,
                "trunc": 0,
                "calls": 0,
                "t3": [],
                "t4_surv": [],
                "t4_rep": [],
                "judge": [],
            },
        )
        acc["calls"] += 1
        acc["lats"].append(float(t.get("latency_ms") or 0.0) / 1000.0)
        acc["cost"] += float(t.get("cost_usd") or 0.0)
        acc["prompt"] += int(t.get("prompt_tokens") or 0)
        acc["cached"] += int(t.get("cached_tokens") or 0)
        acc["comp"] += int(t.get("completion_tokens") or 0)
        acc["reas"] += int(t.get("reasoning_tokens") or 0)
        if str(t.get("finish_reason") or "") == "length":
            acc["trunc"] += 1

    for sc in store.list_bench_scores():
        mid = str(sc.get("model_id") or "")
        if not mid or mid not in by_model:
            continue
        m = sc.get("metrics") or {}
        st = sc.get("scorer_type")
        tid = str(sc.get("test_id") or "")
        if st == "deterministic" and tid.startswith("T3_") and "pass_rate_pct" in m:
            by_model[mid]["t3"].append(float(m["pass_rate_pct"]))
        elif st == "deterministic" and tid.startswith("T4_"):
            if "pinned_fact_survival_pct" in m:
                by_model[mid]["t4_surv"].append(float(m["pinned_fact_survival_pct"]))
            if "mean_max_repetition" in m:
                by_model[mid]["t4_rep"].append(float(m["mean_max_repetition"]))
        elif st == "blind_judge":
            scores_map = (m.get("judgment") or {}).get("scores") or {}
            vals = [
                float(v)
                for agent_scores in scores_map.values()
                if isinstance(agent_scores, dict)
                for v in agent_scores.values()
                if isinstance(v, (int, float))
            ]
            if vals:
                by_model[mid]["judge"].append(sum(vals) / len(vals))

    rows: list[dict[str, Any]] = []
    for mid, acc in sorted(by_model.items()):
        total_lat = sum(acc["lats"])
        vis = max(0, acc["comp"] - acc["reas"])
        rows.append(
            {
                "Model": _short_model_name(mid),
                "Calls": acc["calls"],
                "p50 Lat (s)": round(_pct(acc["lats"], 50), 2),
                "p95 Lat (s)": round(_pct(acc["lats"], 95), 2),
                "Weighted tok/s": round(acc["comp"] / total_lat, 1) if total_lat > 0 else 0.0,
                "$/1k Visible": round(acc["cost"] / vis * 1000.0, 5) if vis > 0 else 0.0,
                "Reasoning %": round(acc["reas"] / acc["comp"] * 100.0, 1) if acc["comp"] > 0 else 0.0,
                "Cache Hit %": round(acc["cached"] / acc["prompt"] * 100.0, 1) if acc["prompt"] > 0 else 0.0,
                "Trunc %": round(acc["trunc"] / acc["calls"] * 100.0, 1) if acc["calls"] > 0 else 0.0,
                "T3 Pass %": round(sum(acc["t3"]) / len(acc["t3"]), 1) if acc["t3"] else "—",
                "T4 Survival %": round(sum(acc["t4_surv"]) / len(acc["t4_surv"]), 1) if acc["t4_surv"] else "—",
                "T4 Rep Index": round(sum(acc["t4_rep"]) / len(acc["t4_rep"]), 3) if acc["t4_rep"] else "—",
                "Judge Avg": round(sum(acc["judge"]) / len(acc["judge"]), 2) if acc["judge"] else "—",
            }
        )
    return pd.DataFrame(rows)
