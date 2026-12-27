# Developer Diary (DEV_LOG.md)

Chronological record of architectural decisions, completed sprints, and development milestones.

---

### 2026-09-03 — Studio-Grade Solo Dev Kit Upgrade (Sprints 1–3)
- **Architectural Enhancements**:
  - Added automated unit and integration testing skill (`app-test-unit` / `/test-unit`) with Vitest/Jest configuration, Zod test examples, and code coverage threshold rules.
  - Added CI/CD pipeline automation skill (`app-ci` / `/ci`) generating GitHub Actions validation (`.github/workflows/ci.yml`) and Dependabot config.
  - Added transactional email system skill (`app-email` / `/email`) with React Email templates, central client, and SPF/DKIM verification.
  - Added web performance & Core Web Vitals optimization skill (`app-perf` / `/perf`) with bundle analysis, Lighthouse audits, dynamic imports, and HTTP caching.
  - Implemented dual-theme design tokens (Light Mode + Dark Mode) in `STYLE_GUIDE.md` with theme verification rule.
  - Added production observability (Sentry error reporting, `/api/health` probe, structured JSON logging) to `app-deploy`.
  - Expanded `app-init` Grill-Me interview to 6 strategic questions covering deployment and integrations.
  - Established Testing Standards (Section 9) and Git & Version Control (Section 10) in `fullstack-dev.md`.
  - Added studio documentation suite skill (`app-docs` / `/docs`, `/docs --all`) with Standard Readme, Keep a Changelog, Production Operations Runbook, REST API docs, and Architectural Decision Record (ADR) standards.
  - Embedded structured `Error Handling & Fallbacks` protocols across all skills in the active toolkit.

---

### 2026-09-05 — Blueprint & Standards Synchronization
- Corrected outdated 4-question Grill-Me reference in `README.md` to 6 questions.
- Updated active skill count in `PROJECT_STATUS.md` from 16 to 17 (10 lifecycle + 7 domain skills).
- Standardized API response format in `ARCHITECTURE.md` and `fullstack-dev.md` to use the `{ success, data, error }` envelope defined in `app-api` and `app-docs`.
- Synchronized `PRD.md` and `PRD_TEMPLATE.md` with the 6-question Grill-Me interview, adding explicit `Deployment Target` and `External Integrations` slots.

---

### 2026-12-05 — Audit Remediation: Skill Inventory Reconciliation
- **Fixes**:
  - Reconciled `PROJECT_STATUS.md` active skill inventory to exactly 18 skills (11 lifecycle + 7 domain), merging `/resume` and `/save` into a single `app-memory` row and downgrading `/security`, `/review`, `/debug` to ⬜ Planned.
  - Restored historically accurate `DEV_LOG.md` 2026-09-05 entry (from 16 to 17 skills, not 18).
  - Completed `.agents/skills/` tree in `EXECUTIVE_REPORT.md` §2.1 to list all 18 skill directories.
  - Restructured `EXECUTIVE_REPORT.md` §2.5 matrix from 19 command rows to 18 skill rows for consistency with `PROJECT_STATUS.md`.
  - Tightened small-changes exemption in `agent-behavior.md` with an explicit never-exempt list (auth, API contracts, Zod schemas, security config, DB migrations, payment logic, env changes).

---

### 2026-12-21 — Agent Room Codebase Optimization (`/optimize`)
- **Monoliths Decomposed**:
  - `agent_room/app.py`: `1,145 → 505` lines (extracted `agent_room/ui/{styles.py, renderers.py, charts.py, __init__.py}`).
  - `agent_room/engine.py`: `1,018 → 796` lines (extracted `agent_room/llm_client.py` at `139` lines and `agent_room/parsers.py` at `154` lines).
- **Spaghetti & DRY Cleanup**:
  - Replaced repeated error-turn persistence + `RoomEvent` blocks in `engine.py` with `_make_error_event()`.
  - Replaced duplicated Human-in-the-Loop queue draining loops with `_drain_human_turns()`.
  - Extracted `_setup_team()` and `_format_roster()` out of `run_room()`.
  - Unified `handle_export_csv` / `handle_export_jsonl` in `app.py` into `handle_export()`.
  - Added `agent_room/pytest.ini` to eliminate the `pytest-asyncio` deprecation warning.
