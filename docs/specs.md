# Bug & Telemetry Audit Checklist (`run_760da6a3e638` — Peer Room)

Audit findings from cross-checking `run_760da6a3e638.csv`, `run_760da6a3e638.md`, and the Live Telemetry & Analytics dashboard screenshot (Peer mode, 5 rounds, 16 calls total).

---

## P1 — Critical Bugs (Distort Data or Run Behavior)

### 1. Sliding Context Window Drops History Mid-Round (`engine.py`)
* **Observed issue:** `prompt_tokens` values indicate that once the transcript exceeds 3 distinct round numbers, the oldest round is dropped immediately *mid-round*, giving agents speaking in the same round different context windows:
  * **Round 4:** `R4t0` (Thinker C, `2,947` prompt tokens) still saw rounds `[1, 2, 3]` (`2,661` prior visible tokens + `286` framing overhead). Immediately after, `R4t1` (Thinker A, `2,477`) and `R4t2` (Thinker B, `2,708`) saw only `[2, 3, 4]`—Round 1 (Blind Openings) dropped mid-round.
  * **Round 5:** `R5t0` (Thinker C, `3,027`) saw `[2, 3, 4]`, whereas `R5t1` (Thinker B, `2,448`) and `R5t2` (Thinker A, `2,761`) saw only `[3, 4, 5]`—Round 2 dropped mid-round.
  * **Summarizer:** Received the full transcript (`4,535` visible peer tokens + `570` framing overhead = `5,105` prompt tokens).
* **Fix:**
  * Compute the sliding window strictly on **completed rounds** so every participant in the same round sees an identical history.
  * Keep Round 1 (`blind_opening`) pinned inside the context window—or allow full transcript retention by default for short benchmark runs (e.g., 3–10 rounds).

### 2. Double-Counting in the `Tokens per Iteration` Stacked Bar Chart (UI / Chart Logic)
* **Observed issue:** The KPI card reports the true total (`33,105` input + `11,406` output = `44,511` tokens), but the stacked bar chart stacks all four raw fields (`Input`, `Output`, `Reasoning`, `Cached`) on top of each other, inflating totals to **`54,405`** (`+9,894` double-counted = `3,579` cached + `6,315` reasoning):
  * Iter 1: `2,235` vs. `1,721` (`+514`, `+29.9%`)
  * Iter 2: `7,234` vs. `6,192` (`+1,042`, `+16.8%`)
  * Iter 3: `12,146` vs. `9,401` (`+2,745`, `+29.2%`)
  * Iter 4: `13,637` vs. `10,688` (`+2,949`, `+27.6%`)
  * Iter 5: `19,153` vs. `16,509` (`+2,644`, `+16.0%`)
* **Fix:** Plot mutually exclusive segments:
  * `uncached_input = prompt_tokens - cached_tokens`
  * `cached_tokens`
  * `visible_output = completion_tokens - reasoning_tokens`
  * `reasoning_tokens`

### 3. Markdown Export Omits Both the Topic and the Summarizer Output (`.md` Exporter)
* **Observed issue:** Although the run title is `Moon` and `amazon/nova-lite-v1` produced `556` output tokens (`402` words), `run_760da6a3e638.md` outputs:
  * `Problem Statement`: `_Not recorded._`
  * `Success Criteria`: `_Not specified._`
  * `Final Solution`: `_No solution was drafted._`
* **Fix:**
  * Verify that the Peer form saves the topic prompt into `runs.problem_statement` (not solely in the run name or `config_json`).
  * Add an explicit `if mode == "peer":` branch to the Markdown exporter that pulls the 5-section report from `peer_summaries` (and optionally appends a Round 1 vs. Round N comparison and shuffled speaking orders).

---

## P2 — Inaccuracies & Team-Mode Leakage (`.md` and UI)

### 4. Team-Mode Placeholders Leak into Peer Markdown Export
* **Observed issue:**
  * `TL;DR` prints `No Challenger evaluation was recorded.` and `Open issues at the end: 0.`
  * `Run Overview` prints empty `Leader: —`, `Workers: —`, and `Challenger: —` rows (while omitting the Peer participants, Summarizer model, and `random_seed`).
  * Empty Blackboard sections remain: `Open Issues`, `Resolved Decisions`, and `Key Assumptions` (`_(none)_`).
  * The `Iterations` table keeps empty `Severity` and `Verdict` columns.
* **Fix:** Hide Challenger and Blackboard sections in Peer exports; list Peer agents, `Summarizer`, and `random_seed` in `Run Overview`; replace `Severity`/`Verdict` columns with `Phase`, `Visible out`, `Reasoning`, `Cached`, and `Order`.

