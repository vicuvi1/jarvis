"""A spoken question through the whole engine: the real pipeline, plugin manager, settings and
talk log. Only the microphone, the speakers, and the speech models are replaced."""
import shutil
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import InputAudioRawFrame, TranscriptionFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameProcessor

import voice.engine as engine_module
from core.db import connect
from core.paths import PROJECT_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings
from core.turns import recent_turns
from voice import wake_word


class PassOn(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


class HearsTheWrongWords(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            await self.push_frame(
                TranscriptionFrame(text="What lime is it?", user_id="", timestamp=""))
        else:
            await self.push_frame(frame, direction)


class Speaks(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.said = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            self.said.append(frame.text)
        await self.push_frame(frame, direction)


@pytest.fixture
def whole_engine(tmp_path, monkeypatch):
    shutil.copytree(PROJECT_DIR / "plugins" / "clock", tmp_path / "plugins" / "clock")
    db = connect(tmp_path / "jarvis.db")
    settings = Settings(db)
    settings.set("follow_up", False)
    settings.set("barge_in", False)
    settings.set("quiet_music", False)
    settings.set("keep_recordings", True)  # the user said yes (a new profile keeps none)
    manager = PluginManager(settings, db, plugins_dir=tmp_path / "plugins",
                            data_dir=tmp_path / "data")
    microphone, speaker = PassOn(), Speaks()

    async def no_warm_up(tts):
        pass

    monkeypatch.setattr(engine_module, "EchoCancellingTransport", lambda params: SimpleNamespace(
        input=lambda: microphone, output=PassOn, echo=SimpleNamespace(lost_db=lambda: 0.0, set_headset_mode=lambda on: None)))
    monkeypatch.setattr(engine_module, "device_pair", lambda index: "Mic / Speakers")
    monkeypatch.setattr(engine_module, "input_devices", lambda: [{"index": 0, "name": "Fake"}])
    monkeypatch.setattr(engine_module, "load_ears", lambda parakeet: wake_word.load_turn_model())
    monkeypatch.setattr(engine_module, "make_stt", lambda *args: HearsTheWrongWords())
    monkeypatch.setattr(engine_module, "make_tts", lambda *args: speaker)
    monkeypatch.setattr(engine_module, "warm_up", no_warm_up)
    events = []
    engine = engine_module.VoiceEngine(events.append, manager, mcp=None)
    engine.turns.folder = tmp_path / "recordings"
    engine.run(manager.load_all())
    engine.plugins_loaded = True
    engine.run(engine._restart(settings.all(), "key"))
    yield SimpleNamespace(engine=engine, events=events, db=db, settings=settings,
                          speaker=speaker, microphone=microphone, folder=engine.turns.folder)
    engine.run(engine._stop())
    engine.run(manager.teardown_all())
    engine.loop.call_soon_threadsafe(engine.loop.stop)
    db.close()


def test_a_spoken_question_is_heard_corrected_answered_and_logged(whole_engine):
    engine = whole_engine.engine
    whole_engine.settings.set("corrections", [
        {"heard": "What lime is", "meant": "What time is", "whole": False}])
    sound = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16).tobytes()
    engine.run(engine._press())
    engine.run(whole_engine.microphone.push_frame(InputAudioRawFrame(sound, 16000, 1)))
    time.sleep(0.2)
    engine.run(engine._release())
    for _ in range(100):
        if whole_engine.speaker.said:
            break
        time.sleep(0.05)

    assert [event for event in whole_engine.events if event["type"] == "error"] == []
    assert whole_engine.speaker.said and "It's" in whole_engine.speaker.said[0]
    turn = recent_turns(whole_engine.db, folder=whole_engine.folder)[0]
    assert turn["heard"] == "What lime is it?" and turn["text"] == "What time is it?"
    assert turn["answered_by"] == "instant: clock" and turn["recording"]
    assert turn["reply"] == whole_engine.speaker.said[0]
