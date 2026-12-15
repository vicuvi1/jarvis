"""Talking over Jarvis: the mic stays open while it thinks and speaks, without hearing itself."""
import asyncio

import numpy as np
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    InterruptionFrame,
    TranscriptionFrame,
)

from brain.router import RouterReply
from core.settings import DEFAULTS
from tests.test_brain import manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_follow_up import claude_says, listening_engine, make_gate
from tests.test_interrupt import STORY, Talk
from tests.test_wake_word import FakeTurnModel, FakeVad, frame
from voice.echo import EchoCanceller
from voice.wake_word import BARGE_IN_VAD, MAX_LOST_DB, WakeWordGate

MIC_RATE, SPEAKER_RATE = 16000, 24000


def barge_in_engine(engine):  # noqa: F811
    listening_engine(engine).barge_in = True
    return engine


def noise(rate, seconds, seed=0):
    """Speech-like sound: noise that gets louder and quieter four times a second."""
    count = int(16000 * seconds)
    t = np.arange(count) / 16000
    sound = np.random.default_rng(seed).standard_normal(count) * 4000 * (1 + np.sin(8 * np.pi * t))
    at = np.arange(int(rate * seconds)) * 16000 / rate
    return np.interp(at, np.arange(count), sound)


async def mic_after_cancelling(jarvis: bool, user: bool) -> EchoCanceller:
    """Four seconds: Jarvis's sound reaches the mic 0.1 s late; the user talks at the end."""
    echo = EchoCanceller()
    await echo.start(MIC_RATE)
    mic = np.zeros(4 * MIC_RATE)
    if jarvis:
        echo.played(noise(SPEAKER_RATE, 4).astype(np.int16).tobytes(), SPEAKER_RATE)
        mic[1600:] += noise(MIC_RATE, 4)[:-1600] * 0.5
    if user:
        mic[-MIC_RATE:] += noise(MIC_RATE, 1, seed=1)
    audio = np.clip(mic, -32768, 32767).astype(np.int16)
    for start in range(0, len(audio), 320):
        cleaned = await echo.filter(audio[start:start + 320].tobytes())
        assert len(cleaned) == 640
    return echo


def test_it_is_on_by_default():
    assert DEFAULTS["barge_in"] is True


async def test_jarvis_does_not_hear_itself():
    echo = await mic_after_cancelling(jarvis=True, user=False)
    assert echo.lost_db() > MAX_LOST_DB


async def test_the_user_is_heard_while_jarvis_speaks():
    echo = await mic_after_cancelling(jarvis=True, user=True)
    assert echo.lost_db() < MAX_LOST_DB


async def test_a_quiet_room_changes_nothing():
    echo = await mic_after_cancelling(jarvis=False, user=True)
    assert abs(echo.lost_db()) < 3


async def test_leftover_echo_does_not_open_a_turn_but_the_user_does():
    events, lost = [], 30.0
    gate = make_gate(events)
    gate.echo_lost_db = lambda: lost
    gate.vad = FakeVad([VADState.SPEAKING] * 2)
    gate.open_while_speaking()
    assert gate.vad.params == BARGE_IN_VAD
    await gate.process_frame(frame(5), None)
    assert events == []
    lost = 5.0
    await gate.process_frame(frame(5), None)
    assert events == ["open"]


def test_the_mic_is_open_while_jarvis_thinks_and_speaks(engine):  # noqa: F811
    barge_in_engine(engine)
    engine.gate.released_at = 0.0

    async def after_turn():
        engine._after_turn(True)

    engine.run(after_turn())
    assert engine.gate.open == "thinking"
    engine._on_audio(BotStartedSpeakingFrame())
    assert engine.gate.open == "speaking"
    engine._on_audio(BotStoppedSpeakingFrame())
    assert engine.gate.open is False


def test_the_mic_stays_open_between_let_me_check_and_the_answer(engine):  # noqa: F811
    barge_in_engine(engine)
    claude_says(engine, "Let me check.", tool=True)
    engine._on_audio(BotStartedSpeakingFrame())
    engine._on_audio(BotStoppedSpeakingFrame())
    assert engine.gate.open == "thinking"


def test_the_setting_keeps_the_mic_closed_while_jarvis_speaks(engine):  # noqa: F811
    listening_engine(engine).barge_in = False
    engine._on_audio(BotStartedSpeakingFrame())
    assert engine.gate.open is False


def test_after_stop_jarvis_listens_for_what_you_want_instead(engine):  # noqa: F811
    barge_in_engine(engine)
    events = []
    engine.on_event = events.append
    engine._on_transcript(TranscriptionFrame(text="Stop.", user_id="", timestamp=""))
    assert events[-1] == {"type": "status", "value": "idle"}
    assert engine.gate.open is True


async def test_the_users_voice_stops_claude_mid_answer(manager):  # noqa: F811
    gate = WakeWordGate("off", None, FakeTurnModel([EndOfTurnState.COMPLETE]),
                        lambda: None, lambda had: None)
    async with Talk(manager, gate, [STORY]) as talk:
        await talk.ask("Tell me a story.")
        await talk.until(lambda: talk.claude.words_sent >= 3)

        gate.open_while_speaking()
        gate.vad = FakeVad([VADState.SPEAKING])
        await gate.process_frame(frame(1000), None)
        await talk.until(lambda: InterruptionFrame.__name__ in talk.seen.names[1:])
        words_when_stopped = talk.claude.words_sent
        await asyncio.sleep(0.3)

        assert gate.held and talk.claude.words_sent == words_when_stopped < len(STORY)
        await gate.end_wake_turn()


async def test_a_typed_question_survives_the_interruption_it_causes(engine, manager):  # noqa: F811
    """"open obsidina an vsc": the open intent looks for the app for a second, then leaves it
    to Claude. The new turn's own interruption must not cancel that."""
    gate = WakeWordGate("off", None, FakeTurnModel(), lambda: None, lambda had: None)
    async with Talk(manager, gate, [["Opening both."]]) as talk:
        async def slow(text, own_words):
            await asyncio.sleep(0.4)

        talk.brain.router.router.answer = slow
        engine.transcript_tap = talk.tap
        await engine._send_text("open obsidina an vsc")
        await talk.until(lambda: talk.seen.text == "Opening both.")


async def test_an_instant_reply_can_be_interrupted_at_once(manager):  # noqa: F811
    """The router answers without Claude, so Pipecat still sees the user's turn as open. The
    voice must silence Jarvis anyway."""
    gate = WakeWordGate("off", None, FakeTurnModel(), lambda: None, lambda had: None)
    async with Talk(manager, gate, []) as talk:
        async def instant(text, own_words):
            return RouterReply("Set your city in the settings.")

        talk.brain.router.router.answer = instant
        await talk.ask("What's the weather?")
        await asyncio.sleep(0.3)
        before = talk.seen.names.count("InterruptionFrame")
        await gate.press()
        await talk.until(
            lambda: talk.seen.names.count("InterruptionFrame") > before, timeout=1.0)