### 5. Summarizer Call Is Folded into Iteration 5 Metrics (`.md` + Table Aggregation)
* **Observed issue:** Row `5` of the `Iterations` table reports `16,509` tokens, `$0.0014`, and `31.5 s`. That silently combines:
  * **Round 5 Peer discussion:** `10,848` tokens, `$0.000982`, `26.57 s`
  * **Summarizer call:** `5,661` tokens (`5,105` in + `556` out), `$0.000440`, `4.94 s` (`34.3%` of Iter 5 tokens, `30.9%` of cost, `15.7%` of call time).
* **Fix:** Render `Summary` as its own separate row (`phase = summary`) instead of merging it into Round 5.

### 6. Wall-Clock Duration Missing from Report (`.md`)
* **Observed issue:** The report lists only summed model call times (`73.7 s of total model call time`; Iter 1 = `8.4 s`). Because Round 1 ran in parallel, actual elapsed wall-clock time from `created_at` (`18:32:34.055510 UTC`) to the final turn end (`18:33:45.487164 UTC`) was **`71.43 s`**, and Round 1 completed in **`3.60 s`** from creation (vs. `8.37 s` summed call time).
* **Fix:** Display both **Wall-clock duration** and **Sum of model call times**.

### 7. Rightmost KPI Card Shows Team-Only Fields in Peer Mode (UI)
* **Observed issue:** Displays `Latest verdict: — · Severity: —`.
* **Fix:** In Peer mode, swap these for Peer-relevant metrics (e.g., `Reas share: 55.4%`, `Cache hit: 10.8%`, `Wall-clock: 71.4 s`).

### 8. Saved-Run Dropdown Out of Sync with Displayed Live View (UI)
* **Observed issue:** The dropdown showed an earlier saved run (`ikea | peer | $0.0035 | completed (2026-12-21 17:58)`), while the KPI cards and charts displayed the newer `Moon` run (`$0.0044`, `18:32–18:33 UTC`).
* **Fix:** Add an explicit active-run banner above the KPI cards (e.g., `Showing: Moon [760da6a3e638]`) and sync the dropdown selection automatically when a run finishes.

### 9. Output Line Chart Conflates Visible Text with Reasoning & Omits Model Names (UI)
* **Observed issue:** `Peer Activity: Output Tokens per Round` plots total `completion_tokens` and labels series only as `Thinker A / B / C`. As a result, `mistralai/mistral-5-nano` (`6,800` total out: `5,470` / `80.4%` reasoning, only `1,330` visible) appears far more verbose than `deepseek/deepseek-v4-flash` (`2,640` total out: `845` / `32.0%` reasoning, **`1,795` visible**—actually the most verbose peer). `google/gemini-2.5-flash-lite` had `1,410` visible and `0` reasoning.
* **Fix:** Split visible output and reasoning into separate series (solid vs. dotted lines) and append `model_short` to every chart legend and bar label.

---

## P3 — CSV Precision, Schema Types & Missing Diagnostics

### 10. Rounding Drift Between `cost_usd` Sum and `cum_cost_usd`
* **Observed issue:** Summing `cost_usd` yields **`0.004418`**, whereas the final `cum_cost_usd` is **`0.004417`** (a `$0.000001` discrepancy). Divergence starts at row 3 (`R2t0`: `0.000366 + 0.000217 = 0.000583` vs. `0.000582`), hits `$0.000002` at row 6 (`R3t0`), and settles at `$0.000001`. This happens because both columns are likely rounded independently to 6 decimals from unrounded floats.
* **Fix:** Store costs at 8–9 decimals (or keep full precision in SQLite/CSV and round only in the UI layer).

### 11. Empty Columns & Dtype Drift
* **Observed issue:** `challenger_severity` and `challenger_verdict` are `NaN` in `16/16` Peer rows. `round_order_index` becomes `float64` (`0.0`, `1.0`, `2.0`) due to `NaN` on the Summarizer row.
* **Fix:** Use nullable integer (`Int64`) for integer indices (or drop Challenger columns in Peer-specific exports), and include precomputed `visible_output_tokens`, `uncached_prompt_tokens`, and `total_tokens` columns.

