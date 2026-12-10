import numpy as np
from pipecat.frames.frames import InputAudioRawFrame
from pynput import keyboard

from core.db import connect
from core.settings import DEFAULTS, Settings
from ui.hotkey import HoldHotkey
from voice.audio import apply_gain, gain_db_for, peak_dbfs
from voice.push_to_talk import PushToTalkGate


def frame(samples: np.ndarray) -> InputAudioRawFrame:
    return InputAudioRawFrame(
        audio=samples.astype(np.int16).tobytes(), sample_rate=16000, num_channels=1
    )


def test_settings_defaults_and_saving(tmp_path):
    settings = Settings(connect(tmp_path / "test.db"))
    assert settings.all() == DEFAULTS
    settings.set("stt", "moonshine-base")
    settings.set("input_device", 4)
    assert Settings(connect(tmp_path / "test.db")).get("stt") == "moonshine-base"
    assert settings.get("input_device") == 4


def test_gain_options():
    quiet = np.full(1600, 328, dtype=np.int16)
    assert gain_db_for(quiet, "off") == 0.0
    assert gain_db_for(quiet, "12") == 12.0
    boosted = apply_gain(quiet, gain_db_for(quiet, "auto"))
    assert abs(peak_dbfs(boosted) - -3.0) < 0.1


def test_gain_clips_instead_of_wrapping():
    loud = np.array([30000, -30000], dtype=np.int16)
    assert list(apply_gain(loud, 12)) == [32767, -32768]


def test_gate_drops_short_recordings():
    gate = PushToTalkGate(gain="off")
    gate.chunks = [frame(np.zeros(1600))]
    assert gate.recording() is None


def test_gate_joins_chunks_and_applies_gain():
    gate = PushToTalkGate(gain="12")
    gate.chunks = [frame(np.full(4000, 100)), frame(np.full(4000, 100))]
    speech = gate.recording()
    samples = np.frombuffer(speech.audio, dtype=np.int16)
    assert len(samples) == 8000
    assert samples[0] == 398


def test_hotkey_needs_both_keys_and_ignores_key_repeat():
    events = []
    hotkey = HoldHotkey(lambda: events.append("press"), lambda: events.append("release"))
    hotkey._key_down(keyboard.Key.space)
    assert events == []
    hotkey._key_down(keyboard.Key.ctrl_l)
    hotkey._key_down(keyboard.Key.space)
    hotkey._key_down(keyboard.Key.space)
    assert events == ["press"]
    hotkey._key_up(keyboard.Key.ctrl_l)
    hotkey._key_up(keyboard.Key.space)
    assert events == ["press", "release"]
