"""The words are looked for while the gate still waits whether the user goes on talking. They count only
when nothing but silence came after that; otherwise the whole recording is heard as before."""
import asyncio
import threading

import numpy as np
import pytest
from pipecat.frames.frames import InputAudioRawFrame, VADUserStoppedSpeakingFrame

from voice import parakeet
from voice.parakeet import SAMPLE_RATE, HeardAhead, ParakeetSTTService
from voice.push_to_talk import AHEAD_LONGEST_SECS, PushToTalkGate

BLOCK = 320  # 20 ms, as the microphone sends them
SILENCE_SECS = 0.5


def talking(secs: float) -> np.ndarray:
    return (8000 * np.sin(np.arange(int(secs * SAMPLE_RATE)) / 5)).astype(np.int16)


def quiet(secs: float) -> np.ndarray:
    return np.zeros(int(secs * SAMPLE_RATE), dtype=np.int16)


class Ears:
    """Speech recognition that "hears" how many seconds of sound are in a recording. hold: it takes its time."""

    def __init__(self):
        self.heard = []
        self.go_on = threading.Event()
        self.go_on.set()
        self.fails = 0

    def free(self) -> bool:
        return self.go_on.is_set()

    def __call__(self, samples, model=None):
        self.go_on.wait(5)
        if self.fails:
            self.fails -= 1
            raise RuntimeError("no memory")
        self.heard.append(round(np.count_nonzero(np.abs(samples) > 100) / SAMPLE_RATE, 1))
        return f"{self.heard[-1]} seconds", []


@pytest.fixture
def ears(monkeypatch):
    found = Ears()
    monkeypatch.setattr(parakeet, "with_doubts", found)
    monkeypatch.setattr(parakeet, "load_parakeet", lambda: None)
    return found


@pytest.fixture
async def desk(ears, monkeypatch):
    """The gate and the speech recognition behind it, with the frames going straight from one to the other."""
    stt, gate = ParakeetSTTService(), PushToTalkGate(gain=0)
    gate.ahead, gate.words = stt.ahead, []
    stt.ahead.hear = ears

    async def sent(frame, *args):
        if isinstance(frame, InputAudioRawFrame):
            gate.sent = frame.audio
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            padded = gate.sent + bytes(int(SILENCE_SECS * SAMPLE_RATE) * 2)
            gate.words += [words.text async for words in stt.run_stt(padded)]

    async def nothing(*args):
        pass

    monkeypatch.setattr(gate, "push_frame", sent)
    monkeypatch.setattr(gate, "broadcast_interruption", nothing)
    for name in ("start_processing_metrics", "stop_processing_metrics"):
        monkeypatch.setattr(stt, name, nothing)
    return gate


async def hears(gate, *parts):
    for part in parts:
        for start in range(0, len(part), BLOCK):
            gate.chunks.append(InputAudioRawFrame(audio=part[start:start + BLOCK].tobytes(), sample_rate=SAMPLE_RATE, num_channels=1))
            gate.look_ahead()
            await asyncio.sleep(0)
        while gate.ahead.task and not gate.ahead.task.done() and gate.ahead.hear.free():
            await asyncio.sleep(0.005)


async def test_the_words_are_there_when_the_turn_ends(desk, ears):
    await desk.press()
    await hears(desk, talking(1.0), quiet(0.2))
    assert ears.heard == [1.0], "it looked during the silence"
    await hears(desk, quiet(0.3))
    await desk.release()
    assert desk.words == ["1.0 seconds"] and ears.heard == [1.0], "and nothing is heard twice"


async def test_talking_on_after_the_pause_counts(desk, ears):
    await desk.press()
    await hears(desk, talking(1.0), quiet(0.2), talking(0.5))
    await desk.release()
    assert desk.words == ["1.5 seconds"], "the key was released at the last word: heard whole"


async def test_the_last_short_sound_of_a_word_makes_it_look_again(desk, ears):
    """The gap before the s of "minutes" is as long as a pause."""
    await desk.press()
    await hears(desk, talking(1.0), quiet(0.12), talking(0.1), quiet(0.2))
    await desk.release()
    assert desk.words == ["1.1 seconds"] and ears.heard == [1.0, 1.1]


async def test_a_slow_pc_never_gets_the_words_of_an_earlier_pause(desk, ears):
    await desk.press()
    ears.go_on.clear()
    await hears(desk, talking(1.0), quiet(0.2), talking(0.6), quiet(0.2))
    ending = asyncio.create_task(desk.release())
    await asyncio.sleep(0.05)
    ears.go_on.set()
    await ending
    assert desk.words == ["1.6 seconds"]


async def test_the_words_of_a_turn_never_reach_the_next_one(desk, ears):
    await desk.press()
    await hears(desk, talking(1.0), quiet(0.2))
    await desk.cancel()  # Mute
    await desk.press()
    await hears(desk, talking(0.4))
    await desk.release()
    assert desk.words == ["0.4 seconds"]


async def test_when_looking_ahead_fails_the_recording_is_heard_as_usual(desk, ears):
    ears.fails = 1
    await desk.press()
    await hears(desk, talking(1.0), quiet(0.3))
    await desk.release()
    assert desk.words == ["1.0 seconds"]


async def test_a_long_recording_is_only_heard_once(desk, ears):
    await desk.press()
    await hears(desk, talking(AHEAD_LONGEST_SECS), quiet(0.3))
    assert ears.heard == []


async def test_only_the_same_recording_gets_the_words(ears):
    ahead = HeardAhead(ears, SILENCE_SECS)
    assert ahead.start(talking(1.0))
    ahead.keep(b"one")
    assert await ahead.words_for(b"another") is None
    assert await ahead.words_for(b"one and silence") is None, "asked once, then forgotten"
