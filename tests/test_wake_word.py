import numpy as np
import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import InputAudioRawFrame

from voice.name import after_name, without_name
from voice.wake_word import WakeWordGate

CHUNK_SAMPLES = 1280


def hears(text):
    """Stands in for speech recognition: whatever is said, it heard this."""
    return lambda samples: text


async def say_jarvis(gate):
    """Someone says just "Jarvis" and pauses: the gate opens an empty turn."""
    gate.vad = FakeVad([VADState.SPEAKING, VADState.QUIET])
    await gate.process_frame(frame(1000), None)
    await gate.process_frame(frame(1000), None)


class FakeVad:
    def __init__(self, states):
        self.states = iter(states)
        self.heard = []
        self.params = None

    def set_params(self, params):
        self.params = params

    async def analyze_audio(self, audio):
        self.heard.append(np.frombuffer(audio, dtype=np.int16).max())
        return next(self.states)


class FakeTurnModel:
    """Answers each "is the user done?" question from a list; counts silent frames like the real one."""

    def __init__(self, verdicts=(), fallback_frames=100):
        self.verdicts = iter(verdicts)
        self.fallback_frames = fallback_frames
        self.silent_frames = 0
        self.questions = 0

    def set_sample_rate(self, rate):
        pass

    def update_vad_start_secs(self, secs):
        pass

    def clear(self):
        self.silent_frames = 0

    def append_audio(self, audio, is_speech):
        self.silent_frames = 0 if is_speech else self.silent_frames + 1
        if self.silent_frames >= self.fallback_frames:
            return EndOfTurnState.COMPLETE
        return EndOfTurnState.INCOMPLETE

    async def analyze_end_of_turn(self):
        self.questions += 1
        return next(self.verdicts), None


def frame(value=0, samples=CHUNK_SAMPLES):
    audio = np.full(samples, value, dtype=np.int16).tobytes()
    return InputAudioRawFrame(audio=audio, sample_rate=16000, num_channels=1)


def make_gate(events, turn_model=None, gain="off", heard="Jarvis"):
    gate = WakeWordGate(gain, hears(heard), turn_model or FakeTurnModel(), lambda: events.append("wake"),
                        lambda had_speech: events.append(f"end:{had_speech}"))
    gate.pushed = []

    async def push_frame(pushed_frame, direction=None):
        gate.pushed.append(type(pushed_frame).__name__)

    gate.push_frame = push_frame
    return gate


async def test_wake_word_opens_the_turn_and_a_finished_sentence_ends_it():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    assert events == [] and gate.pushed == []
    await say_jarvis(gate)
    assert events == ["wake"] and gate.held
    gate.vad = FakeVad([VADState.SPEAKING] * 5 + [VADState.QUIET])
    for _ in range(6):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]
    assert "VADUserStoppedSpeakingFrame" in gate.pushed
    assert not gate.held and not gate.by_wake
    assert gate.turn_model.questions == 1


async def test_a_mid_sentence_pause_keeps_listening():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE, EndOfTurnState.COMPLETE]))
    await say_jarvis(gate)
    gate.vad = FakeVad([VADState.SPEAKING] * 3 + [VADState.QUIET] * 3
                       + [VADState.SPEAKING] * 3 + [VADState.QUIET])
    for _ in range(9):
        await gate.process_frame(frame(5), None)
    assert events == ["wake"] and gate.by_wake
    await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]
    assert gate.turn_model.questions == 2


async def test_a_long_silence_ends_the_turn_even_if_the_model_says_not_done():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE], fallback_frames=4))
    await say_jarvis(gate)
    gate.vad = FakeVad([VADState.SPEAKING] * 3 + [VADState.QUIET] * 4)
    for _ in range(6):
        await gate.process_frame(frame(5), None)
    assert events == ["wake"]
    await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]


async def test_nothing_said_after_the_wake_word_sends_no_audio():
    events = []
    gate = make_gate(events)
    await say_jarvis(gate)
    await gate.end_wake_turn()
    assert events == ["wake", "end:False"]
    assert "VADUserStartedSpeakingFrame" not in gate.pushed
    assert gate.pushed[-1] == "ProposedUserStoppedSpeakingFrame"


def test_autostart_command_uses_the_venv_pythonw():
    from ui.autostart import launch_command

    assert launch_command().endswith('pythonw.exe" -m ui.app')


async def test_the_vad_hears_the_mic_with_the_gain_of_the_wake_word():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]), gain="auto")
    await say_jarvis(gate)
    gate.vad = FakeVad([VADState.SPEAKING, VADState.QUIET])
    await gate.process_frame(frame(100), None)
    assert 2300 <= gate.vad.heard[0] <= 2330



