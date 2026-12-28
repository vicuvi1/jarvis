"""What the Talk log page shows: the kept turns, searched, filtered and counted.

Everything here is plain Python over the rows of table `turns` (core/turns.py writes them): no AI
and no internet. A page asks with a query like

    {"text": "timer", "by": ["Claude Haiku"], "how": ["key"], "plugin": [], "problem": [],
     "flags": ["slow"], "day": "2026-12-24", "after": 812}

where every part may be missing. "sort" is a column and "down" turns it round. "day" starts the list at the end of that day, "after" is the
last turn the page already has (not with "sort": then it asks for a bigger "size"), "size" how many turns to give at once.
"""
import csv
import io
import json
import re
import sqlite3
import threading
import time
import unicodedata
from bisect import bisect_left
from collections import Counter
from datetime import date, datetime, timedelta
from difflib import get_close_matches
from pathlib import Path
from statistics import median

from core.mistakes import CORRECTED, REPEATED
from core.questions import misheard
from core.turns import (
    SHORT_ANSWER,
    SLOW_MS,
    STILL_RUNNING_SECS,
    clear_words,
    mark_playable,
    read_turn,
    recent_turns,
    recording_path,
    turn_rows,
)

PAGE = 100
STRIP_DAYS = 35
HEARD_WRONG = {"Nothing understood", CORRECTED, REPEATED}
BAD, GOOD = -1, 1
YOUR_NOTE, YOU_MARKED = "Your note", "You marked it as bad"
MAX_NOTE = 500
HOW = {"key": "Talk key", "voice": "Voice", "typed": "Typed", "button": "Confirmation button",
       "phone": "Phone", "jarvis": "Jarvis on its own"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
ASKED_OFTEN = 3
NEARLY = 0.75  # how alike a mistyped word must be to one in the log
SHORT_WORD = 4


# Reading and filtering

def add_details(db: sqlite3.Connection):
    """2026-12-24: which conversation a turn belongs to, what it cost, which microphone and
    recogniser heard it, and what the user said about it (star, good or bad, a note). Older turns
    get their conversation from the history; the rest stays empty ("not known")."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    for column, kind in (("conversation", "INTEGER"), ("dollars", "REAL"), ("mic", "TEXT"),
                         ("stt", "TEXT"), ("starred", "INTEGER"), ("rating", "INTEGER"), ("note", "TEXT")):
        if column not in have:
            db.execute(f"ALTER TABLE turns ADD COLUMN {column} {kind}")
    said = db.execute("SELECT ts, text, conversation FROM history WHERE role = 'user' "
                      "AND conversation IS NOT NULL ORDER BY ts").fetchall()
    times = [ts for ts, _, _ in said]
    for turn_id, ts, text in db.execute("SELECT id, ts, text FROM turns WHERE text IS NOT NULL").fetchall():
        for _, other, conversation in said[bisect_left(times, ts - 5):bisect_left(times, ts + 60)]:
            if other == text:
                db.execute("UPDATE turns SET conversation = ? WHERE id = ?", (conversation, turn_id))
                break


def everything(db: sqlite3.Connection, folder: Path, now: float | None = None) -> list[dict]:
    """Every kept turn, newest first, with its problems."""
    return recent_turns(db, -1, folder, now)


class AllTurns:
    """Every kept turn, held in memory for the talk log page. While nothing was written to the
    database the same list is given again. After that only the rows that changed, or that have
    another turn after them now, are worked out anew."""

    def __init__(self):
        self.lock = threading.Lock()  # the page's calls come from several threads
        self.forget()

    def forget(self):
        with self.lock:  # a reading that is going on may still hold deleted words
            self.version, self.turns, self.known = None, [], {}

    def newest_first(self, db: sqlite3.Connection, folder: Path) -> list[dict]:
        with self.lock:
            # what this connection wrote, and whether another program wrote something
            version = (db.total_changes, db.execute("PRAGMA data_version").fetchone()[0])
            if version != self.version:
                self.read(db, time.time())
                self.version = version if len(self.known) == len(self.turns) else None
            mark_playable(self.turns, folder)
            return self.turns

    def read(self, db: sqlite3.Connection, now: float):
        """known: turn id -> (its row, the turn after it, the turn). A turn that may still be
        running isn't in there: time alone can change what is wrong with it."""
        turns, known, newer = [], {}, None
        for row in turn_rows(db):
            old_row, old_newer, turn = self.known.get(row[0], (None, None, None))
            if old_row != row or old_newer is not newer:
                turn = read_turn(row, newer, now)
            turns.append(turn)
            if now - turn["ts"] > STILL_RUNNING_SECS:
                known[turn["id"]] = (row, newer, turn)
            if turn["how"] != "jarvis":
                newer = turn
        self.turns, self.known = turns, known


# Turns that were no request of their own, in plain words (WHO in ui/web/talk.js: the same ones)
NOBODY = {"joined": "part of the next sentence", "echo": "ignored: my own voice",
          "noise": "ignored: only a noise", "phone": "done by your phone"}
NOT_REQUESTS = ("stop", "quiet", *NOBODY)


def who(turn: dict) -> str:
    """Who answered, as the column shows it: every instant command is one group."""
    by = turn["answered_by"] or "nobody"
    return "Instant command" if by.startswith("instant") else NOBODY.get(by, by)


def plugins(turn: dict) -> set[str]:
    by = turn["answered_by"] or ""
    names = {action["name"].split("__")[0] for action in turn["actions"] if "__" in action["name"]}
    return names | ({by[9:]} if by.startswith("instant: ") else set())


def problems(turn: dict) -> set[str]:
    return {problem["kind"] for problem in turn["problems"]}


def still_open(turn: dict) -> bool:
    """It went wrong and the user isn't done with it."""
    return bool(turn["problems"]) and not turn["reviewed"]


FLAGS = {
    "open": still_open,
    "wrong": lambda turn: bool(turn["problems"]),
    # The wait for the useful answer (the "Slow" problem, core/turns.py is_slow), or a slow first sound
    "slow": lambda turn: "Slow" in problems(turn) or (turn["audio_ms"] or 0) > SLOW_MS,
    "tool": lambda turn: any("__" in action["name"] for action in turn["actions"]),
    "yes": lambda turn: any(action["name"] == "confirmed" or action["status"] == "asked for a yes"
                            for action in turn["actions"]),
    "recording": lambda turn: turn["recording"],
    "typed": lambda turn: turn["how"] == "typed",
    "starred": lambda turn: bool(turn["starred"]),
    "note": lambda turn: bool(turn["note"]) or bool(turn["rating"]),
}
COLUMNS = {"by": lambda turn: {who(turn)}, "how": lambda turn: {HOW.get(turn["how"], turn["how"])},
           "plugin": plugins, "problem": problems}


# What each column is sorted by. A turn that has nothing there comes last, both ways.
SORTS = {
    "time": lambda turn: turn["ts"], "you": lambda turn: without_accents(turn["text"] or ""),
    "jarvis": lambda turn: without_accents(turn["reply"] or ""), "by": who, "speed": lambda turn: turn["audio_ms"],
    "cost": lambda turn: 0 if who(turn) == "Instant command" else turn["dollars"],
    "problem": lambda turn: ", ".join(sorted(problems(turn))),
    "mark": lambda turn: (bool(turn["starred"]), turn["rating"] or 0) if turn["starred"] or turn["rating"] else None,
    "next": lambda turn: turn.get("next") and turn["next"]["text"],
    "note": lambda turn: without_accents(turn["note"] or ""), "how": lambda turn: HOW.get(turn["how"], turn["how"]),
    "plugin": lambda turn: ", ".join(sorted(plugins(turn))), "mic": lambda turn: turn["mic"],
}


def in_order(turns: list[dict], query: dict) -> list[dict]:
    """Newest first, or sorted by one column ("sort"), the largest first with "down"."""
    if query.get("sort") not in SORTS:
        return turns
    key = SORTS[query["sort"]]
    empty = [turn for turn in turns if key(turn) in (None, "")]
    return sorted((turn for turn in turns if key(turn) not in (None, "")), key=key,
                  reverse=bool(query.get("down"))) + empty


def without_accents(text: str) -> str:
    """ "Brașov" -> "brasov": so both ways of typing it find it."""
    return "".join(letter for letter in unicodedata.normalize("NFD", text) if not unicodedata.combining(letter)).lower()


def all_words(turn: dict) -> str:
    """What the search looks in, worked out once per turn."""
    if "words" not in turn:
        turn["words"] = without_accents(" ".join(turn[part] or "" for part in ("text", "heard", "reply", "note")))
    return turn["words"]


def look_for(turns: list[dict], text: str) -> dict[str, list[str]]:
    """Each word of a search with what to look for. A word that is nowhere in the log is taken for a
    typing mistake: the log's most similar words stand in for it."""
    wanted, known = {}, set()
    for word in without_accents(text).split():
        wanted[word] = [word]
        if len(word) >= SHORT_WORD and not any(word in all_words(turn) for turn in turns):
            known = known or {one for turn in turns for one in re.findall(r"\w+", all_words(turn))}
            wanted[word] = get_close_matches(word, known, cutoff=NEARLY) or [word]
    return wanted


def with_words(turns: list[dict], query: dict) -> dict:
    return {**query, "words": look_for(turns, query["text"])} if query.get("text") else query


def matches(turn: dict, query: dict, but: str = "") -> bool:
    """Whether the turn fits the query (with_words was called on it). but: one column to leave out
    (its own menu counts what it would show, like a filter in Excel)."""
    for instead in query.get("words", {}).values():
        if not any(word in all_words(turn) for word in instead):
            return False
    for column, values in COLUMNS.items():
        wanted = query.get(column)
        if wanted and column != but and not values(turn) & set(wanted):
            return False
    return all(FLAGS[flag](turn) for flag in query.get("flags") or [] if flag in FLAGS)


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def fitting(turns: list[dict], query: dict) -> list[dict]:
    """The turns the table shows for this query: those that fit, from its day back."""
    query = with_words(turns, query)
    return [turn for turn in turns if matches(turn, query) and from_its_day(turn, query)]


def from_its_day(turn: dict, query: dict) -> bool:
    """The list starts at the day the user went to: back from there, or on when the oldest are first."""
    if not query.get("day"):
        return True
    day = day_of(turn["ts"])
    return day >= query["day"] if query.get("sort") == "time" and not query.get("down") else day <= query["day"]


def sums(turns: list[dict]) -> dict:
    """What the line under the table says about the selected turns."""
    sounds = [turn["audio_ms"] for turn in turns if turn["audio_ms"] is not None]
    return {"average_ms": sum(sounds) / len(sounds) if sounds else None,
            "dollars": sum(turn["dollars"] or 0 for turn in turns)}


def page(turns: list[dict], query: dict, size: int = PAGE) -> dict:
    """One page of the turns that fit, and the counts for the filters, the strip of days and the
    day headers. The counts come with the first page only: scrolling on doesn't change them."""
    query = with_words(turns, query)
    found = [turn for turn in turns if matches(turn, query)]
    rest = in_order([turn for turn in found if from_its_day(turn, query)], query)
    if query.get("after"):
        rest = [turn for turn in rest if turn["id"] < query["after"]]
    shown = [{key: value for key, value in turn.items() if key != "words"} for turn in rest[:size]]
    answer = {"turns": shown, "more": len(rest) > size}
    if query.get("after"):
        return answer
    menus = {column: Counter(value for turn in (
                 [turn for turn in turns if matches(turn, query, but=column)] if query.get(column) else found)
                 for value in values(turn)).most_common() for column, values in COLUMNS.items()}
    not_done = [turn for turn in turns if still_open(turn)]
    without_flags = [turn for turn in turns if matches(turn, {**query, "flags": []})] if query.get("flags") else found
    return answer | {"words": query.get("words", {}), "found": len(found), "total": len(turns), "menus": menus,
                     "flags": {name: sum(map(test, without_flags)) for name, test in FLAGS.items()},
                     "days": days(found), "open": len(not_done),
                     "open_kinds": Counter(kind for turn in not_done for kind in problems(turn)).most_common()}


def days(turns: list[dict]) -> dict[str, dict]:
    """day -> how many turns and how many of them went wrong."""
    found: dict[str, dict] = {}
    for turn in turns:
        one = found.setdefault(day_of(turn["ts"]), {"turns": 0, "bad": 0})
        one["turns"] += 1
        one["bad"] += bool(turn["problems"])
    return found


def parse_day(text: str, today: date | None = None) -> str | None:
    """ "yesterday", "last friday", "12", "12 dec", "dec 12" or "2026-12-12" as a day that is
    not in the future; None when it isn't a day."""
    today = today or date.today()
    text = " ".join(text.lower().replace(",", " ").split())
    if text in ("today", "yesterday"):
        return (today - timedelta(days=text == "yesterday")).isoformat()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    weekday = re.fullmatch(r"(?:(last|on|this) )?(\w{3,})", text)
    if weekday:
        for number, name in enumerate(WEEKDAYS):
            if name.startswith(weekday[2]):
                back = (today.weekday() - number) % 7
                return (today - timedelta(days=back or 7 * (weekday[1] == "last"))).isoformat()
    found = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?(?: ([a-z]{3,}))?", text) or None
    if not found:
        turned = re.fullmatch(r"([a-z]{3,}) (\d{1,2})(?:st|nd|rd|th)?", text)
        found = turned and [None, turned[2], turned[1]]
    if not found:
        return None
    month = MONTHS.index(found[2][:3]) + 1 if found[2] and found[2][:3] in MONTHS else None
    if found[2] and not month:
        return None
    year, wanted = today.year, month or today.month
    for _ in range(12):
        try:
            day = date(year, wanted, int(found[1]))
            if day <= today:
                return day.isoformat()
        except ValueError:
            pass
        if month:
            year -= 1
        else:
            year, wanted = (year, wanted - 1) if wanted > 1 else (year - 1, 12)
    return None


# What the user says about a turn

def star(db: sqlite3.Connection, ids: list[int], on: bool):
    db.executemany("UPDATE turns SET starred = ? WHERE id = ?", [(1 if on else None, int(one)) for one in ids])


def rate(db: sqlite3.Connection, ids: list[int], rating: int | None):
    """Good (1), bad (-1) or neither. A bad one goes into the report, a good one is listed there
    as something that must stay as it is."""
    rating = rating if rating in (GOOD, BAD) else None
    db.executemany("UPDATE turns SET rating = ? WHERE id = ?", [(rating, int(one)) for one in ids])
    in_report(db, YOU_MARKED, dict.fromkeys(ids, "You marked this answer as bad." if rating == BAD else ""))


def set_notes(db: sqlite3.Connection, notes: dict[int, str]):
    """turn id -> what should have happened, in the user's words: it goes into the report with the
    turn. "" takes the note away."""
    notes = {turn_id: " ".join(note.split())[:MAX_NOTE] for turn_id, note in notes.items()}
    db.executemany("UPDATE turns SET note = ? WHERE id = ?", [(note or None, int(one)) for one, note in notes.items()])
    in_report(db, YOUR_NOTE, notes)


def hide_steps(db: sqlite3.Connection, ids: list[int]):
    """No suggested next step for these turns any more."""
    db.executemany("UPDATE turns SET hint_off = 1 WHERE id = ?", [(int(one),) for one in ids])


def with_note(old: str | None, new: str) -> str:
    """A turn that has a note already keeps it, with the new one after it."""
    return old if old and new in old else f"{old}; {new}" if old else new


def in_report(db: sqlite3.Connection, kind: str, details: dict[int, str]):
    """One entry of this kind for each turn in the mistakes database, or none where the detail is "".
    A new entry opens a reviewed turn again."""
    db.executemany("DELETE FROM mistakes WHERE turn_id = ? AND kind = ?", [(int(one), kind) for one in details])
    entries = []
    for turn_id, ts, text, answered_by, actions, reply in rows_of(
            db, [one for one, detail in details.items() if detail], "id, ts, text, answered_by, actions, reply"):
        actions = [{"name": one["name"], "args": one["args"], "status": one["status"]}
                   for one in json.loads(actions or "[]")]
        entries.append((ts, turn_id, kind, details[turn_id], text, answered_by, json.dumps(actions), reply))
    db.executemany("INSERT INTO mistakes (ts, turn_id, kind, detail, said, answered_by, actions, reply) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", entries)
    db.executemany("UPDATE turns SET reviewed = NULL WHERE id = ?", [(entry[1],) for entry in entries])


def rows_of(db: sqlite3.Connection, ids: list[int], columns: str) -> list[tuple]:
    """These columns of the turns with these ids."""
    return db.execute(f"SELECT {columns} FROM turns WHERE id IN (SELECT value FROM json_each(?))",
                      (json.dumps([int(one) for one in ids]),)).fetchall()


def delete_turns(db: sqlite3.Connection, folder: Path, ids: list[int]) -> int:
    """The words, the recording and the notes of these turns; the timings stay. The conversation
    itself (table history) is not touched. Returns how many turns lost something."""
    done = 0
    for turn_id in {int(one) for one in ids}:
        if not db.execute("SELECT 1 FROM turns WHERE id = ?", (turn_id,)).fetchone():
            continue
        clear_words(db, "id = ?", (turn_id,))
        db.execute("DELETE FROM mistakes WHERE turn_id = ?", (turn_id,))
        recording_path(folder, turn_id).unlink(missing_ok=True)
        done += 1
    if done:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return done


# As text: for the clipboard, a file, or a question about some turns

def as_text(turn: dict) -> str:
    """Everything about one turn, for whoever improves Jarvis."""
    lines = [f"{datetime.fromtimestamp(turn['ts']):%Y-%m-%d %H:%M} · {HOW.get(turn['how'], turn['how'])}",
             f"Heard: {turn['heard'] or '(nothing)'}"]
    if turn["text"] != turn["heard"]:
        lines.append(f"Corrected to: {turn['text'] or '(nothing)'}")
    lines.append(f"Answered by: {turn['answered_by'] or 'nobody'}")
    for action in turn["actions"]:
        why = f": {action['detail']}" if action.get("detail") else ""
        lines.append(f"Action: {action['name']} {json.dumps(action['args'])} ({action['status']}{why})")
    lines.append(f"Said: {turn['reply'] or '(nothing)'}")
    lines += [f"Problem: {problem['kind']}: {problem['text']}" for problem in turn["problems"]]
    if turn["error"]:
        lines.append(f"Error: {turn['error']}")
    times = [f"{name} {turn[key]} ms" for name, key in
             (("words", "stt_ms"), ("answer", "llm_ms"), ("voice", "audio_ms")) if turn[key] is not None]
    if times:
        lines.append(f"Times: {', '.join(times)}")
    if turn["mic"] or turn["stt"]:
        lines.append(f"Heard with: {turn['mic'] or 'unknown microphone'}, {turn['stt'] or 'unknown recogniser'}")
    if turn["note"]:
        lines.append(f"What should have happened: {turn['note']}")
    return "\n".join(lines)


def cell(value) -> str:
    """A spreadsheet runs a cell that starts like a formula: a quote in front keeps it text."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def as_csv(turns: list[dict]) -> str:
    out = io.StringIO()
    table = csv.writer(out, lineterminator="\r\n")
    table.writerow(["Time", "How", "You", "Heard", "Jarvis", "Answered by", "First sound (ms)",
                    "Cost ($)", "Problems", "Your note"])
    for turn in reversed(turns):
        table.writerow([f"{datetime.fromtimestamp(turn['ts']):%Y-%m-%d %H:%M:%S}",
                        *map(cell, (HOW.get(turn["how"], turn["how"]), turn["text"], turn["heard"],
                                    turn["reply"], turn["answered_by"])),
                        turn["audio_ms"], turn["dollars"],
                        cell(", ".join(sorted(problems(turn)))), cell(turn["note"])])
    return out.getvalue()


# What the log knows

def spoken(turns: list[dict]) -> list[dict]:
    return [turn for turn in turns if turn["how"] in ("key", "voice") and turn["text_kept"] != 0]


def share_heard_wrong(turns: list[dict]) -> float | None:
    """Of what was spoken, the part that was probably heard wrong (0 to 1)."""
    said = spoken(turns)
    return sum(bool(problems(turn) & HEARD_WRONG) for turn in said) / len(said) if said else None


def week(turns: list[dict], now: float | None = None) -> dict:
    """The last seven days next to the seven before."""
    now = now or time.time()
    this = [turn for turn in turns if turn["ts"] > now - 7 * 86400]
    before = [turn for turn in turns if now - 14 * 86400 < turn["ts"] <= now - 7 * 86400]
    sounds = [turn["audio_ms"] for turn in this if turn["audio_ms"] is not None]
    return {"turns": len(this), "misheard": share_heard_wrong(this),
            "misheard_before": share_heard_wrong(before),
            "voice_ms": median(sounds) if sounds else None}


def changed_words(heard: str, meant: str) -> tuple[str, str]:
    """The part that differs: ("a chimer for ten", "a timer for ten") -> ("chimer", "timer")."""
    old, new = heard.split(), meant.split()
    while old and new and old[0].lower() == new[0].lower():
        old, new = old[1:], new[1:]
    while old and new and old[-1].lower() == new[-1].lower():
        old, new = old[:-1], new[:-1]
    return " ".join(old), " ".join(new)


def times_heard(turns: list[dict], phrase: str) -> int:
    together = r"\W+".join(map(re.escape, phrase.split()))
    words = re.compile(rf"(?<!\w){together}(?!\w)", re.IGNORECASE)
    return sum(bool(words.search(turn["heard"] or "")) for turn in turns)


def wrong_words(turns: list[dict], corrections: list[dict], custom_words: list[str], learn) -> list[dict]:
    """The words that are heard wrong, most often first: {heard, meant, times, sentence, said,
    taught, known}. They come from what the user said again or corrected, and from the
    corrections already taught. learn(heard, meant) raises ValueError when two sentences don't
    make a correction."""
    said = spoken(turns)
    known = {word.lower() for word in custom_words}
    found: dict[tuple, dict] = {}
    pairs = [(one["heard"], one["meant"], True) for one in corrections if not one["whole"]]
    pairs += [(heard, meant, False) for heard, meant in misheard(turns, 0)]
    for heard, meant, taught in pairs:
        if not taught:
            try:
                if learn(heard, meant)["whole"]:
                    continue
            except ValueError:
                continue
        old, new = changed_words(heard, meant)
        if not old or not new or len(new.split()) > 4:
            continue
        one = found.setdefault((old.lower(), new.lower()), {
            "heard": old, "meant": new, "times": max(1, times_heard(said, old)), "sentence": heard,
            "said": meant, "taught": False, "known": new.lower() in known})
        one["taught"] = one["taught"] or taught
    return sorted(found.values(), key=lambda one: -one["times"])


def asked_most(turns: list[dict], most: int = 12) -> list[dict]:
    """What the user asks again and again, with who answers it."""
    groups: dict[str, list[dict]] = {}
    for turn in turns:
        text = turn["text"] or ""
        if turn["how"] == "jarvis" or SHORT_ANSWER.fullmatch(text) or turn["answered_by"] in NOT_REQUESTS:
            continue
        key = " ".join(re.findall(r"[\w']+", text.lower()))
        if key:
            groups.setdefault(key, []).append(turn)
    often = sorted((group for group in groups.values() if len(group) >= ASKED_OFTEN),
                   key=len, reverse=True)[:most]
    return [{"text": group[0]["text"], "times": len(group),
             "by": Counter(map(who, group)).most_common(1)[0][0]} for group in often]


def by_microphone(turns: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for turn in spoken(turns):
        if turn["mic"]:
            groups.setdefault(turn["mic"], []).append(turn)
    return sorted(({"mic": mic, "turns": len(group), "misheard": share_heard_wrong(group)}
                   for mic, group in groups.items()), key=lambda one: one["misheard"])


def by_hour(turns: list[dict]) -> list[int]:
    """How many turns began in each hour of the day (Jarvis's own don't count)."""
    hours = Counter(datetime.fromtimestamp(turn["ts"]).hour for turn in turns if turn["how"] != "jarvis")
    return [hours[hour] for hour in range(24)]
