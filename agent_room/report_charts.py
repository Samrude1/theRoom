"""Automated CSV-driven diagnostic report charts (Matplotlib PNG/SVG) for Agent Room."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd

_BG = "#0b1120"
_PANEL_BG = "#111827"
_GRID = "#1f2937"
_BORDER = "#2b364d"
_TEXT = "#f3f4f6"
_MUTED = "#9ca3af"

_PALETTE = [
    "#38bdf8",  # sky
    "#a78bfa",  # violet
    "#22c55e",  # emerald
    "#f59e0b",  # amber
    "#fb7185",  # rose
    "#2dd4bf",  # teal
    "#f97316",  # orange
    "#818cf8",  # indigo
    "#e879f9",  # fuchsia
    "#94a3b8",  # slate
]


def _read_csv_flexible(csv_path: str | Path) -> pd.DataFrame:
    """Read standard comma-separated or EU semicolon-separated CSV telemetry exports."""
    path = Path(csv_path)
    first_line = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()[:1]
    is_eu = bool(first_line and first_line[0].count(";") > first_line[0].count(","))
    if is_eu:
        return pd.read_csv(path, sep=";", decimal=",", encoding="utf-8-sig")
    return pd.read_csv(path, encoding="utf-8-sig")


def _stage_sort_and_label(row: pd.Series) -> tuple[int, str]:
    phase = str(row.get("phase") or "")
    it = int(row.get("iteration") or 0)
    role = str(row.get("role") or "")
    if phase == "chronicle":
        return (it * 10 + 1, f"Chr R{it}")
    if phase == "chronicle_rollup":
        return (10_000, "Rollup")
    if phase == "summary":
        return (10_000, "Summary")
    if phase == "attribution_check":
        return (20_000, "Attribution")
    if role == "peer" or phase in {"blind_opening", "round_robin"}:
        return (it * 10, f"R{it}")
    return (it, f"I{it}")


def prepare_telemetry_df(csv_path_or_df: str | Path | pd.DataFrame) -> pd.DataFrame:
    """Load and enrich an Agent Room telemetry CSV/DataFrame with derived diagnostic columns."""
    df = (
        _read_csv_flexible(csv_path_or_df)
        if isinstance(csv_path_or_df, (str, Path))
        else csv_path_or_df.copy()
    )
    if df.empty:
        return df

    for col in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "cached_tokens"):
        if col not in df.columns:
            df[col] = 0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)

    for col in ("cost_usd", "cum_cost_usd", "latency_s", "latency_ms", "tokens_per_sec"):
        if col not in df.columns:
            df[col] = 0.0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0).astype(float)

    if (df["latency_s"] == 0.0).all() and (df["latency_ms"] > 0).any():
        df["latency_s"] = df["latency_ms"] / 1000.0
    if (df["latency_ms"] == 0.0).all() and (df["latency_s"] > 0).any():
        df["latency_ms"] = df["latency_s"] * 1000.0

    for col in ("iteration", "turn_index"):
        if col not in df.columns:
            df[col] = 0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0).astype(int)

    if "model_short" not in df.columns:
        df["model_short"] = df.get("model_id", pd.Series("", index=df.index)).astype(str).map(
            lambda m: m.split("/", 1)[-1] if m else ""
        )
    if "phase" not in df.columns:
        df["phase"] = ""
    if "role" not in df.columns:
        df["role"] = ""
    if "agent_name" not in df.columns:
        df["agent_name"] = "Agent"

    df["uncached_prompt_tokens"] = (df["prompt_tokens"] - df["cached_tokens"]).clip(lower=0)
    df["visible_output_tokens"] = (df["completion_tokens"] - df["reasoning_tokens"]).clip(lower=0)
    df["total_tokens"] = df["prompt_tokens"] + df["completion_tokens"]
    df["agent_label"] = [
        f"{a} ({m})" if str(m) else str(a)
        for a, m in zip(df["agent_name"].astype(str), df["model_short"].astype(str))
    ]
    stage_pairs = df.apply(_stage_sort_and_label, axis=1)
    df["stage_order"] = [p[0] for p in stage_pairs]
    df["display_phase"] = [p[1] for p in stage_pairs]
    df["is_peer"] = df["role"].astype(str) == "peer"

    if "timestamp" in df.columns:
        end_ts = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
        df["end_ts"] = end_ts
        df["start_ts"] = end_ts - pd.to_timedelta(df["latency_s"].clip(lower=0.0), unit="s")
        min_start = df["start_ts"].dropna().min()
        if pd.notna(min_start):
            df["rel_start_s"] = (df["start_ts"] - min_start).dt.total_seconds().fillna(0.0)
            df["rel_end_s"] = (df["end_ts"] - min_start).dt.total_seconds().fillna(0.0)
        else:
            df["rel_start_s"] = 0.0
            df["rel_end_s"] = df["latency_s"]
    else:
        df["end_ts"] = pd.NaT
        df["start_ts"] = pd.NaT
        df["rel_start_s"] = 0.0
        df["rel_end_s"] = df["latency_s"]

    if "challenger_severity" not in df.columns:
        df["challenger_severity"] = np.nan
    else:
        df["challenger_severity"] = pd.to_numeric(df["challenger_severity"], errors="coerce")

    return df.sort_values(["stage_order", "iteration", "turn_index"], kind="stable").reset_index(
        drop=True
    )


def _agent_color_map(df: pd.DataFrame) -> dict[str, str]:
    names = sorted({str(n) for n in df["agent_name"].dropna().tolist()})
    cmap: dict[str, str] = {}
    idx = 0
    for name in names:
        low = name.lower()
        if low == "summarizer":
            cmap[name] = "#94a3b8"
        elif low == "challenger":
            cmap[name] = "#fb7185"
        else:
            cmap[name] = _PALETTE[idx % len(_PALETTE)]
            idx += 1
    return cmap


def _style_ax(ax: plt.Axes, title: str, xlabel: str = "", ylabel: str = "") -> None:
    ax.set_facecolor(_PANEL_BG)
    ax.set_title(title, color=_TEXT, fontsize=11, fontweight="bold", pad=9)
    if xlabel:
        ax.set_xlabel(xlabel, color=_MUTED, fontsize=9)
    if ylabel:
        ax.set_ylabel(ylabel, color=_MUTED, fontsize=9)
    ax.tick_params(colors=_MUTED, labelsize=8)
    ax.grid(True, linestyle="--", linewidth=0.5, color=_GRID, alpha=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_color(_BORDER)


def _empty_note(ax: plt.Axes, msg: str) -> None:
    ax.text(
        0.5,
        0.5,
        msg,
        transform=ax.transAxes,
        ha="center",
        va="center",
        color=_MUTED,
        fontsize=9,
    )


def _thin_ticks(ax: plt.Axes, labels: list[str], max_ticks: int = 14) -> None:
    n = len(labels)
    if n == 0:
        return
    step = max(1, int(np.ceil(n / max_ticks)))
    idxs = list(range(0, n, step))
    ax.set_xticks(idxs)
    ax.set_xticklabels([labels[i] for i in idxs], rotation=35 if n > 8 else 0, ha="right" if n > 8 else "center")


def generate_run_charts(
    csv_path: str | Path,
    out_path: str | Path | None = None,
    fmt: str = "png",
    title: str | None = None,
) -> str:
    """Render a 2x3 (or 2x3 + Challenger row) dark-slate telemetry report chart."""
    csv_p = Path(csv_path)
    df = prepare_telemetry_df(csv_p)
    if out_path is None:
        out_p = csv_p.with_name(f"{csv_p.stem}_report.{fmt}")
    else:
        out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    has_challenger = bool(df["challenger_severity"].notna().any()) if not df.empty else False
    fig = plt.figure(figsize=(16, 12.2 if has_challenger else 10.5), dpi=160, facecolor=_BG)
    try:
        if df.empty:
            ax = fig.add_subplot(111)
            _style_ax(ax, "No Telemetry Data")
            _empty_note(ax, f"No rows found in {csv_p.name}")
            fig.savefig(str(out_p), format=fmt, facecolor=_BG)
            return str(out_p)

        cmap = _agent_color_map(df)
        is_peer_run = bool(df["is_peer"].any())
        run_id = str(df["run_id"].iloc[0]) if "run_id" in df.columns else csv_p.stem
        mode_str = "peer" if is_peer_run else "team"
        total_tok = int(df["total_tokens"].sum())
        total_cost = float(df["cost_usd"].sum())
        sum_lat = float(df["latency_s"].sum())
        wall_col = pd.to_numeric(df["wall_clock_s"], errors="coerce").dropna() if "wall_clock_s" in df.columns else pd.Series(dtype=float)
        if not wall_col.empty and float(wall_col.iloc[0]) > 0:
            wall_s = float(wall_col.iloc[0])
        elif df["rel_end_s"].max() > 0:
            wall_s = float(df["rel_end_s"].max())
        else:
            wall_s = sum_lat
        tot_prompt = int(df["prompt_tokens"].sum())
        tot_comp = int(df["completion_tokens"].sum())
        cache_pct = (df["cached_tokens"].sum() / tot_prompt * 100.0) if tot_prompt > 0 else 0.0
        reas_pct = (df["reasoning_tokens"].sum() / tot_comp * 100.0) if tot_comp > 0 else 0.0

        header_title = f"{title}  [{run_id}]" if title else f"Agent Room Report  [{run_id}]"
        subtitle = (
            f"Mode: {mode_str}   |   Tokens: {total_tok:,}   |   "
            f"Cost: ${total_cost:.6f} (${total_cost:.4f})   |   "
            f"Wall-clock: {wall_s:.2f} s   |   Summed call time: {sum_lat:.2f} s   |   "
            f"Cache hit: {cache_pct:.1f}%   |   Reasoning share: {reas_pct:.1f}%"
        )
        fig.suptitle(header_title, color=_TEXT, fontsize=15, fontweight="bold", y=0.975, parse_math=False)
        fig.text(0.5, 0.942, subtitle, ha="center", color=_MUTED, fontsize=9.5, parse_math=False)

        if has_challenger:
            gs = gridspec.GridSpec(
                3, 3, figure=fig, height_ratios=[1, 1, 0.65],
                hspace=0.42, wspace=0.45, left=0.12, right=0.98, top=0.90, bottom=0.06,
            )
        else:
            gs = gridspec.GridSpec(
                2, 3, figure=fig,
                hspace=0.40, wspace=0.45, left=0.12, right=0.98, top=0.89, bottom=0.07,
            )

        # Panel 1: Token Breakdown per Stage (mutually exclusive segments)
        ax1 = fig.add_subplot(gs[0, 0])
        _style_ax(ax1, "1. Token Breakdown per Stage", "Stage", "Tokens")
        stage_grp = (
            df.groupby(["stage_order", "display_phase"], as_index=False)[
                ["uncached_prompt_tokens", "cached_tokens", "visible_output_tokens", "reasoning_tokens", "total_tokens"]
            ]
            .sum()
            .sort_values("stage_order")
        )
        x1 = np.arange(len(stage_grp))
        bottom = np.zeros(len(stage_grp))
        for col, lbl, clr in [
            ("uncached_prompt_tokens", "Uncached In", "#38bdf8"),
            ("cached_tokens", "Cached In", "#22c55e"),
            ("visible_output_tokens", "Visible Out", "#a78bfa"),
            ("reasoning_tokens", "Reasoning", "#f59e0b"),
        ]:
            vals = stage_grp[col].to_numpy(dtype=float)
            if vals.sum() > 0 or col in {"uncached_prompt_tokens", "visible_output_tokens"}:
                ax1.bar(x1, vals, bottom=bottom, label=lbl, color=clr, width=0.68)
                bottom += vals
        for xi, tot in zip(x1, stage_grp["total_tokens"]):
            lbl = f"{tot/1000:.1f}k" if tot >= 1000 else str(int(tot))
            ax1.text(xi, tot + max(bottom.max() * 0.02, 1), lbl, ha="center", va="bottom", color=_TEXT, fontsize=7.5)
        p1_labels = [
            "Attr" if lbl == "Attribution" else lbl
            for lbl in stage_grp["display_phase"].tolist()
        ]
        ax1.set_xticks(x1)
        ax1.set_xticklabels(p1_labels, fontsize=8)
        ax1.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.5, loc="upper left")

        # Panel 2: Visible Output vs Reasoning per Round
        ax2 = fig.add_subplot(gs[0, 1])
        panel2_df = df[(df["is_peer"]) & (df["phase"] != "attribution_check")] if is_peer_run else df
        _style_ax(ax2, "2. Visible Output vs. Reasoning", "Round / Iter", "Tokens")
        if panel2_df.empty:
            _empty_note(ax2, "No round data available")
        else:
            for agent_name, grp in panel2_df.groupby("agent_name", sort=True):
                agg = (
                    grp.groupby("iteration", as_index=False)[
                        ["visible_output_tokens", "reasoning_tokens"]
                    ]
                    .sum()
                    .sort_values("iteration")
                )
                clr = cmap.get(str(agent_name), "#38bdf8")
                lbl = str(grp["agent_label"].iloc[0])
                ax2.plot(
                    agg["iteration"], agg["visible_output_tokens"],
                    color=clr, marker="o", linewidth=2.0, markersize=5, label=f"{lbl} (vis)",
                )
                if agg["reasoning_tokens"].sum() > 0:
                    ax2.plot(
                        agg["iteration"], agg["reasoning_tokens"],
                        color=clr, linestyle=":", marker="x", linewidth=1.6, markersize=5,
                        label=f"{lbl} (reas)",
                    )
            p2_iters = sorted({int(i) for i in panel2_df["iteration"].tolist()})
            if p2_iters:
                ax2.set_xticks(p2_iters)
            ax2.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=6.5, loc="best")

        # Panel 3: Context Growth & Sliding Window Audit
        ax3 = fig.add_subplot(gs[0, 2])
        _style_ax(ax3, "3. Context Growth & Window Audit", "Turn", "Tokens")
        peer_seq = df[(df["is_peer"]) & (df["phase"].isin(["blind_opening", "round_robin"]))].copy()
        if peer_seq.empty:
            peer_seq = df.copy()
        if peer_seq.empty:
            _empty_note(ax3, "No turns available")
        else:
            peer_seq = peer_seq.reset_index(drop=True)
            turn_prefix = "R" if is_peer_run else "I"
            turn_labels = [
                f"{turn_prefix}{int(r)}t{int(t)}"
                for r, t in zip(peer_seq["iteration"], peer_seq["turn_index"])
            ]
            x3 = np.arange(len(peer_seq))
            cum_prior_vis = peer_seq["visible_output_tokens"].cumsum().shift(1, fill_value=0)
            ax3.plot(x3, cum_prior_vis, linestyle="--", color="#94a3b8", linewidth=1.5, label="Cum. prior visible")
            ax3.plot(x3, peer_seq["prompt_tokens"], color="#38bdf8", marker="o", linewidth=2.0, markersize=4, label="Actual prompt")
            # Auto-flag round_robin drops > 10% (never flag blind_opening Round 1)
            prev_rr_prompt: float | None = None
            for idx, row in peer_seq.iterrows():
                if str(row.get("phase") or "") == "round_robin":
                    cur_p = float(row["prompt_tokens"])
                    if prev_rr_prompt is not None and prev_rr_prompt > 0:
                        drop = (cur_p - prev_rr_prompt) / prev_rr_prompt
                        if drop < -0.10:
                            ax3.axvline(idx, color="#fb7185", linestyle=":", linewidth=1.1, alpha=0.8)
                            ax3.annotate(
                                f"{turn_labels[idx]}\n{drop*100:.1f}%",
                                xy=(idx, cur_p),
                                xytext=(4, 10),
                                textcoords="offset points",
                                color="#fb7185",
                                fontsize=6.5,
                                ha="left",
                                va="bottom",
                                bbox={"facecolor": "#0f172a", "alpha": 0.85, "edgecolor": "none", "pad": 1.5},
                            )
                    prev_rr_prompt = cur_p
            _thin_ticks(ax3, turn_labels)
            ax3.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.5, loc="upper left")

        # Panel 4: Execution Timeline (Gantt) — stacked per-stage bars above 40 calls
        ax4 = fig.add_subplot(gs[1, 0])
        if len(df) > 40:
            _style_ax(ax4, "4. Duration per Stage (Stacked by Agent)", "Seconds", "Stage")
            piv = (
                df.pivot_table(
                    index=["stage_order", "display_phase"],
                    columns="agent_name",
                    values="latency_s",
                    aggfunc="sum",
                    fill_value=0.0,
                )
                .sort_index(level=0)
            )
            labels4 = [lbl for _ord, lbl in piv.index]
            y4 = np.arange(len(labels4))
            left4 = np.zeros(len(labels4))
            for a_name in piv.columns:
                vals4 = piv[a_name].to_numpy(dtype=float)
                ax4.barh(y4, vals4, left=left4, color=cmap.get(str(a_name), "#38bdf8"), height=0.72, label=str(a_name))
                left4 += vals4
            step4 = max(1, int(np.ceil(len(labels4) / 14)))
            tick_idxs4 = list(range(0, len(labels4), step4))
            ax4.set_yticks(tick_idxs4)
            ax4.set_yticklabels([labels4[i] for i in tick_idxs4], fontsize=7)
            ax4.invert_yaxis()
            ax4.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=6.5, loc="lower right")
        else:
            _style_ax(ax4, "4. Execution Timeline (Gantt)", "Elapsed seconds", "")
            def _short_phase(lbl: Any) -> str:
                s = str(lbl)
                if s == "Summary":
                    return "Summ"
                if s == "Attribution":
                    return "Attr"
                return s

            ordered = df.sort_values("rel_start_s", kind="stable").reset_index(drop=True)
            y_labels = [
                f"{_short_phase(r['display_phase'])} · {r['agent_name']}" for _, r in ordered.iterrows()
            ]
            durations = (ordered["rel_end_s"] - ordered["rel_start_s"]).clip(lower=0.05)
            colors = [cmap.get(str(n), "#38bdf8") for n in ordered["agent_name"]]
            y_pos = np.arange(len(ordered))
            ax4.barh(y_pos, durations, left=ordered["rel_start_s"], color=colors, height=0.68)
            slowest_idx = int(ordered["latency_s"].idxmax())
            slow_row = ordered.loc[slowest_idx]
            share_pct = (slow_row["latency_s"] / sum_lat * 100.0) if sum_lat > 0 else 0.0
            max_end4 = float(ordered["rel_end_s"].max()) or 1.0
            near_right = float(slow_row["rel_end_s"]) > 0.72 * max_end4
            ax4.text(
                float(slow_row["rel_end_s"]) - (max_end4 * 0.02 if near_right else 0.0),
                slowest_idx,
                f" {slow_row['latency_s']:.2f}s ({share_pct:.0f}%)",
                color="#ffffff" if near_right else "#fb7185",
                va="center",
                ha="right" if near_right else "left",
                fontsize=7,
                fontweight="bold",
                bbox={"facecolor": "#0f172a", "alpha": 0.75, "edgecolor": "none", "pad": 1.0} if near_right else None,
            )
            ax4.set_yticks(y_pos)
            ax4.set_yticklabels(y_labels, fontsize=7)
            ax4.invert_yaxis()

        # Panel 5: Cost Efficiency (USD per 1k total completion vs visible output)
        ax5 = fig.add_subplot(gs[1, 1])
        _style_ax(ax5, "5. Cost Efficiency ($ / 1k Tokens)", "USD per 1k tokens (excl. attr.)", "")
        p5_df = df[df["phase"] != "attribution_check"] if is_peer_run else df
        if p5_df.empty:
            p5_df = df
        ag = (
            p5_df.groupby(["agent_name", "model_short"], as_index=False)[
                ["cost_usd", "completion_tokens", "visible_output_tokens"]
            ]
            .sum()
        )
        ag["y_label"] = [
            f"{a}\n({m})" if str(m) else str(a)
            for a, m in zip(ag["agent_name"].astype(str), ag["model_short"].astype(str))
        ]
        ag["cost_per_1k_comp"] = np.where(
            ag["completion_tokens"] > 0, ag["cost_usd"] / ag["completion_tokens"] * 1000.0, np.nan
        )
        ag["cost_per_1k_vis"] = np.where(
            ag["visible_output_tokens"] > 0, ag["cost_usd"] / ag["visible_output_tokens"] * 1000.0, np.nan
        )
        ag = ag.sort_values("cost_per_1k_vis", ascending=True, na_position="last").reset_index(drop=True)
        y5 = np.arange(len(ag))
        h = 0.36
        ax5.barh(y5 - h / 2, ag["cost_per_1k_comp"].fillna(0), height=h, color="#38bdf8", label="$/1k total out")
        ax5.barh(y5 + h / 2, ag["cost_per_1k_vis"].fillna(0), height=h, color="#a78bfa", label="$/1k visible out")
        max_x5 = float(max(ag["cost_per_1k_comp"].fillna(0).max(), ag["cost_per_1k_vis"].fillna(0).max(), 0.0))
        if max_x5 > 0:
            ax5.set_xlim(0.0, max_x5 * 1.24)
        for i, row in ag.iterrows():
            if pd.notna(row["cost_per_1k_vis"]):
                ax5.text(
                    float(row["cost_per_1k_vis"]), i + h / 2,
                    f" ${row['cost_per_1k_vis']:.6f}", va="center", color=_TEXT, fontsize=6.6,
                    parse_math=False,
                )
        ax5.xaxis.set_major_locator(mticker.MaxNLocator(nbins=5))
        ax5.set_yticks(y5)
        ax5.set_yticklabels(ag["y_label"].tolist(), fontsize=7.2)
        ax5.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.2, loc="lower right")

        # Panel 6: Latency vs Throughput Scatter
        ax6 = fig.add_subplot(gs[1, 2])
        _style_ax(ax6, "6. Latency vs. Throughput", "Latency (s)", "Throughput (tok/s)")
        agent_counts = df["agent_name"].value_counts().to_dict()
        agent_medians = df.groupby("agent_name")["latency_s"].median().to_dict()
        for agent_name, grp in df.groupby("agent_name", sort=True):
            clr = cmap.get(str(agent_name), "#38bdf8")
            lbl = str(grp["agent_label"].iloc[0])
            reas_mask = grp["reasoning_tokens"] > 0
            if (~reas_mask).any():
                sub = grp[~reas_mask]
                ax6.scatter(sub["latency_s"], sub["tokens_per_sec"], color=clr, marker="o", s=55, alpha=0.9, label=lbl)
            if reas_mask.any():
                sub = grp[reas_mask]
                ax6.scatter(
                    sub["latency_s"], sub["tokens_per_sec"], color=clr, marker="^", s=65,
                    edgecolors=_TEXT, linewidths=0.7, alpha=0.95,
                    label=f"{lbl} (reas)" if not (~reas_mask).any() else None,
                )
        # Flag top outliers > 2x agent median (cap at 4 labels & stagger to avoid overlap)
        max_lat6 = float(df["latency_s"].max()) if not df.empty else 0.0
        outliers: list[tuple[float, Any, float]] = []
        for _, row in df.iterrows():
            a_name = row["agent_name"]
            med = float(agent_medians.get(a_name, 0.0))
            if agent_counts.get(a_name, 0) > 1 and med > 0 and row["latency_s"] > 2.0 * med:
                outliers.append((float(row["latency_s"]), row, float(row["latency_s"]) / med))
        outliers.sort(key=lambda item: item[0], reverse=True)
        for rank, (_lat, row, ratio) in enumerate(outliers[:4]):
            near_left = max_lat6 > 0 and float(row["latency_s"]) < 0.35 * max_lat6
            y_off = 10 + (rank % 3) * 12
            ax6.annotate(
                f"{row['display_phase']} ({row['latency_s']:.1f}s, {ratio:.1f}x)",
                xy=(row["latency_s"], row["tokens_per_sec"]),
                xytext=(6 if near_left else -8, y_off),
                textcoords="offset points",
                ha="left" if near_left else "right",
                color="#fb7185",
                fontsize=6.8,
                fontweight="bold",
                bbox={"facecolor": "#0f172a", "alpha": 0.80, "edgecolor": "none", "pad": 1.2},
            )
        ax6.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=6.5, loc="best")

        # Conditional bottom Challenger severity row for Team runs
        if has_challenger:
            axc = fig.add_subplot(gs[2, :])
            _style_ax(axc, "7. Challenger Severity Pulse (1–5)", "Iteration", "Severity")
            chal = df[df["challenger_severity"].notna()].sort_values("iteration")
            axc.plot(chal["iteration"], chal["challenger_severity"], color="#fb7185", marker="o", linewidth=2.5, markersize=8)
            for _, row in chal.iterrows():
                verdict = str(row.get("challenger_verdict") or "")
                if verdict:
                    axc.text(
                        row["iteration"], row["challenger_severity"] + 0.18, verdict,
                        ha="center", color=_TEXT, fontsize=8,
                    )
            axc.set_ylim(0.5, 5.6)
            chal_iters = sorted({int(i) for i in chal["iteration"].tolist()})
            if chal_iters:
                axc.set_xticks(chal_iters)

        fig.savefig(str(out_p), format=fmt, facecolor=_BG)
        return str(out_p)
    finally:
        plt.close(fig)


def generate_comparison_chart(
    csv_paths: list[str | Path],
    labels: list[str] | None = None,
    out_path: str | Path = "comparison.png",
) -> str:
    """Generate a 2x2 multi-run comparison composite chart from 2-5 saved CSV exports."""
    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 2, figsize=(14, 9), dpi=160, facecolor=_BG)
    try:
        fig.suptitle("Agent Room — Multi-Run Comparison", color=_TEXT, fontsize=14, fontweight="bold", y=0.97, parse_math=False)
        ax_cost, ax_mix, ax_lat, ax_eff = axes.ravel()
        _style_ax(ax_cost, "1. Cumulative Cost per Round", "Round / Iter", "USD")
        _style_ax(ax_mix, "2. Total Token Mix", "Tokens", "")
        _style_ax(ax_lat, "3. Latency Distribution (s)", "Seconds", "")
        _style_ax(ax_eff, "4. Cost Efficiency ($ / 1k)", "USD / 1k tokens", "")

        loaded: list[tuple[str, pd.DataFrame]] = []
        for idx, p in enumerate(csv_paths[:5]):
            lbl = labels[idx] if labels and idx < len(labels) else Path(p).stem
            df = prepare_telemetry_df(p)
            if not df.empty:
                loaded.append((lbl, df))

        if not loaded:
            for ax in axes.ravel():
                _empty_note(ax, "No CSV data provided")
            fig.savefig(str(out_p), facecolor=_BG)
            return str(out_p)

        y_names = [lbl for lbl, _ in loaded]
        y_pos = np.arange(len(loaded))
        mix_left = np.zeros(len(loaded))
        eff_total: list[float] = []
        eff_vis: list[float] = []
        lat_data: list[np.ndarray] = []

        for idx, (lbl, df) in enumerate(loaded):
            clr = _PALETTE[idx % len(_PALETTE)]
            per_iter = df.groupby("iteration", as_index=False)["cost_usd"].sum().sort_values("iteration")
            per_iter["cum"] = per_iter["cost_usd"].cumsum()
            ax_cost.plot(per_iter["iteration"], per_iter["cum"], color=clr, marker="o", linewidth=2.0, label=lbl)

            tot_tok = float(df["total_tokens"].sum())
            vis_tok = float(df["visible_output_tokens"].sum())
            tot_cost = float(df["cost_usd"].sum())
            eff_total.append(tot_cost / tot_tok * 1000.0 if tot_tok > 0 else 0.0)
            eff_vis.append(tot_cost / vis_tok * 1000.0 if vis_tok > 0 else 0.0)
            lat_data.append(df["latency_s"].to_numpy(dtype=float))

        for col, slbl, clr in [
            ("uncached_prompt_tokens", "Uncached In", "#38bdf8"),
            ("cached_tokens", "Cached In", "#22c55e"),
            ("visible_output_tokens", "Visible Out", "#a78bfa"),
            ("reasoning_tokens", "Reasoning", "#f59e0b"),
        ]:
            vals = np.array([float(df[col].sum()) for _, df in loaded])
            ax_mix.barh(y_pos, vals, left=mix_left, color=clr, label=slbl, height=0.58)
            mix_left += vals
        ax_mix.set_yticks(y_pos)
        ax_mix.set_yticklabels(y_names, fontsize=8)
        ax_mix.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.5)

        bp = ax_lat.boxplot(lat_data, orientation="horizontal", tick_labels=y_names, patch_artist=True)
        for patch, idx in zip(bp["boxes"], range(len(loaded))):
            patch.set_facecolor(_PALETTE[idx % len(_PALETTE)])
            patch.set_alpha(0.55)

        h = 0.35
        ax_eff.barh(y_pos - h / 2, eff_total, height=h, color="#38bdf8", label="$/1k total tokens")
        ax_eff.barh(y_pos + h / 2, eff_vis, height=h, color="#a78bfa", label="$/1k visible output")
        ax_eff.set_yticks(y_pos)
        ax_eff.set_yticklabels(y_names, fontsize=8)
        ax_eff.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.5)
        ax_cost.legend(facecolor=_PANEL_BG, edgecolor=_BORDER, labelcolor=_TEXT, fontsize=7.5)

        fig.tight_layout(rect=[0, 0, 1, 0.94])
        fig.savefig(str(out_p), facecolor=_BG)
        return str(out_p)
    finally:
        plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Agent Room PNG/SVG telemetry report charts.")
    parser.add_argument("csv_path", help="Path to a run_*.csv telemetry export.")
    parser.add_argument("--out", default=None, help="Output image path (default: <csv_stem>_report.<fmt>).")
    parser.add_argument("--format", dest="fmt", choices=["png", "svg"], default="png", help="Output format.")
    parser.add_argument("--title", default=None, help="Optional run title for the chart header.")
    args = parser.parse_args()
    out = generate_run_charts(args.csv_path, out_path=args.out, fmt=args.fmt, title=args.title)
    print(f"Generated report chart: {out}")


if __name__ == "__main__":
    main()