- **Verification**:
  - `py_compile`: passed across all 12 Python modules.
  - `pytest -c agent_room\pytest.ini agent_room\tests\test_smoke.py -v`: **5 passed**.
  - Live server probe (`http://127.0.0.1:7860`): **HTTP 200 OK** in 1.5s.

---

### 2026-12-21 — Security Hardening, Live OpenRouter Catalog & Session Checkpoint
- **Security Fixes (`/security`)**:
  - Resolved `LOW-01` (`_safe_export_path`) and `LOW-02` (`_sanitize_csv_cell`) in `agent_room/telemetry.py` with tests in `agent_room/tests/test_smoke.py`.
- **Live OpenRouter Model Catalog**:
  - Added `agent_room/model_catalog.py` using `httpx` to fetch `GET https://openrouter.ai/api/v1/models`, parse `$/1M` pricing, context window, free status, and reasoning support, and pin `DEFAULT_MODELS` at the top.
  - Wired **Sync OpenRouter Models** and `All / Cheap (≤$0.50/M) / Reasoning / Free` filters into `agent_room/app.py`, preserving currently selected model IDs across filter switches.
  - Verified live fetch returned **449 models** (25 Free, 230 Cheap, 355 Reasoning).
- **Git & Release**:
  - Updated `README.md` to match the modular layout and pytest config.
  - Pushed commits `8860a11` (initial scaffold), `1e01a62` (modular refactor & security hardening), and `bd36405` (live OpenRouter model catalog) to `origin/main`.


---

### 2026-12-21 — UI Overhaul (P1–P3), Markdown Report & EU CSV Export
- **Live Room & Markdown**:
  - Added sanitized `markdown-it-py` HTML rendering in `agent_room/ui/renderers.py` (`_normalize_markdown()` strips stray `**` on headings) and `show_progress="hidden"` with animated running clock SVG + `Thinking...` / `Processing...` cards and live client-side elapsed timer.
  - Added sticky run header with budget progress bar, turn role filter, Jump to latest, collapsible long turns, red error cards, Blackboard diff view, Config Presets (`presets` table), Repeat Runs (1–5), `Ctrl+Enter`/`Esc` shortcuts, and Light Theme toggle.
- **Analytics, Compare & Exports**:
  - Added Per-Agent Summary, Per-Iteration Breakdown, Challenger Issue Tracker, weighted `Score` + `🏆 Winner` banner, `Cost / Sev ↓`, multi-metric Radar chart, editable Run Notes & Tags, and turn-by-turn Replay slider.
  - Created `agent_room/report.py` for deterministic **Export Report (MD)** with TL;DR; rounded CSV exports (`utf-8-sig`, separate `Include reasoning`, and **EU/Finnish CSV `; + ,`** locale option).
- **Verification**:
  - `pytest -c agent_room\pytest.ini agent_room\tests\test_smoke.py -v`: **13 passed** (0 warnings).
  - Pushed commits `a421123` and `eef826c` to `origin/main`.

- **Export UX & Specs Cleanup (`1c5e294`, `d670027`)**:
  - Simplified Tab 3 **Export Run Data** into a 3-step flow (full-width run dropdown, `MD / CSV / JSONL` format radio, single **Export** button, collapsed **Export Options** accordion) and fixed `report.py` TL;DR severity edge case + transcript heading demotion.
  - Translated, cleaned up, and standardized `docs/specs.md` into English aligned with the current `agent_room/` architecture.

---

