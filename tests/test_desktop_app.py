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


def test_moonshine_falls_back_to_whisper_for_other_languages():
    from voice.speech import LANGUAGES, VOICE_SYSTEM_PROMPT
    from voice.stt import stt_for_language, whisper_model

    assert stt_for_language("moonshine-base", "en") == "moonshine-base"
    assert stt_for_language("moonshine-base", "de") == "whisper-small.en"
    assert whisper_model("whisper-small.en", "en") == "small.en"
    assert whisper_model("whisper-small.en", "de") == "small"
    assert "German" in VOICE_SYSTEM_PROMPT.format(language=LANGUAGES["de"][0])


def test_hotkey_swallows_space_only_while_ctrl_is_held():
    from types import SimpleNamespace

    from pynput import keyboard

    from ui.hotkey import VK_SPACE, HoldHotkey

    events = []
    hotkey = HoldHotkey(lambda: events.append("press"), lambda: events.append("release"))
    swallowed = []
    hotkey.listener.suppress_event = lambda: swallowed.append(True)
    space = SimpleNamespace(vkCode=VK_SPACE)

    hotkey._filter_space(0x0100, space)
    assert swallowed == [] and events == []
    hotkey._key_up(keyboard.Key.space)

    hotkey._key_down(keyboard.Key.ctrl_l)
    hotkey._filter_space(0x0100, space)
    hotkey._filter_space(0x0100, space)
    hotkey._filter_space(0x0101, space)
    assert events == ["press", "release"] and len(swallowed) == 3


def make_app(tmp_path, monkeypatch):
    import ui.app
    from core.db import connect as real_connect

    monkeypatch.setattr(ui.app, "connect", lambda: real_connect(tmp_path / "jarvis.db"))
    return ui.app.JarvisApp()


def test_plugin_list_builds_the_settings_form(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    clock = next(p for p in app.plugin_list() if p["name"] == "clock")
    assert clock["enabled"] is True
    field = clock["settings"][0]
    assert field["key"] == "time_format" and field["enum"] == ["24h", "12h"]
    assert field["value"] == "24h"


def test_plugin_settings_are_validated_and_saved_without_engine(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    assert app.set_plugin_setting("clock", "time_format", "13h")["error"]
    assert app.set_plugin_setting("clock", "time_format", "12h") == {"error": None}
    assert app.settings.get("plugin.clock.time_format") == "12h"
    result = app.set_plugin_enabled("clock", False)
    assert next(p for p in result["plugins"] if p["name"] == "clock")["enabled"] is False


def test_activity_lists_tool_calls_and_latency(tmp_path, monkeypatch):
    from core.db import log_tool_call
    from core.latency import record_latency

    app = make_app(tmp_path, monkeypatch)
    log_tool_call(app.db, "clock", "now", {}, "ok")
    record_latency(app.db, "whisper-small.en", {"stt": 200, "audio": 400})
    activity = app.activity()
    assert activity["tool_calls"][0]["tool"] == "now"
    assert activity["latency"][0]["llm_ms"] is None
    assert activity["average"]["turns"] == 1


def test_mute_blocks_the_talk_key(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    calls = []
    app.engine = type("Engine", (), {"press": lambda s: calls.append("press"),
                                      "release": lambda s: calls.append("release")})()
    app.tray.refresh = lambda: None
    app.toggle_mute()
    app.press()
    assert app.muted and "press" not in calls
    app.toggle_mute()
    app.press()
    assert calls[-1] == "press"
