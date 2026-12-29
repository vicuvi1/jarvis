"""Everything that goes wrong inside Jarvis, kept until somebody has looked at it.

The talk log knows what went wrong in a conversation (core/mistakes.py). This is the rest:
every warning and error of the program itself, of the libraries it uses, of its window and of
its background jobs, and every action that failed. The same problem is one row in the table
`problems` with how often it happened, first and last, and in which build. One that comes back
after it was reviewed is open again and marked: the fix didn't work.

Nothing is saved in private chat. Keys, email addresses and the Windows user name are taken
out, and with "Keep history" off only the place and the kind of error stay.
"""
import faulthandler
import logging
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import traceback
from pathlib import Path

from loguru import logger

from core.build import build_id
from core.log import keep_log
from core.privacy import without_private

ERROR, WARNING, ACTION = "error", "warning", "action"
MAX_WHAT = 500
CRASH_LOG_BYTES = 1_000_000
TRACE_LINES = 25
SHOWN = 25
EVERY_SECS = 1.0
# What libraries say about a font or a word they read a little differently: nothing went wrong.
HARMLESS = re.compile(r"phonemizer:_resume\|words count mismatch|fontTools\S*\|.* NOT subset; don't know how")
NUMBERS = re.compile(r"0x[0-9a-f]+|\d+", re.IGNORECASE)

SAVE = """
INSERT INTO problems (key, kind, place, what, trace, first, last, times, build)
VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
ON CONFLICT (key) DO UPDATE SET
    times = CASE WHEN reviewed IS NULL THEN times + 1 ELSE 1 END,
    first = CASE WHEN reviewed IS NULL THEN first ELSE excluded.first END,
    came_back = came_back OR reviewed IS NOT NULL,
    reviewed = NULL, last = excluded.last, build = excluded.build,
    what = excluded.what, trace = excluded.trace
"""


def save(db: sqlite3.Connection, kind: str, place: str, what: str, trace: str = "", ts: float | None = None):
    """One more time that this happened. Numbers don't make it another problem ("task 12", "task 13")."""
    what = without_private(what.strip())[:MAX_WHAT]
    now = ts or time.time()
    db.execute(SAVE, (f"{kind}|{place}|{NUMBERS.sub('#', what)}", kind, place, what, without_private(trace), now, now, build_id()))


def of_record(record: dict, words: bool) -> tuple:
    """(kind, place, what, trace, time) of one log line. words: whether its text may be kept."""
    kind = ERROR if record["level"].no >= logging.ERROR else WARNING
    exception = record["exception"]
    trace, name = "", ""
    if exception and exception.type:
        name = exception.type.__name__
        lines = "".join(traceback.format_exception(*exception)).splitlines()
        if not words:
            lines = [line for line in lines if line.startswith("  File ")]
        trace = "\n".join(lines[-TRACE_LINES:])
    what = f"{record['message']} {f'({name})' if name else ''}" if words else name or "Details not kept."
    return kind, f"{record['name']}:{record['function']}", what, trace, record["time"].timestamp()


class ProblemLog:
    """Saves warnings and errors from the log in the database, in a thread of its own, so nobody
    who logs something waits for the disk."""

    def __init__(self, db: sqlite3.Connection, settings):
        self.db = db
        self.settings = settings
        self.waiting: queue.Queue = queue.Queue()
        self.sink = logger.add(self.take, level="WARNING", filter=keep_log)
        threading.Thread(target=self.save_all, daemon=True).start()

    def take(self, message):
        record = message.record
        if not HARMLESS.match(f"{record['name']}:{record['function']}|{record['message']}"):
            self.waiting.put(of_record(record, self.settings.get("keep_history")))

    def save_all(self):
        while (problem := self.waiting.get()) is not None:
            try:
                save(self.db, *problem)
            except sqlite3.Error as error:
                print(f"A problem couldn't be saved: {error}", file=sys.stderr or sys.__stderr__)
            finally:
                self.waiting.task_done()
        self.waiting.task_done()

    def close(self):
        """Everything logged so far is saved before Jarvis closes."""
        logger.remove(self.sink)
        self.waiting.put(None)
        self.waiting.join()