### 2026-12-21 — Second-Pass Refactor & DRY Cleanup (`/optimize`)
- **Files Refactored**:
  - `agent_room/app.py`: `1,250 → 992` lines (extracted `agent_room/ui/handlers.py` at `330` lines for catalog sync/filter, timeline/diff, turn filter, exports, compare, replay, presets, and run notes/tags).
  - `agent_room/engine.py`: Extracted `_execute_agent_call()` and `_finalize_turn_event()` to remove repeated OpenRouter call/error/persist/`RoomEvent` boilerplate across Leader Focus, Workers, Challenger, and Leader Synthesis phases inside `run_room()`.
  - `agent_room/ui/charts.py`: Extracted `_build_agent_bar_chart()` to eliminate duplicated horizontal bar chart construction between `build_agent_cost_chart()` and `build_agent_latency_chart()`.
- **Verification**:
  - `pytest -c agent_room\pytest.ini agent_room\tests\test_smoke.py -v`: **13 passed** in `7.85s` (0 warnings).
  - Updated `.agents/blueprint/ARCHITECTURE.md` to include `ui/handlers.py`.
- **Tab Layout & Comparison Decomposition**:
  - `agent_room/app.py`: `992 → 744` lines (total `1,250 → 744` lines, **−40%**); extracted `agent_room/ui/tabs.py` (`430` lines) with `build_live_room_tab()`, `build_telemetry_tab()`, and `build_compare_tab()`, and pruned unused imports.
  - `agent_room/ui/charts.py`: Decomposed `build_comparison_outputs()` into `_summarize_run_for_compare()`, `_score_comparison_rows()`, and `_style_comparison_figure()`.
  - Re-verified `pytest -c agent_room\pytest.ini agent_room\tests\test_smoke.py -v`: **13 passed** in `8.10s` (0 warnings).
  - Updated `.agents/blueprint/ARCHITECTURE.md` to include `ui/tabs.py`.

---

### 2026-12-21 — Audit Fixes, P1 Reliability & P2 Logic (`4977145`, `ae03c38`, `771c77a`)
- **Audit & CI (`4977145`)**:
  - Pinned `httpx>=0.27.0` in `agent_room/requirements.txt`, synced `ARCHITECTURE.md`, narrowed `except Exception:` in `parsers.py`, and created `.github/workflows/ci.yml`.
- **P1 Reliability & Benchmark Validity (`ae03c38`)**:
  - Added retry with exponential backoff + jitter, empty-completion error detection, optional `max_output_tokens`, `parse_ok` flags, and persisted `parse_failures` (SQLite migration + MD report warning + Blackboard preservation).
  - Added `agent_room/tests/test_p1_reliability.py` (5 tests).
- **P2 Logic, Metrics & Cleanups (`771c77a`)**:
  - Added configurable `early_stop_max_severity=2` (requiring empty `open_issues`), capped `estimated_final_cost_usd` at `max_budget_usd` (`Est. max` KPI label), added `MAX_CONTEXT_CHARS_PER_TURN = 6000` truncation and `MAX_BLACKBOARD_ITEMS = 12` prompt cap, replaced magic `999` with `_ERROR_TURN_INDEX`, and backed `RunControl.stop_requested` with `threading.Event`.
  - Added `agent_room/tests/test_p2_logic.py` (4 tests). Total suite: **22 passed** (0 warnings).
- **UI Selector Polish & Future Roadmap**:
  - Cleared pre-filled stale model IDs from Tab 1 dropdowns (`ui/tabs.py`), added required-model validation in `handle_start()`, and fixed leftover `DEFAULT_*_MODEL` `NameError` references in `app.py`.
  - Added **Role-Free Discussion Room (Peer Personas Mode)** to `docs/specs.md` §10, `PROJECT_STATUS.md`, and `SESSION_STATE.md`.

---

### 2026-12-21 — Catalog Filtering, Markdown Headers & Peer Discussion Room
- **Catalog & Parsing (`e1703c3`, `de0eac8`, `e43a479`)**:
  - Excluded `:batch` and non-text models in `model_catalog.py`, added **Search Models** textbox and `[CHAT]`/`[VISION]` badges.
  - Switched Leader Synthesis and Challenger prompts/parsers to Markdown section headers (`## Summary` / `## Verdict` etc.) with backward-compatible JSON fallback.
