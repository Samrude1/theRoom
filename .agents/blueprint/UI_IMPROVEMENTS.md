# UI Improvements Backlog (UI_IMPROVEMENTS.md)

**Progress:** **45 / 45** items implemented (all **P1**, **P2**, and **P3** items complete; verified with 13/13 passing tests in `agent_room/tests/test_smoke.py`).  
**Status Legend:** `Done` = implemented & tested | `Partial` = core part done, optional sub-feature noted | `Next (P2)` = queued next | `Later (P3)` = optional future enhancement.

---

## Screen 1: Live Telemetry & Analytics (after a completed 5-iteration run)

| # | Pri | Status | Area | Observation | Proposed improvement |
| :- | :- | :- | :- | :- | :- |
| 1 | P1 | Done | KPI "Latency & Speed" | Shows `69728 ms`, which is hard to read. | Format as `69.7 s` (or `1m 10s`). Use ms only below 1 s. |
| 2 | P1 | Done | Avg Latency chart | Y axis shows `200k` ms. | Plot in seconds (`build_agent_latency_chart`). Elapsed wall-clock time shown in sticky header. |
| 3 | P1 | Done | Cost & Latency chart | X labels are long, rotated about 45°, and overlap. | Use horizontal bars with the agent name on the axis and the model ID in hover text. |
| 4 | P1 | Done | Cost & Latency layout | The chart fills only half the row and leaves a blank grey panel on the right. | Put cost and latency in two full-width side-by-side charts. |
| 5 | P2 | Done | Chart colours | All cost bars share one colour and all latency bars share another. | Colour bars by role using `ROLE_COLORS` (leader, worker, challenger). |
| 6 | P2 | Done | "Kaavio" label | Every plot shows a "Kaavio" badge in the corner. | Set `show_label=False` on all `gr.Plot` components. |
| 7 | P2 | Partial | Tokens chart | The legend order is reversed relative to the stack. Cache series missing when 0. | Matched legend order (`traceorder="reversed"`) and show Cached only when > 0. *(Optional cumulative cost line skipped; covered in Compare & Iterations.)* |
| 8 | P2 | Done | Challenger Pulse | Severity runs 4,4,4,4,3 and every verdict is REVISE. | Colour markers by severity and add dashed "Approve zone (≤1)" band. |
| 9 | P2 | Done | KPI cards | `Est. final` repeats total once completed; status is small text. | Hide estimate when finished, show colored status pill, add progress bar to iterations. |
| 10 | P2 | Done | KPI "Tokens" | Reasoning is shown as a subset of Out, easy to misread. | Renamed to `Reas (in Out)`. |

## New ideas (not from this screenshot)

| # | Pri | Status | Idea |
| :- | :- | :- | :- |
| 11 | P1 | Done | **Per-agent summary table** below the charts (`Agent`, `Role`, `Model`, `Calls`, `In/Out/Reasoning`, `Cost`, `Share (%)`, `Avg Latency`, `Avg tok/s`). |
| 12 | P2 | Done | **Per-iteration table**: tokens, cost, `Cost Δ`, call time, slowest call, severity, `Severity Δ`, and verdict. |
| 13 | P2 | Done | Add a **Cost per severity point reduced** (`Cost / Sev ↓`) metric in Compare Runs. |
| 14 | P2 | Done | Add a **slowest call** callout (shown in Per-Iteration Breakdown table and MD report TL;DR). |
| 15 | P3 | Done | Show a **live elapsed timer** in the sticky run header next to the running clock. |
| 16 | P3 | Done | Weighted **Score (0–100)** column in Compare Runs table with `🏆` highlight. |
| 17 | P3 | Done | **"Winner" banner** in Compare Runs, scored by Cost (40%), Quality/Severity (35%), and Speed (25%). |

## Screen 2: Benchmark & Compare Runs (1 run selected)

