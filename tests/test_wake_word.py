import numpy as np
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import InputAudioRawFrame

from voice.wake_word import CHUNK_SAMPLES, WakeWordGate


class FakeModel:
    """Scores 1.0 on chunks whose first sample is 1000 (our stand-in for "Hey Jarvis")."""

    def predict(self, chunk):
        return {"hey_jarvis": 1.0 if chunk[0] == 1000 else 0.0}

    def reset(self):
        pass


class FakeVad:
    def __init__(self, states):
        self.states = iter(states)

    async def analyze_audio(self, audio):
        return next(self.states)


def frame(value=0, samples=CHUNK_SAMPLES):
    audio = np.full(samples, value, dtype=np.int16).tobytes()
    return InputAudioRawFrame(audio=audio, sample_rate=16000, num_channels=1)


def make_gate(events):
    gate = WakeWordGate("off", FakeModel(), lambda: events.append("wake"),
                        lambda had_speech: events.append(f"end:{had_speech}"))
    gate.pushed = []

    async def push_frame(pushed_frame, direction=None):
        gate.pushed.append(type(pushed_frame).__name__)

    gate.push_frame = push_frame
    return gate


async def test_wake_word_opens_the_turn_and_silence_ends_it():
    events = []
    gate = make_gate(events)
    await gate.process_frame(frame(), None)
    assert events == [] and gate.pushed == []
    await gate.process_frame(frame(1000), None)
    assert events == ["wake"] and gate.held
    gate.vad = FakeVad([VADState.SPEAKING] * 5 + [VADState.QUIET])
    for _ in range(6):
        await gate.process_frame(frame(5), None)
    assert events == ["wake", "end:True"]
    assert "VADUserStoppedSpeakingFrame" in gate.pushed
    assert not gate.held and not gate.by_wake


async def test_nothing_said_after_the_wake_word_sends_no_audio():
    events = []
    gate = make_gate(events)
    await gate.process_frame(frame(1000), None)
    await gate.end_wake_turn()
    assert events == ["wake", "end:False"]
    assert "VADUserStartedSpeakingFrame" not in gate.pushed
    assert gate.pushed[-1] == "ProposedUserStoppedSpeakingFrame"


def test_autostart_command_uses_the_venv_pythonw():
    from ui.autostart import launch_command

    assert launch_command().endswith('pythonw.exe" -m ui.app')
