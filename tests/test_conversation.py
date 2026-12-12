"""Open conversation: starting, ending, the open microphone, and staying quiet when overhearing."""
import time
from types import SimpleNamespace

import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from brain.confirm import ConfirmGate, needs_no_answer
from brain.pipeline import OPEN_MICROPHONE_NOTE
from core.mistakes import could_be_instant
from core.turns import find_problems
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_follow_up import FakeGate, FakeTurnModel, FakeVad, frame, make_gate
from voice.silence import SilentReply

DOWN = FrameDirection.DOWNSTREAM


async def test_lets_talk_and_thats_all(jarvis):  # noqa: F811
    changes = []

    async def changed(on):
        changes.append(on)

    jarvis.manager.bus.subscribe("conversation", changed)
    assert await say(jarvis, "That's all.") is None
    assert "listening" in await say(jarvis, "Okay, let's talk.")
    assert await say(jarvis, "That's all, thanks.") == "Okay, talk to you later."
    assert await say(jarvis, "Bye") is None
    assert changes == [True, False]


async def test_the_open_microphone_needs_no_key_or_name_until_it_is_closed():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    gate.vad = FakeVad([VADState.SPEAKING, VADState.QUIET, VADState.SPEAKING])
    gate.always_open = True
    await gate.process_frame(frame(5), None)
    await gate.process_frame(frame(5), None)
    assert not gate.by_wake
    await gate.process_frame(frame(5), None)
    assert events.count("open") == 2
    gate.by_wake = gate.held = gate.always_open = False
    await gate.process_frame(frame(1000), None)
    assert events.count("open") == 2


def test_a_quiet_conversation_ends_by_itself(engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr("voice.engine.CONVERSATION_ENDS_AFTER_SECS", 0.05)
    said = []

    async def announce(text):
        said.append(text)

    engine.gate, engine._announce = FakeGate(), announce
    engine.run(engine.manager.bus.publish("conversation", True))
    assert engine.conversation and engine.gate.always_open
    time.sleep(0.3)
    assert not engine.conversation and not engine.gate.always_open
    assert len(said) == 1


async def test_claude_is_told_that_the_microphone_is_open(manager):  # noqa: F811
    processor = router_processor(manager, ConfirmGate(), [])
    for on in (True, False):
        processor.open_microphone = lambda on=on: on
        heard = TranscriptionFrame(text="Tell me a story", user_id="", timestamp="")
        await processor.process_frame(heard, DOWN)
        assert (OPEN_MICROPHONE_NOTE in heard.text) is on


@pytest.mark.parametrize("parts, shown, silent", [
    (["(sil", "ent)"], "", 1), (["(silent)", " okay"], "", 1), ([" (Silent)."], "", 1),
    (["Hey", " there"], "Hey there", 0), (["(", "laughs) ok"], "(laughs) ok", 0), ([], "", 0),
])
async def test_a_silent_answer_is_taken_out(parts, shown, silent):
    told, pushed = [], []
    filter_ = SilentReply(lambda: told.append(1))

    async def push_frame(one, direction=DOWN):
        pushed.append(one)

    filter_.push_frame = push_frame
    for one in [LLMFullResponseStartFrame(), *map(LLMTextFrame, parts), LLMFullResponseEndFrame()]:
        await filter_.process_frame(one, DOWN)
    assert "".join(one.text for one in pushed if isinstance(one, LLMTextFrame)) == shown
    assert len(told) == silent
    assert isinstance(pushed[-1], LLMFullResponseEndFrame)


def test_overheard_turns_are_no_problem_in_the_talk_log():
    turn = {"ts": 0, "text": "Mum, dinner is ready", "reply": None, "error": None, "actions": [],
            "answered_by": "quiet", "secs": 2, "stt_ms": 1, "llm_ms": None, "audio_ms": None}
    assert find_problems(turn, None, now=1000) == []


def test_an_answer_like_yeah_is_neither_cut_off_nor_a_slow_command():
    turn = {"ts": 0, "text": "Yeah. Go ahead.", "reply": None, "error": None, "secs": 2,
            "answered_by": None, "stt_ms": 1, "llm_ms": None, "audio_ms": None, "actions": []}
    newer = {"ts": 5, "text": "What's the weather?"}
    assert find_problems(turn, newer, now=1000) == []
    assert find_problems(turn | {"text": "Open it now"}, newer, now=1000)
    action = {"name": "system__open_app", "args": {}, "status": "ok"}
    assert could_be_instant(turn | {"actions": [action]}) is None
    assert could_be_instant(turn | {"text": "Open it", "actions": [action]})


def test_a_sentence_that_stops_in_the_middle_waits_for_the_rest():
    for text in ("Now search for lofi beats and", "Open the...", "Search for music and put it"):
        assert needs_no_answer(text, jarvis_asked=False)
    for text in ("Play the A team", "Where did I put it?", "What are you up to"):
        assert not needs_no_answer(text, jarvis_asked=False)


def test_clicking_a_question_twice_asks_it_once(engine):  # noqa: F811
    sent = []

    async def frame(one, direction=DOWN):
        sent.append(one)

    engine.transcript_tap = SimpleNamespace(push_frame=frame, broadcast_interruption=frame)
    engine.last_sent, engine.last_sent_at = ("typed", "Any mail?"), time.monotonic()
    engine.run(engine._send_text("Any mail?"))
    assert sent == []
