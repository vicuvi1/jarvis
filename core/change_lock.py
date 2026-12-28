"""One lock for whatever replaces a part of Jarvis: an official update, or a change Growth switches on.

It is a small file with its owner and the time it was taken, in the folder where Growth keeps its versions.
Whoever has it may go on; the other one waits. A lock older than ten minutes was left by something that
crashed and is taken over. The time is handed in, so tests choose it.
"""
import contextlib
import json
from pathlib import Path

from core import paths

LOCK_SECS = 600
NAME = "change.lock"
UPDATE, GROWTH = "update", "growth"


def folder() -> Path:
    return paths.DATA_DIR / "growth" / "versions"


def _read(path: Path) -> dict | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if type(found) is dict else None


def _fresh(held: dict | None, now: float) -> bool:
    ts = held.get("ts") if held else None
    return type(ts) in (int, float) and now - LOCK_SECS <= ts <= now + LOCK_SECS


def take(owner: str, now: float, where: Path | None = None) -> bool:
    """True when `owner` has the lock now. Taking it again changes nothing."""
    if type(owner) is not str or not owner:
        raise ValueError("A lock needs an owner.")
    where = where or folder()
    path = where / NAME
    held = _read(path)
    if held and held.get("owner") == owner:
        return True
    if path.exists():
        if _fresh(held, now):
            return False
        with contextlib.suppress(OSError):
            path.unlink()
    try:
        where.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as file:
            file.write(json.dumps({"owner": owner, "ts": now}))
    except OSError:
        return False
    return True


def keep(owner: str, now: float, where: Path | None = None) -> bool:
    """The owner is still at work: the ten minutes start again. False when somebody else has the lock."""
    path = (where or folder()) / NAME
    if (_read(path) or {}).get("owner") != owner:
        return False
    try:
        path.write_text(json.dumps({"owner": owner, "ts": now}), encoding="utf-8")
    except OSError:
        return False
    return True


def give_back(owner: str, where: Path | None = None) -> bool:
    path = (where or folder()) / NAME
    if (_read(path) or {}).get("owner") != owner:
        return False
    with contextlib.suppress(OSError):
        path.unlink()
    return not path.exists()


def holder(now: float, where: Path | None = None) -> str:
    """Who has the lock at this moment, or "" when nobody does."""
    held = _read((where or folder()) / NAME)
    return str(held.get("owner") or "") if _fresh(held, now) else ""