### 12. Missing Diagnostics Columns (Routing Spikes & Reproducibility)
* **Observed issue:** On Round 5, `deepseek/deepseek-v4-flash` jumped from `2.61–3.05 s` (`115.1–132.2 tok/s`, `0` reasoning, `1,280` cached tokens on R3–R4) to **`20.63 s`** (`59.7 tok/s`, `845` reasoning tokens, `0` cached tokens), yet cost `$0.000384`—lower than the R1–R4 linear fit prediction (`~$0.000548`). OpenRouter likely rerouted Round 5 to a different backend provider, but the CSV lacks provider metadata to confirm.
* **Fix:** Export `provider`, `finish_reason`, `random_seed`, and `wall_clock_s` in the CSV (and consider optional OpenRouter provider pinning for A/B benchmarks).

---

## P4 — Summarizer Prompt & Content Quality (`amazon/nova-lite-v1`)

Not a CSV/MD serialization bug, but worth addressing in the same iteration:
* **Scope drift on ISRU:** Section 3 correctly notes Thinker C argued for *water and oxygen* ISRU within 3–5 years, while Section 4 expands that to *"immediate ISRU independence"* and Section 5 to *"full ISRU independence."*
* **Omitted participant in Section 3:** Under *Definition of a "Base"*, only Thinker C vs. Thinker B are contrasted, omitting Thinker A even though Section 4 reports A favored prolonged Earth reliance.
* **Thin technical grounding:** Specific technical constraints/mechanisms (e.g., radiation, lunar dust, lunar night/power, launch mass/costs) behind A and B's skepticism were dropped from the summary.
* **Fix:** Tighten the Summarizer prompt:
  > *"Preserve the exact scope of each claim (for example, do not conflate partial ISRU such as water/oxygen with full self-sufficiency), include every participant's stance on each major disagreement where stated, and retain concrete technical reasons, numbers, and constraints mentioned."*
* Enable `attribution_check` on the next `Moon` test run to verify whether Thinker C flags the scope widening.

---

## Verified / No Fix Needed

* Total tokens (`44,511`) and 4-decimal total cost (`$0.0044`) match across CSV, KPI card, and MD.
* In the MD report, rounded per-iteration costs sum to `$0.0044` (`0.0004 + 0.0007 + 0.0009 + 0.0010 + 0.0014`), rounded per-agent costs sum to `$0.0044` (`0.0015 + 0.0014 + 0.0011 + 0.0004`), and rounded shares sum to `100%` (`34 + 31 + 25 + 10`).
* Summed model call time (`73.65 s` via `latency_s`, `73.66 s` via `latency_ms / 1000`) matches the MD report's `73.7 s`.
* `latency_s` matches `latency_ms / 1000` (max abs diff `0.0048 s`), and `tokens_per_sec` matches `completion_tokens / (latency_ms / 1000)` (max abs diff `0.049 tok/s` from rounding).
* Round 1 (`blind_opening`) ran concurrently as designed (all 3 calls finished within `0.26 s` of each other).

---

## Automated Report Charts Specification (`report_charts.py`)

This section extends the fixes above with an automated, CSV-driven visualization module so every run produces publication-ready diagnostic charts directly from its existing CSV export—without modifying the engine or SQLite schema.

### 1. Goals & Two-Layer Architecture

1. **Static Report Generator (`report_charts.py`, Matplotlib → PNG/SVG):**
   * Takes a single run CSV path (e.g., `run_760da6a3e638.csv`) and generates a high-DPI 2×3 diagnostic composite image (e.g., `<slug>_<run_id>_report.png`).
   * Runs automatically at the end of each run and embeds directly into the Markdown export (`![Telemetry Charts](<slug>_<run_id>_report.png)`).
   * Also exposes a standalone CLI (`python report_charts.py <path_to_csv> [--out <output_path>] [--format png|svg]`) so historical CSV exports can be re-plotted anytime.
2. **Shared Data Prep Helper for Gradio/Plotly:**
   * Extract a single `prepare_telemetry_df(csv_path_or_df)` function returning the cleaned DataFrame with all derived columns below.
   * Reuse this same helper in `app.py` so interactive Plotly charts stay consistent with the static PNG report.

### 2. Inputs & Derived Columns (`prepare_telemetry_df`)

Uses only columns already present in the CSV export:
`run_id`, `timestamp`, `iteration`, `turn_index`, `phase`, `round_order_index`, `agent_name`, `role`, `model_short`, `model_id`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `cached_tokens`, `cost_usd`, `cum_cost_usd`, `latency_s`, `latency_ms`, `tokens_per_sec`, `challenger_severity`, `challenger_verdict`.

