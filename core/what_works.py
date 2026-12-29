"""What works, what doesn't and what isn't connected (Settings > What works). Only from what really
happened: the last time a tool of it ran, or the last Test. Never "works" because it is only switched on."""
import sqlite3
import time
from datetime import datetime

from core.failures import REASONS

# (key, the plugins behind it, name, what it is for)
ABILITIES = (
    ("google", ("google",), "Google Calendar and Gmail", "Your events and email"),
    ("todo", ("todo",), "Todoist", "Your to-do list"),
    ("weather", ("weather",), "Weather", "Your city"),
    ("telegram", ("telegram",), "Telegram", "Ask Jarvis from your phone"),
    ("phone", ("phone",), "Phone notifications (ntfy)", "Timers and finished tasks on your phone"),
    ("companion", ("companion",), "Phone app", "Jarvis's own page on your phone"),
    ("media", ("media",), "Music", "Plays songs, pauses and skips"),
    ("calls", ("calls",), "Calls", "Rings people on Viber, WhatsApp or by phone"),
    ("system", ("system", "windows"), "Apps, windows and volume", "Opens and closes them"),
    ("timers", ("timers",), "Timers, alarms and reminders", "Also while the window is closed"),
    ("web", ("web",), "Web search", "Looks things up online"),
    ("screen", ("screen",), "Your screen", "Looks at it when you ask"),
    ("files", ("files",), "Your files", "Finds and reads them"),
    ("documents", ("documents",), "New files", "PDF, Word, Excel and slides"),
    ("tasks", ("tasks",), "Background tasks", "Longer jobs while you go on"),
    ("notes", ("notes",), "Notes", "Writes them down and finds them"),
    ("money", ("money",), "Finance Helper", "Write down what you spend by voice"),
    ("notion", ("notion",), "Notion", "Save notes there"),
    ("lights", ("lights",), "Home Assistant", "Your lights and plugs"),
)
LOOK_BACK_SECS = 30 * 86400
# The request was wrong or the answer was old, not the ability broken.
NOT_BROKEN = {"not_found", "refused", "stale", "no_location", "unknown_place", "ambiguous_location", "unknown_app",
              "not_open", "not_verified", "sign_in_pending"}


def when(at: float, now: float | None = None) -> str:
    """ "today at 14:05", "yesterday at 09:10", "on 24 December" """
    then, today = datetime.fromtimestamp(at), datetime.fromtimestamp(now or time.time()).date()
    days = (today - then.date()).days
    if days < 1:
        return f"today at {then:%H:%M}"
    return f"yesterday at {then:%H:%M}" if days == 1 else f"on {then.day} {then:%B}"


def last_uses(db: sqlite3.Connection | None, now: float | None = None) -> dict[str, dict]:
    """The newest real use of each plugin: {plugin: {"ok", "at", "why"}}. Tools say themselves whether they
    worked; an instant answer (table turns) counts as a use that worked, unless it is an apology ("I couldn't
    find that", "I pressed play, but nothing started")."""
    if db is None:
        return {}
    since = (now or time.time()) - LOOK_BACK_SECS
    found: dict[str, dict] = {}
    for plugin, status, reason, at in db.execute(
            "SELECT plugin, status, reason, ts FROM tool_calls WHERE ts > ? AND status IN "
            "('ok', 'empty', 'unverified', 'error') ORDER BY id", (since,)):
        if status == "error" and reason in NOT_BROKEN:
            continue
        found[plugin] = {"ok": status != "error", "at": at, "why": reason or ""}
    for who, at in db.execute("SELECT answered_by, MAX(ts) FROM turns WHERE ts > ? AND error IS NULL "
                              "AND answered_by LIKE 'instant: %' AND COALESCE(reply, '') NOT LIKE 'I %' GROUP BY answered_by", (since,)):
        plugin = who.removeprefix("instant: ")
        if at > found.get(plugin, {"at": 0})["at"]:
            found[plugin] = {"ok": True, "at": at, "why": ""}
    return found


def newest_use(db: sqlite3.Connection | None) -> dict[str, float]:
    """When each plugin was last asked for something, worked or not, as far back as the logs go (90 days)."""
    if db is None:
        return {}
    tools = dict(db.execute("SELECT plugin, MAX(ts) FROM tool_calls GROUP BY plugin"))
    for who, at in db.execute("SELECT answered_by, MAX(ts) FROM turns WHERE answered_by LIKE 'instant: %' GROUP BY answered_by"):
        plugin = who.removeprefix("instant: ")
        tools[plugin] = max(at, tools.get(plugin, 0))
    return tools


def verdict(uses: list[dict], test: dict | None, name: str, now: float | None = None) -> tuple[str, str]:
    """("works" | "trouble" | "untried", the sentence) from the last uses and the last Test."""
    seen = [*uses, *([test | {"why": "", "test": True}] if test else [])]
    if not seen:
        return "untried", "Ready, not used yet"
    last = max(seen, key=lambda one: one["at"])
    if last["ok"]:
        return "works", f"{'Tested' if last.get('test') else 'Worked'} {when(last['at'], now)}"
    reason = REASONS.get(last["why"])
    why = reason.say.format_map(Names(name)) if reason else ""
    return "trouble", f"Failed {when(last['at'], now)}" + (f". {why}" if why else "")


class Names(dict):
    """The words a reason's sentence leaves open, filled with the ability's own name."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name

    def __missing__(self, key: str) -> str:
        return self.name if key in ("service", "name") else "it"
