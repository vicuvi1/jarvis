"""The sentences that went wrong before (tests/fixtures/history_sentences.json) go where they should.
They run before every release, so a fixed one stays fixed. What was heard is checked in
tests/test_hear_only_you.py; this is only where the words go, and nothing is done with them."""
import json
from pathlib import Path

from brain.confirm import is_stop
from tests.test_first_plugins import jarvis  # noqa: F401
from voice.engine import is_noise_filler
from voice.wake_word import unfinished

SENTENCES = json.loads((Path(__file__).parent / "fixtures" / "history_sentences.json").read_text(encoding="utf-8"))["sentences"]


def goes_to(router, said: str) -> str:
    """In the engine's order: a stop, only a sound, half a sentence, an instant command, Claude."""
    if is_stop(said):
        return "stop"
    if is_noise_filler(said):
        return "nothing"
    found = router.find(said)
    if found:
        return found[0].name
    return "waits" if unfinished(said) else "claude"


async def test_what_went_wrong_before_goes_right_now(jarvis):  # noqa: F811
    wrong = {one["said"]: got for one in SENTENCES if "phase" not in one
             and (got := goes_to(jarvis.router, one["said"])) != one["goes_to"]}
    assert wrong == {}
    ready = [one["said"] for one in SENTENCES if "phase" in one
             and goes_to(jarvis.router, one["said"]) == one["goes_to"]]
    assert ready == [], "these go right already: take \"phase\" away in history_sentences.json"