Compute and attach these derived columns:
* `uncached_prompt_tokens = (prompt_tokens - cached_tokens).clip(lower=0)`
* `visible_output_tokens = (completion_tokens - reasoning_tokens).clip(lower=0)`
* `total_tokens = prompt_tokens + completion_tokens`
* `end_ts = pd.to_datetime(timestamp, utc=True)`
* `start_ts = end_ts - pd.to_timedelta(latency_s, unit="s")`
* `rel_start_s` / `rel_end_s`: seconds elapsed relative to `start_ts.min()`
* `agent_label`: `f"{agent_name} ({model_short})"` (used across legends and bar labels)
* `display_phase`: keeps `"summary"` separated from peer rounds (e.g., `R1`..`R5`, `Summary`, `Attribution`) so Summarizer metrics are not folded into the last discussion round.
* `is_peer`: `role == "peer"`

Handle missing or zero denominators safely (e.g., `np.where(visible_output_tokens > 0, ..., np.nan)` when computing per-visible-token costs).

### 3. Six-Panel Composite Layout (2×3 Grid)

Render on a readable dark slate theme matching the Gradio dashboard (e.g., `figsize=(16, 10.5)`, `dpi=160`, generous padding, subtle dashed gridlines, clear `agent_label` legends with no overlapping labels):

| Panel                                            | Position     | Chart Type & Data                                                                                                                                                                                            | Key Purpose & Design Details                                                                                                                                                                                                                                                                            |
| :----------------------------------------------- | :----------- | :----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **1. Token Breakdown per Stage**                 | Row 1, Col 1 | Stacked bar chart grouped by `display_phase` (`R1..RN`, then `Summary` as its own bar). Mutually exclusive segments: `uncached_prompt_tokens`, `cached_tokens`, `visible_output_tokens`, `reasoning_tokens`. | Eliminates double-counting and separates Summarizer overhead from the final round. Label each bar with its true total (e.g., `16.5k` split into `R5` and `Summary` bars).                                                                                                                               |
| **2. Visible Output vs. Reasoning per Round**    | Row 1, Col 2 | Line chart over peer rounds (`iteration`, `is_peer == True`). Solid line + circle marker for `visible_output_tokens`; dotted line + `x` marker for `reasoning_tokens` (only plotted when sum `> 0`).         | Separates verbosity from internal thinking. Example (`run_760da6a3e638.csv`): clearly distinguishes `mistral-5-nano` (`1,330` visible, `5,470` / `80.4%` reasoning) from `deepseek-v4-flash` (`1,795` visible, `845` / `32.0%` reasoning) and `gemini-2.5-flash-lite` (`1,410` visible, `0` reasoning). |
| **3. Context Growth & Sliding Window Audit**     | Row 1, Col 3 | Chronological line chart across peer turns (`R{iter}t{turn}`): dashed reference line for cumulative prior `visible_output_tokens` vs. solid line for actual `prompt_tokens`.                                 | Surfaces context-window truncation, prompt framing overhead, and mid-round asymmetry. Apply automatic drop annotations (see Section 4).                                                                                                                                                                 |
| **4. Execution Timeline (Gantt)**                | Row 2, Col 1 | Horizontal bars (`barh`) from `rel_start_s` to `rel_end_s`, one row per call in chronological order (top-to-bottom), colored by `agent_name`.                                                                | Visually confirms Round 1 parallelism, inter-turn orchestration gaps (~0.2 s), and latency bottlenecks (e.g., Thinker C R5 at `20.63 s`, `28.0%` of the `73.65 s` summed call time).                                                                                                                    |
| **5. Cost Efficiency: Total vs. Visible Output** | Row 2, Col 2 | Grouped horizontal or vertical bar chart per agent comparing `cost_usd / completion_tokens * 1000` vs. `cost_usd / visible_output_tokens * 1000` (USD per 1k tokens). Annotate exact `$0.000xxx` values.     | Reveals hidden reasoning cost. Example (`run_760da6a3e638.csv`): `mistral-5-nano` looks cheapest per total completion token (`$0.000220/1k`) yet is costliest per visible token (`$0.001127/1k` vs. `deepseek-v4-flash` at `$0.000625/1k` and `gemini-2.5-flash-lite` at `$0.000963/1k`).               |
| **6. Latency vs. Throughput Scatter**            | Row 2, Col 3 | Scatter plot of `latency_s` (x-axis) vs. `tokens_per_sec` (y-axis), colored by `agent_label`, marker shape distinguishing reasoning (`reasoning_tokens > 0`) vs. non-reasoning calls.                        | Exposes outliers and likely provider rerouting spikes (e.g., Thinker C R5 at `20.63 s` / `59.7 tok/s` separating sharply from its R1–R4 cluster).                                                                                                                                                       |

