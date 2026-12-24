"""What the user teaches in the talk log: "open this code" -> "open VS Code"."""
import pytest
from pipecat.frames.frames import TranscriptionFrame
from pipecat.processors.frame_processor import FrameDirection

from voice.corrections import add_correction, apply_corrections, learn
from voice.custom_words import CustomWords


def test_small_words_are_learned_with_the_words_around_them():
    learned = learn("Open this code for me.", "Open VS Code for me")
    assert learned == {"heard": "Open this code", "meant": "Open VS Code", "whole": False}
    assert apply_corrections("Yeah, open this code, please.", [learned]) == \
        "Yeah, open VS Code, please."
    for untouched in ("Explain this code.", "Open this file.", "Reopen this code."):
        assert apply_corrections(untouched, [learned]) == untouched


def test_other_words_are_learned_with_the_word_before_them():
    learned = learn("Open the door.", "open YouTube")
    assert apply_corrections("Open the door for me.", [learned]) == "Open YouTube for me."
    assert apply_corrections("Close the door.", [learned]) == "Close the door."


@pytest.mark.parametrize("heard, meant", [
    ("Said.", "Shut up."), ("Open", "Open Edge"), ("Open this", "Open Edge"),
    ("Play some music now", "Play music now"),
])
def test_a_risky_change_only_counts_for_the_whole_sentence(heard, meant):
    learned = learn(heard, meant)
    assert learned["whole"]
    assert apply_corrections(f"Jarvis, {heard}", [learned]) == meant.rstrip(".")
    assert apply_corrections(f"I think {heard} again", [learned]) == f"I think {heard} again"


@pytest.mark.parametrize("meant", ["", " . ", "Open the door", "x" * 301])
def test_nothing_to_learn_is_explained(meant):
    with pytest.raises(ValueError):
        learn("Open the door.", meant)


def test_the_newest_correction_of_the_same_words_wins():
    first, second = learn("Open the door", "Open YouTube"), learn("open the door", "open Edge")
    assert add_correction([first], second) == [second]


async def test_a_new_correction_works_without_a_restart(monkeypatch):
    saved, passed = [], []
    words = CustomWords(lambda: ["Spotify"], lambda: saved)

    async def push(frame, direction):
        passed.append(frame.text)

    monkeypatch.setattr(words, "push_frame", push)
    for _ in range(2):
        frame = TranscriptionFrame(text="Open the door and Spotifi", user_id="", timestamp="")
        await words.process_frame(frame, FrameDirection.DOWNSTREAM)
        saved.append(learn("Open the door", "Open YouTube"))
    assert passed == ["Open the door and Spotify", "Open YouTube and Spotify"]


def test_stop_correction_never_rewrites_a_longer_sentence():
    correction = learn("Okay, it's not", "Okay, stop.")
    assert correction["whole"]
    for whole in (True, False):
        saved = [dict(correction, whole=whole)]
        assert apply_corrections("Okay, it's not ready", saved) == "Okay, it's not ready"
        assert apply_corrections("Okay, it's not", saved) == "Okay stop"