async def test_a_follow_up_right_after_an_answer_needs_no_wake_word():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]))
    gate.open_follow_up()
    gate.vad = FakeVad([VADState.QUIET, VADState.SPEAKING] + [VADState.SPEAKING] * 3 + [VADState.QUIET])
    await gate.process_frame(frame(5), None)
    assert events == []
    await gate.process_frame(frame(5), None)
    assert events == ["wake"] and gate.by_wake and len(gate.chunks) == 1
    for _ in range(4):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]


async def test_no_follow_up_after_the_window_closes(monkeypatch):
    from voice import wake_word

    events = []
    gate = make_gate(events)
    gate.open_follow_up()
    monkeypatch.setattr(wake_word.time, "monotonic", lambda: gate.follow_up_until + 1)
    gate.vad = FakeVad([VADState.SPEAKING])
    await gate.process_frame(frame(5), None)
    assert events == [] and not gate.held


async def test_muted_mic_hears_nothing_not_even_the_wake_word():
    events = []
    gate = make_gate(events)
    gate.muted = True
    await gate.process_frame(frame(1000), None)
    assert events == [] and not gate.held
    await gate.press()
    await gate.process_frame(frame(5), None)
    assert gate.chunks == []


@pytest.mark.windows_only
def test_only_one_jarvis_at_a_time(monkeypatch):
    from ui import single_instance

    monkeypatch.setattr(single_instance, "MUTEX_NAME", "Local\\JarvisTestMutex")
    assert single_instance.claim()
    first = single_instance._mutex
    assert not single_instance.claim()
    single_instance._mutex = first


async def test_the_name_and_the_question_in_one_go():
    """The user says it without a pause: the turn holds the words already said."""
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]), heard="Jarvis, what")
    gate.vad = FakeVad([VADState.SPEAKING] * 14 + [VADState.QUIET])
    for _ in range(10):
        await gate.process_frame(frame(5), None)
    assert events == []
    await gate.process_frame(frame(5), None)
    assert events == ["wake"] and len(gate.chunks[0].audio) == 11 * CHUNK_SAMPLES * 2
    for _ in range(4):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]


async def test_a_short_request_is_answered_without_a_long_silence():
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]), heard="Jarvis, stop.")
    gate.vad = FakeVad([VADState.SPEAKING] * 4 + [VADState.QUIET] * 2)
    for _ in range(6):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]


async def test_talk_without_the_name_is_ignored_and_looked_at_twice_at_most():
    events, looks = [], []
    gate = make_gate(events)
    gate.transcribe = lambda samples: looks.append(1) or "I told Jarvis about it"
    gate.vad = FakeVad([VADState.SPEAKING] * 60 + [VADState.QUIET])
    for _ in range(61):
        await gate.process_frame(frame(5), None)
    assert events == [] and gate.pushed == [] and len(looks) == 2


@pytest.mark.parametrize("text, rest", [
    ("Jarvis, what time is it?", "what time is it?"),
    ("Hey Jarvis open Spotify", "open Spotify"),
    ("Yarvis, stop.", "stop."),
    ("Jarvis.", ""),
    ("Travis is late again", None),
    ("The service is bad", None),
    ("I told Jarvis about it", None),
    ("", None),
])
def test_the_name_must_come_first(text, rest):
    assert after_name(text) == rest


def test_the_name_is_not_part_of_the_request():
    assert without_name("Jarvis, what time is it?") == "What time is it?"
    assert without_name("What time is it, Jarvis?") == "What time is it?"
    assert without_name("Jarvis.") == "Jarvis."
    assert without_name("Who is Jarvis?") == "Who is Jarvis?"


async def long_silence(said):
    """The user stops talking and the turn model never says "done": only the long silence ends it."""
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE], fallback_frames=4))
    gate.hear = hears(said)
    await say_jarvis(gate)
    gate.vad = FakeVad([VADState.SPEAKING] * 3 + [VADState.QUIET] * 40)
    for _ in range(7):
        await gate.process_frame(frame(5), None)
    return gate, events


async def test_a_hesitation_gets_more_time_once():
    gate, events = await long_silence("Book a table for, hmm, let me think")
    assert events == ["wake"]
    for _ in range(18):
        await gate.process_frame(frame(5), None)
    assert events == ["wake"]
    for _ in range(2):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]


async def test_a_finished_sentence_ends_at_the_long_silence():
    _, events = await long_silence("Book a table for two")
    assert events == ["wake", "end:True"]


@pytest.mark.parametrize("said", ["Turn on the lights and", "Um", "Stai să mă gândesc"])
async def test_trailing_off_counts_as_a_hesitation(said):
    _, events = await long_silence(said)
    assert events == ["wake"]


def test_hands_free_turns_may_last_45_seconds():
    from voice.wake_word import MAX_TURN_SECS
    assert MAX_TURN_SECS == 45
