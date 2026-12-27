# Agent Room

**Agent Room** is a locally run multi-agent discussion and LLM benchmarking lab built with Python, Gradio, OpenRouter, Pydantic v2, Plotly, and SQLite. It supports two modes:

- **Team Room**: Multiple LLM agents collaborate across 1–100 iterations (Leader, Workers, and a system-locked Red Team Challenger) using a versioned Blackboard + Sliding Window.
- **Peer Discussion Room**: Role-free equal peers with optional custom personas debate any topic across 2–100 rounds (Blind Opening → shuffled Round-Robin → optional Rolling Chronicle memory → separate Neutral 5-Section Summarizer or Evolution Rollup → optional Attribution Check).

---

## Goals

1. **Study Emergent Multi-Agent Dynamics**: Observe how solutions and viewpoints evolve across model families (e.g., Qwen, Kimi, Gemini, DeepSeek, Mistral), tracking premature agreement, *goal drift*, and Round 1 → Round N position shifts.
2. **Capture Exact Telemetry & Benchmark Runs**: Record atomic metrics from every LLM call (prompt, completion, reasoning, and cached tokens, exact USD cost, latency, and tokens/sec) in SQLite so runs can be compared side by side.

---

## Key Features

- **Team Room (`fixed` & `dynamic` modes)**:
  - **Fixed (Benchmark)**: Reproducible lineup (Leader + Architect + Pragmatist + Challenger) with custom OpenRouter models per role.
  - **Dynamic (Leader Recruits)**: Iteration 0 recruits `1..max_workers` specialists tailored to the problem statement.
  - **Parallel Workers (`asyncio.gather`)**: Runs all workers within each discussion round concurrently (`parallel_workers=True`), cutting Team Room wait time by ~3×.
  - **System-Locked Challenger (Red Team)**: Always present; outputs critique, `severity` (`1–5`), and `verdict` (`REJECT | REVISE | APPROVE`) with design-vs-execution & offline live-fact rules.
- **Peer Discussion Room (Role-Free Mode)**:
  - **Blind Opening (Round 1)**: All peers answer in parallel with zero peer leakage.
  - **Randomized Round-Robin (Rounds 2..N)**: Seeded shuffle per round (logged in `runs.round_orders_json`) with anti-sycophancy prompts and no forced consensus.
  - **Anchored Sliding Window**: Pins Round 1 Blind Openings + the last `2` *completed* rounds by default (`context_window_rounds = 2`, `completed_before_round`) so all speakers in a round see identical prior history, with a `~250`-word target per turn to bound token growth.
  - **Separate Neutral Summarizer**: Produces a third-person 5-section Markdown summary preserving claim scope, disagreements, per-agent shifts, concrete technical constraints, and open questions.
  - **Optional Attribution Check**: Peers verify whether Sections 3 & 4 accurately represent their own stated positions (`✅ Accurate` / `⚠️ Flagged`).
  - **Rolling Chronicle Memory (100-Round Endurance)**: Optional `chronicle_every_n_rounds` (e.g., `10`) compresses visible outputs into a compact 4-section factual chronicle (`chronicles` table, capped at `chronicle_max_tokens=600`) injected as `[CHRONICLE THROUGH R{k}]` between pinned Round 1 and recent rounds. Auto-disables single-shot summary & attribution check when `num_rounds > 20`, checkpoints run stats after every round, and optionally runs a single `chronicle_rollup` call producing `## Evolution Summary (R1–R{N})`.
  - **Blind-Only & Override Support**: Supports 1-round blind-only runs (`num_rounds >= 1`, `enable_summary=False`) and `system_override` for strict schema evaluation.
