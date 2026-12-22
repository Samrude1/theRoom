# Security Audit & Vulnerability Report (SECURITY_AUDIT.md)

This document tracks security assessments, vulnerability scans, OWASP Top 10 compliance audits, and remediation steps. Update this file whenever running `/security` (`security`).

**Last Audited**: 2026-12-22  
**Scope**: Full `agent_room/` codebase including recent additions (`peer_engine.py`, `peer_prompts.py`, `report.py`, `report_charts.py`, `bench_runner.py`, `bench_scoring.py`, `bench_rescore.py`, `benchmarks/suite.json`, `ui/{tabs,handlers,renderers,charts}.py`, `telemetry.py`, `llm_client.py`, `app.py`), `.gitignore`, Git history, and `.venv` dependencies.  
**Overall Risk Rating**: 🟢 **Low** (local-only single-user application; 0 critical/high/medium vulnerabilities; 2 minor hardening items found in new code).

---

## 1. Security Scorecard & Health Summary

| Category | Status | Assessment |
| :--- | :--- | :--- |
| **Authentication & Session Security** | 🟩 Passed | Local-only `127.0.0.1:7860` lab; no credentials stored in browser. Enable Gradio `auth=` if ever exposed beyond localhost. |
| **Authorization & Access Control** | 🟩 Passed | Single-user local tool; per-session `RunControl` keyed by random `uuid4().hex` in `gr.State`. |
| **Injection Defense** | 🟩 Passed | All SQLite queries in `agent_room/telemetry.py` are parameterized; zero `eval`, `exec`, `subprocess`, `os.system`, `pickle`, or `yaml.load` calls. Export `run_id` path-traversal validation (`LOW-01`) and CSV formula neutralization (`LOW-02`) are implemented and tested. |
| **XSS & Content Security** | 🟩 Passed | `render_turn_feed()` and `telemetry_active_banner` (including not-found state, `LOW-04` resolved) use `html.escape()`. External Markdown image beacons remain noted as `LOW-03`. |
| **CSRF Protection** | 🟩 Passed | Localhost-only Gradio API/WebSocket; no cross-site cookie-based auth. |
| **Secrets & Credentials** | 🟩 Passed | 0 hardcoded secrets found in source or Git history; `.env*` and `runs.db` ignored in `.gitignore`; `OPENROUTER_API_KEY` loaded from env only and never written to SQLite or exports. |
| **Dependency Vulnerabilities** | 🟨 Warning / Action Needed | Installed `.venv` packages are up-to-date current releases (`gradio 6.34.0`, `fastapi 0.168.3`, `starlette 1.11.2`, `openai 3.74.1`, `pydantic 2.14.4`, `Jinja2 3.1.6`, `pillow 13.0.0`, `httpx 0.29.0`). `pip-audit` is not installed yet for automated CVE database verification. |
| **CORS & Network Policy** | 🟩 Passed | Binds strictly to `127.0.0.1:7860` with `share=False` default; no `0.0.0.0` binding or wildcard CORS configured. |

*Status Legend: 🟩 Passed / Secure | 🟨 Warning / Action Needed | 🟥 Critical Vulnerability | ⬜ Pending Audit*

---

## 2. Vulnerability Log

