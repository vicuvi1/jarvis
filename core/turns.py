"""The talk log: one row per thing the user said, with what was heard, what Jarvis did about it,
what it answered, how long it took, and (if the setting is on) the recording itself. With text
history off (setting `keep_history`) a row keeps only its timings: no words, no actions.

TurnLog is filled in by the voice engine while a turn happens. find_problems looks at the
finished rows and says in plain words what seems to have gone wrong, with simple rules and
no AI: so it is free, instant and the same every time.
"""
import asyncio
import base64
import json
import re
import sqlite3
import time
import wave
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from core import instant
from core.latency import (
    NEW_TURN_MARKERS,
    NOT_AN_ANSWER,
    ROUTE_TARGETS,
    STARTS,
    breakdown,
    useful_result,
)
from core.loops import spawn
from core.paths import DATA_DIR
from core.privacy import logged_args
from core.replies import spoken_part

RECORDINGS_DIR = DATA_DIR / "recordings"
KEEP_RECORDINGS = 50
WAVE_BARS = 60
COLUMNS = ("id", "ts", "how", "secs", "heard", "text", "answered_by", "actions", "reply", "error",
           "stt_ms", "llm_ms", "audio_ms", "endpoint_ms", "router_ms", "output_ms", "answer_output_ms", "route",
           "text_kept", "conversation", "dollars", "mic", "stt", "starred", "rating", "note", "reviewed", "hint_off",
           *(f"{name}_ms" for name in NEW_TURN_MARKERS))
WORDS = ("heard", "text", "reply")
ERROR_NOT_KEPT = "Error (details not kept)"

STILL_RUNNING_SECS = 30
REACTION_SECS = 60
SAME_WORDS = 0.75
SLOW_MS = 2500
COULD_NOT = re.compile(
    r"\b(?:couldn't|can't|cannot|isn't (?:set up|connected|available)|wouldn't|"
    r"didn't (?:catch|recogni[sz]e|get)|don't have|not sure what|which \w+ do you mean|"
    r"do you mean|did you mean|set your city|isn't playing yet)\b", re.IGNORECASE)
CORRECTION = re.compile(r"^(?:no\b|nope\b|not (?:that|what)|i mean|i meant|i said|that's not|that'?s wrong|that was "
                        r"(?:wrong|not)|that is wrong|wrong|you (?:got|did) (?:it|that) wrong)",
                        re.IGNORECASE)
WANTS_SILENCE = re.compile(r"\b(?:shut up|stop talking|be quiet|shush)\b", re.IGNORECASE)

# Answers, and words that only show the user heard it: nothing went wrong when no reply came.
SHORT_ANSWER = re.compile(
    r"(?:\W*\b(?:yes|yeah|yep|sure|okay|ok|go ahead|do it|please|no|nope|very|good|great|nice|"
    r"fine|thanks|thank you)\b\W*)+", re.IGNORECASE)


