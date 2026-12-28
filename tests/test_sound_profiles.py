from types import SimpleNamespace

import numpy as np
import pytest

from voice import profiles
from voice.echo import EchoCanceller
from voice.speech import FirstClauseAggregator, pronounce_english, tts_for_language


def test_profiles_reject_background_noise_and_missing_interruptions():
    for levels in ((-40, -35, -37, -38, -25), (-55, -26, -23, -30, -30)):
        with pytest.raises(ValueError):
            profiles.SoundCheck(*([value] for value in levels)).profile()


async def test_sound_check_runs_locally_and_restores_command_gate(monkeypatch):
    saved = {"other": {"gain": 10}}
    results = []
    output = SimpleNamespace(sample_rate=24000, echo=SimpleNamespace(measurements=None))
    gate = SimpleNamespace(held=False, muted=False, recent=np.zeros(2), apply_profile=results.append)
    settings = SimpleNamespace(get=lambda k: saved, set=lambda key, values: saved.update(values))
    engine = SimpleNamespace(gate=gate, output=output, manager=SimpleNamespace(app_settings=settings),
                             status="idle", checking=False, muted=False, pair="mic / Bose", device_index=0)
    levels = iter([-58, -27, -30, -44, -25])

    def event(data):
        assert gate.muted
        output.echo.measurements.append(next(levels))

    async def write(frame):
        assert gate.muted and frame.sample_rate == 24000
        return True

    async def render(*args):
        return bytes(3200), 16000

    async def skip(delay):
        pass

    output.write_audio_frame = write
    engine.on_event = event
    monkeypatch.setattr(profiles, "render", render)
    monkeypatch.setattr(profiles, "device_pair", lambda index: engine.pair)
    monkeypatch.setattr(profiles.asyncio, "sleep", skip)
    result = await profiles.check_sound(engine, "en", "natural", "af_heart", True)
    assert "message" in result
    assert results == [saved[engine.pair]]
    assert saved[engine.pair]["barge_floor"] > saved[engine.pair]["floor"]
    assert saved["other"]["gain"] == 10
    assert not gate.muted and not engine.checking and output.echo.measurements is None

    engine.on_event = lambda data: setattr(engine, "cancel_check", True)
    result = await profiles.check_sound(engine, "en", "natural", "af_heart", True)
    assert "error" in result and len(results) == 1
    assert not gate.muted and not engine.checking and output.echo.measurements is None
    engine.muted = gate.muted = True
    assert "error" in await profiles.check_sound(engine, "en", "natural", "af_heart", True)
    assert gate.muted


def test_echo_backlog_drops_old_samples_only():
    echo = EchoCanceller()
    for _ in range(500):
        echo.played(bytes(480), 24000)
    assert len(echo.waiting) == 192000
    audio = bytes([1]) * 48000
    echo.played(audio, 24000)
    assert len(echo.waiting) == 192000
    assert echo.waiting.endswith(audio)


async def test_natural_voice_fallback_and_phrase_boundaries():
    assert tts_for_language("natural", "de") == "piper"
    assert tts_for_language("natural", "en") == "natural"
    assert await pronounce_english("CPU and APIs", "sentence") == "C P U and APIs"
    chunks = FirstClauseAggregator(max_first_words=3)
    assert not [c async for c in chunks.aggregate("Call the Dr. ")]
    assert [c.text async for c in chunks.aggregate("Lee now. ")] == ["Call the Dr. Lee"]


async def test_calibration_rejects_residual_sound_but_keeps_interruptions():
    from pipecat.audio.vad.vad_analyzer import VADState

    from tests.test_wake_word import FakeVad, frame, make_gate

    gate = make_gate([], gain="auto")
    gate.vad = FakeVad([VADState.SPEAKING] * 3)
    gate.apply_profile({"floor": -52, "barge_floor": -37, "gain": 11})
    assert gate.turn_gain_db == 11
    gate.open_while_speaking()
    assert not await gate.user_started_talking(frame(200))
    assert await gate.user_started_talking(frame(2000))
    gate.open_follow_up()
    assert await gate.user_started_talking(frame(200))


async def test_idle_output_change_restarts_once_with_existing_settings(monkeypatch):
    from voice import engine

    starts = []

    async def restart(settings, key, recovery=False):
        starts.append(settings)

    monkeypatch.setattr(engine, "WATCH_EVERY_SECS", 0)
    monkeypatch.setattr(engine, "device_pair", lambda index: "Webcam / Bose")
    active = SimpleNamespace(status="idle", checking=False, device_index=None, conversation=False,
                             pair="Webcam / Speakers", started_with=({"tts": "natural"}, "fake"),
                             _restart=restart, gate=None, _favourite_came=lambda: False, _real_default_came=lambda: False,
                             muted=False, switching_privacy=False, live_calls={},
                             mic_recovery=engine.MicRecovery())
    active._recover = lambda why: engine.VoiceEngine._recover(active, why)
    await engine.VoiceEngine._watch_mic(active)
    assert starts == [{"tts": "natural"}]
    assert await active._recover("changed") is False  # Windows saying it again is not a second restart
    assert starts == [{"tts": "natural"}]