- **Peer Discussion Room (Phases 1–5)**:
  - Added `PeerAgentConfig`, `PeerRunConfig`, `AttributionResult`, `phase`, `round_order_index` in `schemas.py` and additive SQLite migrations + `peer_summaries` table in `telemetry.py` (CSV/JSONL include `phase`, `round_order_index`).
  - Added `agent_room/peer_prompts.py` and `agent_room/peer_engine.py` (parallel Blind Opening, seeded shuffled Round-Robin, separate Neutral 5-Section Summarizer, optional Attribution Check).
  - Wired **Room Mode** toggle, Peer persona panel, phase badges, 8-dropdown catalog sync, and **Peer Summary & Audit** sub-tab in `app.py` and `ui/{tabs,handlers,renderers}.py`.
  - Added `agent_room/tests/test_peer_room.py`. Total suite: **24 passed** in `9.41s` (0 warnings).
- **Peer Telemetry, Anchored Sliding Window & UI Cleanup (`d88f425`, `cadcb09`)**:
  - Updated `_LLM_ROLES` in `ui/charts.py` and `report.py` to include `peer` and `summarizer`; added `Peers`/`Summarizer` to the turn filter.
  - Added `context_window_rounds = 2` (Round 1 + last 2 rounds) and `target_words_per_turn = 250` for bounded multi-round Peer discussions.
  - Removed the Light Theme toggle and hid Team-only options (`Iterations`, `Repeat Runs`, `Early Stopping`) in Peer mode. Total suite: **25 passed** in `8.74s` (0 warnings).
- **README Sync & Pro Peer Analytics (`b404b65`, `cdfbbbb`)**:
  - Updated `README.md` with Peer Discussion Room, reliability features, catalog search/badges, updated structure, and 25-test suite command.
  - Added **Load Saved Run** selector to Tab 2 (`Live Telemetry & Analytics`) and `build_peer_verbosity_chart()` / `build_pulse_or_peer_chart()` in `ui/charts.py`. Total suite: **25 passed** in `11.74s` (0 warnings).


---

### 2026-12-22 — Peer Telemetry Bugfixes (P1–P4) & Automated Report Charts (`report_charts.py`)
- **P1 + P4 Core Fixes**:
  - Fixed mid-round sliding context window drop in `agent_room/peer_prompts.py` via `completed_before_round`.
  - Tightened Neutral Summarizer prompt for scope fidelity, full roster coverage, and concrete technical details.
  - Fixed double-counting in `ui/charts.py` `build_tokens_chart()` with mutually exclusive token segments (`uncached_input`, `cached_tokens`, `visible_output`, `reasoning_tokens`).
  - Added dedicated `_build_peer_markdown_report()` in `report.py` and attached `peer_summary` in `telemetry.py:get_run_details()`.
- **P2 Telemetry & UI Polish**:
  - Separated `Summary`/`Attribution` stages out of final Peer round; preserved integer `Iter` labels for Team runs.
  - Added `_compute_wall_clock_ms()`, `RunSummary.room_mode`, and `RunSummary.wall_clock_ms`; replaced Peer 4th KPI card with reasoning share %, cache hit %, and wall-clock time.
  - Added `telemetry_active_banner` above Tab 2 KPI cards and auto-synced `telemetry_run_selector` on run completion via `.then()`.
  - Split `build_peer_verbosity_chart()` into solid visible output vs. dotted reasoning with short model names.
- **P3 CSV Precision & Diagnostics**:
  - Captured `provider` and `finish_reason` on `LLMCallResult` / `TurnRecord` with safe `ALTER TABLE` SQLite migrations in `telemetry.py`.
  - Upgraded CSV costs to 9 decimals, added `uncached_prompt_tokens`, `visible_output_tokens`, `total_tokens`, `random_seed`, `wall_clock_s`, and omitted empty Challenger columns on Peer runs.