- **Benchmark Suite (`agent_room_bench_v1`)**:
  - **6 Repo-Free Tests** (`agent_room/benchmarks/suite.json`): `T1` Lunar Base EN, `T2` Impossible Spec Trap (Team), `T3` Strict JSON Mock Tools (1R blind-only), `T4` API Deprecation 15R endurance, `T5` Lunar Base FI (paired EN/FI parity twin), and `T6` single-threaded `asyncio` `AsyncCache` debug (Team).
  - **Batch Runner CLI** (`bench_runner.py`): `--preset homogenous_ab | mixed_seat_swap`, `--tests`, `--repeats`, `--max-budget-usd`, and `--dry-run`, with `reasoning_profile` (`{"effort": "low", "exclude": false}`), optional `provider_pinning`, SHA-256 prompt hashing, and automatic deterministic scoring persisted to `bench_scores`.
  - **Zero-LLM-Cost Deterministic Scorers** (`bench_scoring.py`): `T3` strict JSON/schema/abstention validator, `T4` pinned-fact survival + TF-IDF cosine repetition index, speaking-order correlation, and EN/FI parity.
  - **Offline Re-Scoring CLI** (`bench_rescore.py`): Re-evaluate saved SQLite transcripts via `--mode judge` (anonymized `Agent X/Y/Z` blind judge), `--mode ground_truth` (`T2`/`T6` + false-positive traps), or `--mode summarizer` (multi-summarizer attribution flag comparison).
- **Automated Diagnostic Report Charts (`report_charts.py`)**:
  - Generates dark-slate 2×3 PNG/SVG diagnostic composites (plus conditional Challenger severity row for Team runs), multi-run 2×2 comparisons, and a standalone CLI.
  - Embedded automatically into exported Markdown reports and downloadable from Tab 2's **Generate PNG Report** button.
- **Reliability & Parsing**:
  - Transient retry with exponential backoff + jitter (`RateLimitError`, timeouts, connection errors, `5xx`), empty-completion detection, optional `max_output_tokens`, and `parse_failures` tracking.
  - Clean **Markdown section-header** prompts/parsers for Leader Synthesis and Challenger evaluations (with backward-compatible JSON fallback).
