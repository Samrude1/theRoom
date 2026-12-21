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
  - Graceful **Stop / Abort** button.
  - Configurable **Budget Cap (USD)**.
  - Optional **Early Stopping** (stops when the Challenger returns `APPROVE` with `severity <= 1`).
  - **Human-in-the-Loop** guidance injection mid-run.
- **Separate Reasoning Storage**: Models returning `reasoning` / `reasoning_content` have it persisted separately and rendered inside a collapsed `<details>` block rather than mixed into the visible response.
- **Three-Tab Gradio UI**:
  1. **Live Room**: Control panel, real-time discussion feed, and Blackboard & Timeline iteration slider (`0 → N`).
  2. **Live Telemetry & Analytics**: Real-time KPI cards and 3 Plotly charts (Tokens per Iteration, Challenger Pulse, Cost & Latency per Agent/Model).
  3. **Benchmark & Compare Runs**: Multi-select saved runs from SQLite, comparison table, overlaid severity & cumulative cost chart, side-by-side final Blackboards, and CSV/JSONL exports.

---

## Tech Stack

- **Language**: Python 3.11+
- **UI**: Gradio 6 (`gr.Blocks` with async generator streaming)
- **LLM API**: OpenRouter (`https://openrouter.ai/api/v1`) via `openai.AsyncOpenAI` with usage accounting
- **Validation**: Pydantic v2
- **Storage & Exports**: SQLite (`agent_room/runs.db`) + CSV & JSONL exports (`agent_room/exports/`)
- **Charts & Data**: Plotly, Pandas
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
│   ├── telemetry.py          # SQLite persistence, queries, hardened CSV/JSONL export
│   ├── prompts.py            # System prompts (Leader, Recruiter, Workers, locked Challenger) & context builders
│   ├── llm_client.py         # OpenRouter AsyncOpenAI client & usage-accounting wrapper
│   ├── parsers.py            # Robust JSON extraction & structured output parsers with fallbacks
│   ├── engine.py             # Async orchestration loop, RunControl, Blackboard + Sliding Window state machine
│   ├── app.py                # Gradio UI wiring, session RunControl registry, and server entrypoint
│   ├── ui/
│   │   ├── __init__.py       # Barrel exports for UI helpers
│   │   ├── styles.py         # Dark technical lab CSS & shared Plotly layout tokens
│   │   ├── renderers.py      # Escaped HTML turn feed, Blackboard Markdown, and KPI card renderers
│   │   └── charts.py         # Plotly telemetry charts & multi-run comparison helpers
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
- [Specification](docs/specs.md)
