"""Follow-up without the key or wake word: the mic opens for a few seconds after an answer."""
from types import SimpleNamespace

from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)

from core.settings import DEFAULTS
from tests.test_engine import engine  # noqa: F401
from tests.test_wake_word import FakeTurnModel, FakeVad, frame
from voice.wake_word import FIRST_GAIN_DB, SAMPLE_RATE, WakeWordGate


def make_gate(events, turn_model=None, gain="off"):
    """The gate as push-to-talk mode uses it: no wake word model."""
    gate = WakeWordGate(gain, None, turn_model or FakeTurnModel(), lambda: events.append("open"),
                        lambda had_speech: events.append(f"end:{had_speech}"))
    gate.pushed = []

    async def push_frame(pushed_frame, direction=None):
        gate.pushed.append(type(pushed_frame).__name__)

    gate.push_frame = push_frame
    return gate


class FakeGate(WakeWordGate):
    """Only remembers whether the follow-up window is open."""

    def __init__(self):
        self.held = False
        self.open = False

    def open_follow_up(self):
        self.open = True

    def open_while_thinking(self):
        self.open = "thinking"

    def open_while_speaking(self):
        self.open = "speaking"

    def close_follow_up(self):
        self.open = False


def listening_engine(engine):  # noqa: F811
    engine.gate = FakeGate()
    engine.follow_up = True
    return engine


def claude_says(engine, text="It will rain.", tool=False):  # noqa: F811
    engine._on_llm(LLMFullResponseStartFrame())
    if text:
        engine._on_llm(LLMTextFrame(text))
    if tool:
        engine._on_llm(FunctionCallsStartedFrame(function_calls=[]))
    engine._on_llm(LLMFullResponseEndFrame())


def jarvis_speaks(engine):  # noqa: F811
    engine._on_audio(BotStartedSpeakingFrame())
    engine._on_audio(BotStoppedSpeakingFrame())


def test_follow_up_is_on_by_default():
    assert DEFAULTS["follow_up"] is True


async def test_without_a_wake_model_only_a_follow_up_opens_the_mic():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    gate.vad = FakeVad([VADState.SPEAKING] * 5 + [VADState.QUIET])
    await gate.process_frame(frame(1000), None)
    await gate.process_frame(frame(5), None)
    assert events == [] and not gate.held and gate.vad.heard == []
    gate.open_follow_up()
    await gate.process_frame(frame(5), None)
    assert events == ["open"] and gate.by_wake
    for _ in range(5):
        await gate.process_frame(frame(5), None)
    assert events == ["open", "end:True"]
    assert "VADUserStoppedSpeakingFrame" in gate.pushed


async def test_the_window_closes_when_jarvis_speaks_again():
    events = []
    gate = make_gate(events)
    gate.vad = FakeVad([VADState.SPEAKING])
    gate.open_follow_up()
    gate.close_follow_up()
    await gate.process_frame(frame(5), None)
    assert events == [] and not gate.held


async def test_the_window_does_not_open_while_the_key_is_held():
    gate = make_gate([])
    await gate.press()
    gate.open_follow_up()
    assert gate.follow_up_until == 0.0


async def test_a_key_recording_sets_the_gain_for_the_follow_up():
    events = []
    gate = make_gate(events, gain="auto")
    await gate.press()
    for _ in range(SAMPLE_RATE // 1280):
        await gate.process_frame(frame(100), None)
    await gate.release()
    gate.open_follow_up()
    gate.vad = FakeVad([VADState.QUIET])
    await gate.process_frame(frame(100), None)
    assert gate.turn_gain_db == 30.0 and gate.vad.heard[0] == 3162


async def test_a_short_click_on_the_key_leaves_the_gain_alone():
    gate = make_gate([], gain="auto")
    await gate.press()
    await gate.process_frame(frame(100), None)
    await gate.release()
    assert gate.turn_gain_db == FIRST_GAIN_DB


def test_the_mic_opens_after_claude_has_answered(engine):  # noqa: F811
    listening_engine(engine)
    claude_says(engine)
    assert not engine.gate.open
    jarvis_speaks(engine)
    assert engine.gate.open


def test_the_mic_opens_after_an_instant_reply(engine):  # noqa: F811
    listening_engine(engine)
    engine._on_reply("Volume set to 30.")
    jarvis_speaks(engine)
    assert engine.gate.open


def test_the_mic_stays_closed_after_a_timer_or_an_error(engine):  # noqa: F811
    listening_engine(engine)
    engine.run(engine._announce("Your timer is done."))
    jarvis_speaks(engine)
    assert not engine.gate.open
    claude_says(engine, text=None)
    jarvis_speaks(engine)
    assert not engine.gate.open


def test_the_mic_stays_closed_while_a_tool_runs(engine):  # noqa: F811
    listening_engine(engine)
    claude_says(engine, "Let me check.", tool=True)
    jarvis_speaks(engine)
    assert not engine.gate.open
    claude_says(engine, "Two new emails.")
    jarvis_speaks(engine)
    assert engine.gate.open


def test_the_mic_opens_for_the_yes_after_a_confirmation_question(engine):  # noqa: F811
    listening_engine(engine)
    claude_says(engine, text=None, tool=True)
    engine._on_reply("Send the email? Say yes or no.")
    jarvis_speaks(engine)
    assert engine.gate.open


def test_one_reply_opens_the_mic_once(engine):  # noqa: F811
    listening_engine(engine)
    claude_says(engine)
    jarvis_speaks(engine)
    engine.run(engine._announce("Your timer is done."))
    engine._on_audio(BotStartedSpeakingFrame())
    assert not engine.gate.open
    engine._on_audio(BotStoppedSpeakingFrame())
    assert not engine.gate.open


def test_the_setting_turns_it_off(engine):  # noqa: F811
    listening_engine(engine).follow_up = False
    claude_says(engine)
    jarvis_speaks(engine)
    assert not engine.gate.open


def test_pressing_the_key_forgets_the_interrupted_reply(engine):  # noqa: F811
    listening_engine(engine)
    engine.dictation = SimpleNamespace(on=False)
    claude_says(engine)

    async def press():
        engine.gate.press = lambda: _nothing()
        await engine._press()

    async def _nothing():
        pass

    engine.run(press())
    jarvis_speaks(engine)
    assert not engine.gate.open

