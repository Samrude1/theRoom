# Technical Architecture: Agent Room

## 1. Module Layout (`agent_room/`)
```text
agent_room/
├── .env.example          # Environment template (OPENROUTER_API_KEY, optional overrides)
├── pytest.ini            # Pytest async fixture loop scope configuration
├── requirements.txt      # gradio, openai, pydantic, plotly, pandas, markdown-it-py, httpx, python-dotenv, pytest
├── config.py             # OpenRouter endpoint, default models, paths, runtime constants
├── schemas.py            # Pydantic v2 schemas (AgentConfig, RunConfig, BlackboardState, TurnRecord, RoomEvent)
├── model_catalog.py      # Live OpenRouter /api/v1/models fetch, pricing/tier parsing & filtering
├── telemetry.py          # SQLite persistence, presets, run notes/tags, queries, hardened CSV/JSONL/MD exports
├── report.py             # Deterministic Markdown report generator with TL;DR, tables, and optional transcript
├── prompts.py            # English system prompts (Leader, Recruiter, Workers, locked Challenger) & context builders
├── llm_client.py         # OpenRouter AsyncOpenAI client construction & usage-accounting wrapper
├── parsers.py            # Robust JSON extraction & structured output parsers with fallbacks
├── engine.py             # Async orchestration loop, RunControl, Blackboard + Sliding Window state machine
├── app.py                # Gradio UI wiring, session RunControl registry, and server entrypoint
├── ui/
│   ├── __init__.py       # Barrel exports for UI helpers
│   ├── styles.py         # Dark technical lab CSS & shared Plotly layout tokens
│   ├── renderers.py      # Escaped HTML turn feed, Blackboard Markdown, and KPI card renderers
│   ├── charts.py         # Plotly telemetry charts & multi-run comparison helpers
│   ├── handlers.py       # Modular Gradio callback handlers (catalog, presets, replay, export, compare)
│   └── tabs.py           # Modular Gradio tab layout builders (Live Room, Telemetry, Compare)
└── tests/
    └── test_smoke.py     # Unit & integration smoke tests with mocked AsyncOpenAI client
```

---

## 2. Runtime Data Flow
```mermaid
flowchart TD
    UI["Gradio UI (app.py)"] -->|"RunConfig + session_id"| Engine["Async Engine (engine.py)"]
    UI -.->|"Stop / HITL message"| Control["RunControl (queue + stop flag)"]
    Control -.-> Engine
    Engine -->|"Pinned Goal + Blackboard + Sliding Window"| Prompts["Prompt Builders (prompts.py)"]
    Engine -->|"AsyncOpenAI + usage.include=True"| OpenRouter["OpenRouter API"]
    OpenRouter -->|"Content + Reasoning + Usage/Cost"| Engine
    Engine -->|"Parameterized SQL"| Store["TelemetryStore (telemetry.py)"]
    Store --> DB[("SQLite runs.db")]
    Engine -->|"yield RoomEvent"| UI
    Store -->|"CSV / JSONL"| Exports["agent_room/exports/"]
```

---

## 3. Run Lifecycle
1. **Iteration 0 (Setup)**:
   - Save `RunConfig` to `runs` table with status `"running"`.
   - Build team:
     - `fixed`: Leader + `Architect / Strategist` + `Pragmatist / Implementer` + locked `Challenger (Red Team)`.
     - `dynamic`: Leader returns structured JSON `RecruitmentPlan` (`1..max_workers` specialists); engine assigns worker models round-robin and **always** appends the locked `Challenger (Red Team)`.
   - Persist initial `BlackboardState` snapshot (`iteration = 0`).
2. **Iteration `1..max_iterations`**:
   - Check `control.stop_requested` and `total_cost_usd >= max_budget_usd` before the iteration and between turns.
   - Drain queued Human-in-the-Loop messages and inject into context (also persisted/displayed as `human` turn).
   - **Leader (Focus)**: Sets iteration objective based on Pinned Goal, latest Blackboard, and previous Challenger critique.
   - **Workers (Free Discussion)**: Discuss in natural language for `discussion_rounds_per_iteration` rounds, addressing teammates by name.
   - **Challenger (Red Team Evaluation)**: Outputs critique plus structured `severity` (`1–5`) and `verdict` (`REJECT | REVISE | APPROVE`).
   - **Leader (Synthesis)**: Updates `BlackboardState` and persists snapshot to `blackboard_snapshots`.
   - Emit `RoomEvent` after every turn and blackboard snapshot so Gradio streams live updates.
   - If `early_stopping` is enabled and `verdict == "APPROVE"` and `severity <= 1`, terminate cleanly with status `"completed"`.
3. **Finalization**:
   - Update `runs` row with final `status` (`completed | stopped | budget_reached | error`), `total_cost_usd`, `total_tokens`, `completed_iterations`, and `final_verdict`.

---

## 4. SQLite Schema (`telemetry.py`)
- **`runs`**: `run_id` (PK), `created_at`, `name`, `problem_statement`, `success_criteria`, `team_mode`, `max_iterations`, `max_budget_usd`, `config_json`, `status`, `total_cost_usd`, `total_tokens`, `completed_iterations`, `final_verdict`.
- **`turns`**: `id` (PK), `run_id`, `timestamp`, `iteration`, `turn_index`, `agent_name`, `role`, `model_id`, `raw_output`, `reasoning_content`, `prompt_tokens`, `completion_tokens`, `reasoning_tokens`, `cached_tokens`, `cost_usd`, `latency_ms`, `tokens_per_sec`, `challenger_severity`, `challenger_verdict`, `input_messages_json`. Indexed on `(run_id, iteration, turn_index)`.
- **`blackboard_snapshots`**: `id` (PK autoincrement), `run_id`, `iteration`, `state_json`, `created_at`. Indexed on `(run_id, iteration)`.

---

## 5. Concurrency & Control Model
- Each browser session receives a unique `session_id` stored in `gr.State`.
- A module-level registry maps `session_id -> RunControl` (protected by a `threading.Lock`).
- `RunControl.request_stop()` sets a stop flag checked before each iteration and turn.
- `RunControl.push_human_message(msg)` pushes text to a thread-safe `queue.Queue[str]`, which `engine.py` drains at the start of the next iteration (and before worker rounds).
- All user/model HTML rendered in the Live Discussion feed is escaped with `html.escape()` to prevent XSS.

---

## 6. Error Handling & Fallbacks
- OpenRouter calls wrap timeouts and API exceptions without crashing the async generator; errors are recorded as an `error` turn and update run status to `"error"`.
- Structured JSON extraction (`_extract_json_object`) strips markdown code fences and locates the outermost JSON object, falling back safely to deterministic defaults if a model emits malformed JSON.
- Missing `usage` fields default cleanly to `0` / `0.0`.
