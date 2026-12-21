# Agent Room

**Agent Room** is a locally run multi-agent discussion and LLM benchmarking lab built with Python, Gradio, OpenRouter, Pydantic v2, Plotly, and SQLite. It supports two modes:

- **Team Room**: Multiple LLM agents collaborate across 1–100 iterations (Leader, Workers, and a system-locked Red Team Challenger) using a versioned Blackboard + Sliding Window.
- **Peer Discussion Room**: Role-free equal peers with optional custom personas debate any topic across 2–20 rounds (Blind Opening → shuffled Round-Robin → separate Neutral 5-Section Summarizer → optional Attribution Check).

---

## Goals

1. **Study Emergent Multi-Agent Dynamics**: Observe how solutions and viewpoints evolve across model families (e.g., Qwen, Kimi, Gemini, DeepSeek, Mistral), tracking premature agreement, *goal drift*, and Round 1 → Round N position shifts.
2. **Capture Exact Telemetry & Benchmark Runs**: Record atomic metrics from every LLM call (prompt, completion, reasoning, and cached tokens, exact USD cost, latency, and tokens/sec) in SQLite so runs can be compared side by side.

---

## Key Features

- **Team Room (`fixed` & `dynamic` modes)**:
  - **Fixed (Benchmark)**: Reproducible lineup (Leader + Architect + Pragmatist + Challenger) with custom OpenRouter models per role.
  - **Dynamic (Leader Recruits)**: Iteration 0 recruits `1..max_workers` specialists tailored to the problem statement.
  - **System-Locked Challenger (Red Team)**: Always present; outputs critique, `severity` (`1–5`), and `verdict` (`REJECT | REVISE | APPROVE`).
- **Peer Discussion Room (Role-Free Mode)**:
  - **Blind Opening (Round 1)**: All peers answer in parallel with zero peer leakage.
  - **Randomized Round-Robin (Rounds 2..N)**: Seeded shuffle per round (logged in `runs.round_orders_json`) with anti-sycophancy prompts and no forced consensus.
  - **Anchored Sliding Window**: Pins Round 1 Blind Openings + the last `2` rounds by default (`context_window_rounds = 2`) with a `~250`-word target per turn to bound token growth.
  - **Separate Neutral Summarizer**: Produces a third-person 5-section Markdown summary preserving agreements, disagreements, per-agent shifts, and open questions.
  - **Optional Attribution Check**: Peers verify whether Sections 3 & 4 accurately represent their own stated positions (`✅ Accurate` / `⚠️ Flagged`).
- **Reliability & Parsing**:
  - Transient retry with exponential backoff + jitter (`RateLimitError`, timeouts, connection errors, `5xx`), empty-completion detection, optional `max_output_tokens`, and `parse_failures` tracking.
  - Clean **Markdown section-header** prompts/parsers for Leader Synthesis and Challenger evaluations (with backward-compatible JSON fallback).
- **Runtime Controls**:
  - **Graceful Stop / Abort** (`threading.Event`), **Budget Cap (USD)**, **Early Stopping** (Team Room only: `APPROVE`, `severity <= 2`, no open issues), **Human-in-the-Loop** guidance injection, and **Repeat Runs (1–5)**.
  - **Config Presets**: Save, load, and delete room setups in SQLite.
  - **Live Chat-Only OpenRouter Catalog**: Sync 400+ models (automatically excludes `:batch` and non-text models), filter by `All / Cheap / Reasoning / Free`, search by name/ID, and view `[CHAT]`, `[VISION]`, `[FREE]`, `[CHEAP]`, and `[REASONING]` badges. Dropdowns start empty so no stale model IDs are pre-filled.
  - **Keyboard Shortcuts**: `Ctrl+Enter` to start, `Esc` to stop.
- **Separate Reasoning Storage**: Models returning `reasoning` / `reasoning_content` have it persisted separately and rendered inside a collapsed `<details>` block.
- **Three-Tab Gradio UI with Sticky Run Header**:
  1. **Live Room**: Sticky elapsed/budget header, animated running clock & `Thinking...` / `Processing...` indicators, Room Mode switch (`Team Room` vs. `Peer Discussion`), sanitized Markdown turn feed with role/phase filtering (`All`, `Leader`, `Workers`, `Challenger`, `Peers`, `Summarizer`, `Errors`), collapsible long turns, **Blackboard & Timeline** slider with diff view, and **Peer Summary & Audit** sub-tab.
  2. **Live Telemetry & Analytics**: Formatted KPI cards (`Est. max` capped at budget), 4 Plotly charts (Tokens per Iteration, Challenger Pulse with Approve zone, role-colored horizontal Cost & Latency charts), plus **Per-Agent Summary**, **Per-Iteration Breakdown**, and **Challenger Issue Tracker** tables (populated for both Team and Peer roles).
  3. **Benchmark & Compare Runs**: Multi-select saved runs (**Select Latest 2** / **Clear**), weighted **Winner** banner (`Score`, `Cost / Sev ↓`, `Tags`), overlaid severity/cost & multi-metric **Radar** charts, side-by-side Blackboards, editable **Run Notes & Tags**, turn-by-turn **Replay** slider, and **3-step Export** (`Markdown Report` with TL;DR, formula-safe `CSV` with optional EU/Finnish `; + ,` locale, and `JSONL` including `phase` and `round_order_index`).

---

## Tech Stack

- **Language**: Python 3.11+ (tested on Python 3.14)
- **UI**: Gradio 6 (`gr.Blocks` with async generator streaming, dark technical lab theme)
- **LLM API**: OpenRouter (`https://openrouter.ai/api/v1`) via `openai.AsyncOpenAI` + `httpx`
- **Validation**: Pydantic v2
- **Storage & Exports**: SQLite (`agent_room/runs.db`) + Markdown (`.md`), CSV (`.csv`), & JSONL (`.jsonl`) exports (`agent_room/exports/`)
- **Markdown & Charts**: `markdown-it-py` (XSS-safe HTML rendering), Plotly, Pandas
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
│   ├── report.py             # Deterministic Markdown end-of-run report builder with TL;DR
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
│   │   ├── charts.py         # Plotly telemetry/radar charts, summary tables & comparison helpers
│   │   ├── handlers.py       # Modular Gradio callback handlers (catalog, exports, replay, presets)
│   │   └── tabs.py           # Modular Gradio tab builders (Live Room, Telemetry, Compare)
│   └── tests/
│       ├── test_smoke.py          # SQLite, exports, Team Room, catalog, UI & security tests
│       ├── test_p1_reliability.py # Retries, empty responses, max_tokens, Markdown/JSON parsers
│       ├── test_p2_logic.py       # RunControl, budget cap, early stop, context truncation, catalog filter
│       └── test_peer_room.py      # Blind opening, shuffled rounds, summary, attribution, sliding window
├── docs/
│   ├── specs.md              # Project specification (Team & Peer modes)
│   └── IMPROVEMENT_PLAN.md   # Review findings & improvement tracker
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

## Running Tests

Run the full suite (25 unit and integration tests covering Team Room, Peer Discussion Room, reliability retries, parsers, exports, catalog filtering, and UI construction):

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
- [Specification](docs/specs.md)
