"""Taking back what the user just did in the talk log (Ctrl+Z).

Before each change the page asks one of the functions here how to put things back, and adds that to
its Steps. All of it is only in memory: a deleted turn leaves the disk at once, and after
DELETED_SECS it leaves the memory too, with every older step on that turn: those hold its words as
well. Then nothing can bring it back.
"""
import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from core import instant
from core.talk_log import YOU_MARKED, YOUR_NOTE, rows_of
from core.turns import recording_path

KEPT_STEPS = 50
DELETED_SECS = 60
WORDS = ("heard", "text", "reply", "actions", "error", "text_kept", "starred", "rating", "note", "reviewed", "hint_off")


class Steps:
    """What can be taken back, the newest last."""

    def __init__(self):
        self.steps: list[dict] = []

    def add(self, what: str, ids: list[int], put_back: Callable[[], None], secs: float | None = None):
        """what: "the star on 3 turns". secs: how long it can be taken back (None: until Jarvis closes)."""
        self.steps = [*self.steps, {"what": what, "ids": ids, "put_back": put_back,
                                    "until": time.time() + secs if secs else None}][-KEPT_STEPS:]
        if secs:
            timer = threading.Timer(secs, self.drop_old)
            timer.daemon = True
            timer.start()

    def drop_old(self):
        kept, deleted = [], set()
        for step in reversed(self.steps):
            if step["until"] and step["until"] <= time.time():
                deleted.update(step["ids"])
            elif not deleted.intersection(step["ids"]):
                kept.append(step)
        self.steps = kept[::-1]

    def forget(self):
        """The user deleted words for good somewhere else: no older step may bring them back."""
        self.steps = []

    def take_back(self) -> dict | None:
        """Undo the newest step; {what, ids} of it, or None when there is nothing."""
        self.drop_old()
        if not self.steps:
            return None
        step = self.steps.pop()
        step["put_back"]()
        return {"what": step["what"], "ids": step["ids"]}


def marks(db: sqlite3.Connection, ids: list[int], *columns: str) -> Callable[[], None]:
    """How these columns of the turns are now, with the user's own entries in the mistakes report."""
    turns = rows_of(db, ids, ", ".join((*columns, "id")))
    entries = [entry for entry in mistakes_of(db, ids) if entry[2] in (YOUR_NOTE, YOU_MARKED)]

    def put_back():
        db.executemany(f"UPDATE turns SET {' = ?, '.join(columns)} = ? WHERE id = ?", turns)
        db.executemany("DELETE FROM mistakes WHERE turn_id = ? AND kind IN (?, ?)",
                       [(turn[-1], YOUR_NOTE, YOU_MARKED) for turn in turns])
        insert_mistakes(db, entries)
    return put_back


def reviews(db: sqlite3.Connection, ids: list[int] | None) -> Callable[[], None]:
    """Which of these turns (None: all) are reviewed now, with their entries in the report."""
    inside = []
    if ids is None:
        ids = [one for (one,) in db.execute("SELECT id FROM turns")]
        inside = db.execute("SELECT key FROM problems WHERE reviewed IS NULL").fetchall()
    turns = rows_of(db, ids, "reviewed, id")
    entries = db.execute("SELECT reviewed, turn_id, kind, id FROM mistakes").fetchall()

    def put_back():
        db.executemany("UPDATE turns SET reviewed = ? WHERE id = ?", turns)
        # by turn and kind, because an entry that came back has a new number; a wish has no turn
        db.executemany("UPDATE mistakes SET reviewed = ? WHERE turn_id IS ? AND kind = ? AND (turn_id NOT NULL OR id = ?)", entries)
        db.executemany("UPDATE problems SET reviewed = NULL WHERE key = ?", inside)
    return put_back


def whole_turns(db: sqlite3.Connection, folder: Path, ids: list[int]) -> Callable[[], None]:
    """Everything that deleting these turns takes away: words, marks, report entries, recordings."""
    put_marks_back = marks(db, ids, *WORDS)
    entries = mistakes_of(db, ids)
    said = {instant.plain(text) for (text,) in rows_of(db, ids, "text") if text}
    ideas = [row for row in db.execute("SELECT * FROM instant_ideas").fetchall() if row[0] in said]
    recordings = {path: path.read_bytes() for one in ids if (path := recording_path(folder, one)).exists()}

    def put_back():
        put_marks_back()
        insert_mistakes(db, entries)
        db.executemany("INSERT OR IGNORE INTO instant_ideas VALUES (?, ?, ?, ?, ?, ?)", ideas)
        for path, sound in recordings.items():
            path.write_bytes(sound)
    return put_back


def correction(settings, before: list[dict], learned: dict) -> Callable[[], None]:
    """The correction goes, and the one it replaced comes back. before: the corrections until then."""
    replaced = [one for one in before if one["heard"].lower() == learned["heard"].lower()]

    def put_back():
        now = settings.get("corrections")
        if learned in now:
            settings.set("corrections", [*(one for one in now if one != learned), *replaced])
    return put_back


def instant_command(settings, said: str) -> Callable[[], None]:
    """Claude answers this sentence again; it can still be offered."""
    def put_back():
        settings.set(instant.SETTING, {key: value for key, value in settings.get(instant.SETTING).items()
                                       if key != instant.plain(said)})
    return put_back


def mistakes_of(db: sqlite3.Connection, ids: list[int]) -> list[tuple]:
    return db.execute("SELECT ts, turn_id, kind, detail, said, answered_by, actions, reply, reviewed FROM mistakes "
                      "WHERE turn_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)).fetchall()


def insert_mistakes(db: sqlite3.Connection, entries: list[tuple]):
    """They get new numbers: a newer entry may have taken the old one."""
    db.executemany("INSERT OR REPLACE INTO mistakes (ts, turn_id, kind, detail, said, answered_by, actions, "
                   "reply, reviewed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", entries)