| Date | ID | Severity | Component | Description | Remediation | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 2026-12-21 | `LOW-01` | Low | `agent_room/telemetry.py` ([L333](../../agent_room/telemetry.py#L333), [L357](../../agent_room/telemetry.py#L357)) | `export_run_jsonl` and `export_run_csv` build output paths using `f"run_{run_id}.jsonl"` / `f"run_{run_id}.csv"`. While gated by a SQLite lookup and normally populated by `uuid4().hex[:12]`, a crafted `run_id` inserted directly into SQLite could traverse outside `exports_dir`. | Implemented `_safe_export_path` validating `run_id` against `^[A-Za-z0-9_-]+$` and asserting `out_path.is_relative_to(base_dir)`. Covered by `test_export_security_hardening`. | Resolved |
| 2026-12-21 | `LOW-02` | Low | `agent_room/telemetry.py` ([L363-L366](../../agent_room/telemetry.py#L363-L366)) | `export_run_csv(..., include_text=True)` writes raw LLM output directly to CSV cells; cells starting with `=`, `+`, `-`, or `@` can trigger spreadsheet formula injection when opened in Excel or LibreOffice Calc. | Implemented `_sanitize_csv_cell` prefixing leading `=`, `+`, `-`, `@`, `\t`, or `\r` with `'`. Covered by `test_export_security_hardening`. | Resolved |
| 2026-12-21 | `LOW-03` | Low | `agent_room/app.py` ([L845-L847](../../agent_room/app.py#L845-L847), [L885-L887](../../agent_room/app.py#L885-L887)) | LLM-generated Blackboard Markdown rendered via `gr.Markdown` is script-sanitized by Gradio, but could include external Markdown image URLs (`![](https://...)`) that trigger unintended outbound requests when viewed. | Optionally strip/disable external image embeds when rendering untrusted LLM Markdown, or keep runs restricted to trusted models/local review. | Open |
| 2026-12-22 | `LOW-04` | Low | `agent_room/ui/handlers.py` ([L250](../../agent_room/ui/handlers.py#L250)) | `handle_load_telemetry_run()` interpolates `run_id` directly into an HTML banner (`Run <code>{run_id}</code> not found.`) without `html.escape()`. | Wrap `run_id` in `html.escape(str(run_id))` (matching the found-run banner below it). | Resolved |
| 2026-12-22 | `LOW-05` | Low | `agent_room/telemetry.py` (`export_run_report_png`) | `export_run_report_png(run_id, fmt="png")` builds suffix `f"report.{fmt}"` without allowlisting `fmt` (still bounded by `_safe_export_path`). | Allowlist `fmt in {"png", "svg"}` and raise `ValueError` otherwise. | Resolved |
| 2026-12-21 | `INFO-01` | Info | `agent_room/app.py` ([L1123-L1141](../../agent_room/app.py#L1123-L1141)) | No authentication or custom CSP / `X-Frame-Options` / `X-Content-Type-Options` headers are configured because the server is localhost-only (`127.0.0.1:7860`). | If ever exposed on a LAN or public host, enable Gradio `auth=`, terminate TLS via a reverse proxy, and configure CSP, `X-Frame-Options: DENY`, and `X-Content-Type-Options: nosniff`. | Accepted (local-only) |

---

## 3. Dependency Audit Summary
- **Method**: Inspected `.venv` installed versions via `pip list` (`pip-audit` is not currently installed in `.venv`).
- **Key Packages**:
  - `gradio 6.34.0`, `gradio_client 2.7.2`, `safehttpx 0.1.9`
  - `fastapi 0.168.3`, `starlette 1.11.2`, `uvicorn 0.58.0`
  - `openai 3.74.1`, `httpx 0.29.0`, `certifi 2026.11.20`
  - `pydantic 2.14.4`, `pydantic_core 2.50.5`
  - `Jinja2 3.1.6`, `MarkupSafe 3.0.4`, `PyYAML 6.0.5`, `pillow 13.0.0`, `python-multipart 0.0.37`
- **Recommendation**: Install `pip-audit` (or run it in CI) for automated OSV/PyPA CVE scanning whenever dependencies are updated.

---

## 4. Hardcoded Secrets Scan
- **Regex Scan** across `agent_room/`, `docs/`, `.agents/`, `bin/`, `package.json`, `AGENTS.md`, `README.md` for `sk-`, `ghp_`, `AKIA`, `AIza`, private keys, and credentialed database URIs: **0 real secrets found**.
  - *Whitelisted false positive*: `.agents/skills/security/SKILL.md` lines 19–20 (documentation examples listing pattern prefixes).
- **Dangerous Pattern Scan** in `agent_room/**/*.py` for `eval(`, `exec(`, `subprocess`, `os.system`, `pickle.`, `yaml.load`, `shell=True`, `innerHTML`, `dangerouslySetInnerHTML`, `mark_safe`, `0.0.0.0`, `share=True`: **0 matches**.
- **Git History Check**: `git log --all --stat -- "*.env" ".env" "agent_room/.env"` returned **empty** (no `.env` files ever committed).
- **`.gitignore` Verification**: `.env`, `.env.local`, `.env.*.local`, `.venv/`, `agent_room/runs.db*`, and `agent_room/exports/` are properly ignored.
