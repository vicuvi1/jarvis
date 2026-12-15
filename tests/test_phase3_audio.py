"""Tests for Phase 3: echo backlog, speaker barge-in, push-to-talk pre-roll, short stops."""
import numpy as np
from pipecat.frames.frames import InputAudioRawFrame

from brain.confirm import interruption_stop
from tests.test_follow_up import make_gate
from voice.echo import EchoCanceller
from voice.profiles import is_speaker_output
from voice.push_to_talk import PushToTalkGate
from voice.wake_word import BARGE_IN_VAD, SPEAKER_BARGE_IN_VAD


def test_echo_canceller_keeps_multi_second_chunks_without_wiping():
    echo = EchoCanceller()
    one_sec = b"\x01\x00" * 24000
    echo.played(one_sec, 24000)
    echo.played(one_sec, 24000)
    assert len(echo.waiting) == 2 * len(one_sec)


def test_speaker_output_detection():
    assert is_speaker_output("Webcam Mic / Speakers (Realtek Audio)") is True
    assert is_speaker_output("Webcam Mic / Bose QuietComfort Headphones") is False
    assert is_speaker_output("Webcam Mic / Galaxy Buds2 Pro") is False
    assert is_speaker_output("") is False


def test_wake_word_gate_uses_stricter_vad_on_speakers():
    gate = make_gate([])
    gate.open_while_speaking()
    assert gate.vad.params == BARGE_IN_VAD
    gate.on_speakers = True
    gate.open_while_speaking()
    assert gate.vad.params == SPEAKER_BARGE_IN_VAD


async def test_push_to_talk_keeps_short_pre_roll():
    gate = PushToTalkGate(gain="off")
    gate.push_frame = lambda f, d=None: _noop()
    gate.broadcast_interruption = _noop
    chunk = InputAudioRawFrame(audio=np.full(1600, 100, dtype=np.int16).tobytes(),
                               sample_rate=16000, num_channels=1)
    for _ in range(5):
        await gate.process_frame(chunk, None)
    await gate.press()
    assert 1 <= len(gate.chunks) <= 2


def test_interruption_stop_catches_short_parakeet_mistakes():
    for phrase in ("Okay, it's not.", "It's not", "Top.", "Stuff"):
        assert interruption_stop(phrase)
    assert not interruption_stop("It's not raining today")


async def _noop():
    pass