- **Automated Report Charts (`report_charts.py`)**:
  - Added `matplotlib>=3.8.0` to `agent_room/requirements.txt` and installed `matplotlib-3.11.2`.
  - Implemented `prepare_telemetry_df()`, `generate_run_charts()` (2×3 PNG/SVG + conditional Challenger row), `generate_comparison_chart()`, and CLI `main()`.
  - Wired PNG generation into `export_run_markdown()` and Tab 2 **Generate PNG Report** button.
  - Fixed Matplotlib 3.11 `boxplot(..., orientation="horizontal")` deprecation warning.
- **Verification**:
  - Expanded `agent_room/tests/test_peer_room.py` and created `agent_room/tests/test_report_charts.py`; updated `test_smoke.py` EU CSV 9-decimal expectation.
  - `compileall` clean; `pytest -c agent_room\pytest.ini agent_room\tests -v`: **29 passed in 15.51s** (0 warnings).
  - Added `docs/` to `.gitignore`.


---

### 2026-12-22 — Benchmark Suite (`agent_room_bench_v1`), Scorers, Blind Judge & Leaderboard
- **Suite & Engine Hooks**:
  - Created `agent_room/benchmarks/suite.json` (`T1`–`T6`, `homogenous_ab` & `mixed_seat_swap`, `blind_judge_rubric`).
  - Extended `llm_client.py` with optional `reasoning_profile` & `provider_pinning` in `extra_body`.
  - Extended `schemas.py`, `peer_prompts.py`, `peer_engine.py`, and `engine.py` for 1-round blind-only runs, `enable_summary=False`, `system_override`, and `bench_meta`.
- **Scoring, Runner & Offline Re-Scoring**:
  - Added additive `bench_scores` table + CRUD helpers to `telemetry.py`.
  - Created `agent_room/bench_scoring.py` (prompt hash, `T3` strict JSON/abstention validator, `T4` pinned-fact survival + TF-IDF cosine repetition, speaking-order correlation, EN/FI parity).
  - Created `agent_room/bench_runner.py` CLI (auto-scoring + `--dry-run`) and `agent_room/bench_rescore.py` CLI (`judge`, `ground_truth`, `summarizer`).
- **UI & Verification**:
  - Added **Model Card Benchmark Leaderboard** accordion to Tab 3 (`ui/{charts,tabs,handlers}.py`, `app.py`).
  - Added `agent_room/tests/test_benchmarks.py` (5 tests).
  - Verified `compileall` clean, `pytest`: **34 passed in 14.89s** (0 warnings), and `bench_runner.py --dry-run --preset homogenous_ab --tests T3,T1,T5 --repeats 1` exit 0.


---

### 2026-12-22 — Security Audit, Code Review & Optimization Pass
- **Security (`/security`)**:
  - Fixed `LOW-04` (`html.escape` on not-found `run_id` banner in `ui/handlers.py`) and `LOW-05` (`fmt in {"png", "svg"}` allowlist in `telemetry.py:export_run_report_png`). Updated `SECURITY_AUDIT.md`.
- **Code Review (`/review`)**:
  - Created `.agents/blueprint/CODE_REVIEW.md` with graded scorecard and prioritized findings.
- **Optimization (`/optimize`)**:
  - Extracted `agent_room/ui/compare_charts.py` from `agent_room/ui/charts.py` (`986 → 575` lines) with backward-compatible re-exports.
  - Added single-query `TelemetryStore.get_model_telemetry_turns()` eliminating N+1 SQLite reads in `build_benchmark_leaderboard_table()`.
  - Replaced silent `except Exception:` blocks in `telemetry.py` and `ui/handlers.py` with `logging.warning(...)`.
  - Removed 87 lines of dead legacy 4-dropdown catalog handlers in `ui/handlers.py`.
  - Added mocked tests for `rescore_blind_judge()`, `rescore_ground_truth()`, and `rescore_summarizer_compare()` in `test_benchmarks.py`.
  - Verified `compileall` clean and `pytest`: **35 passed in 13.70s** (0 warnings).


---