class TurnLog:
    """Writes the current turn to the table `turns`, and saves it again whenever more is known.
    Every method does nothing while no turn is open."""

    def __init__(self, db: sqlite3.Connection | None, keep_recordings: Callable[[], bool],
                 folder: Path = RECORDINGS_DIR, keep_text: Callable[[], bool] = lambda: True):
        self.db = db
        self.keep_recordings = keep_recordings
        self.keep_text = keep_text
        self.folder = folder
        self.turn: dict | None = None

    def begin(self, how: str, audio: bytes = b"", sample_rate: int = 16000):
        """how: "key" (talk key), "voice" (the name, a follow-up or talking over Jarvis),
        "typed", or "jarvis" (a plugin asked on its own). audio: 16-bit mono."""
        if not self.db:
            return
        self.save()
        secs = len(audio) / 2 / sample_rate if audio else None
        kept = 1 if self.keep_text() else 0
        row = self.db.execute("INSERT INTO turns (ts, how, secs, text_kept) VALUES (?, ?, ?, ?)",
                              (time.time(), how, secs, kept))
        self.turn = {"id": row.lastrowid, "actions": [], "text_kept": kept}
        if audio and self.keep_recordings():
            starred = frozenset(
                turn_id for (turn_id,) in self.db.execute("SELECT id FROM turns WHERE starred = 1")
            )
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                save_recording(self.folder, row.lastrowid, audio, sample_rate, starred)
            else:
                spawn(
                    asyncio.to_thread(save_recording, self.folder, row.lastrowid, audio, sample_rate, starred),
                    "save turn recording",
                )

    def current_id(self) -> int | None:
        """The talk-log row of the open turn: its performance row points at it."""
        return self.turn["id"] if self.turn else None

    def set(self, **values):
        if self.turn:
            self.turn.update(values)
            self.save()

    def went_on(self, turn_id: int | None, text: str):
        """That turn was only the first half of a sentence; the next one has all of it."""
        if self.db and turn_id is not None:
            self.db.execute("UPDATE turns SET answered_by = 'joined', "
                            "text = CASE WHEN text_kept = 1 THEN ? END WHERE id = ?", (text, turn_id))

    def answered_by(self, who: str):
        """Who handled it. The first one counts: Claude may add words after a confirmed action."""
        if self.turn and "answered_by" not in self.turn:
            self.set(answered_by=who)

    def action(self, call_id: str, name: str, args: dict, status: str = "running"):
        if self.turn:
            self.turn["actions"].append({"id": call_id, "name": name, "args": logged_args(name, args),
                                         "status": status})
            self.save()

    def action_result(self, call_id: str, status: str, detail: str = ""):
        """detail is kept for failures only: results can hold emails or file contents."""
        for action in self.turn["actions"] if self.turn else []:
            if action["id"] == call_id:
                if detail:
                    detail = "Tool failed. Private details omitted."
                action |= {"status": status, "detail": detail}
        self.save()

    def late_result(self, call_id: str, status: str):
        """An action went on after its turn (brain/unfinished.py): its own row says how it ended."""
        if self.turn and any(action["id"] == call_id for action in self.turn["actions"]):
            return self.action_result(call_id, status)
        if not self.db:
            return
        for turn_id, saved in self.db.execute("SELECT id, actions FROM turns WHERE text_kept = 1 "
                                              "ORDER BY id DESC LIMIT 20").fetchall():
            actions = json.loads(saved or "[]")
            if found := [action for action in actions if action["id"] == call_id]:
                found[0]["status"] = status
                self.db.execute("UPDATE turns SET actions = ? WHERE id = ?", (json.dumps(actions), turn_id))
                return

    def add_reply(self, text: str):
        """Not saved yet: replies arrive word by word. Call save() when one is complete."""
        if self.turn:
            self.turn["reply"] = self.turn.get("reply", "") + text

    def next_part(self):
        """A further part of the reply starts (after a tool, or after a question was asked)."""
        if self.turn and self.turn.get("reply"):
            self.turn["reply"] = self.turn["reply"].rstrip() + " "

    def save(self):
        """Once the user deleted this turn's words (core/retention.py), only its timings are saved."""
        if not self.turn:
            return
        if self.turn["text_kept"] and not self.db.execute(
                "SELECT 1 FROM turns WHERE id = ? AND text_kept = 1", (self.turn["id"],)).fetchone():
            self.turn["text_kept"] = 0
        values = {**self.turn, "actions": json.dumps(self.turn["actions"])}
        if not values["text_kept"]:
            values |= dict.fromkeys(WORDS) | {"actions": "[]"}
            values["error"] = ERROR_NOT_KEPT if values.get("error") else None
        turn_id = values.pop("id")
        fields = ", ".join(f"{name} = ?" for name in values)
        self.db.execute(f"UPDATE turns SET {fields} WHERE id = ?", (*values.values(), turn_id))


def recording_path(folder: Path, turn_id: int) -> Path:
    return folder / f"{int(turn_id)}.wav"


