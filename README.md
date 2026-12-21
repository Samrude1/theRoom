# Agent Room

**Agent Room** is a locally run multi-agent discussion and LLM benchmarking lab built with Python, Gradio, OpenRouter, Pydantic v2, Plotly, and SQLite. Multiple LLM agents collaborate across a configurable number of iterations (1–100) to solve a problem while a system-locked Red Team Challenger pushes back against weak assumptions, sycophancy, and goal drift.

---

## Goals

1. **Study Emergent Multi-Agent Dynamics**: Observe how solutions evolve over iterations, how different model families (e.g., Qwen, Kimi, Gemini, DeepSeek) interact, and when premature agreement or *goal drift* emerges.
2. **Capture Exact Telemetry & Benchmark Runs**: Record atomic metrics from every LLM call (prompt, completion, reasoning, and cached tokens, exact USD cost, latency, and tokens/sec) in SQLite so the same problem can be compared side by side across model configurations.

---

## Key Features

- **Two Team Modes**:
  - **Fixed (Benchmark)**: Reproducible lineup (Leader + Architect + Pragmatist + Challenger) with custom OpenRouter models per role for A/B comparisons.
  - **Dynamic (Leader Recruits)**: Iteration 0 recruits `1..max_workers` complementary specialists on the fly based on the problem statement.
- **System-Locked Challenger (Red Team)**: Always present regardless of team mode. The Leader cannot omit, alter, or silence it. Outputs both critique and structured `severity` (`1–5`) and `verdict` (`REJECT | REVISE | APPROVE`).
- **Blackboard + Sliding Window Context Management**: Combines an immutable **Pinned Goal**, a versioned **BlackboardState** snapshot per iteration (`current_solution`, `open_issues`, `resolved_decisions`, `key_assumptions`), and a sliding window of the current iteration's turns so discussions scale across 3–100 iterations.
- **Runtime Controls**:
  - **Graceful Stop / Abort**, **Budget Cap (USD)**, **Early Stopping**, **Human-in-the-Loop** guidance injection, and **Repeat Runs (1–5)** consistency mode.
  - **Config Presets**: Save, load, and delete room setups in SQLite.
  - **Live OpenRouter Catalog**: Sync 400+ models with `All / Cheap / Reasoning / Free` filters and `[FREE]` / `[CHEAP]` / `[REASONING]` tier badges.
  - **Keyboard Shortcuts & Theme**: `Ctrl+Enter` to start, `Esc` to stop, and a Dark Lab / Light Theme toggle.
- **Separate Reasoning Storage**: Models returning `reasoning` / `reasoning_content` have it persisted separately and rendered inside a collapsed `<details>` block rather than mixed into the visible response.
- **Three-Tab Gradio UI with Sticky Run Header**:
  1. **Live Room**: Sticky elapsed/budget header, animated running clock & `Thinking...` / `Processing...` indicators, sanitized Markdown turn feed with role filtering, collapsible long turns, and Blackboard & Timeline slider (`0 → N`) with iteration diff view.
  2. **Live Telemetry & Analytics**: Formatted KPI cards, 4 Plotly charts (Tokens per Iteration, Challenger Pulse with Approve zone, role-colored horizontal Cost & Latency charts), plus **Per-Agent Summary**, **Per-Iteration Breakdown**, and **Challenger Issue Tracker** tables.
  3. **Benchmark & Compare Runs**: Multi-select saved runs (with **Select Latest 2** / **Clear**), weighted **Winner** banner (`Score`, `Cost / Sev ↓`, `Tags`), overlaid severity/cost & multi-metric **Radar** charts, scrollable side-by-side Blackboards, editable **Run Notes & Tags**, turn-by-turn **Replay** slider, and **Markdown Report (with TL;DR)** / hardened **CSV** / **JSONL** exports.

---

## Tech Stack

- **Language**: Python 3.11+
- **UI**: Gradio 6 (`gr.Blocks` with async generator streaming)
- **LLM API**: OpenRouter (`https://openrouter.ai/api/v1`) via `openai.AsyncOpenAI` with usage accounting
- **Validation**: Pydantic v2
- **Storage & Exports**: SQLite (`agent_room/runs.db`) + Markdown Report (`.md`), CSV (`.csv`), & JSONL (`.jsonl`) exports (`agent_room/exports/`)
- **Markdown & Charts**: `markdown-it-py` (XSS-safe HTML rendering), Plotly, Pandas
- **Testing**: pytest, pytest-asyncio

---

## Project Structure

```text
.
├── agent_room/
│   ├── .env.example          # Environment variable template (OPENROUTER_API_KEY)
│   ├── pytest.ini            # Pytest async fixture loop scope configuration
│   ├── requirements.txt      # Python dependencies
│   ├── config.py             # OpenRouter settings, defaults, paths, color tokens
│   ├── schemas.py            # Pydantic v2 models (RunConfig, AgentConfig, BlackboardState, TurnRecord, ...)
│   ├── telemetry.py          # SQLite persistence, presets, run notes/tags, CSV/MD/JSONL exports
│   ├── report.py             # Deterministic Markdown end-of-run report builder with TL;DR
│   ├── model_catalog.py      # Live OpenRouter /models sync, filtering, and tier badges
│   ├── prompts.py            # System prompts (Leader, Recruiter, Workers, locked Challenger) & context builders
│   ├── llm_client.py         # OpenRouter AsyncOpenAI client & usage-accounting wrapper
│   ├── parsers.py            # Robust JSON extraction & structured output parsers with fallbacks
│   ├── engine.py             # Async orchestration loop, RunControl, Blackboard + Sliding Window state machine
│   ├── app.py                # Gradio UI wiring, session RunControl registry, and server entrypoint
│   ├── ui/
│   │   ├── __init__.py       # Barrel exports for UI helpers
│   │   ├── styles.py         # Dark Lab & Light Theme CSS + shared Plotly layout tokens
│   │   ├── renderers.py      # Sanitized Markdown feed, running clock/status banner, Blackboard, KPIs
│   │   └── charts.py         # Plotly telemetry/radar charts, summary tables, & multi-run comparison
│   └── tests/
│       └── test_smoke.py     # Smoke tests with mocked AsyncOpenAI client
├── docs/
│   └── specs.md              # Original project specification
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

Open `http://127.0.0.1:7860` in your browser.

---

## Default Model Presets

The UI provides quick-select presets and allows entering **any** OpenRouter model ID:

- `qwen/qwen3.8-flash`
- `moonshotai/kimi-k2.7-code`
- `google/gemini-2.5-flash`
- `deepseek/deepseek-chat`

---

## Running Smoke Tests

The test suite verifies SQLite persistence, CSV/JSONL exports, 2-iteration runs in both `fixed` and `dynamic` team modes (including the locked Challenger and Human-in-the-Loop injection), graceful stop handling, and Gradio UI construction using a mocked OpenRouter client:

```powershell
.venv\Scripts\pytest -c agent_room\pytest.ini agent_room\tests\test_smoke.py -v
```

---

## Documentation

- [PRD](.agents/blueprint/PRD.md)
- [Architecture](.agents/blueprint/ARCHITECTURE.md)
- [Style Guide](.agents/blueprint/STYLE_GUIDE.md)
- [Project Status](.agents/blueprint/PROJECT_STATUS.md)
- [UI Improvements Backlog](.agents/blueprint/UI_IMPROVEMENTS.md)
- [Specification](docs/specs.md)
