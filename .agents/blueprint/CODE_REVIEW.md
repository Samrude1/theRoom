# Code Review & Quality Audit (CODE_REVIEW.md)

**Last Reviewed**: 2026-12-22  
**Scope**: Full `agent_room/` codebase (28 Python modules, 34 passing pytest tests, 0 warnings, `compileall` clean).  
**App Type**: Local-only Python/Gradio 6 multi-agent benchmarking lab (SEO/public SSR checks are N/A for localhost tools).

---

## 1. Scorecard (A–F)

| Category | Grade | Assessment |
| :--- | :---: | :--- |
| **Security (OWASP)** | **A** | 0 secrets, parameterized SQL, CSV formula neutralization, `_safe_export_path` traversal guard, `fmt` allowlist (`LOW-05`), `html.escape()` on all UI banners/feeds (`LOW-04` resolved). Only open item: external Markdown image beacons (`LOW-03`) and `pip-audit` in CI. |
| **Reliability & Correctness** | **A** | Retries with backoff + jitter, empty-response guard, `RunControl` `threading.Event`, mid-round sliding window invariance, mutually exclusive token stacks, 9-decimal CSV precision, additive SQLite migrations. |
| **Test Coverage** | **A-** | 34 unit & integration tests across 5 test files (`test_smoke.py`, `test_p1_reliability.py`, `test_p2_logic.py`, `test_peer_room.py`, `test_report_charts.py`, `test_benchmarks.py`) covering core paths in ~15s. Missing: live OpenRouter integration check & `bench_rescore.py` LLM-mocked tests for all 3 modes. |
| **Performance** | **B+** | Async parallel Blind Opening and Attribution Check; Matplotlib uses `Agg` + `try/finally: plt.close(fig)`. **Debt:** `build_benchmark_leaderboard_table()` queries `get_run_details()` N+1 times (one SQLite connection per run) across up to 500 runs. |
| **Architecture & Modularity** | **B** | Clean separation between engines, schemas, storage, reporting, charts, and Gradio UI modules. **Debt:** `app.py` (`1,115` lines), `ui/charts.py` (`986` lines), `engine.py` (`962` lines), and `telemetry.py` (`832` lines) have grown large again after Peer + Benchmark additions. |
| **Code Quality & DRY** | **B+** | Consistent type annotations, Pydantic v2 validation, docstrings. Minor DRY opportunities: duplicated `handle_sync_models` / `handle_filter_models` legacy helpers in `ui/handlers.py`, silent `except Exception:` swallowing in `telemetry.py:765` and `ui/handlers.py:337`, and `ui/charts.py` duplicating mutually exclusive token math instead of sharing a pure-pandas helper. |
| **Accessibility (WCAG 2.1 AA)** | **B** | Status banner uses `role="status" aria-live="polite"`, decorative SVGs use `aria-hidden="true"`, keyboard shortcuts (`Ctrl+Enter` / `Esc`) work. Dark slate palette generally has strong contrast; verify muted chip/annotation contrast on small font sizes. |

---

## 2. Prioritized Findings & Refactoring Proposals

### Medium — Performance & Error Observability
1. **`PERF-01` — N+1 SQLite Queries in `build_benchmark_leaderboard_table()`** ([charts.py](../../agent_room/ui/charts.py#L893-L905))
   - Currently calls `store.get_run_details(run_id)` in a loop for up to 500 runs, opening a new SQLite connection per run and loading unused `raw_output`, `input_messages_json`, `blackboards`, and `peer_summary`.
   - **Fix**: Add a single aggregate SQL method `TelemetryStore.get_model_telemetry_aggregates()` querying `turns` directly (returns `model_id`, `calls`, `latency_ms`, `cost_usd`, `prompt_tokens`, `cached_tokens`, `completion_tokens`, `reasoning_tokens`, `finish_reason`).
2. **`OBS-01` — Silent `except Exception:` in PNG Report Generation** ([telemetry.py](../../agent_room/telemetry.py#L765), [handlers.py](../../agent_room/ui/handlers.py#L337))
   - If `generate_run_charts()` fails, both `export_run_markdown()` and `handle_generate_png_report()` silently swallow the exception with no log or user-visible error message.
   - **Fix**: Log the exception via `logging.getLogger(__name__).warning(...)` and return an error status string in `handle_generate_png_report()`.

### Low — Maintainability & DRY
3. **`ARCH-01` — Growing Monolithic Modules (`>800` lines)**
   - `agent_room/app.py` (`1,115` lines): Live streaming handlers (`handle_start`, `handle_start_peer`) can be extracted into `agent_room/ui/stream_handlers.py` (~350 lines saved).
   - `agent_room/ui/charts.py` (`986` lines): Move comparison helpers (`build_comparison_outputs`, `build_comparison_extras`, `build_benchmark_leaderboard_table`) into `agent_room/ui/compare_charts.py`.
   - `agent_room/telemetry.py` (`832` lines): Optional split of CSV/JSONL/MD/PNG export methods into `agent_room/exports.py`.
4. **`DRY-01` — Legacy Unused Handlers in `ui/handlers.py`**
   - `handle_sync_models()` and `handle_filter_models()` (4-dropdown versions) were superseded by `handle_sync_models_all()` and `handle_filter_models_all()`. Confirm no tests import them, then remove (~60 lines).
5. **`DRY-02` — Shared Token Breakdown Helper**
   - `ui/charts.py` computes `uncached_input` / `visible_output` inline rather than reusing a small Matplotlib-free helper shared with `report_charts.py` (extracting `prepare_telemetry_df` into `telemetry_df.py` avoids pulling `matplotlib` into Gradio's Plotly path).
6. **`TEST-01` — Mocked Tests for `bench_rescore.py` Modes**
   - `test_benchmarks.py` covers `anonymize_transcript()` cleanly; add mocked `call_openrouter` tests for `rescore_blind_judge()`, `rescore_ground_truth()`, and `rescore_summarizer_compare()`.
7. **`CI-01` — Add `pip-audit` & `ruff` to GitHub Actions**
   - `.github/workflows/ci.yml` currently runs syntax check + `pytest`. Adding `pip-audit` (CVE scan) and `ruff check` catches regressions automatically.

---

## 3. Verification Snapshot
- `python -m compileall -q agent_room`: **Clean (exit 0)**
- `pytest -c agent_room\pytest.ini agent_room\tests -v`: **34 passed, 0 warnings**
