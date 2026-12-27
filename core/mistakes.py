"""The mistakes database: what went wrong and what could be better, kept until somebody has
looked at it.

The talk log finds problems in the turns (find_problems, plain rules, no AI). collect() copies
each one into the table `mistakes`, once, and adds commands that went to Claude but could have
been instant. add_idea() saves what the user wished for, or asked for and Jarvis has no way to
do. report() turns the open ones into a text, grouped by
kind and the most frequent first, with the problems inside the program (core/problems.py), to hand
to whoever improves Jarvis. review() closes them, so
the next report only holds new mistakes.
"""
import json
import sqlite3
import time
from difflib import SequenceMatcher

from core import problems
from core.turns import SHORT_ANSWER, is_slow, recent_turns, slow_reason

IDEA, COULD_BE_INSTANT = "Idea", "Could be instant"
IMPROVEMENTS = (IDEA, COULD_BE_INSTANT)
INSTANT_PLUGINS = ("media", "system", "timers", "notes", "clock", "weather", "windows")
SHORT_COMMAND_WORDS = 8
SETTLED_SECS = 120
SAME_SENTENCE = 0.85
CORRECTED, REPEATED = "You corrected it", "You repeated it"
EXAMPLES = 8
MAX_REPLY_LENGTH = 200
RECHECK_SECS = 14 * 86400


def add_idea(db: sqlite3.Connection, said: str, idea: str):
    db.execute("INSERT INTO mistakes (ts, kind, detail, said, actions) VALUES (?, ?, ?, ?, '[]')",
               (time.time(), IDEA, idea, said))


def could_be_instant(turn: dict) -> str | None:
    """A short command that Claude answered with one simple action: a rule could do it at once."""
    actions = turn["actions"]
    by_rule = (turn["answered_by"] or "").startswith("instant")
    if SHORT_ANSWER.fullmatch(turn["text"] or ""):
        return None
    if by_rule or len(actions) != 1 or len((turn["text"] or "").split()) > SHORT_COMMAND_WORDS:
        return None
    name = actions[0]["name"]
    if actions[0]["status"] == "error" or name.split("__")[0] not in INSTANT_PLUGINS:
        return None
    secs = f" It took {turn['audio_ms'] / 1000:.1f} s." if turn["audio_ms"] else ""
    return f"Claude only had to call {name}.{secs}"


def collect(db: sqlite3.Connection, now: float | None = None) -> None:
    """Save the problems of every finished turn that was not looked at yet. Turns of the last
    two minutes wait: what the user says next can still show that an answer was wrong."""
    now = now or time.time()
    last = db.execute("SELECT MAX(turn_id) FROM mistakes_seen").fetchone()[0] or 0
    waiting = db.execute("SELECT COUNT(*) FROM turns WHERE id > ?", (last,)).fetchone()[0]
    settled = [turn for turn in recent_turns(db, waiting, now=now)
               if turn["id"] > last and turn["ts"] < now - SETTLED_SECS]
    for turn in reversed(settled):
        if turn["how"] == "jarvis":
            continue
        found = [
            problem for problem in turn["problems"]
            if not (turn["how"] == "typed" and problem["kind"] in (CORRECTED, REPEATED))
        ]
        slow_command = could_be_instant(turn)
        if slow_command:
            found.append({"kind": COULD_BE_INSTANT, "text": slow_command})
        for problem in found:
            _save(db, turn, problem["kind"], problem["text"])
    if settled:
        db.execute("DELETE FROM mistakes_seen")
        db.execute("INSERT INTO mistakes_seen VALUES (?)", (settled[0]["id"],))


def _save(db: sqlite3.Connection, turn: dict, kind: str, detail: str, reviewed: float | None = None):
    actions = [{"name": action["name"], "args": action["args"], "status": action["status"]}
               for action in turn["actions"]]
    db.execute(
        "INSERT OR IGNORE INTO mistakes (ts, turn_id, kind, detail, said, answered_by, "
        "actions, reply, reviewed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (turn["ts"], turn["id"], kind, detail, turn["text"], turn["answered_by"],
         json.dumps(actions), turn["reply"], reviewed))


def recheck_slow(db: sqlite3.Connection, now: float) -> int:
    """Until 2026-12-27 "Slow" went by the first sound, so a quick acknowledgement hid a slow
    answer. This looks once more at the turns of the last two weeks that collect() already
    passed and adds the missing "Slow" entries; older turns keep what they had. A turn the user
    already closed gets its entry closed too, turns without words are left alone, and running it
    again adds nothing. Returns how many it added."""
    last = db.execute("SELECT MAX(turn_id) FROM mistakes_seen").fetchone()[0] or 0
    since = now - RECHECK_SECS
    recent = db.execute("SELECT COUNT(*) FROM turns WHERE id >= (SELECT MIN(id) FROM turns "
                        "WHERE ts >= ?)", (since,)).fetchone()[0]
    have = {turn_id for turn_id, in db.execute("SELECT turn_id FROM mistakes WHERE kind = 'Slow'")}
    added = 0
    for turn in recent_turns(db, recent, now=now):
        if (turn["id"] > last or turn["ts"] < since or turn["how"] == "jarvis" or turn["id"] in have
                or turn["text_kept"] == 0 or not is_slow(turn)):
            continue
        _save(db, turn, "Slow", slow_reason(turn), turn["reviewed"])
        added += 1
    return added


