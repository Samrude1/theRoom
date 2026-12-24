"""SQLite telemetry persistence, querying, and CSV/JSONL export for Agent Room."""

from __future__ import annotations

import csv
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any

from config import DB_PATH, EXPORTS_DIR
from schemas import BlackboardState, PeerRunConfig, RunConfig, TurnRecord, utc_now_iso

_LOGGER = logging.getLogger(__name__)

_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_LEGACY_SYNTHESIS_RE = re.compile(r"^\*\*Iteration (\d+) Synthesis\*\*")


def _sanitize_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in string CSV cells."""
    if isinstance(value, str) and value.startswith(_CSV_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _clean_export_text(text: Any) -> str:
    if text is None:
        return ""
    return _LEGACY_SYNTHESIS_RE.sub(r"Iteration \1 Synthesis", str(text))

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    name TEXT NOT NULL,
    problem_statement TEXT NOT NULL,
    success_criteria TEXT DEFAULT '',
    team_mode TEXT NOT NULL,
    max_iterations INTEGER NOT NULL,
    max_budget_usd REAL NOT NULL,
    config_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    total_cost_usd REAL NOT NULL DEFAULT 0.0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    completed_iterations INTEGER NOT NULL DEFAULT 0,
    final_verdict TEXT,
    tags TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS presets (
    name TEXT PRIMARY KEY,
    config_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS turns (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    iteration INTEGER NOT NULL,
    turn_index INTEGER NOT NULL,
    agent_name TEXT NOT NULL,
    role TEXT NOT NULL,
    model_id TEXT NOT NULL,
    raw_output TEXT NOT NULL,
    reasoning_content TEXT,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    tokens_per_sec REAL NOT NULL DEFAULT 0.0,
    challenger_severity INTEGER,
    challenger_verdict TEXT,
    input_messages_json TEXT NOT NULL DEFAULT '[]',
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_turns_run_iter
ON turns(run_id, iteration, turn_index);

CREATE INDEX IF NOT EXISTS idx_turns_role_model
ON turns(role, model_id);

CREATE INDEX IF NOT EXISTS idx_runs_created_at
ON runs(created_at DESC);

CREATE TABLE IF NOT EXISTS blackboard_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    iteration INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_blackboard_run_iter
ON blackboard_snapshots(run_id, iteration);

CREATE TABLE IF NOT EXISTS peer_summaries (
    run_id TEXT PRIMARY KEY,
    summary_md TEXT NOT NULL,
    attribution_json TEXT,
    summarizer_model_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE TABLE IF NOT EXISTS bench_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    test_id TEXT NOT NULL,
    suite_id TEXT NOT NULL,
    scorer_type TEXT NOT NULL,
    model_id TEXT,
    metrics_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_bench_scores_run
ON bench_scores(run_id, scorer_type);

CREATE TABLE IF NOT EXISTS chronicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    through_round INTEGER NOT NULL,
    chronicle_md TEXT NOT NULL,
    model_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES runs(run_id)
);

CREATE INDEX IF NOT EXISTS idx_chronicles_run_round
ON chronicles(run_id, through_round);
"""

_CSV_BASE_COLUMNS = [
    "run_id",
    "timestamp",
    "iteration",
    "turn_index",
    "phase",
    "round_order_index",
    "agent_name",
    "role",
    "model_short",
    "model_id",
    "provider",
    "finish_reason",
    "random_seed",
    "wall_clock_s",
    "prompt_tokens",
    "uncached_prompt_tokens",
    "cached_tokens",
    "completion_tokens",
    "visible_output_tokens",
    "reasoning_tokens",
    "total_tokens",
    "cost_usd",
    "cum_cost_usd",
    "latency_s",
    "latency_ms",
    "tokens_per_sec",
    "challenger_severity",
    "challenger_verdict",
]

_CSV_TEXT_COLUMNS = ["raw_output"]
_CSV_REASONING_COLUMNS = ["reasoning_content"]