### 2026-12-22 — Performance Audit (`/perf`), SQLite Indexes & README Sync (`b4cff85`)
- **Performance Benchmark** (12 runs / 157 turns / 13 models): `matplotlib` lazy-loaded (`False` at startup), `list_runs()` `8.1 ms`, `build_benchmark_leaderboard_table()` `9.3 ms`, `build_app()` `612 ms`, `import app` `4,201 ms`.
- **SQLite Indexes (`b4cff85`)**: Added `idx_runs_created_at ON runs(created_at DESC)` and `idx_turns_role_model ON turns(role, model_id)` to `agent_room/telemetry.py` and verified via `EXPLAIN QUERY PLAN` (covering index + zero temp B-tree sort).
- **Docs**: Updated `CODE_REVIEW.md` Performance grade (**B+ → A-**) and synced `README.md` with `ui/compare_charts.py` and **35** tests.


---

### 2026-12-22 — `report_charts.py` Layout Polish (`10b92ca`) & 100-Round Peer Chronicle Mode
- **Chart Fixes (`10b92ca`)**: Disabled `parse_math`, read `wall_clock_s`, increased `wspace=0.45`/`left=0.12`, wrapped Panel 5 labels with `1.24×` xlim padding, `MaxNLocator(nbins=5)`, excluded `attribution_check` from Panel 5 bars, integer ticks on Panels 2 & 7, dark-bbox Panel 3 drop labels, Team `I{iter}t{turn}` prefix, left-edge Panel 6 outlier clamp.
- **Rolling Chronicle Endurance Mode**:
  - Extended `schemas.py` (`num_rounds <= 200`, `chronicle` / `chronicle_rollup` phases, chronicle config fields).
  - Added `build_chronicle_update_messages()`, `build_chronicle_rollup_messages()`, and `[CHRONICLE THROUGH R{k}]` injection in `peer_prompts.py`.
  - Added `chronicles` table + helpers in `telemetry.py`; per-round checkpointing + >20R auto-disable of single-shot summary/attribution in `peer_engine.py`.
  - Separated `Chr R{k}` / `Rollup` bars in `report.py`, `ui/charts.py`, and `report_charts.py`; stacked Panel 4 by agent above 40 calls; raised `peer_rounds` UI slider to `100`.
  - Added `test_peer_rolling_chronicle_and_final_rollup()` in `test_peer_room.py` (**36 passed in 15.77s**, 0 warnings).
  - Synced `README.md`.


---

### 2026-12-24 — Saved Discussion Log & Next Features (Phases 1–3)
- **Discussion Log Exports (`22d5834`, `129213f`, `009062c`)**: Added Tab 2 per-agent Markdown viewer + download, removed `<details>` wrappers from `report.py` appendices, and added `Full Discussion Chat Log (MD)` to Tab 3 export radio.
- **Next Features (Phases 1–3)**:
  - **Phase 1**: Peer side-by-side summary cards (`render_compare_peer_summary_html`), Tab 1 **Endurance / Chronicle Settings (>20 rounds)** accordion, and `detect_run_warnings()` strip/TL;DR bullets.
  - **Phase 2**: Extracted `compute_turn_repetition_series()` + Tab 2 **Looping & Repetition Analysis** chart, `All / Team / Peer` run-mode filter across all selectors, and transactional `TelemetryStore.delete_run()` with confirmation checkbox.
  - **Phase 3**: Tab 3 **Benchmark Suite Launcher (`agent_room_bench_v1`)** (Dry Run / Run Batch) and **Offline Blind Judge** with automatic leaderboard refresh.
  - **Verification**: Added unit tests in `test_benchmarks.py`; `compileall` clean; `pytest`: **38 passed in 15.13s** (0 warnings). Synced `README.md`.


---

