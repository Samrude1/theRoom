# Project Specification: Agent Room — Multi-Agent Discussion & Benchmark Lab

## 1. Project Vision & Goals

**Agent Room** is a locally run multi-agent discussion system and LLM benchmarking lab where multiple language-model agents collaborate to solve a given problem across a configurable number of iterations (e.g., 2, 10, or 100 rounds).

The system has two primary goals:

1. **Study Emergent Dynamics & Topic Evolution:** Observe how a solution evolves across iterations, how different model families (e.g., Qwen, Kimi, Gemini, DeepSeek) interact, and when premature agreement (*sycophancy*) or *goal drift* emerges.
2. **Capture Exact Telemetry & Benchmark Runs:** Record atomic metrics from every LLM call (prompt, completion, reasoning, and cached tokens, exact USD cost, latency, and tokens/sec) in SQLite so the same problem can be run across different model lineups and compared side by side.

---

## 2. Tech Stack & Dependencies

- **Language:** Python 3.11+
- **UI:** Gradio 6 (`gr.Blocks` with `async` generator streaming and `show_progress="hidden"`)
- **LLM API:** OpenRouter API (`https://openrouter.ai/api/v1`) via `openai.AsyncOpenAI` with usage accounting
- **Data Models & Validation:** Pydantic v2
- **Storage & Exports:** SQLite (`agent_room/runs.db`) + Markdown Report (`.md`), CSV (`.csv`, standard or EU/Finnish `; + ,`), and JSONL (`.jsonl`) exports (`agent_room/exports/`)
- **Markdown & Charts:** `markdown-it-py` (XSS-safe HTML rendering), Plotly, Pandas
- **Configuration:** `.env` file (`OPENROUTER_API_KEY`)
- **Testing:** `pytest`, `pytest-asyncio`

---

## 3. Project Directory Structure

```text
agent_room/
├── .env.example          # OPENROUTER_API_KEY=...
├── pytest.ini            # Pytest async fixture loop scope configuration
├── requirements.txt      # gradio, openai, pydantic, plotly, pandas, markdown-it-py, python-dotenv, pytest
├── config.py             # OpenRouter settings, defaults, paths, role/severity/verdict color tokens
├── schemas.py            # Pydantic v2 models (RunConfig, AgentConfig, BlackboardState, TurnRecord, ...)
├── telemetry.py          # SQLite persistence, presets, run notes/tags, CSV/MD/JSONL exports
├── report.py             # Deterministic Markdown end-of-run report builder with TL;DR
├── model_catalog.py      # Live OpenRouter /models sync, filtering, and tier badges
├── prompts.py            # System prompts (Leader, Recruiter, Workers, locked Challenger) & context builders
├── llm_client.py         # OpenRouter AsyncOpenAI client & usage-accounting wrapper
├── parsers.py            # Robust JSON extraction & structured output parsers with fallbacks
├── engine.py             # Async orchestration loop, RunControl, Blackboard + Sliding Window state machine
├── app.py                # Gradio UI wiring, session RunControl registry, and server entrypoint
├── ui/
│   ├── __init__.py       # Barrel exports for UI helpers
│   ├── styles.py         # Dark Lab & Light Theme CSS + shared Plotly layout tokens
│   ├── renderers.py      # Sanitized Markdown feed, running clock/status banner, Blackboard, KPIs
│   └── charts.py         # Plotly telemetry/radar charts, summary tables, & multi-run comparison
└── tests/
    └── test_smoke.py     # Smoke tests with mocked AsyncOpenAI client
```

---

## 4. Core Architecture & Operating Logic

### 4.1. Team Modes & Roles

The system supports two user-selectable team modes:

- **Mode A — Fixed Team (Benchmark Mode):** The user configures a reproducible lineup (Leader + Architect + Pragmatist + Challenger) and assigns a custom OpenRouter model ID to each role for A/B comparisons.
- **Mode B — Dynamic Team (Leader Recruits):** Iteration 0 is a recruitment round. The Leader reads the problem statement and dynamically creates `1..max_workers` complementary specialist agents (defining each agent's name, specialty, perspective, and concise system prompt).

**Hardcoded Rule — System-Locked Challenger (Red Team):**

- At least one Challenger is always present in the room, regardless of team mode.
- The Challenger is locked at the system level: the Leader cannot omit it, alter its core mandate, or silence it.

### 4.2. Context Management (Scales Across 3–100 Iterations)

Raw chat history does not scale to 100 iterations. The engine uses a **Blackboard + Sliding Window** architecture:

- **Pinned Goal:** The original Problem Statement and Success Criteria are injected immutably into every agent's context on every turn.
- **Blackboard (Shared State):** A structured workspace (`current_solution`, `open_issues`, `resolved_decisions`, `key_assumptions`) updated by the Leader at the end of each iteration. Every iteration saves its own snapshot for timeline scrubbing and diffing.
- **Sliding Window:** Agents see only the current iteration's turns (plus an optional concise summary of the previous iteration) alongside the up-to-date Blackboard.

### 4.3. Natural Discussion vs. Structured Metadata

- **Free-Form Worker Discussion:** Specialists converse in natural English and reference teammates by name so model chemistry and interaction dynamics remain observable.
- **Structured End-of-Iteration Metadata:**
  - The **Challenger** returns a natural-language critique plus structured `severity` (`1–5`) and `verdict` (`REJECT | REVISE | APPROVE`).
  - The **Leader** returns a synthesis summary plus an updated `BlackboardState` object.

### 4.4. Single-Run Lifecycle

1. **Iteration 0 (Setup):** Persist `RunConfig` to SQLite. Initialize the Iteration 0 Blackboard. If `dynamic` mode is active, the Leader recruits worker agents via structured JSON output.
2. **Iteration `i` (`1 → max_iterations`):**
   - Check halt flags (`stop_requested`, `max_budget_usd` reached).
   - Drain any queued Human-in-the-Loop (HITL) messages into the room context.
   - **Leader (Focus):** Defines the iteration's focus based on the latest Blackboard and previous Challenger critique.
   - **Workers:** Discuss freely across `discussion_rounds_per_iteration` rounds.
   - **Challenger:** Evaluates the proposal for logical gaps and edge cases, returning `severity` (`1–5`) and `verdict`.
   - **Leader (Synthesis):** Updates the Blackboard and persists the iteration snapshot.
   - **Early Stopping (optional):** If enabled and the Challenger returns `APPROVE` with `severity <= 1`, end the run cleanly before `max_iterations`.
3. **Completion:** Update final run statistics in SQLite (`status`: `completed | stopped | budget_reached | error`).

---

## 5. OpenRouter Integration & Telemetry

### 5.1. API Calls & Usage Accounting

Calls use OpenRouter's OpenAI-compatible API (`https://openrouter.ai/api/v1`) with `extra_body={"usage": {"include": True}}`. For every call, `llm_client.py` parses:

- `prompt_tokens` (`int`)
- `completion_tokens` (`int`)
- `reasoning_tokens` (`int`, from `usage.completion_tokens_details.reasoning_tokens`, default `0`)
- `cached_tokens` (`int`, from `usage.prompt_tokens_details.cached_tokens`, default `0`)
- `cost_usd` (`float`, from `usage.cost`, default `0.0`)
- `latency_ms` (`float`, measured wall-clock duration)
- `tokens_per_sec` (`float`, `completion_tokens / (latency_ms / 1000)`)

If a model returns a separate reasoning chain (`reasoning` / `reasoning_content`), it is stored in `reasoning_content` and never mixed into the visible turn response.

### 5.2. Model Catalog & Presets

The UI includes quick-select preset models, free-text entry for any OpenRouter model ID, and a live **Sync OpenRouter Models** button (`/models`) with `All / Cheap (≤$0.50/M) / Reasoning / Free` filters and `[FREE]` / `[CHEAP]` / `[REASONING]` tier badges:

- `qwen/qwen3.8-flash`
- `moonshotai/kimi-k2.7-code`
- `google/gemini-2.5-flash`
- `deepseek/deepseek-chat`

---

## 6. Data Models (Pydantic & SQLite)

### 6.1. Core Pydantic Schemas (`schemas.py`)

```python
class AgentConfig(BaseModel):
    name: str
    role: Literal["leader", "worker", "challenger"]
    model_id: str
    system_prompt: str
    temperature: float = 0.7


class BlackboardState(BaseModel):
    iteration: int = 0
    current_solution: str = ""
    open_issues: list[str] = []
    resolved_decisions: list[str] = []
    key_assumptions: list[str] = []


class ChallengerEvaluation(BaseModel):
    critique: str
    severity: int  # 1 (minor) - 5 (critical)
    verdict: Literal["REJECT", "REVISE", "APPROVE"]


class TurnRecord(BaseModel):
    id: str
    run_id: str
    timestamp: str
    iteration: int
    turn_index: int
    agent_name: str
    role: str
    model_id: str
    raw_output: str
    reasoning_content: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    tokens_per_sec: float = 0.0
    challenger_severity: int | None = None
    challenger_verdict: str | None = None
```

### 6.2. SQLite Tables & Exports (`telemetry.py`, `report.py`)

- **`runs`**: `run_id` (PK), `created_at`, `name`, `problem_statement`, `success_criteria`, `team_mode`, `max_iterations`, `max_budget_usd`, `config_json`, `status`, `total_cost_usd`, `total_tokens`, `completed_iterations`, `final_verdict`, `tags`, `notes`.
- **`turns`**: All `TurnRecord` fields + `input_messages_json` for full reproducibility.
- **`blackboard_snapshots`**: `run_id`, `iteration`, `state_json`, `created_at`.
- **`presets`**: `name` (PK), `config_json`, `updated_at` for saved UI configuration presets.

Export functions:

- `export_run_markdown(run_id, include_transcript=False)` — generates a deterministic `.md` report with a top-level **TL;DR**, tables, and optional collapsible transcript.
- `export_run_csv(run_id, include_text=False, include_reasoning=False, eu_locale=False)` — generates a formula-safe, `utf-8-sig` CSV (with optional EU/Finnish `;` delimiter and comma decimals).
- `export_run_jsonl(run_id)` — exports complete raw run metadata, turns, and Blackboard snapshots.

---

## 7. Gradio UI Specification (`app.py`, `ui/`)

The interface features a **Dark Lab / Light Theme** toggle, `Ctrl+Enter` / `Esc` shortcuts, a sticky run header (live elapsed timer, running clock, and budget bar), and three tabs (`gr.Tabs`):

### Tab 1: Live Room (Controls & Discussion)

- **Left Column (Control Panel):** Config Presets (Save / Load / Delete), Run Name/Tag, Problem Statement, Success Criteria, Team Mode (`Fixed` / `Dynamic`), `Max Workers`, `Discussion Rounds / Iter`, Live OpenRouter Catalog filter + sync, per-role model dropdowns, `Iterations`, `Budget Cap (USD)`, `Repeat Runs (Consistency)`, `Early Stopping`, `Start` / `Stop`, animated running-clock status banner, and Human-in-the-Loop message injection.
- **Right Column (Live View):**
  - **Sub-tab A — Live Discussion:** Role filter (`All`, `Leader`, `Workers`, `Challenger`, `Errors`), Jump-to-latest anchor, sanitized Markdown turn cards, collapsible long turns, collapsed `<details>` reasoning chains, red error callouts, and an active `Thinking...` / `Processing...` card.
  - **Sub-tab B — Blackboard & Timeline:** Iteration snapshot slider (`0 → N`), cleaned Blackboard Markdown view, and collapsible **Changes from Previous Iteration** diff accordion.

### Tab 2: Live Telemetry & Analytics

- **KPI Cards:** Total Cost & Status pill, Total Tokens (`In`, `Out`, `Reas (in Out)`, `Cache`), Avg Latency & Speed, and Iteration progress bar & Challenger verdict.
- **Plotly Charts:** Tokens per Iteration, Challenger Pulse (with `Approve zone ≤ 1`), and side-by-side role-colored horizontal Cost & Latency charts.
- **Breakdown Tables:** Per-Agent Summary, Per-Iteration Breakdown (with `Cost Δ`, `Severity Δ`, and `Slowest Call`), and Challenger Issue Tracker.

### Tab 3: Benchmark & Compare Runs

- **Run Comparison:** Multi-select saved runs (plus **Select Latest 2** / **Clear** / **Refresh Runs**), weighted **Winner** banner, Comparison Table (`Score`, `Tags`, `Cost / Sev ↓`, per-role models), overlaid Severity & Cumulative Cost chart, Multi-Metric Radar chart, and scrollable side-by-side final Blackboards.
- **Export Run Data:** 3-step export flow (`1. Choose Saved Run` → `2. Choose Format` (`MD` / `CSV` / `JSONL`) → `Export`), with collapsed **Export Options** (`Include full discussion text`, `Include model reasoning`, `EU / Finnish CSV`).
- **Run Notes & Tags:** Editable tags and notes persisted in SQLite.
- **Replay Mode:** Turn-by-turn replay slider for any saved run.

---

## 8. System Prompt Design Principles (`prompts.py`)

- **Leader:** Keeps the room anchored on the Pinned Goal, sets each iteration's focus, and synthesizes results into the Blackboard. Hard rule: never ignore, dismiss, or soften Challenger findings (`severity 3–5`).
- **Workers:** Encouraged to hold natural, constructive, independent dialogue with teammates by name. Fixed mode pairs complementary roles (Architect/Strategist vs. Pragmatist/Implementer).
- **Challenger (Red Team):** Strictly adversarial, high-signal verification. Anti-sycophancy rule: never rubber-stamp weak proposals; assign realistic severity (`3–5`) when concrete flaws remain and reserve `APPROVE` (`severity 1`) for thorough solutions.

---

## 9. Implementation Roadmap

1. **Phase 1 — Foundation & Schemas:** `requirements.txt`, `.env.example`, `config.py`, `schemas.py`.
2. **Phase 2 — Telemetry Layer:** `telemetry.py` (SQLite schema, CRUD, presets, notes/tags, hardened CSV/MD/JSONL exports).
3. **Phase 3 — Prompts & Engine:** `prompts.py`, `llm_client.py`, `parsers.py`, `engine.py` (`async def run_room(...)` generator with OpenRouter usage accounting and `RunControl`).
4. **Phase 4 — Gradio UI:** `app.py` and `ui/{styles.py, renderers.py, charts.py}` implementing all three tabs, live clock/timer, Stop/HITL controls, presets, replay, and exports.
5. **Phase 5 — Smoke Tests & Verification:** `tests/test_smoke.py` verifying SQLite persistence, exports, mocked `fixed`/`dynamic` 2-iteration runs, graceful stop, security hardening, catalog sync, Markdown safety, and UI helpers.

---

## 10. Planned Future Features

### Role-Free Discussion Room (Peer Personas Mode)
- **Concept:** A new **role-free room mode** where agents freely discuss any user-chosen topic — e.g., politics, philosophy, ethics, creative brainstorming, or open-ended problem solving.
- **No Hierarchy:** No Leader, no Workers, and no enforced Red Team Challenger. Every participant is an equal peer with their own distinct **persona** (name, viewpoint/personality, and model ID).
- **Shared Monitoring & Telemetry:** Reuses the exact same monitoring infrastructure — live discussion feed, sanitized Markdown rendering, elapsed timer, budget cap, HITL message injection, SQLite persistence, Tab 2 KPIs/charts/per-agent tables, Tab 3 Compare/Replay, and MD/CSV/JSONL exports.


///////////////////////////

Markdown for free chatroom
# Feature Specification: Peer Discussion Room (Agent Room Extension)

## 1. Overview & Goals

This specification adds a **Peer Discussion Room** (`room_mode = "peer"`) alongside the existing hierarchical Team Room (`room_mode = "team"` with Leader, Workers, Challenger, and Blackboard).

In Peer Discussion Room mode, multiple equal AI agents discuss a shared topic or dilemma freely across `N` iterations (e.g., 5 rounds for initial testing) with **no Leader, no forced Challenger, and no requirement to reach consensus**. Agents are fully allowed to disagree all the way to the end. Once the final round completes, a **separate neutral Summarizer** ("scribe") reads the discussion and produces a structured summary preserving both agreements and disagreements.

### Primary Goals
1. **Unbiased peer dynamics:** Observe how different models (e.g., Qwen variants, Kimi variants, or any OpenRouter model ID) reason, interact, hold their ground, or shift stances when placed on equal footing.
2. **Eliminate false consensus:** Avoid pressure toward sycophancy or watered-down compromises by separating discussion from summarization and removing voting/agreement loops.
3. **Reusable telemetry & benchmarking:** Reuse the existing OpenRouter Usage Accounting, SQLite logging, and Gradio comparison tooling to track cost, token breakdown, latency, reasoning tokens, and position shifts across models.

### Explicit Non-Goals (v1)
* No Leader/orchestrator or dynamic team recruitment during Peer runs.
* No `AGREE` / `AMEND` consensus voting or multi-round draft revision loop.
* No Blackboard state mutations between rounds (optional Blackboard stays exclusive to Team mode).

---

## 2. Core Protocol & Turn-Taking Design

To reduce common multi-agent failure modes—anchoring on the first speaker, recency/ordering bias, and premature agreement—Peer mode follows a strict 3-phase flow (plus 1 optional verification step):

### Phase 1: Blind Opening (Round 1)
* All participating agents receive the topic prompt (and optional context/constraints) **in parallel** (`asyncio.gather`) **without seeing any other agent's output**.
* Responses are withheld until every participant finishes, then revealed together into the room transcript.
* **Purpose:** Reduces anchoring on the first speaker and records each model's uninfluenced initial position for later shift comparison.

### Phase 2: Randomized Round-Robin (Rounds 2 → N)
* At the start of each round, the speaking order is **randomly shuffled** (optionally seeded with a stored `random_seed` for reproducible logging).
* Every agent receives **exactly one turn per round** in the shuffled order.
* Agents speak in free-form natural language and are encouraged to address other participants by name, challenge weak reasoning, update their view if convinced, or defend a dissenting stance.
* All prior messages from Round 1 through the current turn are visible to the active speaker (within context limits; see Section 5).

### Phase 3: Separate Neutral Summarizer (1 Call After Round N)
* After Round `N` concludes, a **separate Summarizer** (not one of the discussion participants, using an independent system prompt—and optionally a distinct OpenRouter model) reviews the transcript.
* The Summarizer writes in the **third person**, treating all agents symmetrically without picking a winner or inventing a false consensus.
* The output **must follow the 5-section template** in Section 3.

### Phase 4 (Optional Toggle): Attribution Check (`enable_attribution_check = false` by default)
* A lightweight audit to detect whether the Summarizer distorted any agent's stance—**not** a consensus vote.
* Each participant receives the generated summary and its own prior statements (and/or brief transcript excerpt), then returns structured JSON:
  ```json
  {
    "accurate": true,
    "note": null
  }
If accurate is false, note holds a concise 1–2 sentence correction clarifying what was misrepresented.

In v1, these results are stored and displayed below the summary as an Attribution Audit section without triggering a rewrite loop.

3. Final Summary Output Structure
Free-form summarization prompts tend to smooth over sharp disagreements. The Summarizer prompt should enforce these exact 5 sections:

Markdown
## 1. Core of the Discussion
Brief (2–3 sentence) overview of the topic and the main directions the conversation branched into.

## 2. Shared Views
Points where participants clearly aligned.
(If there was no meaningful alignment, state explicitly: "No clear shared position.")

## 3. Key Points of Disagreement
Grouped by theme:
- **[Theme]:** [Agent/Model X] argues ... vs. [Agent/Model Y] disagrees because ...

## 4. Per-Agent Positions and Shifts
- **[Agent A (model_id)]:** Initial stance (Round 1) → Final stance (Round N). Note whether the agent held firm, refined its position, or changed its mind (and what triggered the shift, if visible).
- **[Agent B (model_id)]:** ...

## 5. Open Questions & Edge Cases
Important issues, trade-offs, or counterarguments raised during discussion that remained unresolved.
4. Role & Prompting Principles (prompts.py)
Blind Opening Prompt: Ask the agent for its clear, independent initial take on the topic. Do not mention other participants. Request concise, concrete reasoning.

Round-Robin Peer Prompt: Identify the agent by name and list the other peers in the room. Instruct the agent to:

Engage directly with specific claims made by other agents (by name).

Avoid empty flattery or polite agreement purely for harmony (anti-sycophancy).

Explicitly state if it still disagrees—or clearly explain why it changed its mind.

Note that consensus is not required or rewarded.

Neutral Summarizer Prompt: Explicitly instruct third-person neutral reporting, zero speculation beyond what agents actually wrote, symmetrical treatment of all models, and strict adherence to the 5-section format. Explicitly forbid phrasing such as "overall, the agents reached a compromise" unless the transcript truly supports it.

Attribution Check Prompt (optional): Ask the agent strictly whether Section 3 and Section 4 accurately reflect its own stated position—explicitly instructing it to ignore whether it agrees with other agents' opinions.

5. Context Management
Short/standard benchmark runs (e.g., 3–10 rounds, 2–5 agents): Pass the full transcript from Round 1 through the current turn to Round-Robin agents and to the Summarizer so nuanced references and Round 1 vs. Round N shifts remain intact.

Longer runs / safety guard: Add a configurable max_context_turns or sliding-window option (always keeping Pinned Topic + Round 1 Blind Openings + last K rounds visible) if token usage grows past a threshold.

Keep max_budget_usd and stop_requested checks active before every call, consistent with Team mode.

6. Data Model & Telemetry Integration
Reuse the existing OpenRouter Usage Accounting fields (prompt_tokens, completion_tokens, reasoning_tokens, cached_tokens, cost_usd, latency_ms, tokens_per_sec, reasoning_content) and SQLite storage (runs.db).

Suggested Minimal Schema Additions
runs table:

Add room_mode ("team" | "peer", default "team").

Store Peer-specific config in config_json (participant list, summarizer_model_id, num_rounds, random_seed, enable_attribution_check).

Store round_orders_json (exact shuffled speaking order for each round 2..N).

Add or store in a companion table peer_summaries: run_id, summary_md, attribution_json (nullable), summarizer_model_id, created_at.

turns table:

Reuse existing fields (run_id, iteration / round number, turn_index, agent_name, role, model_id, raw_output, reasoning_content, token/cost/latency metrics, input_messages_json).

Add phase ("blind_opening" | "round_robin" | "summary" | "attribution_check", nullable for Team mode).

Add round_order_index (integer position within that round's shuffled turn order).

Support role values "peer" and "summarizer".

Benchmark Metrics Enabled by Peer Mode
Position Shift: Direct side-by-side comparison of each model's Round 1 Blind Opening vs. Round N final turn (plus Section 4 summary).

Speaking Order Audit: Stored round_orders_json enables checking whether speaking order correlates with token length or later agreement.

Model Cost / Verbosity Profile: Equal turn counts across all peers make token, reasoning, latency, and USD comparisons strictly apples-to-apples.

Summarizer Fidelity (when attribution check is enabled): Count of accurate: false flags per Summarizer model.

7. Gradio UI Additions (app.py)
Tab 1 – Live Room:

Add a Room Mode selector (Team Room vs. Peer Discussion).

When Peer Discussion is selected, hide Team-only controls (Leader/Challenger locks, dynamic recruitment, Blackboard, Early Stopping) and show:

Participant list (e.g., 2–5 configurable peer rows: Name, Model ID, optional brief Perspective/Note, Temperature).

Rounds (N) selector (e.g., default 5).

Random Seed (optional, blank = random; logged either way).

Summarizer Model ID (editable dropdown/textbox).

Enable Attribution Check checkbox (off by default).

Live Feed: Label turns clearly with phase badges (Blind Opening, Round 2 [Order: 1/3], Summary), cost, token count, and collapsible <details> block for reasoning_content.

Sub-tab: Replace the Blackboard sub-tab with Final Summary (plus optional Attribution Audit badges and a quick Round 1 vs. Round N viewer per agent).

Tab 2 – Live Telemetry: Reuse existing KPI cards and Plotly charts (group naturally by peer name/model and include summarizer as its own row/bar).

Tab 3 – Benchmark & Run Comparison: Allow filtering by room_mode and viewing final summaries side by side across runs with the same topic prompt. Keep CSV/JSONL export working with the added phase and round_order_index columns.

8. Implementation Plan (Incremental)
Schemas & DB migration (schemas.py, telemetry.py): Add room_mode, phase, round_order_index, PeerConfig / AttributionResult Pydantic models, and backward-compatible SQLite columns/peer_summaries table (ensure existing Team runs continue working).

Prompts (prompts.py): Add Blind Opening, Round-Robin Peer, Neutral 5-Section Summarizer, and optional Attribution Check prompts.

Engine (engine.py): Implement run_peer_room(...) as an async generator yielding live UI updates: parallel Round 1 → shuffled Round-Robin 2..N → single Summarizer call → optional parallel Attribution Check. Reuse the shared OpenRouter request/telemetry helper, budget check, and stop flag.

UI (app.py): Add the Room Mode switch, Peer configuration panel, Final Summary / Round 1 vs. Round N view, and comparison filtering.

Smoke Test: Run a 5-round test with 3 mixed lightweight models (e.g., two different model families plus a third) on a topic with genuine trade-offs. Verify:

Round 1 calls executed blindly with zero peer leakage.

Round 2–5 speaking orders shuffled and persisted.

Summary preserves disagreements across all 5 sections.

Attribution check flags/passes cleanly when toggled on.

CSV/JSONL exports include the new metadata columns.


<ElicitationsGroup message="Miten haluat täydentää tätä ennen kuin laitat raportin suunnittelupöydälle?">
  <Elicitation label="Kirjoita valmiit EN system-promptit prompts.py-tiedostoon" query="Kirjoita valmiit englanninkieliset system-promptit Peer Discussion Room -tilaan (Blind Opening, Randomized Round-Robin, Neutral 5-Section Summarizer ja optional Attribution Check), jotka voi liittää suoraan prompts.py-tiedostoon."/>
  <Elicitation label="Lisää tarkat Pydantic- ja SQLite-skeemat koodina" query="Laadi tarkat Python/Pydantic-skeemat ja SQLite-muutokset Peer Discussion Room -tilan liittämiseksi olemassa olevaan Agent Room -koodipohjaan rikkomatta Team Room -tilaa."/>
</ElicitationsGroup>