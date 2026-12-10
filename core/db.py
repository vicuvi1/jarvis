"""The app's SQLite database: settings, conversation history, tool-call log, latency."""
import json
import sqlite3
import time
from pathlib import Path

from core.paths import DATA_DIR

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY, ts REAL, role TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY, ts REAL, plugin TEXT, tool TEXT, args TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS latency (
    id INTEGER PRIMARY KEY, ts REAL, stt TEXT, stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER
);
"""


def connect(path: Path = DATA_DIR / "jarvis.db") -> sqlite3.Connection:
    """Open the database (creating it and its tables if needed). Safe to share between threads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.executescript(SCHEMA)
    return db


def add_history(db: sqlite3.Connection, role: str, text: str):
    db.execute("INSERT INTO history (ts, role, text) VALUES (?, ?, ?)", (time.time(), role, text))


def recent_history(db: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """The last `limit` chat messages, oldest first."""
    rows = db.execute(
        "SELECT ts, role, text FROM history ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(zip(("ts", "role", "text"), row, strict=True)) for row in reversed(rows)]


def recent_tool_calls(db: sqlite3.Connection, limit: int = 50) -> list[dict]:
    rows = db.execute(
        "SELECT ts, plugin, tool, args, status FROM tool_calls ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(zip(("ts", "plugin", "tool", "args", "status"), row, strict=True)) for row in rows]


def log_tool_call(db: sqlite3.Connection, plugin: str, tool: str, args: dict, status: str):
    db.execute(
        "INSERT INTO tool_calls (ts, plugin, tool, args, status) VALUES (?, ?, ?, ?, ?)",
        (time.time(), plugin, tool, json.dumps(args), status),
    )