- **Runtime Controls**:
  - **Graceful Stop / Abort** (`threading.Event`), **Budget Cap (USD)**, **Early Stopping** (Team Room only: `APPROVE`, `severity <= 2`, no open issues), **Plateau Early Stop** (auto-stops when severity doesn't drop for `N` consecutive iterations, default `2`), **Reasoning Cap Dropdown** (`Model Default / Low Effort / Medium Effort / Max 2000 Reasoning Tokens`), **Human-in-the-Loop** guidance injection, and **Repeat Runs (1–5)**.
  - **Config Presets**: Save, load, and delete room setups in SQLite.
  - **Live Chat-Only OpenRouter Catalog**: Sync 400+ models (automatically excludes `:batch` and non-text models), filter by `All / Cheap / Reasoning / Free`, search by name/ID, and view `[CHAT]`, `[VISION]`, `[FREE]`, `[CHEAP]`, and `[REASONING]` badges. Dropdowns start empty so no stale model IDs are pre-filled.
  - **Keyboard Shortcuts**: `Ctrl+Enter` to start, `Esc` to stop.
- **Separate Reasoning Storage**: Models returning `reasoning` / `reasoning_content` have it persisted separately and rendered inside a collapsed `<details>` block.
- **Three-Tab Gradio UI with Sticky Run Header**:
  1. **Live Room**: Sticky elapsed/budget header, animated running clock & `Thinking...` / `Processing...` indicators, Room Mode switch (`Team Room` vs. `Peer Discussion`), **Endurance / Chronicle Settings (>20 rounds)** accordion, sanitized Markdown turn feed with role/phase filtering (`All`, `Leader`, `Workers`, `Challenger`, `Peers`, `Summarizer`, `Errors`), collapsible long turns, **Blackboard & Timeline** slider with diff view, and **Peer Summary & Audit** sub-tab.
  2. **Live Telemetry & Analytics**: Active-run banner + **Load Saved Run** selector (auto-synced on run completion), **Generate PNG Report** button, Peer-aware KPI cards + automatic **warning strip** (`>60%` reasoning share, `>50%` single-model cost dominance, `finish_reason='length'` truncations), 4 Plotly charts (mutually exclusive stacked Tokens per Stage/Iteration, Challenger Pulse or Peer Visible Output vs. Reasoning with short model names, role-colored Cost & Latency bars), **Looping & Repetition Analysis** (TF-IDF cosine curve), **Per-Agent Summary**, **Per-Iteration Breakdown** (`Summary`/`Attribution`/`Chr R{k}`/`Rollup` split out), **Challenger Issue Tracker**, and **Saved Discussion Rounds (Markdown Log)** with per-agent chat filter and standalone `.md` download.
  3. **Benchmark & Compare Runs**: `All / Team / Peer` run-mode filter, multi-select saved runs (**Select Latest 2** / **Clear**), weighted **Winner** banner (`Score`, `Cost / Sev ↓`, `Tags`), overlaid severity/cost & multi-metric **Radar** charts, side-by-side Blackboards (Team) or **Neutral Summaries + Attribution Audit** (Peer), **Benchmark Suite Launcher** (Dry Run / Run Batch) & **Offline Blind Judge**, **Model Card Benchmark Leaderboard**, editable **Run Notes & Tags**, turn-by-turn **Replay** slider, safe **Delete Selected Run** (with confirm checkbox), and **3-step Export** (`Markdown Report`, `Full Discussion Chat Log (MD)`, 9-decimal formula-safe `CSV` with optional EU/Finnish `; + ,` locale, and `JSONL`).

---

## Tech Stack

- **Language**: Python 3.11+ (tested on Python 3.14)
- **UI**: Gradio 6 (`gr.Blocks` with async generator streaming, dark technical lab theme)
- **LLM API**: OpenRouter (`https://openrouter.ai/api/v1`) via `openai.AsyncOpenAI` + `httpx`
- **Validation**: Pydantic v2
- **Storage & Exports**: SQLite (`agent_room/runs.db`) + Markdown (`.md`), CSV (`.csv`), & JSONL (`.jsonl`) exports (`agent_room/exports/`)
- **Markdown & Charts**: `markdown-it-py` (XSS-safe HTML rendering), Plotly, Matplotlib (static PNG/SVG report composites), Pandas
- **Testing & CI**: pytest, pytest-asyncio, GitHub Actions (`.github/workflows/ci.yml`)

---

## Project Structure

```text
.
├── .github/workflows/
│   └── ci.yml                # GitHub Actions: syntax check + full pytest suite
├── agent_room/
│   ├── .env.example          # Environment variable template (OPENROUTER_API_KEY)
│   ├── pytest.ini            # Pytest async fixture loop scope configuration
│   ├── requirements.txt      # Python dependencies (including httpx & markdown-it-py)
│   ├── config.py             # OpenRouter settings, limits, paths, color tokens
│   ├── schemas.py            # Pydantic v2 models (Team & Peer configs, Blackboard, TurnRecord, ...)
│   ├── telemetry.py          # SQLite persistence, presets, peer summaries, notes/tags, exports
│   ├── report.py             # Deterministic Team & Peer Markdown report builder with TL;DR & wall-clock
│   ├── report_charts.py      # Automated Matplotlib 2×3 PNG/SVG diagnostic & 2×2 comparison charts + CLI
│   ├── benchmarks/
│   │   └── suite.json        # agent_room_bench_v1 (T1–T6, matrix presets, blind judge rubric)
│   ├── bench_scoring.py      # Deterministic scorers (T3 JSON, T4 drift/TF-IDF, order bias, EN/FI parity)
│   ├── bench_runner.py       # Batch benchmark suite runner CLI (--dry-run, presets, auto-scoring)
│   ├── bench_rescore.py      # Offline re-scoring CLI (blind judge, ground truth, summarizer cmp)
│   ├── model_catalog.py      # Live OpenRouter /models sync, chat filter, search, & badges
│   ├── prompts.py            # Team Room system prompts & Markdown-header builders
│   ├── peer_prompts.py       # Peer Room prompts (Blind Opening, Round-Robin, Summarizer, Attribution)
│   ├── llm_client.py         # OpenRouter AsyncOpenAI client, retry/backoff & empty-response guard
│   ├── parsers.py            # Markdown-header & JSON parsers with safe fallbacks
│   ├── engine.py             # Async Team Room orchestration loop & RunControl (threading.Event)
│   ├── peer_engine.py        # Async Peer Discussion Room engine
│   ├── app.py                # Gradio UI wiring, session RunControl registry & entrypoint
│   ├── ui/
│   │   ├── __init__.py       # Barrel exports for UI helpers
│   │   ├── styles.py         # Dark Lab CSS & shared Plotly layout tokens
│   │   ├── renderers.py      # Sanitized Markdown feed, phase badges, Blackboard, Peer summary, KPIs
│   │   ├── charts.py         # Plotly telemetry charts, summary tables & stage breakdown
│   │   ├── compare_charts.py # Comparison outputs, winner scoring, radar plot & benchmark leaderboard
│   │   ├── handlers.py       # Modular Gradio callback handlers (catalog, exports, replay, presets)
│   │   └── tabs.py           # Modular Gradio tab builders (Live Room, Telemetry, Compare)
│   └── tests/
│       ├── test_smoke.py          # SQLite, exports, Team Room, catalog, UI & security tests
│       ├── test_p1_reliability.py # Retries, empty responses, max_tokens, Markdown/JSON parsers
│       ├── test_p2_logic.py       # RunControl, budget cap, early stop, context truncation, catalog filter
│       ├── test_peer_room.py      # Blind opening, shuffled rounds, window invariance, Peer MD, migrations
│       ├── test_report_charts.py  # prepare_telemetry_df, 2×3 PNG/SVG, and 2×2 comparison chart tests
│       └── test_benchmarks.py     # suite.json, T3/T4 scorers, 1R blind-only, anonymizer & leaderboard
└── .agents/
    └── blueprint/            # PRD, architecture, style guide, security audit, and project status
```

---

## Quick Start

### 1. Create a virtual environment and install dependencies

```powershell
python -m venv .venv
.venv\Scripts\pip install -r agent_room\requirements.txt
```

### 2. Configure your OpenRouter API key

Copy `agent_room/.env.example` to `agent_room/.env` and set your key:

```env
OPENROUTER_API_KEY=your_openrouter_api_key_here
```

### 3. Launch Agent Room

```powershell
.venv\Scripts\python.exe agent_room\app.py
```

Open `http://127.0.0.1:7860` in your browser, click **Sync OpenRouter Models**, select your models (or paste any OpenRouter model ID), and click **Start**.

---

## Benchmark & Report Chart CLIs

```powershell
# Preview benchmark suite plan with zero API calls
.\.venv\Scripts\python.exe agent_room\bench_runner.py --dry-run --preset homogenous_ab --tests T3,T1,T5 --repeats 1

# Run recommended first batch (T3, T1, T5)
.\.venv\Scripts\python.exe agent_room\bench_runner.py --preset homogenous_ab --tests T3,T1,T5 --repeats 1

# Offline blind judge on a saved run
.\.venv\Scripts\python.exe agent_room\bench_rescore.py --run-id <RUN_ID> --mode judge

# Re-plot any saved CSV export as a 2×3 diagnostic PNG/SVG
.\.venv\Scripts\python.exe agent_room\report_charts.py agent_room\exports\run_<RUN_ID>.csv --format png
```

---

## Running Tests

Run the full suite (39 unit and integration tests covering Team Room, parallel workers, Peer Discussion Room, Rolling Chronicle endurance, free-length mode, per-model provider pinning, saved discussion log, compare cards, warnings, repetition curve, run filtering/deletion, reliability retries, parsers, exports, SQLite migrations, catalog filtering, report charts, benchmark suite/scorers/rescorer, and UI construction):

```powershell
.venv\Scripts\python.exe -m compileall -q agent_room
.venv\Scripts\python.exe -m pytest -c agent_room\pytest.ini agent_room\tests -v
```

---

## Cost Note

Live runs call real OpenRouter APIs. Always keep a **Budget Cap (USD)** set (e.g., `$0.25–$0.50`) when testing new models or multi-round debates.

---

## Documentation

- [PRD](.agents/blueprint/PRD.md)
- [Architecture](.agents/blueprint/ARCHITECTURE.md)
- [Style Guide](.agents/blueprint/STYLE_GUIDE.md)
- [Project Status](.agents/blueprint/PROJECT_STATUS.md)
- [UI Improvements Backlog](.agents/blueprint/UI_IMPROVEMENTS.md)
- [Security Audit](.agents/blueprint/SECURITY_AUDIT.md)