def repeated(db: sqlite3.Connection, since: float) -> list[str]:
    """Sentences Jarvis got wrong at least twice since then, newest first: the user corrected
    it, or had to say it again to Claude."""
    collect(db)
    rows = db.execute(
        "SELECT said FROM mistakes WHERE ts >= ? AND said IS NOT NULL AND (kind = ? OR "
        "(kind = ? AND answered_by NOT LIKE 'instant%')) ORDER BY id DESC",
        (since, CORRECTED, REPEATED)).fetchall()
    found = []
    for index, (said,) in enumerate(rows):
        alike = [other for (other,) in rows[index + 1:] if same_sentence(said, other)]
        if alike and not any(same_sentence(said, other) for other in found):
            found.append(said)
    return found


def same_sentence(one: str, other: str) -> bool:
    return SequenceMatcher(None, one.lower(), other.lower()).ratio() >= SAME_SENTENCE


def counts(db: sqlite3.Connection) -> list[tuple[str, int]]:
    """How many open entries there are of each kind, the most frequent first."""
    collect(db)
    return db.execute("SELECT kind, COUNT(*) FROM mistakes WHERE reviewed IS NULL "
                      "GROUP BY kind ORDER BY 2 DESC, kind").fetchall()


def report(db: sqlite3.Connection, lessons: list[str] = ()) -> str:
    """The open entries as text, mistakes first, with the newest examples of each kind."""
    found = sorted(counts(db), key=lambda entry: entry[0] in IMPROVEMENTS)
    lines = ["# Jarvis: what went wrong and what could be better", ""]
    inside = problems.report(db)
    if not found and not inside:
        lines.append("Nothing new.")
    for kind, count in found:
        group = "To improve" if kind in IMPROVEMENTS else "Went wrong"
        lines += [f"## {group}: {kind}: {count}", ""]
        rows = db.execute(
            "SELECT ts, said, detail, answered_by, actions, reply FROM mistakes "
            "WHERE kind = ? AND reviewed IS NULL ORDER BY id DESC LIMIT ?", (kind, EXAMPLES))
        for ts, said, detail, answered_by, actions, reply in rows:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
            lines.append(f"- {when}, you said: {said or '(nothing understood)'}")
            lines.append(f"  - {'To improve' if kind in IMPROVEMENTS else 'Problem'}: {detail}")
            for action in json.loads(actions):
                lines.append(f"  - Action: {action['name']} {json.dumps(action['args'])} "
                             f"({action['status']})")
            if reply:
                lines.append(f"  - {answered_by or 'Jarvis'} answered: {reply[:MAX_REPLY_LENGTH]}")
        lines.append("")
    lines += inside
    good = db.execute("SELECT text, reply FROM turns WHERE rating = 1 AND text IS NOT NULL "
                      "ORDER BY id DESC LIMIT ?", (EXAMPLES,)).fetchall()
    if good:
        lines += ["## The user liked these: keep them as they are", ""]
        lines += [f"- “{said}” → {(reply or '')[:MAX_REPLY_LENGTH]}" for said, reply in good] + [""]
    if lessons:
        lines += ["## Lessons the user already taught", "", *(f"- {text}" for text in lessons)]
    return "\n".join(lines).rstrip() + "\n"


def review(db: sqlite3.Connection, turns: list[int] | None = None) -> int:
    """Close every open entry, or those of some turns: the next report leaves them out, and the talk
    log shows those turns as done. Nothing is deleted."""
    now = time.time()
    if turns is None:
        db.execute("UPDATE turns SET reviewed = ? WHERE reviewed IS NULL AND ts < ?", (now, now - SETTLED_SECS))
        return problems.review(db, now) + db.execute(
            "UPDATE mistakes SET reviewed = ? WHERE reviewed IS NULL", (now,)).rowcount
    collect(db)
    db.executemany("UPDATE turns SET reviewed = ? WHERE id = ?", [(now, int(turn_id)) for turn_id in turns])
    return sum(db.execute("UPDATE mistakes SET reviewed = ? WHERE reviewed IS NULL AND turn_id = ?",
                          (now, int(turn_id))).rowcount for turn_id in turns)


def open_again(db: sqlite3.Connection, turns: list[int]):
    """The user isn't done with these after all."""
    db.executemany("UPDATE turns SET reviewed = NULL WHERE id = ?", [(int(turn_id),) for turn_id in turns])
    db.executemany("UPDATE mistakes SET reviewed = NULL WHERE turn_id = ?", [(int(turn_id),) for turn_id in turns])
