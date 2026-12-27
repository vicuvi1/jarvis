"""Voice settings 02: releasing the talk key sends the turn, Mute throws it away.

Before, Mute while the key was held (or while a turn opened by the name was running) ended the
turn the way a release does: the recording went to speech recognition and the command ran."""
import time
from types import SimpleNamespace

import numpy as np
from pipecat.frames.frames import InputAudioRawFrame, TranscriptionFrame

from core.turns import recent_turns
from tests.test_engine import engine  # noqa: F401
from tests.test_whole_engine import whole_engine  # noqa: F401
from voice.wake_word import WakeWordGate

SOUND = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16)


def knows_the_words(running):
    """The stand-in recogniser always hears "What lime is it?": with this it is the clock."""
    running.settings.set("corrections", [{"heard": "What lime is", "meant": "What time is", "whole": False}])


def talk(running):
    running.engine.run(running.microphone.push_frame(InputAudioRawFrame(SOUND.tobytes(), 16000, 1)))
    time.sleep(0.2)


def mute(running, muted=True):
    running.engine.muted = muted
    running.engine.run(running.engine._apply_mute())


def wait_for_an_answer(running, secs=1.5):
    for _ in range(int(secs / 0.05)):
        if running.speaker.said:
            break
        time.sleep(0.05)
    return running.speaker.said


def statuses(running):
    return [event["value"] for event in running.events if event["type"] == "status"]


def test_mute_while_the_key_is_held_runs_nothing_and_unmuting_starts_empty(whole_engine):  # noqa: F811
    running, gate = whole_engine, whole_engine.engine.gate
    knows_the_words(running)
    running.engine.run(running.engine._press())
    talk(running)
    assert gate.held and gate.chunks
    mute(running)
    assert not gate.held and gate.chunks == [] and gate.pre_roll == []
    assert wait_for_an_answer(running, 1.0) == []
    assert statuses(running)[-1] == "idle" and running.engine.waiting_for_words == type(running.engine.waiting_for_words)()
    assert [turn for turn in recent_turns(running.db, folder=running.folder) if turn["heard"]] == []
    talk(running)  # while muted nothing is kept, not even for the next turn's beginning
    assert gate.pre_roll == [] and len(gate.recent) == 0

    mute(running, False)
    running.engine.run(running.engine._press())
    assert gate.chunks == []
    talk(running)
    running.engine.run(running.engine._release())
    assert wait_for_an_answer(running) and "It's" in running.speaker.said[0]
    assert len(running.speaker.said) == 1


def test_mute_ends_a_turn_opened_by_the_name_and_the_time_for_a_follow_up(whole_engine):  # noqa: F811
    running, gate = whole_engine, whole_engine.engine.gate
    assert isinstance(gate, WakeWordGate)
    running.engine.run(gate.start_turn_with(SOUND))
    assert gate.by_wake and gate.held and gate.heard_speech
    mute(running)
    assert not gate.by_wake and not gate.held and not gate.heard_speech and gate.chunks == []
    assert wait_for_an_answer(running, 1.0) == []

    mute(running, False)
    gate.open_follow_up()
    talk(running)
    mute(running)
    assert gate.follow_up_until == 0.0 and len(gate.recent) == 0 and not gate.held
    assert wait_for_an_answer(running, 0.5) == []


def test_mute_while_dictating_types_nothing(whole_engine):  # noqa: F811
    running = whole_engine
    running.engine.run(running.engine._press(True))
    talk(running)
    mute(running)
    time.sleep(0.5)
    assert [event for event in running.events if event["type"] == "dictation"] == []
    assert not running.engine.gate.held and statuses(running)[-1] == "idle"


def test_dictation_whose_words_come_back_after_mute_is_not_typed(engine):  # noqa: F811
    async def nothing_open():
        return False

    engine.gate = SimpleNamespace(dictated=True, held=False, muted=False, cancel=nothing_open)
    engine.inputs = 3
    engine.waiting_for_words.append((3, True))
    engine.muted = True
    engine.run(engine._apply_mute())
    engine._on_heard(TranscriptionFrame(text="made up words", user_id="", timestamp=""))
    engine._on_dictated("made up words")
    assert [event for event in engine.events if event["type"] == "dictation"] == []

    engine.inputs = 4
    engine.waiting_for_words.append((4, True))
    engine._on_heard(TranscriptionFrame(text="new words", user_id="", timestamp=""))
    engine._on_dictated("new words")
    assert [event["text"] for event in engine.events if event["type"] == "dictation"] == ["new words"]


def test_mute_after_the_key_was_released_lets_that_question_finish_once(whole_engine):  # noqa: F811
    running = whole_engine
    knows_the_words(running)
    running.engine.run(running.engine._press())
    talk(running)
    running.engine.run(running.engine._release())
    mute(running)
    assert wait_for_an_answer(running) and len(running.speaker.said) == 1
    time.sleep(0.3)
    assert len(running.speaker.said) == 1
    assert recent_turns(running.db, folder=running.folder)[0]["answered_by"] == "instant: clock"
    talk(running)
    assert not running.engine.gate.held and len(running.speaker.said) == 1