def save_recording(folder: Path, turn_id: int, audio: bytes, sample_rate: int,
                   starred: frozenset | set = frozenset()):
    """Write <turn id>.wav and delete all but the newest KEEP_RECORDINGS and the starred ones."""
    folder.mkdir(parents=True, exist_ok=True)
    with wave.open(str(recording_path(folder, turn_id)), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(sample_rate)
        file.writeframes(audio)
    ours = [path for path in folder.glob("*.wav")
            if path.stem.isdigit() and int(path.stem) not in starred]
    for old in sorted(ours, key=lambda path: int(path.stem))[:-KEEP_RECORDINGS]:
        old.unlink()


TEXT_DELETED = "Error (details deleted)"


def clear_words(db: sqlite3.Connection, where: str, values: tuple = ()):
    """The words, actions and notes of these turns go, the rows and their timings stay. Deleted
    content is overwritten in the file, not only unlinked."""
    db.execute("PRAGMA secure_delete = ON")
    instant.forget(db, [text for (text,) in db.execute(
        f"SELECT text FROM turns WHERE text IS NOT NULL AND {where}", values)])
    db.execute("UPDATE turns SET heard = NULL, text = NULL, reply = NULL, note = NULL, rating = NULL, "
               "starred = NULL, actions = '[]', error = CASE WHEN error IS NULL THEN NULL ELSE ? END, "
               f"text_kept = 0 WHERE {where}", (TEXT_DELETED, *values))


def delete_recordings(folder: Path):
    """Every clip of Jarvis's own (<turn id>.wav) in that folder; other files stay."""
    for path in folder.glob("*.wav"):
        if path.stem.isdigit():
            path.unlink()


def read_samples(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as file:
        return np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)


def load_recording(turn_id: int, folder: Path = RECORDINGS_DIR) -> dict | None:
    """The recording as a data URL the page can play, and its loudness over time (0 to 1)
    for the drawing. None when it was not kept."""
    path = recording_path(folder, turn_id)
    if not path.exists():
        return None
    samples = read_samples(path)
    parts = np.array_split(np.abs(samples.astype(np.float32)), WAVE_BARS)
    peaks = [float(part.max()) / 32768 if len(part) else 0.0 for part in parts]
    encoded = base64.b64encode(path.read_bytes()).decode()
    return {"src": f"data:audio/wav;base64,{encoded}", "peaks": [round(peak, 3) for peak in peaks]}


def recent_turns(db: sqlite3.Connection, limit: int = 100, folder: Path = RECORDINGS_DIR,
                 now: float | None = None) -> list[dict]:
    """The newest turns first, each with its list of problems and whether it can be played.
    limit -1: all of them."""
    turns, newer = [], None
    for row in turn_rows(db, limit):
        turns.append(read_turn(row, newer, now or time.time()))
        if turns[-1]["how"] != "jarvis":
            newer = turns[-1]
    mark_playable(turns, folder)
    return turns


def turn_rows(db: sqlite3.Connection, limit: int = -1) -> list[tuple]:
    return db.execute(f"SELECT {', '.join(COLUMNS)} FROM turns ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def read_turn(row: tuple, newer: dict | None, now: float) -> dict:
    """One row as the talk log uses it. newer: the turn after it."""
    turn = dict(zip(COLUMNS, row, strict=True))
    turn["actions"] = json.loads(turn["actions"] or "[]")
    turn["problems"] = find_problems(turn, newer, now)
    return turn


def mark_playable(turns: list[dict], folder: Path):
    playable = {path.stem for path in folder.glob("*.wav")}
    for turn in turns:
        turn["recording"] = str(turn["id"]) in playable


def speed_per_ai(db: sqlite3.Connection, since: float) -> list[dict]:
    """Average time to the first spoken word for each AI, and for instant commands."""
    rows = db.execute(
        "SELECT CASE WHEN answered_by LIKE 'instant%' THEN 'Instant commands' ELSE answered_by END "
        "AS who, AVG(audio_ms), COUNT(*) FROM turns WHERE ts >= ? AND audio_ms IS NOT NULL "
        "AND answered_by IS NOT NULL GROUP BY who ORDER BY 2", (since,))
    return [{"name": name, "ms": ms, "turns": count} for name, ms, count in rows]


def find_problems(turn: dict, newer: dict | None, now: float) -> list[dict]:
    """What seems to have gone wrong in a turn, as {kind, text}. newer is the turn after it:
    what the user said next often shows that the answer was wrong."""
    problems = []

    def add(kind: str, text: str):
        problems.append({"kind": kind, "text": text})

    if turn.get("text_kept") == 0:
        if turn["error"]:
            add("Error", turn["error"])
        if is_slow(turn):
            add("Slow", slow_reason(turn))
        return problems

    text, reply = turn["text"] or "", spoken_part(turn["reply"] or "").replace("’", "'")
    said_next = (newer["text"] or "") if newer and newer["ts"] - turn["ts"] < REACTION_SECS else ""
    over = newer is not None or now - turn["ts"] > STILL_RUNNING_SECS

    if turn["error"]:
        add("Error", turn["error"])
    for action in turn["actions"]:
        if action["status"] == "error":
            add("Action failed", f"{action['name']}: {action.get('detail') or 'no reason given'}")
    if not text and over:
        add("Nothing understood",
            f"Speech recognition got no words out of {turn['secs'] or 0:.1f} s of sound.")
    elif not turn["reply"] and not turn["error"] and turn["answered_by"] not in NOT_AN_ANSWER and over:
        if SHORT_ANSWER.fullmatch(text):
            pass
        elif said_next:
            add("Cut off", "You spoke again before Jarvis answered.")
        else:
            add("No answer", "Jarvis heard you but never answered.")
    if WANTS_SILENCE.search(text) and reply:
        add("Kept talking", "You asked for silence and Jarvis answered instead.")
    if COULD_NOT.search(reply):
        add("Couldn't do it", "Jarvis said it couldn't, or asked what you meant.")
    if CORRECTION.search(said_next):
        add("You corrected it", f"Next you said: “{said_next}”")
    elif text and said_next and SequenceMatcher(
            None, text.lower(), said_next.lower()).ratio() >= SAME_WORDS:
        add("You repeated it", f"Next you said: “{said_next}”")
    if is_slow(turn):
        add("Slow", slow_reason(turn))
    return problems


def is_slow(turn: dict) -> bool:
    """The user waited more than SLOW_MS for the useful answer (core/latency.py `useful_result`):
    an acknowledgement before a tool doesn't make a slow answer quick. A row without that time
    (older builds, or the answer never came) goes by its first sound, as before 2026-12-27."""
    found = useful_result(turn)
    ms = found["ms"] if found["outcome"] == "timed" else turn.get("audio_ms")
    return (ms or 0) > SLOW_MS


def slow_reason(turn: dict) -> str:
    """Where the time until the useful answer went, from the markers the turn has (see
    core/latency.py). Time between markers that weren't recorded is called not measured, never
    given to a step it can't be shown to belong to."""
    info = breakdown(turn)
    if not info or info["total"] is None:
        found = useful_result(turn)
        if found["outcome"] == "timed":
            what = "was sent to the speakers" if found["end"] == "written" else "was ready"
            return (f"{found['ms'] / 1000:.1f} s from {STARTS[found['start']]} until the answer's "
                    f"first sound {what}; where the time went was not measured.")
        return (f"{(turn.get('audio_ms') or 0) / 1000:.1f} s until the first sound; the useful "
                "answer was not timed, and where the time went was not measured.")
    target = ROUTE_TARGETS.get(info["route"])
    goal = f", target {target / 1000:.1f} s" if target else ""
    what = "was sent to the speakers" if info["end"] == "output" else "was ready"
    parts = "; ".join(f"{part['label']} {part['ms'] / 1000:.1f} s" for part in info["parts"]
                      if part["ms"] is not None)
    return (f"{info['total'] / 1000:.1f} s from {info['basis']} until the answer's first sound "
            f"{what} ({info['route']} reply{goal}): {parts}.")
