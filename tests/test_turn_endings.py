"""Hearing 07: why each turn ended is written down (never what was said), and the fixed
sequences below replay the ways a turn opens and closes with a stand-in VAD, turn model and
recogniser. They are today's timing: no threshold was changed."""
import numpy as np
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import InputAudioRawFrame

from tests.test_engine import engine  # noqa: F401
from tests.test_wake_word import FakeTurnModel, FakeVad, frame, hears, make_gate, say_jarvis
from voice import wake_word
from voice.push_to_talk import PushToTalkGate

SPEAKING, QUIET = VADState.SPEAKING, VADState.QUIET


async def talk(gate, states, value=5):
    gate.vad = FakeVad(states)
    for _ in states:
        await gate.process_frame(frame(value), None)


def sound(gate) -> bytes:
    return b"".join(chunk.audio for chunk in gate.chunks)


async def test_a_finished_sentence_after_a_short_pause_ends_by_the_turn_model():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    await say_jarvis(gate)
    await talk(gate, [SPEAKING] * 5 + [QUIET])
    assert events == ["wake", "end:True"] and gate.ended_by == "smart_turn"


async def test_an_unfinished_sentence_goes_on_and_only_the_long_silence_ends_it():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE], fallback_frames=4))
    await say_jarvis(gate)
    await talk(gate, [SPEAKING] * 3 + [QUIET] * 3)
    assert events == ["wake"] and gate.ended_by == ""
    await talk(gate, [QUIET])
    assert events == ["wake", "end:True"] and gate.ended_by == "silence"


async def test_a_hesitation_at_the_long_silence_waits_once_more_and_says_so(monkeypatch):
    monkeypatch.setattr(wake_word, "HESITATION_MIN_SECS", 0)
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE], fallback_frames=2))
    gate.hear = hears("so I was, hmm")
    await say_jarvis(gate)
    await talk(gate, [SPEAKING] * 3 + [QUIET] * 2)
    assert events == ["wake"] and gate.extended and gate.extra_left > 0
    gate.extra_left = 0.03
    await talk(gate, [QUIET])
    assert events == ["wake", "end:True"] and gate.ended_by == "hesitation_wait"


async def test_a_complete_command_never_pays_for_the_hesitation_check():
    """The check runs only at the long silence, never when the turn model says the sentence is
    over after a short pause: no recognition is run there."""
    events, heard = [], []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    gate.hear = lambda samples: heard.append(len(samples)) or "and"
    await say_jarvis(gate)
    await talk(gate, [SPEAKING] * 5 + [QUIET])
    assert events == ["wake", "end:True"] and heard == [] and not gate.extended


async def test_nothing_said_after_the_name_ends_without_a_turn(monkeypatch):
    monkeypatch.setattr(wake_word, "NO_SPEECH_TIMEOUT_SECS", 0.01)
    events = []
    gate = make_gate(events)
    await say_jarvis(gate)
    await gate.turn_task
    assert events == ["wake", "end:False"] and gate.ended_by == "no_speech"


async def test_the_key_takes_over_a_turn_without_losing_or_doubling_its_sound():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE] * 9))
    said = np.full(1600, 7, dtype=np.int16)
    await gate.start_turn_with(said)
    await gate.process_frame(frame(9), None)
    before = sound(gate)
    await gate.press()
    assert not gate.by_wake and gate.held and sound(gate) == before
    assert before.count(said.tobytes()) == 1
    await gate.process_frame(InputAudioRawFrame(audio=np.full(16000, 11, dtype=np.int16).tobytes(),
                                                sample_rate=16000, num_channels=1), None)
    assert await gate.release() is True
    assert gate.ended_by == "key" and gate.pushed.count("InputAudioRawFrame") == 1
    assert events == ["wake"]


async def test_the_talk_key_and_mute_say_how_they_ended():
    gate = PushToTalkGate("off")

    async def push_frame(pushed, direction=None):
        pass

    gate.push_frame = push_frame
    await gate.press()
    await gate.release()
    assert gate.ended_by == "key"
    await gate.press()
    assert gate.ended_by == ""
    await gate.cancel()
    assert gate.ended_by == "cancelled"


def test_the_engine_keeps_how_a_turn_was_taken_and_no_words(engine):  # noqa: F811
    engine.gate = PushToTalkGate("off")
    engine.gate.ended_by, engine.gate.trailing_ms = "smart_turn", 260
    engine.turn_opened_by = "voice"
    engine._note_capture(True)
    assert list(engine.captures) == [{"mode": "voice", "ended_by": "smart_turn", "had_speech": True,
                                      "waited_ms": 260, "asked_again": False}]
    assert engine.events == []
    engine.gate.dictated = True
    engine._note_capture(True)
    assert engine.captures[-1]["mode"] == "dictation"
    engine.private = True
    engine._note_capture(True)
    assert len(engine.captures) == 2
    for _ in range(60):
        engine.private = False
        engine._note_capture(False)
    assert len(engine.captures) == 50
