"""Tests for Bluetooth earbud audio quality, headset bypass, continuous wake-word detection,
VAD headroom clamping, phonetic name matching, and voice/wake-word default upgrades."""
import numpy as np
import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState

from core.db import connect
from core.settings import DEFAULTS, Settings
from tests.test_wake_word import CHUNK_SAMPLES, FakeTurnModel, FakeVad, frame, make_gate
from voice.audio import is_bluetooth_handsfree, non_bluetooth_microphone
from voice.echo import EchoCanceller
from voice.name import after_name, without_name
from voice.wake_word import NORMAL_VAD, SPEAKER_BARGE_IN_VAD


def test_bluetooth_handsfree_detection_and_pc_mic_fallback():
    assert is_bluetooth_handsfree("Headset (Galaxy Buds3 Pro Hands-Free AG Audio)") is True
    assert is_bluetooth_handsfree("Headset (AirPods Pro Hands-Free)") is True
    assert is_bluetooth_handsfree("Microphone Array (Realtek High Definition Audio)") is False
    assert is_bluetooth_handsfree("HD Pro Webcam C920") is False

    devices = [
        {"index": 1, "name": "CABLE Output (VB-Audio Virtual Cable)"},
        {"index": 2, "name": "Headset (Galaxy Buds3 Pro Hands-Free)"},
        {"index": 3, "name": "Microphone Array (Intel Smart Sound Technology)"},
    ]
    assert non_bluetooth_microphone(devices) == devices[2]
    assert non_bluetooth_microphone(devices[:2]) is None


async def test_echo_canceller_headset_mode_bypasses_double_dsp_and_keeps_lost_db_zero():
    echo = EchoCanceller()
    await echo.start(16000)
    echo.set_headset_mode(True)
    raw = (np.sin(np.arange(320) * 0.2) * 8000).astype(np.int16).tobytes()
    echo.played(b"\x10\x00" * 24000, 24000)
    assert not echo.waiting
    out = await echo.filter(raw)
    assert out == raw
    assert echo.lost_db() == 0.0


async def test_vad_audio_prevents_bluetooth_mic_clipping_while_keeping_quiet_gain():
    gate = make_gate([], FakeTurnModel(), gain="auto")
    # Loud Bluetooth headset speech (~ -8.7 dBFS) must not clip to 32767 under +20 dB FIRST_GAIN_DB
    hot = np.full(CHUNK_SAMPLES, 12000, dtype=np.int16).tobytes()
    scaled_hot = gate._vad_audio(hot)
    assert int(np.max(np.abs(scaled_hot))) <= 23500
    assert int(np.max(np.abs(scaled_hot))) > 12000

    # Quiet mic speech (~ -50 dBFS) still receives the full turn_gain_db (+20 dB = 10x)
    quiet = np.full(CHUNK_SAMPLES, 100, dtype=np.int16).tobytes()
    scaled_quiet = gate._vad_audio(quiet)
    assert 990 <= int(np.max(np.abs(scaled_quiet))) <= 1010


async def test_continuous_jarvis_do_this_opens_turn_without_requiring_pause_after_name():
    """Saying 'Jarvis, do this' smoothly in one breath: at the first 0.8 s check Parakeet
    hears 'Jarvis' while the user is still talking — the gate must open the turn immediately
    instead of throwing it away."""
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.COMPLETE]), heard="Jarvis")
    gate.vad = FakeVad([VADState.SPEAKING] * 14 + [VADState.QUIET])
    for _ in range(11):
        await gate.process_frame(frame(500), None)
    assert events == ["wake"] and gate.held and gate.by_wake and gate.heard_speech
    # Continue speaking 'do this' and then pause -> finishes the turn cleanly
    for _ in range(4):
        await gate.process_frame(frame(500), None)
    assert events == ["wake", "end:True"]


async def test_close_follow_up_and_listen_for_name_restore_normal_vad_after_speaker_barge_in():
    gate = make_gate([], FakeTurnModel())
    gate.on_speakers = True
    gate.open_while_speaking()
    assert gate.vad.params == SPEAKER_BARGE_IN_VAD
    gate.close_follow_up()
    assert gate.vad.params == NORMAL_VAD

    # Even if speaker barge-in params lingered, listen_for_name resets back to NORMAL_VAD
    gate.vad.set_params(SPEAKER_BARGE_IN_VAD)
    gate.vad.states = iter([VADState.QUIET])
    await gate.listen_for_name(frame(100))
    assert gate.vad.params == NORMAL_VAD


@pytest.mark.parametrize("text, rest", [
    ("Um, hey Jarvis, open Spotify", "open Spotify"),
    ("Hmm Jarvis do this", "do this"),
    ("Uh, Jarvis, what time is it?", "what time is it?"),
    ("Charvis, turn off the lights", "turn off the lights"),
    ("Gervis, stop.", "stop."),
    ("Jar vis, open Chrome", "open Chrome"),
    ("Hey Jar vis", ""),
    ("Travis is late again", None),
    ("The service is bad", None),
    ("I told Jarvis about it", None),
])
def test_name_matching_handles_fillers_bluetooth_near_misses_and_splits(text, rest):
    assert after_name(text) == rest
    if rest:
        assert without_name(text).lower() == rest.lower()


def test_settings_upgrade_old_voice_and_wake_word_defaults_once(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    s = Settings(db)
    # Simulate an existing user still on old untouched defaults
    s.set("edge_voice", "en-GB-RyanNeural")
    s.set("edge_rate", "+6%")
    s.set("listen_mode", "push_to_talk")
    s.update_old_defaults()
    assert s.get("edge_voice") == "en-US-AndrewMultilingualNeural"
    assert s.get("edge_rate") == "+10%"
    # A saved way of listening stays (voice settings 02): it can't be told from an old default,
    # and "wake_word" would turn on listening without the key.
    assert s.get("listen_mode") == "push_to_talk"

    # If the user later switches back to push_to_talk or picks another voice, migration never overrides again
    s.set("listen_mode", "push_to_talk")
    s.set("edge_voice", "en-GB-ThomasNeural")
    s.update_old_defaults()
    assert s.get("listen_mode") == "push_to_talk"
    assert s.get("edge_voice") == "en-GB-ThomasNeural"

    # Fresh profile defaults
    assert DEFAULTS["listen_mode"] == "wake_word"
    assert DEFAULTS["edge_voice"] == "en-US-AndrewMultilingualNeural"
    assert DEFAULTS["edge_rate"] == "+10%"
