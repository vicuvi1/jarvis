"""The few questions only the user can answer about what went wrong.

The talk log marks every turn that may have gone wrong. Most of that is for whoever improves
Jarvis. Two kinds are for the user, because one click settles them:

- misheard: the user said nearly the same again and then it worked, so the first time was
  probably heard wrong. "I heard X. Did you say Y?" A yes becomes a correction.
- lesson: the same sentence went wrong twice. "What should I do when you say X?" The answer
  becomes a lesson.

A question that was answered, or waved away, never comes back (table question_answers).
"""
import itertools
import re
import sqlite3
import time
from collections.abc import Callable
from difflib import SequenceMatcher

from core.mistakes import CORRECTED, REPEATED, repeated, same_sentence
from core.turns import SHORT_ANSWER, recent_turns

TURNS = 150
LOOK_BACK_SECS = 14 * 86400
MOST_AT_ONCE = 3
MEANT = re.compile(r"^no[,.!]? (?:i (?:meant|mean|said) )(.+)$", re.IGNORECASE)
ALIKE = 0.6


def open_questions(db: sqlite3.Connection, learn: Callable[[str, str], dict],
                   corrections: list[dict]) -> list[dict]:
    """At most three, as {key, kind, heard, meant}. learn(heard, meant) raises ValueError when
    the two sentences don't make a correction."""
    since = time.time() - LOOK_BACK_SECS
    answered = {key for (key,) in db.execute("SELECT key FROM question_answers")}
    taught = {correction["heard"].lower() for correction in corrections}
    found = []
    for heard, meant in misheard(recent_turns(db, TURNS), since):
        try:
            if learn(heard, meant)["heard"].lower() in taught:
                continue
        except ValueError:
            continue
        found.append({"kind": "misheard", "heard": heard, "meant": meant})
    for said in repeated(db, since):
        if not any(same_sentence(said, question["heard"]) for question in found):
            found.append({"kind": "lesson", "heard": said, "meant": ""})
    questions = {}
    for question in found:
        key = f"{question['kind']}: {question['heard'].lower()}"
        if key not in answered:
            questions.setdefault(key, {"key": key, **question})
    return list(questions.values())[:MOST_AT_ONCE]


def misheard(turns: list[dict], since: float) -> list[tuple[str, str]]:
    """(heard, meant) for spoken turns, newest first (as recent_turns gives them)."""
    pairs = []
    for newer, turn in itertools.pairwise(turns):
        meant = meant_instead(turn, newer) if turn["ts"] >= since else None
        if meant:
            pairs.append((turn["text"], meant))
    return pairs


def meant_instead(turn: dict, newer: dict) -> str | None:
    """What the user really said in this spoken turn, when the turn after it shows that."""
    heard, said_next = turn["text"] or "", newer["text"] or ""
    if turn["how"] not in ("key", "voice") or SHORT_ANSWER.fullmatch(heard):
        return None
    kinds = {problem["kind"] for problem in turn["problems"]}
    corrected = MEANT.match(said_next)
    if CORRECTED in kinds and corrected:
        meant = corrected[1]
    elif REPEATED in kinds and not newer["problems"]:
        meant = said_next
    else:
        return None
    return meant if words_differ(heard, meant) else None


def words_differ(heard: str, meant: str) -> bool:
    """Other words in a sentence that is alike: not the same again, and not just longer."""
    old, new = (re.findall(r"[\w']+", text.lower()) for text in (heard, meant))
    longer = set(old) <= set(new) or set(new) <= set(old)
    return not longer and SequenceMatcher(None, " ".join(old), " ".join(new)).ratio() >= ALIKE


def settle(db: sqlite3.Connection, key: str):
    db.execute("INSERT OR REPLACE INTO question_answers VALUES (?, ?)", (key, time.time()))