**Header / Subtitle Strip:** Include run title (when supplied), `run_id`, mode (`peer` or `team`), total true tokens (`sum(total_tokens)`), total cost (`sum(cost_usd)`, formatted to 4–6 decimals), wall-clock elapsed time (`rel_end_s.max()`), summed model call time (`sum(latency_s)`), and cache/reasoning percentages.

**Conditional Team-Mode Support:** If `df["challenger_severity"].notna().any()`, expand the figure (e.g., add a bottom full-width row or switch to a 2×3 + 1 layout) plotting Challenger `severity` (1–5) over `iteration` with `verdict` (`REJECT` / `REVISE` / `APPROVE`) markers.

### 4. Automatic Annotation & Scaling Rules

Do not hardcode turn names, labels, or thresholds to any single dataset—derive annotations programmatically:

* **Context-drop markers (Panel 3):** Restrict detection to `phase == "round_robin"` (or `iteration >= 2`) so parallel `blind_opening` tokenizer differences (e.g., `131 -> 115`, `-12.2%`, on `run_760da6a3e638.csv`) are not falsely flagged. Draw a vertical dotted marker and label whenever `prompt_tokens` drops by more than `10%` compared to the previous `round_robin` turn (e.g., `R4t1`: `2,947 -> 2,477`, `-15.9%`; `R5t1`: `3,027 -> 2,448`, `-19.1%`).
* **Latency outlier markers (Panels 4 & 6):** Highlight the single slowest call in the run with its duration and share of summed call time. Additionally, flag any call where `latency_s > 2.0 * agent_median_latency` (skipping agents with only 1 call, such as `Summarizer`).
* **Dynamic colors & long-run scaling:**
  * Generate a colorblind-friendly discrete palette dynamically mapped to sorted `agent_name` values (reserving a distinct neutral/amber color for `Summarizer` and crimson for `Challenger` when present), supporting 2–10+ agents.
  * For runs with `> 20` turns (e.g., 20–100 iterations), thin x-axis tick labels automatically (target max ~12–15 visible ticks) and limit Gantt row labels to round boundaries or switch Panel 4 to per-round aggregated duration bars above ~40 calls.
* **Headless execution & memory hygiene:**
  * Call `matplotlib.use("Agg")` before importing `pyplot`.
  * Wrap rendering in `try ... finally: plt.close(fig)` to avoid memory leaks across repeated Gradio runs.
  * Gracefully skip optional panels (e.g., missing timestamps or zero rows for a phase) with a clean centered note instead of raising an exception.

### 5. Multi-Run Comparison Function (`generate_comparison_chart`)

Add a second entry point in `report_charts.py` for A/B benchmarks across 2–5 saved CSVs of the same topic:
`generate_comparison_chart(csv_paths: list[str], labels: list[str] | None = None, out_path: str = "comparison.png") -> str`

Suggested 2×2 comparison grid:
1. **Cumulative Cost over Completed Rounds** (USD curve per run)
2. **Total Token Mix per Run** (horizontal stacked bar: uncached input, cached input, visible output, reasoning)
3. **Latency Distribution per Run** (median, IQR/box or strip + max call marker)
4. **Visible vs. Total Cost Efficiency per Run** (`$/1k` visible output vs. `$/1k` total tokens, plus Team-mode final `severity` when applicable)

### 6. Implementation & Acceptance Checks

1. Create `report_charts.py` with `prepare_telemetry_df`, `generate_run_charts`, `generate_comparison_chart`, and a CLI `main()`.
2. Wire `generate_run_charts` into the end-of-run export flow and embed the generated image link in the Markdown report; add a `"Generate PNG Report"` / download button in Tab 2 / Tab 3 of `app.py`.
3. Add `matplotlib` to `requirements.txt` if not already installed.
4. **Verification test on `run_760da6a3e638.csv`:**
   * Header displays `44,511` tokens and `$0.004418` (`$0.0044` rounded).
   * Panel 1 splits `Round 5` and `Summary` into separate bars totaling `10,848` and `5,661` tokens (`16,509` combined).
   * Panel 3 flags `R4t1` (`-15.9%`) and `R5t1` (`-19.1%`) automatically without flagging Round 1.
   * Panel 4 and Panel 6 highlight `Thinker C (deepseek-v4-flash) R5` (`20.63 s`, `6.81x` its `3.03 s` median, `59.7 tok/s`).
   * Panel 5 reports `$0.001127` (`Thinker B`), `$0.000963` (`Thinker A`), and `$0.000625` (`Thinker C`) per 1k visible output tokens.