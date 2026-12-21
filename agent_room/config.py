"""Configuration constants and environment loading for Agent Room."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent

# Load .env from agent_room/ first, then fall back to repository root.
load_dotenv(APP_DIR / ".env", override=False)
load_dotenv(REPO_ROOT / ".env", override=False)

APP_TITLE = "Agent Room"
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")

DEFAULT_MODELS: list[str] = [
    "qwen/qwen3.8-flash",
    "moonshotai/kimi-k2.7-code",
    "google/gemini-2.5-flash",
    "deepseek/deepseek-chat",
]

DEFAULT_LEADER_MODEL = "google/gemini-2.5-flash"
DEFAULT_WORKER_1_MODEL = "qwen/qwen3.8-flash"
DEFAULT_WORKER_2_MODEL = "moonshotai/kimi-k2.7-code"
DEFAULT_CHALLENGER_MODEL = "deepseek/deepseek-chat"

DEFAULT_MAX_ITERATIONS = 5
MAX_ITERATIONS_LIMIT = 100
DEFAULT_MAX_WORKERS = 3
MIN_WORKERS_LIMIT = 1
MAX_WORKERS_LIMIT = 5
DEFAULT_DISCUSSION_ROUNDS = 1
MAX_DISCUSSION_ROUNDS = 3
DEFAULT_MAX_BUDGET_USD = 0.50
DEFAULT_TIMEOUT_SECONDS = 90.0
LLM_MAX_RETRIES = 3
LLM_RETRY_BASE_DELAY_SECONDS = 1.0
MAX_CONTEXT_CHARS_PER_TURN = 6000
MAX_BLACKBOARD_ITEMS = 12
DEFAULT_TEMPERATURE = 0.7
CHALLENGER_TEMPERATURE = 0.4
LEADER_TEMPERATURE = 0.5

_raw_db_path = os.getenv("AGENT_ROOM_DB_PATH", "runs.db")
DB_PATH: Path = (
    Path(_raw_db_path)
    if Path(_raw_db_path).is_absolute()
    else APP_DIR / _raw_db_path
)
EXPORTS_DIR: Path = APP_DIR / "exports"

# Optional attribution headers recommended by OpenRouter.
OPENROUTER_HEADERS: dict[str, str] = {
    "HTTP-Referer": os.getenv("OPENROUTER_SITE_URL", "http://localhost:7860"),
    "X-Title": os.getenv("OPENROUTER_APP_TITLE", APP_TITLE),
}

# Dark technical lab palette (mirrored from .agents/blueprint/STYLE_GUIDE.md).
ROLE_COLORS: dict[str, str] = {
    "leader": "#38bdf8",
    "worker": "#a78bfa",
    "challenger": "#fb7185",
    "peer": "#2dd4bf",
    "summarizer": "#34d399",
    "human": "#fbbf24",
    "system": "#64748b",
    "error": "#ef4444",
}

SEVERITY_COLORS: dict[int, str] = {
    1: "#22c55e",
    2: "#84cc16",
    3: "#f59e0b",
    4: "#f97316",
    5: "#ef4444",
}

VERDICT_COLORS: dict[str, str] = {
    "APPROVE": "#22c55e",
    "REVISE": "#f59e0b",
    "REJECT": "#ef4444",
}

COMPARE_COLORS: list[str] = [
    "#38bdf8",
    "#a78bfa",
    "#22c55e",
    "#f59e0b",
    "#fb7185",
]


def get_openrouter_api_key() -> str:
    """Return the current OpenRouter API key from environment."""
    return os.getenv("OPENROUTER_API_KEY", "").strip()
