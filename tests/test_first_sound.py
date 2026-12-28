"""The first phrase of a reply is a race between the online voice and the one on this PC (phase 4 of the
reliability plan, voice/edge.py): the user hears whichever has sound first, and never both."""
import asyncio
import sys
import time

import numpy as np
import pytest
from pipecat.frames.frames import TTSAudioRawFrame

from brain.router import fix_swapped_letters
from plugins.conversation.plugin import HELLO, I_HEAR_YOU
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_speech_recovery import Voice, audio
from voice import edge
from voice.edge import KEPT_SILENCE, SAMPLE_RATE, HeadStart, without_silence
from voice.reply_cache import COMMON
from voice.speech import WARM_PHRASES


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(edge, "LOCAL_STARTS_AFTER", 0.02)
    monkeypatch.setattr(edge, "PATIENCE", 0.1)


class Slow(Voice):
    """The online voice needs `online` seconds for its sound."""

    def __init__(self, online: float, **kwargs):
        super().__init__(**kwargs)
        speak = self.edge.stream

        async def late(text):
            await asyncio.sleep(online)
            async for piece in speak(text):
                yield piece

        self.edge.stream = late


async def test_the_online_voice_speaks_when_it_is_quick_and_the_local_one_never_starts():
    voice = Voice()
    assert audio(await voice.say("It is five.")) == b"edge"
    assert voice.spoken == [] and voice.fallback == ""


async def test_the_local_voice_speaks_when_the_online_one_is_slow():
    voice = Slow(online=2)
    began = time.perf_counter()
    assert audio(await voice.say("It is five.")) == b"ko"
    assert time.perf_counter() - began < 1
    assert voice.spoken == ["It is five."] and voice.fallback == "slower" and voice.last_voice is None


async def test_the_online_voice_is_still_taken_within_the_patience():
    voice = Slow(online=0.05)
    assert audio(await voice.say("It is five.")) == b"edge"
    assert voice.last_voice == "edge" and voice.failures == []


async def test_the_rest_of_a_reply_keeps_the_voice_that_began_it():
    voice = Slow(online=2)
    await voice.say("It is five.")
    assert audio(await voice.say("Time for tea.")) == b"ko"
    assert voice.edge.calls == 0


async def test_only_the_first_phrase_is_a_race():
    voice = Voice()
    await voice.say("It is five.")
    voice.edge.steps = ["hang"]
    later = asyncio.create_task(voice.say("Time for tea."))
    await voice.edge.reached.wait()
    await asyncio.sleep(0.2)
    assert not later.done() and voice.spoken == []
    later.cancel()


async def test_an_online_voice_that_loses_twice_rests_so_the_voice_stops_changing():
    voice = Slow(online=2)
    await voice.say("One.", "a")
    assert not voice.edge.resting()
    await voice.say("Two.", "b")
    assert voice.edge.resting()


async def test_online_only_never_starts_the_local_voice():
    voice = Slow(online=0.3, mode="edge")
    assert audio(await voice.say("It is five.")) == b"edge"
    assert voice.spoken == []


async def test_a_phrase_made_ahead_of_time_waits_for_the_online_voice():
    voice = Slow(online=0.3)
    assert audio(await voice.say("Paused.", "warm-up-1")) == b"edge"
    assert voice.spoken == []


async def test_a_broken_local_voice_leaves_the_slow_online_one():
    voice = Slow(online=0.3)
    voice.fail = True
    assert audio(await voice.say("It is five.")) == b"edge"
    assert voice.failures == []


async def test_stop_ends_both_voices():
    voice = Voice("hang")
    going = asyncio.create_task(voice.say("It is five."))
    await voice.edge.reached.wait()
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going
    assert voice.edge.closed == 1
    await asyncio.sleep(0.05)
    assert voice.spoken == [] and not voice.edge.resting()


async def test_the_local_voice_is_stopped_when_it_is_not_needed():
    closed = []

    async def frames():
        try:
            yield TTSAudioRawFrame(audio=b"ko", sample_rate=24000, num_channels=1)
            await asyncio.Event().wait()
        finally:
            closed.append(True)

    local = HeadStart(frames())
    await local.has_sound.wait()
    await local.stop()
    assert closed == [True]


def test_the_silence_before_the_first_word_is_left_out():
    quiet = np.zeros(SAMPLE_RATE // 5, dtype=np.int16)
    word = np.full(2400, 3000, dtype=np.int16)
    kept = np.frombuffer(without_silence(np.concatenate([quiet, word]).tobytes()), dtype=np.int16)
    assert len(kept) == len(word) + int(KEPT_SILENCE * SAMPLE_RATE)
    assert without_silence(word.tobytes()) == word.tobytes()
    assert without_silence(quiet.tobytes()) == b""


# Everyday sentences that needed Claude before


async def test_everyday_sentences_are_answered_without_claude(jarvis, monkeypatch):  # noqa: F811
    windows = sys.modules[type(jarvis.manager.plugins["windows"].plugin).__module__]
    monkeypatch.setattr(windows, "open_windows", lambda: [
        (1, "A long private title", "msedge"), (2, "Another title", "msedge"), (3, "Songs", "spotify")])

    async def say(text):
        return (await jarvis.router.answer(text)).text

    assert await say("Can you hear me?") == "Yes, I can hear you."
    assert await say("Hey Jarvis") == "Hey, what can I do for you?"
    assert await say("What windows are open?") == "Edge and Spotify are open."
    assert await say("Set an alarm for 7 tomorrow morning") == await say("Set an alarm for 7:00 tomorrow")


def test_what_is_said_most_is_ready_as_sound():
    assert {HELLO, I_HEAR_YOU} <= COMMON and {HELLO, I_HEAR_YOU} <= set(WARM_PHRASES)
    assert set(WARM_PHRASES) <= COMMON


def test_only_swapped_letters_are_put_right():
    known = {"update", "yourself", "night", "timer"}
    assert fix_swapped_letters("Udpate yourslef", known) == "update yourself"
    assert fix_swapped_letters("Good thing", known) == "Good thing"  # not "good night"
    assert fix_swapped_letters("Set a tamer", known) == "Set a tamer"
