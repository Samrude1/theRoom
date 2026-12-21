# Product Requirements Document (PRD): Agent Room

## 1. Overview
- **Project Name**: Agent Room
- **Type**: Local Multi-Agent Discussion & LLM Benchmarking Lab
- **Target Users**: Solo AI developer / researcher comparing multi-agent dynamics and model families
- **Tech Stack**: Python 3.11+, Gradio 5+, OpenRouter API (`openai` `AsyncOpenAI`), Pydantic v2, SQLite, Plotly, Pandas, python-dotenv
- **Design Style**: Dark-mode technical lab interface with clear role badges, collapsible reasoning traces, and interactive Plotly telemetry
- **Deployment Target**: Local execution (Gradio server on `127.0.0.1:7860`)
- **External Integrations**: OpenRouter API (`https://openrouter.ai/api/v1`) with usage accounting

---

## 2. Core Objectives
1. **Emergent Dynamics & Topic Evolution**: Observe how a solution evolves over configurable iterations (1–100), how different model families (e.g., Qwen, Kimi, Gemini, DeepSeek) interact, and when sycophancy or *goal drift* occurs.
2. **Exact Raw Telemetry & Benchmarking**: Capture atomic telemetry per LLM call (prompt/completion/reasoning/cached tokens, exact USD cost, latency, tokens/sec) so the same problem can be run across different model configurations and compared side by side.

---

## 3. Core Features & User Stories
1. **As a researcher**, I want to run a problem in **Fixed Team (Benchmark)** mode (Leader + Architect + Pragmatist + Challenger) with custom OpenRouter models per role so that I can run reproducible A/B comparisons.
2. **As a researcher**, I want to run a problem in **Dynamic Team (Leader Recruits)** mode where Iteration 0 recruits `1..max_workers` specialists on the fly while preserving a system-locked Red Team Challenger.
3. **As a researcher**, I want **Blackboard + Sliding Window** context management (with Pinned Goal) so that multi-agent discussions remain coherent across 3–100 iterations without context blow-up.
4. **As a user**, I want to **Stop / Abort** a run, enforce a **Budget Cap (USD)**, toggle **Early Stopping** (when Challenger returns `APPROVE` and `severity <= 1`), and inject **Human-in-the-Loop** messages mid-run.
5. **As an analyst**, I want real-time KPI cards and Plotly charts (Tokens per Iteration, Challenger Severity Pulse, Cost & Latency per Agent/Model).
6. **As an analyst**, I want to compare 2–3 saved SQLite runs side by side (table, severity/cost curves, final Blackboard solutions) and export any run to CSV or JSONL.

---

## 4. UI Tabs & Navigation (Gradio `gr.Blocks`)
| Tab | Purpose |
| :--- | :--- |
| **Live Room** | Control panel (run tag, problem statement, success criteria, team mode, model pickers, iterations, budget cap, early stopping, Stop & HITL) + Live Discussion feed (with collapsible reasoning chains) + Blackboard & Timeline slider (`0 → N`) |
| **Live Telemetry & Analytics** | Real-time KPI cards (cost, token breakdown, latency/tok/s, iteration & severity) + 3 Plotly charts (tokens/iteration, Challenger pulse, cost & latency per agent/model) |
| **Benchmark & Compare Runs** | Multi-select saved runs from SQLite, comparison dataframe, overlaid severity & cumulative cost chart, side-by-side final Blackboard solutions, CSV/JSONL export downloads |

---

## 5. Hardcoded System Rules
- **Always-On Red Team Challenger**: At least one Challenger agent is always present regardless of team mode. In Dynamic mode, the Leader cannot omit, alter, or silence the Challenger.
- **Anti-Sycophancy**: The Challenger outputs both free critique and structured `severity` (`1–5`) and `verdict` (`REJECT | REVISE | APPROVE`).
- **Separate Reasoning Storage**: If a model returns `reasoning` / `reasoning_content`, it is persisted separately and rendered inside a collapsed `<details>` block rather than mixed into the final spoken output.

---

## 6. Data Model & Storage
- **Database**: Local SQLite (`agent_room/runs.db`) with parameterized queries.
- **Tables**:
  - `runs`: Run config, status (`running | completed | stopped | budget_reached | error`), total cost, total tokens, completed iterations, final verdict.
  - `turns`: All `TurnRecord` fields + `input_messages_json` for full reproducibility.
  - `blackboard_snapshots`: Per-iteration `BlackboardState` JSON snapshots for timeline scrubbing.
- **Exports**: `agent_room/exports/run_<run_id>.jsonl` (full raw data) and `run_<run_id>.csv` (tabular telemetry).

---

## 7. Acceptance Criteria
- [ ] All modules under `agent_room/` follow `docs/specs.md` architecture (`config.py`, `schemas.py`, `telemetry.py`, `prompts.py`, `engine.py`, `app.py`).
- [ ] All UI labels, system prompts, agent roles, and docs are in English.
- [ ] Fixed and Dynamic team modes both enforce the locked Challenger rule.
- [ ] OpenRouter usage telemetry (`prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `cached_tokens`, `cost_usd`, `latency_ms`, `tokens_per_sec`) is parsed safely with fallbacks.
- [ ] Stop button, budget cap, early stopping, and Human-in-the-Loop injection work cleanly mid-run.
- [ ] Smoke tests pass covering SQLite persistence, CSV/JSONL exports, 2-iteration mocked runs in both modes, and Gradio `build_app()`.
- [ ] Gradio server starts locally and serves HTTP 200 without errors.

---

## 8. Technical Architecture Reference
See [ARCHITECTURE.md](ARCHITECTURE.md) and [STYLE_GUIDE.md](STYLE_GUIDE.md).
