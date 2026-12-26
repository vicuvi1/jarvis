"""Two bugs of the bug hunt of 2026-12-25: "okay, forget it" deleted things, and a second key
pressed before the words were back sent dictated text to Claude, or typed a question."""
import asyncio
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import InputAudioRawFrame, TranscriptionFrame
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService

from brain.confirm import is_no, is_yes
from tests.test_whole_engine import PassOn, Speaks, whole_engine  # noqa: F401
from voice import engine as engine_module

SOUND = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16).tobytes()


@pytest.mark.parametrize("text", ["Okay, forget it.", "Yeah, forget it", "Sure, forget about it.", "Forget it!",
                                  "ok forget that", "Da, forget it"])
def test_forget_it_is_a_no_to_a_deletion(text):
    for question in ("Delete the email from Dana?", "Remove 3 files?", "Clear the to-do list?",
                     "I'm not sure I heard Dana right. Delete the email from Dana?"):
        assert not is_yes(text, question) and is_no(text)


def test_forget_it_is_still_a_yes_when_asked_about_forgetting():
    assert is_yes("Yes, forget it", "Forget that you like tea?")
    assert is_yes("Yes, delete it", "Forget that you like tea?")
    assert is_yes("Yes, remove it", "Delete the email?")
    assert not is_no("Forget that I like tea")


class SlowEars(SegmentedSTTService):
    """Real speech recognition's queue, with a script. Like Whisper, it says nothing at all
    about a recording without words (None)."""

    def __init__(self, lines):
        super().__init__(settings=STTSettings(model="script", language=None))
        self.lines = list(lines)

    async def run_stt(self, audio):
        await asyncio.sleep(0.8)
        if line := self.lines.pop(0):
            yield TranscriptionFrame(line, "", "")


@pytest.mark.parametrize("lines, dictated, typed, asked", [
    (["Dear Ana", "What time is it?"], [True, False], ["Dear Ana"], ["What time is it?"]),
    (["What time is it?", "Dear Ana"], [False, True], ["Dear Ana"], ["What time is it?"]),
    ([None, "What time is it?"], [True, False], [], ["What time is it?"]),
    ([None, "Dear Ana"], [False, True], ["Dear Ana"], []),
    (["Dear Ana", "Love, Tom"], [True, True], ["Dear Ana", "Love, Tom"], []),
])
def test_words_go_where_their_own_key_sent_them(whole_engine, monkeypatch, lines, dictated, typed, asked):  # noqa: F811
    engine, ears, microphone = whole_engine.engine, SlowEars(lines), PassOn()
    monkeypatch.setattr(engine_module, "make_stt", lambda *args: ears)
    monkeypatch.setattr(engine_module, "make_tts", lambda *args: Speaks())
    monkeypatch.setattr(engine_module, "EchoCancellingTransport", lambda params: SimpleNamespace(
        input=lambda: microphone, output=PassOn, echo=SimpleNamespace(lost_db=lambda: 0.0, set_headset_mode=lambda on: None)))
    engine.run(engine._restart(whole_engine.settings.all(), "key"))
    time.sleep(0.5)  # until the new pipeline runs
    del whole_engine.events[:]
    releases = []
    for dictate in dictated:  # the second key goes down while the first words are still being recognised
        engine.run(engine._press(dictate=dictate))
        engine.run(microphone.push_frame(InputAudioRawFrame(SOUND, 16000, 1)))
        time.sleep(0.2)
        releases.append(asyncio.run_coroutine_threadsafe(engine._release(), engine.loop))
        time.sleep(0.1)
    until = time.monotonic() + 8
    arrived = lambda: sum(one["type"] in ("dictation", "user") for one in list(whole_engine.events))
    while time.monotonic() < until and (ears.lines or engine.waiting_for_words or arrived() < len(typed + asked)):
        time.sleep(0.05)
    time.sleep(0.3)  # one too many would still come now
    events = list(whole_engine.events)
    assert [one["text"] for one in events if one["type"] == "dictation"] == typed
    assert [one["text"] for one in events if one["type"] == "user"] == asked
    assert not engine.waiting_for_words
    for release in releases:
        release.result(5)