class FromLibraries(logging.Handler):
    """Hands what libraries log with Python's own logging to our log."""

    def emit(self, record: logging.LogRecord):
        place = {"name": record.name, "function": record.funcName or "", "line": record.lineno}
        logger.patch(lambda ours: ours.update(place)).opt(exception=record.exc_info).log(
            "ERROR" if record.levelno >= logging.ERROR else "WARNING", "{}", without_private(record.getMessage()))


def keep_the_end(path: Path, most: int = CRASH_LOG_BYTES):
    """Cut a file that grew past most down to its last part, from a whole line on."""
    if path.is_file() and path.stat().st_size > most:
        with open(path, "rb") as file:
            file.seek(-most // 2, os.SEEK_END)
            end = file.read().partition(b"\n")[2]
        path.write_bytes(end)


def catch_everything(folder: Path):
    """What would otherwise vanish in the installed app, which has no console: libraries' warnings,
    errors nobody caught, and a crash of Python itself (logs/crash.log)."""
    logging.basicConfig(handlers=[FromLibraries()], level=logging.WARNING, force=True)

    def uncaught(kind, error, trace):
        if not issubclass(kind, KeyboardInterrupt):
            logger.opt(exception=(kind, error, trace)).error("Nobody caught this error")

    sys.excepthook = uncaught
    threading.excepthook = lambda args: uncaught(args.exc_type, args.exc_value, args.exc_traceback)
    folder.mkdir(parents=True, exist_ok=True)
    keep_the_end(folder / "crash.log")
    crash_file = open(folder / "crash.log", "a", encoding="utf-8")  # noqa: SIM115 - open as long as Jarvis runs
    faulthandler.enable(crash_file)


def open_problems(db: sqlite3.Connection, limit: int = SHOWN) -> list[dict]:
    """Errors first, then failed actions, then warnings; the most frequent first."""
    names = ("kind", "place", "what", "trace", "first", "last", "times", "build", "came_back")
    rows = db.execute(f"SELECT {', '.join(names)} FROM problems WHERE reviewed IS NULL "
                      "ORDER BY CASE kind WHEN 'error' THEN 0 WHEN 'action' THEN 1 ELSE 2 END, times DESC, last DESC "
                      "LIMIT ?", (limit,)).fetchall()
    return [dict(zip(names, row, strict=True)) for row in rows]


def count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM problems WHERE reviewed IS NULL").fetchone()[0]


def report(db: sqlite3.Connection) -> list[str]:
    """The open problems as lines of the mistakes report."""
    found = open_problems(db)
    if not found:
        return []
    total = count(db)
    lines = [f"## Problems inside Jarvis: {total}", ""]
    if total > len(found):
        lines += [f"The {len(found)} that matter most.", ""]
    for one in found:
        times = "once" if one["times"] == 1 else f"{one['times']} times"
        last = time.strftime("%Y-%m-%d %H:%M", time.localtime(one["last"]))
        back = ", CAME BACK after it was reviewed" if one["came_back"] else ""
        lines.append(f"- {one['kind']} in {one['place']}, {times}, last {last}, build {one['build']}{back}: {one['what']}")
        if one["trace"]:
            lines += ["", "  ```", *(f"  {line}" for line in one["trace"].splitlines()), "  ```", ""]
    return [*lines, ""]


def review(db: sqlite3.Connection, now: float) -> int:
    return db.execute("UPDATE problems SET reviewed = ? WHERE reviewed IS NULL", (now,)).rowcount


def forget_words(db: sqlite3.Connection):
    """The user deleted the talk log's words: an error's text can quote them too."""
    db.execute("UPDATE problems SET what = 'Details deleted.', trace = ''")