### 2026-12-27 — Clean A/B Upgrades, T5 Fix, Challenger Calibration & Live Dynamic Team Runs
- **A/B Upgrades (`4e8cb6a`)**: Added `target_words_per_turn=None` qualitative mode and `provider_pinning_by_model` across `schemas.py`, `peer_prompts.py`, `peer_engine.py`, `engine.py`, and `bench_runner.py` (**39/39** tests passing).
- **`T1`–`T5` Fixes (`33792b5`)**: Passed `language` (`en`/`fi`) into Peer round-robin prompts to fix `T5` English contradiction; persisted `T1_vs_T5_parity` to `bench_scores`.
- **Challenger & Chart Fixes (`5a490a1`)**: After analyzing `5bb4b68c21e9` (`$0.4099`, 61m, stuck at `4/5` demanding signed DPAs/tests) vs. `e5cb2ef242dd` (`$0.0620`) & `ca824617475e` (`$0.0837`), added design-vs-execution rule to `CHALLENGER_SYSTEM_PROMPT` and staggered/capped Panel 6 outlier labels in `report_charts.py`.
- **Live Verification (`cfc50df52a4d` — `weekend road trip`)**: Dynamic Team with Gemini Flash Lite Leader + Challenger ran in `9m 53s` for `$0.0333` (12.3× cheaper, 6.2× faster, severity `3 → 3 → 3`, Blackboard `8 → 5 → 7`, `0` parse failures/truncations). Identified Workers' hidden reasoning (`93%` on `mistral-5-nano`, `83%` on `deepseek-v4-flash-latest`) as the remaining latency driver.


---

### 2026-12-27 (Late) — Parallel Workers, Plateau Early Stop, Reasoning Cap UI & Offline Challenger Rule
- **Parallel Team Workers (`engine.py`, `schemas.py`)**: Replaced sequential worker loop with `asyncio.gather()` when `parallel_workers=True` (~3× faster Team Room).
- **Plateau Early Stop (`engine.py`, `schemas.py`, `ui/tabs.py`, `app.py`)**: Added `plateau_early_stop_rounds` (default `2` in Tab 1) to halt gracefully when severity fails to drop for consecutive iterations.
- **Reasoning Cap Dropdown (`ui/tabs.py`, `app.py`)**: Exposed `Model Default / Low Effort / Medium Effort / Max 2000 Reasoning Tokens` directly in Tab 1 for both Team and Peer modes.
- **Challenger Offline Live-Fact Rule (`prompts.py`)**: Instructed Challenger not to stall in `REVISE` over un-browsable live prices/schedules when flagged as pre-flight checks.
- **Verification**: Updated `test_active_process_indicators_and_engine_status_events` in `test_smoke.py`; `compileall` clean; **39/39** pytest tests passing (0 warnings). Synced `README.md`.


---

### 2026-12-28 — Fail Fast on Empty `finish_reason='length'` Responses
- **Live Run Finding (`98d736f800c5`)**: `deepseek/deepseek-v4-flash-vision-exp` (DeepInfra) hit a `131,072`-token (`100%` reasoning, `0` visible, `$0.08484`, `1,073.8s`) loop and was auto-retried once, doubling cost/wait.
- **Fix**: Updated `agent_room/llm_client.py` so empty completions with `finish_reason == "length"` fail fast (`0` retries), while transient empty `"stop"` responses still retry once.
- **Verification**: Updated `agent_room/tests/test_p1_reliability.py` (**5 passed in 3.06s**, 0 warnings) + `compileall` clean.

---

### 2026-12-28 — Panel 4 Gantt Label Fix & Run `98d736f800c5` Audit (`f398276`, `27db82c`)
- **Audit of `98d736f800c5` (`Qwen3.8 vs Kimi - Benchmark 1`)**: Confirmed `parallel_workers` worked (all 3 `I1` workers persisted within `0.19s`) and the ~1,200s Gantt gap was the pre-`f398276` empty-`length` retry loop.
- **Chart Fix (`27db82c`)**: Updated `agent_room/report_charts.py` Panel 4 to right-align slowest-call labels inside the bar with a dark translucent pill badge when near the right edge, preventing bleed into Panel 5 y-labels.
- **Verification**: `test_report_charts.py` (**1 passed in 3.62s**), re-plotted `run_98d736f800c5.report.png` and visually verified zero overlap; pushed `f398276` and `27db82c` to `origin/main`.
