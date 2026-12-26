"""One suggested next step for each turn that went wrong, shown in the talk log.

Plain rules, no AI and no cost. A suggestion only says what could be done: nothing happens until
the user accepts it (key A). They can also hide it (key H), and then that turn gets no other one.

- teach: the next sentence shows what the user really said. {heard, meant} becomes a correction.
- instant: it was only slow, and the same sentence always led to the same tool (core/instant.py).
- done: there is nothing to fix (a noise, or words that were taught since). Marks it as reviewed.
- ask: it went wrong just now, so ask the same again.
- note: write down what should have happened.
"""
import itertools
import time
from collections.abc import Callable

from core import instant
from core.questions import meant_instead

JUST_NOW_SECS = 600
STALE_SECS = 7 * 86400


def add_steps(turns: list[dict], ideas: set[str], corrections: list[dict],
              learn: Callable[[str, str], dict], now: float | None = None):
    """Puts "next" on every turn (all of them, newest first): {kind, text, ...} or None.
    ideas: the sentences that could be instant. learn raises ValueError for what can't be taught."""
    now = now or time.time()
    taught = {correction["heard"].lower() for correction in corrections}
    for newer, turn in itertools.pairwise([None, *turns]):
        wanted = turn["problems"] and not (turn["reviewed"] or turn["hint_off"] or turn["text_kept"] == 0)
        turn["next"] = step_for(turn, newer, ideas, taught, learn, now) if wanted else None


def step_for(turn: dict, newer: dict | None, ideas: set[str], taught: set[str],
             learn: Callable[[str, str], dict], now: float) -> dict | None:
    if now - turn["ts"] > STALE_SECS:
        return None
    kinds = {problem["kind"] for problem in turn["problems"]}
    if "Nothing understood" in kinds and kinds <= {"Nothing understood", "Slow"}:
        return {"kind": "done", "text": "Just noise, done"}
    meant = meant_instead(turn, newer) if newer and turn.get("how") != "typed" else None
    if meant:
        try:
            learned = learn(turn["text"], meant)
        except ValueError:
            learned = None
        if learned and learned["heard"].lower() in taught:
            return {"kind": "done", "text": "Taught already, done"}
        if learned:
            return {"kind": "teach", "text": f"Teach “{learned['heard']}” → “{learned['meant']}”", "meant": meant}
    if kinds == {"Slow"}:
        return {"kind": "instant", "text": "Make it instant"} if instant.plain(turn["text"] or "") in ideas else None
    if turn["note"]:
        return None
    if kinds & {"Error", "No answer"} and turn["text"] and turn["how"] != "jarvis" and now - turn["ts"] < JUST_NOW_SECS:
        return {"kind": "ask", "text": "Ask it again"}
    return {"kind": "note", "text": "Write a note"}