class TelemetryStore:
    """Parameterized SQLite storage layer for Agent Room runs and telemetry."""

    def __init__(self, db_path: Path | str = DB_PATH, exports_dir: Path | str = EXPORTS_DIR) -> None:
        self.db_path = Path(db_path)
        self.exports_dir = Path(exports_dir)
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_db(self) -> None:
        """Create required SQLite tables and indexes if they do not exist."""
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(runs)").fetchall()
            }
            if "tags" not in existing_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
            if "notes" not in existing_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
            if "parse_failures" not in existing_cols:
                conn.execute(
                    "ALTER TABLE runs ADD COLUMN parse_failures INTEGER NOT NULL DEFAULT 0"
                )
            if "room_mode" not in existing_cols:
                conn.execute(
                    "ALTER TABLE runs ADD COLUMN room_mode TEXT NOT NULL DEFAULT 'team'"
                )
            if "round_orders_json" not in existing_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN round_orders_json TEXT")

            turn_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(turns)").fetchall()
            }
            if "phase" not in turn_cols:
                conn.execute("ALTER TABLE turns ADD COLUMN phase TEXT")
            if "round_order_index" not in turn_cols:
                conn.execute("ALTER TABLE turns ADD COLUMN round_order_index INTEGER")
            if "provider" not in turn_cols:
                conn.execute("ALTER TABLE turns ADD COLUMN provider TEXT")
            if "finish_reason" not in turn_cols:
                conn.execute("ALTER TABLE turns ADD COLUMN finish_reason TEXT")

    def update_run_metadata(self, run_id: str, tags: str = "", notes: str = "") -> None:
        """Update editable tags and notes for a saved run."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET tags = ?, notes = ? WHERE run_id = ?",
                (tags.strip(), notes.strip(), run_id),
            )

    def save_preset(self, name: str, config: dict[str, Any]) -> None:
        """Save or overwrite a named UI configuration preset."""
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Preset name cannot be empty.")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO presets (name, config_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (cleaned, json.dumps(config, ensure_ascii=False), utc_now_iso()),
            )

    def list_presets(self) -> list[str]:
        """Return saved preset names ordered alphabetically."""
        with self._connect() as conn:
            rows = conn.execute("SELECT name FROM presets ORDER BY name ASC").fetchall()
        return [str(r["name"]) for r in rows]

    def get_preset(self, name: str) -> dict[str, Any] | None:
        """Return saved preset config dict by name, or None."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT config_json FROM presets WHERE name = ?",
                (name,),
            ).fetchone()
        if row is None:
            return None
        try:
            return json.loads(row["config_json"])
        except json.JSONDecodeError:
            return None

    def delete_preset(self, name: str) -> None:
        """Delete a named preset if it exists."""
        with self._connect() as conn:
            conn.execute("DELETE FROM presets WHERE name = ?", (name,))

    def delete_run(self, run_id: str) -> bool:
        """Delete a saved run and all dependent child records inside one transaction."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if existing is None:
                return False
            conn.execute("DELETE FROM bench_scores WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM chronicles WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM peer_summaries WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM blackboard_snapshots WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM turns WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        return True

    def save_run(self, config: RunConfig, status: str = "running") -> None:
        """Insert or replace a run record in the database."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO runs (
                    run_id, created_at, name, problem_statement, success_criteria,
                    team_mode, max_iterations, max_budget_usd, config_json, status,
                    total_cost_usd, total_tokens, completed_iterations, final_verdict
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    config.run_id,
                    utc_now_iso(),
                    config.name,
                    config.problem_statement,
                    config.success_criteria,
                    config.team_mode,
                    config.max_iterations,
                    config.max_budget_usd,
                    config.model_dump_json(),
                    status,
                    0.0,
                    0,
                    0,
                    None,
                ),
            )

    def update_run_stats(
        self,
        run_id: str,
        *,
        status: str | None = None,
        total_cost_usd: float | None = None,
        total_tokens: int | None = None,
        completed_iterations: int | None = None,
        final_verdict: str | None = None,
        parse_failures: int | None = None,
        config: RunConfig | None = None,
    ) -> None:
        """Update aggregate statistics or status for a run."""
        updates: list[str] = []
        params: list[Any] = []
        if status is not None:
            updates.append("status = ?")
            params.append(status)
        if parse_failures is not None:
            updates.append("parse_failures = ?")
            params.append(int(parse_failures))
        if total_cost_usd is not None:
            updates.append("total_cost_usd = ?")
            params.append(total_cost_usd)
        if total_tokens is not None:
            updates.append("total_tokens = ?")
            params.append(total_tokens)
        if completed_iterations is not None:
            updates.append("completed_iterations = ?")
            params.append(completed_iterations)
        if final_verdict is not None:
            updates.append("final_verdict = ?")
            params.append(final_verdict)
        if config is not None:
            updates.append("config_json = ?")
            params.append(config.model_dump_json())

        if not updates:
            return

        params.append(run_id)
        sql = f"UPDATE runs SET {', '.join(updates)} WHERE run_id = ?"
        with self._connect() as conn:
            conn.execute(sql, params)

    def save_peer_run(self, config: PeerRunConfig, status: str = "running") -> None:
        """Insert or replace a Peer Discussion Room run record."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO runs (
                    run_id, created_at, name, problem_statement, success_criteria,
                    team_mode, room_mode, max_iterations, max_budget_usd, config_json,
                    status, total_cost_usd, total_tokens, completed_iterations, final_verdict
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    config.run_id,
                    utc_now_iso(),
                    config.name,
                    config.topic,
                    config.context,
                    "peer",
                    "peer",
                    config.num_rounds,
                    config.max_budget_usd,
                    config.model_dump_json(),
                    status,
                    0.0,
                    0,
                    0,
                    None,
                ),
            )

    def update_peer_round_orders(self, run_id: str, round_orders: dict[str, list[str]]) -> None:
        """Persist shuffled speaking orders for Peer Discussion rounds 2..N."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET round_orders_json = ? WHERE run_id = ?",
                (json.dumps(round_orders, ensure_ascii=False), run_id),
            )

    def save_peer_summary(
        self,
        run_id: str,
        summary_md: str,
        summarizer_model_id: str,
        attribution_results: list[dict[str, Any]] | None = None,
    ) -> None:
        """Persist the neutral 5-section Peer summary and optional attribution audit."""
        attr_json = (
            json.dumps(attribution_results, ensure_ascii=False)
            if attribution_results is not None
            else None
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO peer_summaries (
                    run_id, summary_md, attribution_json, summarizer_model_id, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, summary_md, attr_json, summarizer_model_id, utc_now_iso()),
            )

    def get_peer_summary(self, run_id: str) -> dict[str, Any] | None:
        """Return saved Peer summary record for a run, or None if absent."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM peer_summaries WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        raw_attr = data.get("attribution_json")
        if raw_attr:
            try:
                data["attributions"] = json.loads(raw_attr)
            except json.JSONDecodeError:
                data["attributions"] = []
        else:
            data["attributions"] = []
        return data

    def save_chronicle(
        self,
        run_id: str,
        through_round: int,
        chronicle_md: str,
        model_id: str,
    ) -> None:
        """Persist a rolling chronicle snapshot for long-horizon Peer runs."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO chronicles (run_id, through_round, chronicle_md, model_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, int(through_round), chronicle_md, model_id, utc_now_iso()),
            )

    def get_chronicles(self, run_id: str) -> list[dict[str, Any]]:
        """Return saved chronicle snapshots ordered by through_round ascending."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM chronicles WHERE run_id = ? ORDER BY through_round ASC, id ASC",
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_bench_score(
        self,
        *,
        run_id: str,
        test_id: str,
        suite_id: str,
        scorer_type: str,
        metrics: dict[str, Any],
        model_id: str | None = None,
    ) -> None:
        """Persist a benchmark scorer result for a saved run."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO bench_scores (
                    run_id, test_id, suite_id, scorer_type, model_id, metrics_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    test_id,
                    suite_id,
                    scorer_type,
                    model_id,
                    json.dumps(metrics, ensure_ascii=False),
                    utc_now_iso(),
                ),
            )

    def get_bench_scores_for_run(self, run_id: str) -> list[dict[str, Any]]:
        """Return all bench_scores rows attached to one run_id."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bench_scores WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            try:
                item["metrics"] = json.loads(item["metrics_json"])
            except json.JSONDecodeError:
                item["metrics"] = {}
            out.append(item)
        return out

    def get_model_telemetry_turns(
        self,
        roles: tuple[str, ...] = ("leader", "worker", "challenger", "peer", "summarizer"),
    ) -> list[dict[str, Any]]:
        """Fetch lightweight per-turn telemetry rows across all runs in a single SQL query."""
        if not roles:
            return []
        placeholders = ", ".join("?" for _ in roles)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    model_id,
                    latency_ms,
                    cost_usd,
                    prompt_tokens,
                    cached_tokens,
                    completion_tokens,
                    reasoning_tokens,
                    finish_reason
                FROM turns
                WHERE role IN ({placeholders}) AND model_id != ''
                """,
                roles,
            ).fetchall()
        return [dict(row) for row in rows]

    def list_bench_scores(self, scorer_type: str | None = None) -> list[dict[str, Any]]:
        """Return all saved bench_scores rows, optionally filtered by scorer_type."""
        with self._connect() as conn:
            if scorer_type:
                rows = conn.execute(
                    "SELECT * FROM bench_scores WHERE scorer_type = ? ORDER BY id DESC",
                    (scorer_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM bench_scores ORDER BY id DESC"
                ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            try:
                item["metrics"] = json.loads(item["metrics_json"])
            except json.JSONDecodeError:
                item["metrics"] = {}
            out.append(item)
        return out

    def save_turn(
        self,
        turn: TurnRecord,
        input_messages: list[dict[str, Any]] | None = None,
    ) -> None:
        """Persist a single turn record alongside its exact input messages."""
        input_messages_json = json.dumps(input_messages or [], ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO turns (
                    id, run_id, timestamp, iteration, turn_index, agent_name, role,
                    model_id, raw_output, reasoning_content, prompt_tokens,
                    completion_tokens, reasoning_tokens, cached_tokens, cost_usd,
                    latency_ms, tokens_per_sec, challenger_severity,
                    challenger_verdict, phase, round_order_index, provider,
                    finish_reason, input_messages_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn.id,
                    turn.run_id,
                    turn.timestamp,
                    turn.iteration,
                    turn.turn_index,
                    turn.agent_name,
                    turn.role,
                    turn.model_id,
                    turn.raw_output,
                    turn.reasoning_content,
                    turn.prompt_tokens,
                    turn.completion_tokens,
                    turn.reasoning_tokens,
                    turn.cached_tokens,
                    turn.cost_usd,
                    turn.latency_ms,
                    turn.tokens_per_sec,
                    turn.challenger_severity,
                    turn.challenger_verdict,
                    turn.phase,
                    turn.round_order_index,
                    turn.provider,
                    turn.finish_reason,
                    input_messages_json,
                ),
            )

    def save_blackboard(self, run_id: str, state: BlackboardState) -> None:
        """Persist a BlackboardState snapshot for a given iteration."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO blackboard_snapshots (run_id, iteration, state_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    run_id,
                    state.iteration,
                    state.model_dump_json(),
                    utc_now_iso(),
                ),
            )

    def list_runs(self, limit: int = 200) -> list[dict[str, Any]]:
        """Return saved runs ordered from newest to oldest with aggregate speed."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    r.*,
                    (
                        SELECT AVG(t.tokens_per_sec)
                        FROM turns t
                        WHERE t.run_id = r.run_id AND t.tokens_per_sec > 0
                    ) AS avg_tokens_per_sec
                FROM runs r
                ORDER BY r.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["avg_tokens_per_sec"] = float(item["avg_tokens_per_sec"] or 0.0)
            results.append(item)
        return results

    def get_run_details(self, run_id: str) -> dict[str, Any] | None:
        """Return full run metadata, all turns, and all blackboard snapshots."""
        with self._connect() as conn:
            run_row = conn.execute(
                "SELECT * FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                return None

            turn_rows = conn.execute(
                """
                SELECT * FROM turns
                WHERE run_id = ?
                ORDER BY iteration ASC, turn_index ASC, timestamp ASC
                """,
                (run_id,),
            ).fetchall()

            bb_rows = conn.execute(
                """
                SELECT iteration, state_json, created_at
                FROM blackboard_snapshots
                WHERE run_id = ?
                ORDER BY iteration ASC, id ASC
                """,
                (run_id,),
            ).fetchall()

        run_dict = dict(run_row)
        try:
            run_dict["config"] = json.loads(run_dict["config_json"])
        except json.JSONDecodeError:
            run_dict["config"] = {}

        turns = [dict(row) for row in turn_rows]
        blackboards: list[dict[str, Any]] = []
        for row in bb_rows:
            try:
                state = json.loads(row["state_json"])
            except json.JSONDecodeError:
                state = {}
            blackboards.append(
                {
                    "iteration": row["iteration"],
                    "created_at": row["created_at"],
                    "state": state,
                }
            )

        return {
            "run": run_dict,
            "turns": turns,
            "blackboards": blackboards,
            "peer_summary": self.get_peer_summary(run_id),
            "chronicles": self.get_chronicles(run_id),
        }

    def _safe_export_path(self, run_id: str, suffix: str) -> Path:
        """Validate run_id and ensure the resolved export path stays inside exports_dir."""
        if not _SAFE_RUN_ID_RE.fullmatch(run_id):
            raise ValueError(f"Invalid run_id for export: {run_id!r}")
        base_dir = self.exports_dir.resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        out_path = (base_dir / f"run_{run_id}.{suffix}").resolve()
        if not out_path.is_relative_to(base_dir):
            raise ValueError(f"Export path escapes exports directory for run_id: {run_id!r}")
        return out_path

    def export_run_jsonl(self, run_id: str) -> str:
        """Export complete raw run data (metadata, turns, snapshots) to JSONL."""
        out_path = self._safe_export_path(run_id, "jsonl")
        details = self.get_run_details(run_id)
        if details is None:
            raise ValueError(f"Run not found: {run_id}")

        with out_path.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({"record_type": "run", **details["run"]}, ensure_ascii=False) + "\n")
            for turn in details["turns"]:
                record = dict(turn)
                try:
                    record["input_messages"] = json.loads(record.get("input_messages_json", "[]"))
                except json.JSONDecodeError:
                    record["input_messages"] = []
                fh.write(json.dumps({"record_type": "turn", **record}, ensure_ascii=False) + "\n")
            for snap in details["blackboards"]:
                fh.write(
                    json.dumps({"record_type": "blackboard_snapshot", **snap}, ensure_ascii=False)
                    + "\n"
                )
        return str(out_path)

    def export_run_csv(
        self,
        run_id: str,
        include_text: bool = False,
        include_reasoning: bool = False,
        eu_locale: bool = False,
    ) -> str:
        """Export tabular turn telemetry to CSV with 9-decimal cost precision and derived columns."""
        from report import _compute_wall_clock_ms

        out_path = self._safe_export_path(run_id, "csv")
        details = self.get_run_details(run_id)
        if details is None:
            raise ValueError(f"Run not found: {run_id}")

        run_row = details["run"]
        cfg = run_row.get("config") or {}
        is_peer = (
            str(run_row.get("room_mode") or "") == "peer"
            or str(run_row.get("team_mode") or "") == "peer"
        )
        random_seed = cfg.get("random_seed") if isinstance(cfg, dict) else None
        wall_clock_s = _compute_wall_clock_ms(run_row, details["turns"]) / 1000.0

        columns = [
            col
            for col in _CSV_BASE_COLUMNS
            if not (is_peer and col in {"challenger_severity", "challenger_verdict"})
        ]
        if include_text:
            columns.extend(_CSV_TEXT_COLUMNS)
        if include_reasoning:
            columns.extend(_CSV_REASONING_COLUMNS)

        def _fmt(val: float, decimals: int) -> Any:
            rounded = round(val, decimals)
            if eu_locale:
                return f"{rounded:.{decimals}f}".replace(".", ",")
            return rounded

        cum_cost = 0.0
        with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=columns,
                extrasaction="ignore",
                delimiter=";" if eu_locale else ",",
            )
            writer.writeheader()
            for turn in details["turns"]:
                cost = float(turn.get("cost_usd") or 0.0)
                cum_cost += cost
                latency_ms = float(turn.get("latency_ms") or 0.0)
                tps = float(turn.get("tokens_per_sec") or 0.0)
                model_id = str(turn.get("model_id") or "")
                p_tok = int(turn.get("prompt_tokens") or 0)
                c_tok = int(turn.get("completion_tokens") or 0)
                r_tok = int(turn.get("reasoning_tokens") or 0)
                ca_tok = int(turn.get("cached_tokens") or 0)
                row_data: dict[str, Any] = {
                    **turn,
                    "model_short": model_id.split("/", 1)[-1] if model_id else "",
                    "provider": turn.get("provider") or "",
                    "finish_reason": turn.get("finish_reason") or "",
                    "random_seed": random_seed if random_seed is not None else "",
                    "wall_clock_s": _fmt(wall_clock_s, 2),
                    "uncached_prompt_tokens": max(0, p_tok - ca_tok),
                    "visible_output_tokens": max(0, c_tok - r_tok),
                    "total_tokens": p_tok + c_tok,
                    "cost_usd": _fmt(cost, 9),
                    "cum_cost_usd": _fmt(cum_cost, 9),
                    "latency_s": _fmt(latency_ms / 1000.0, 2),
                    "latency_ms": _fmt(latency_ms, 1),
                    "tokens_per_sec": _fmt(tps, 1),
                    "raw_output": _clean_export_text(turn.get("raw_output")),
                }
                sanitized_row = {col: _sanitize_csv_cell(row_data.get(col)) for col in columns}
                writer.writerow(sanitized_row)
        return str(out_path)

    def export_run_report_png(self, run_id: str, fmt: str = "png") -> str:
        """Generate a 2x3 diagnostic report chart PNG/SVG for the given run."""
        from report_charts import generate_run_charts

        if fmt not in {"png", "svg"}:
            raise ValueError(f"Unsupported report chart format: {fmt!r}")
        details = self.get_run_details(run_id)
        if details is None:
            raise ValueError(f"Run not found: {run_id}")
        csv_path = self.export_run_csv(run_id)
        out_path = self._safe_export_path(run_id, f"report.{fmt}")
        title = str(details["run"].get("name") or run_id)
        return generate_run_charts(csv_path, out_path=str(out_path), fmt=fmt, title=title)

    def export_run_markdown(self, run_id: str, include_transcript: bool = False) -> str:
        """Export a human-readable Markdown report with a TL;DR and embedded telemetry chart."""
        from report import build_markdown_report

        out_path = self._safe_export_path(run_id, "md")
        details = self.get_run_details(run_id)
        if details is None:
            raise ValueError(f"Run not found: {run_id}")
        chart_name: str | None = None
        try:
            png_path = Path(self.export_run_report_png(run_id, fmt="png"))
            chart_name = png_path.name
        except Exception as exc:
            _LOGGER.warning("Failed to generate report chart for run %s: %s", run_id, exc)
            chart_name = None
        out_path.write_text(
            build_markdown_report(
                details,
                include_transcript=include_transcript,
                chart_image_name=chart_name,
            ),
            encoding="utf-8",
        )
        return str(out_path)

    def export_run_discussion_markdown(
        self,
        run_id: str,
        agent_filter: str = "All Agents",
    ) -> str:
        """Export a clean, uncollapsed Markdown chat log (all agents or one agent)."""
        from ui.renderers import render_saved_discussion_markdown

        details = self.get_run_details(run_id)
        if details is None:
            raise ValueError(f"Run not found: {run_id}")
        parsed_turns = [TurnRecord.model_validate(t) for t in details["turns"]]
        cleaned = (agent_filter or "All Agents").strip()
        if cleaned and cleaned != "All Agents":
            slug = re.sub(r"[^A-Za-z0-9_-]+", "_", cleaned).strip("_").lower() or "agent"
            suffix = f"chat_{slug}.md"
        else:
            suffix = "discussion.md"
        out_path = self._safe_export_path(run_id, suffix)
        run_name = str(details["run"].get("name") or run_id)
        header = f"# {run_name} (`{run_id}`)\n\n"
        body = render_saved_discussion_markdown(parsed_turns, agent_filter=cleaned or "All Agents")
        out_path.write_text(header + body + "\n", encoding="utf-8")
        return str(out_path)


# Module-level convenience wrappers matching the specification API.
def init_db(db_path: Path | str = DB_PATH) -> None:
    TelemetryStore(db_path=db_path).init_db()


def save_run(config: RunConfig, status: str = "running", db_path: Path | str = DB_PATH) -> None:
    TelemetryStore(db_path=db_path).save_run(config, status=status)


def update_run_stats(run_id: str, db_path: Path | str = DB_PATH, **kwargs: Any) -> None:
    TelemetryStore(db_path=db_path).update_run_stats(run_id, **kwargs)


def save_turn(
    turn: TurnRecord,
    input_messages: list[dict[str, Any]] | None = None,
    db_path: Path | str = DB_PATH,
) -> None:
    TelemetryStore(db_path=db_path).save_turn(turn, input_messages=input_messages)


def save_blackboard(run_id: str, state: BlackboardState, db_path: Path | str = DB_PATH) -> None:
    TelemetryStore(db_path=db_path).save_blackboard(run_id, state)


def list_runs(limit: int = 200, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    return TelemetryStore(db_path=db_path).list_runs(limit=limit)


def get_run_details(run_id: str, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    return TelemetryStore(db_path=db_path).get_run_details(run_id)


def export_run_jsonl(
    run_id: str,
    db_path: Path | str = DB_PATH,
    exports_dir: Path | str = EXPORTS_DIR,
) -> str:
    return TelemetryStore(db_path=db_path, exports_dir=exports_dir).export_run_jsonl(run_id)


def export_run_csv(
    run_id: str,
    include_text: bool = False,
    include_reasoning: bool = False,
    eu_locale: bool = False,
    db_path: Path | str = DB_PATH,
    exports_dir: Path | str = EXPORTS_DIR,
) -> str:
    return TelemetryStore(db_path=db_path, exports_dir=exports_dir).export_run_csv(
        run_id,
        include_text=include_text,
        include_reasoning=include_reasoning,
        eu_locale=eu_locale,
    )