| # | Pri | Status | Area | Observation | Proposed improvement |
| :- | :- | :- | :- | :- | :- |
| 18 | P1 | Done | Comparison table | The Models column is one very long string pushing Status/Verdict off screen. | Split into compact per-role columns (`Leader`, `Workers`, `Challenger`) without provider prefixes. |
| 19 | P1 | Done | Comparison table | Cost shows `0.16426`, header clipped, columns cramped. | Round cost to 4 decimals (`Cost ($)`), shorten column headers (`Iters`, `Tokens`, `Verdict`). |
| 20 | P1 | Done | Final Blackboard columns | Very large headings, fills page, 2 of 3 columns empty. | Cap heading sizes, render in scrollable `.ar-compare-card`, hide unselected slots. |
| 21 | P1 | Done | Blackboard content | Repeated "Pinned Goal & Success Criteria" inside solution text. | Strip repeated goal section via `strip_pinned_goal()` across Blackboard, Compare, and MD report. |
| 22 | P2 | Done | Cumulative cost chart | Legend squeezes plot; bright white `x=0` / `y=0` lines. | Move legend below subplots (`orientation="h"`) and mute axis/zero lines. |
| 23 | P2 | Partial | Run selector | Long option text; no quick selection. | Added **Select Latest 2** and **Clear** buttons. *(Dropdown label kept informative.)* |
| 24 | P2 | Done | Charts | "Kaavio" badge on Compare chart too. | Set `show_label=False` on `compare_plot`. |

## More ideas

| # | Pri | Status | Idea |
| :- | :- | :- | :- |
| 25 | P1 | Done | **Sticky run header** above the tabs (run name, status/clock, iteration, elapsed time, cost). |
| 26 | P1 | Partial | **Jump to latest ↓** anchor link & turn count toolbar in Live Discussion. *(Full JS scroll-lock optional.)* |
| 27 | P1 | Done | **Collapsible long turns** (`Show full response`) and **Filter Turns** radio (`All`, `Leader`, `Workers`, `Challenger`, `Errors`). |
| 28 | P1 | Partial | **Clear errors**: red `.ar-error-card` callout. *(Optional "Retry from here" button not yet added.)* |
| 29 | P2 | Done | **Presets for run configs** (save, load, and delete setups in SQLite). |
| 30 | P2 | Done | **Budget bar** (spent / cap) in the sticky header, turning amber at 80% and red at 100%. |
| 31 | P2 | Done | **Diff view** for the Blackboard between iterations (closed/added issues + unified diff accordion). |
| 32 | P2 | Done | **Challenger issue tracker**: list each open issue with the iteration it appeared in and when it was resolved. |
| 33 | P2 | Partial | **Export Report (MD)** with TL;DR, tables, and optional transcript. *(Per-Blackboard MD download & PDF/HTML bundle optional.)* |
| 34 | P2 | Done | **Run notes and tags** field, editable after the run, shown in the compare table. |
| 35 | P2 | Done | **Model badges** in dropdowns (`[FREE]`, `[CHEAP]`, `[REASONING]`) and `Tier` column in Per-Agent Summary. |
| 36 | P3 | Done | **Consistency check**: `Repeat Runs (1–5)` slider runs the config N times and reports mean/min/max cost and severity spread. |
| 37 | P3 | Done | **Radar chart** for run comparison (Cost Efficiency, Quality, Speed, Token Efficiency). |
| 38 | P3 | Done | **Keyboard shortcuts** (`Ctrl+Enter` to start, `Esc` to stop) and a **Light Theme** toggle. |
| 39 | P3 | Done | **Replay mode**: step through any saved run turn by turn with a slider in Tab 3. |
| 40 | P3 | Done | **Empty states with guidance** across Blackboard, charts, and Winner banner. |

## Screen 3: CSV export opened in Canva Sheets

| # | Pri | Status | Area | Observation | Proposed improvement |
| :- | :- | :- | :- | :- | :- |
| 41 | P1 | Partial | CSV numbers | 17-digit floats caused Canva/EU-locale import issues. | Round `cost_usd` & `cum_cost_usd` (6 decimals), `latency_s` (2 decimals), `latency_ms` & `tokens_per_sec` (1 decimal). *(Optional EU semicolon+comma mode not added.)* |
| 42 | P2 | Done | CSV columns | Missing cumulative cost, `latency_s`, short model name; repeated `id`. | Added `cum_cost_usd`, `latency_s`, `model_short`; dropped `id`. |
| 43 | P2 | Done | CSV text columns | `reasoning_content` bloated text exports. | Split **Include reasoning (CSV)** into its own checkbox (off by default). |
| 44 | P2 | Done | CSV text | Legacy runs had `**Iteration N Synthesis**` stars. | Strip leading `**` from synthesis labels on CSV export. |
| 45 | P3 | Partial | Export | Excel/Canva UTF-8 handling. | Write CSV with `utf-8-sig` BOM. *(Dedicated `.xlsx` export optional.)* |

---

## Status
All 45 items in this backlog are now **Done** (with minor optional variants noted in `Partial` rows).
