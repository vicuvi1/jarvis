"""App settings stored in SQLite, and reading API keys from the environment."""
import json
import os
import sqlite3
import winreg
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
LOG_DIR = PROJECT_DIR / "logs"

DEFAULTS = {
    "input_device": None,
    "stt": "whisper-small.en",
    "gain": "auto",
}


class Settings:
    """Key/value settings in data/jarvis.db. Values are stored as JSON."""

    def __init__(self, path: Path = DATA_DIR / "jarvis.db"):
        path.parent.mkdir(exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        self.db.commit()

    def get(self, key: str):
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else DEFAULTS.get(key)

    def set(self, key: str, value):
        self.db.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value))
        )
        self.db.commit()

    def all(self) -> dict:
        return {key: self.get(key) for key in DEFAULTS}


def env_var(name: str) -> str | None:
    """Read an environment variable, falling back to the user's saved Windows variables.

    `setx` saves to the registry but only programs started afterwards see it, so a Jarvis
    started from an old Explorer or terminal would otherwise miss a freshly set key.
    """
    value = os.environ.get(name)
    if value:
        return value
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            return winreg.QueryValueEx(key, name)[0] or None
    except OSError:
        return None
