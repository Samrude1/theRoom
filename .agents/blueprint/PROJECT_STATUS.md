# Project Status: Agent Room

## Current Phase
- **Status**: MVP Scaffolded & Verified (`/init` complete)
- **Language**: English (UI, prompts, docs, code)
- **Spec Source**: [docs/specs.md](../../docs/specs.md)

---

## Feature Matrix
| Feature | Spec Section | Status |
| :--- | :--- | :--- |
| Foundation & Config (`requirements.txt`, `.env.example`, `config.py`) | §2, §3, §9 Phase 1 | Done |
| Pydantic v2 Schemas (`schemas.py`) | §6.1, §9 Phase 1 | Done |
| SQLite Telemetry Layer & CSV/JSONL Exports (`telemetry.py`) | §6.2, §9 Phase 2 | Done |
| English System Prompts & Context Builders (`prompts.py`) | §4.2, §8, §9 Phase 3 | Done |
| Async OpenRouter Engine & RunControl (`engine.py`) | §4, §5, §9 Phase 3 | Done |
| Fixed & Dynamic Team Modes + Locked Red Team Challenger | §4.1 | Done |
| Gradio UI — Tab 1: Live Room & Blackboard Timeline (`app.py`) | §7, §9 Phase 4 | Done |
| Gradio UI — Tab 2: Live Telemetry & Plotly Charts (`app.py`) | §7, §9 Phase 4 | Done |
| Gradio UI — Tab 3: Benchmark & Compare Runs + Exports (`app.py`) | §7, §9 Phase 4 | Done |
| Smoke Tests & Local Launch Verification (`tests/test_smoke.py`) | §9 Phase 5 | Done |

---

## Verification Summary
- Virtual environment created at `.venv` with `gradio 6.34.0`, `openai 3.74.1`, `pydantic 2.14.4`, `plotly 7.2.0`, `pandas 3.1.2`, `python-dotenv 1.2.4`, `pytest 9.2.0`, `pytest-asyncio 1.5.0`.
- `pytest agent_room\tests\test_smoke.py -v`: **4 passed**.
- Live server probe (`agent_room/app.py` on `http://127.0.0.1:7860`): **HTTP 200 OK** in 1.5s.

---

## Next Milestones
1. Add your `OPENROUTER_API_KEY` to `agent_room/.env` (copy from `agent_room/.env.example`) and run live multi-model benchmark comparisons.
2. Optional future enhancements: dynamic OpenRouter model catalog search, saved prompt presets, and automated run tagging.
