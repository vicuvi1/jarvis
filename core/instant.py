"""The user's own instant commands.

A sentence Claude answered with the same single tool call, with the same arguments, at least
three times on two days doesn't need Claude: after the user agrees, the router runs that tool by
itself. Only "safe" tools, and only a short answer Jarvis itself wrote (never text from emails or
web pages): anything else goes to Claude as before.

Ideas are in the table instant_ideas, the agreed ones in the setting "instant_commands":
{"is the light on": {"tool": "home__state", "args": {}}}.
"""
import json
import re
import sqlite3
from datetime import date

from core.plugin import ToolResult

SETTING = "instant_commands"
TIMES, DAYS = 3, 2
MAX_WORDS = 14
MAX_ANSWER = 240
MAKE_IT = re.compile(r"^(?:(?:yes|okay|ok)[, ]+)?make (?:it|that|this) instant(?: please)?[.!]*$", re.IGNORECASE)


def plain(text: str) -> str:
    """The sentence in a form that compares: "Is the light on?" -> "is the light on"."""
    return " ".join(re.findall(r"[\w']+", text.lower().replace("’", "'")))


def speakable(result: ToolResult) -> bool:
    return bool(result.content) and not (result.is_error or result.untrusted or result.image) and (
        len(result.content) <= MAX_ANSWER)


def add_table(db: sqlite3.Connection):
    db.execute("CREATE TABLE IF NOT EXISTS instant_ideas (said TEXT PRIMARY KEY, tool TEXT, args TEXT, "
               "times INTEGER, days TEXT, offered INTEGER DEFAULT 0)")


def notice(db: sqlite3.Connection, said: str, ran: list[tuple[str, dict, ToolResult]]):
    """One answer of Claude's: what was asked and which safe tools ran for it."""
    said = plain(said)
    if not said or len(said.split()) > MAX_WORDS:
        return
    if len(ran) != 1 or not speakable(ran[0][2]):
        db.execute("DELETE FROM instant_ideas WHERE said = ?", (said,))
        return
    tool, args = ran[0][0], json.dumps(ran[0][1], sort_keys=True)
    today = date.today().isoformat()
    row = db.execute("SELECT tool, args, times, days FROM instant_ideas WHERE said = ?", (said,)).fetchone()
    if row and row[:2] == (tool, args):
        days = sorted({*json.loads(row[3]), today})
        db.execute("UPDATE instant_ideas SET times = ?, days = ? WHERE said = ?",
                   (row[2] + 1, json.dumps(days), said))
    else:
        db.execute("INSERT OR REPLACE INTO instant_ideas (said, tool, args, times, days) VALUES (?, ?, ?, 1, ?)",
                   (said, tool, args, json.dumps([today])))


def ideas(db: sqlite3.Connection, settings, new_only: bool = False) -> list[dict]:
    """The sentences that could be instant, the most said first. new_only: not offered yet."""
    known = settings.get(SETTING)
    return [{"said": said, "tool": tool, "times": times} for said, tool, times, days, offered in db.execute(
        "SELECT said, tool, times, days, offered FROM instant_ideas ORDER BY times DESC").fetchall()
        if times >= TIMES and len(json.loads(days)) >= DAYS and said not in known and not (new_only and offered)]


def mark_offered(db: sqlite3.Connection, said: str):
    db.execute("UPDATE instant_ideas SET offered = 1 WHERE said = ?", (said,))


def make(db: sqlite3.Connection, settings, said: str) -> bool:
    row = db.execute("SELECT tool, args FROM instant_ideas WHERE said = ?", (plain(said),)).fetchone()
    if row:
        settings.set(SETTING, settings.get(SETTING) | {plain(said): {"tool": row[0], "args": json.loads(row[1])}})
    return bool(row)


def drop(db: sqlite3.Connection, settings, said: str):
    """Claude answers it again, and it isn't offered a second time."""
    settings.set(SETTING, {key: value for key, value in settings.get(SETTING).items() if key != plain(said)})
    mark_offered(db, plain(said))


def forget(db: sqlite3.Connection, sentences: list[str]):
    """The user deleted these words from the talk log."""
    db.executemany("DELETE FROM instant_ideas WHERE said = ?", [(plain(text),) for text in sentences])
