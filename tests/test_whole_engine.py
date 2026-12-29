"""A spoken question through the whole engine: the real pipeline, plugin manager, settings and
talk log. Only the microphone, the speakers, and the speech models are replaced."""
import asyncio
import shutil
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import (
    InputAudioRawFrame,
    LLMFullResponseStartFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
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
    rig = SimpleNamespace(db=db, settings=settings)

    def new_transport(params):
        """Like the real one: every start of the engine gets parts of its own."""
        rig.microphone = PassOn()
        return SimpleNamespace(input=lambda: rig.microphone, output=PassOn,
                               echo=SimpleNamespace(lost_db=lambda: 0.0, set_headset_mode=lambda on: None))

    def new_voice(*args):
        rig.speaker = Speaks()
        return rig.speaker

    async def no_warm_up(tts):
        pass

    monkeypatch.setattr(engine_module, "EchoCancellingTransport", new_transport)
    monkeypatch.setattr(engine_module, "device_pair", lambda index: "Mic / Speakers")
    monkeypatch.setattr(engine_module, "input_devices", lambda: [{"index": 0, "name": "Fake"}])
    monkeypatch.setattr(engine_module, "load_ears", lambda parakeet: wake_word.load_turn_model())
    monkeypatch.setattr(engine_module, "make_stt", lambda *args: HearsTheWrongWords())
    monkeypatch.setattr(engine_module, "make_tts", new_voice)
    monkeypatch.setattr(engine_module, "warm_up", no_warm_up)
    events = []
    engine = engine_module.VoiceEngine(events.append, manager, mcp=None)
    engine.turns.folder = tmp_path / "recordings"
    engine.run(manager.load_all())
    engine.plugins_loaded = True
    engine.run(engine._restart(settings.all(), "key"))
    rig.engine, rig.events, rig.folder = engine, events, engine.turns.folder
    yield rig
    engine.run(engine._stop())
    engine.run(manager.teardown_all())
    engine.loop.call_soon_threadsafe(engine.loop.stop)
    db.close()


def ask_aloud(whole_engine) -> str:
    """Hold the key, say what the pretend speech recognition turns into "What lime is it?", and
    let go. What Jarvis said."""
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
    return (whole_engine.speaker.said or [""])[0]


def test_a_spoken_question_is_heard_corrected_answered_and_logged(whole_engine):
    ask_aloud(whole_engine)

    assert [event for event in whole_engine.events if event["type"] == "error"] == []
    assert whole_engine.speaker.said and "It's" in whole_engine.speaker.said[0]
    turn = recent_turns(whole_engine.db, folder=whole_engine.folder)[0]
    assert turn["heard"] == "What lime is it?" and turn["text"] == "What time is it?"
    assert turn["answered_by"] == "instant: clock" and turn["recording"]
    assert turn["reply"] == whole_engine.speaker.said[0]


def test_the_key_during_a_start_says_so(whole_engine):
    engine = whole_engine.engine
    engine.starting = True
    engine.run(engine._press())
    engine.starting = False
    assert whole_engine.events[-1] == {"type": "error", "message": engine_module.STILL_STARTING}
    assert not engine.gate.held


class HearsInOrder(FrameProcessor):
    """Speech recognition that hears the next of these sentences in each recording."""

    def __init__(self, *sentences):
        super().__init__()
        self.sentences = list(sentences)

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            await self.push_frame(TranscriptionFrame(text=self.sentences.pop(0), user_id="", timestamp=""))
        else:
            await self.push_frame(frame, direction)


def test_a_sentence_in_two_halves_reaches_claude_as_one_question(whole_engine, monkeypatch):
    """The second half came while Claude was still thinking about the first."""
    engine, questions = whole_engine.engine, []
    monkeypatch.setattr(engine_module, "make_stt", lambda *args: HearsInOrder("Describe the red house.", "and the blue one"))
    monkeypatch.setattr(engine_module, "JOIN_SECS", 60)  # a busy PC is not what this is about
    whole_engine.settings.set("barge_in", True)
    engine.run(engine._restart(whole_engine.settings.all(), "key"))
    llm = engine.brain.llm

    async def thinks(context):
        questions.append([message["content"] for message in context.get_messages() if message["role"] == "user"])
        await llm.push_frame(LLMFullResponseStartFrame())
        await asyncio.sleep(30)

    monkeypatch.setattr(llm, "_process_context", thinks)
    sound = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16)

    async def says():
        await engine.gate.start_turn_with(sound)
        await engine.gate.end_wake_turn()

    for asked in (1, 2):
        engine.run(says())
        for _ in range(400):
            if len(questions) == asked:
                break
            time.sleep(0.03)
    assert len(questions) == 2
    assert len(questions[1]) == 1 and questions[1][0].startswith("Describe the red house and the blue one")
    said = [row[0] for row in whole_engine.db.execute("SELECT answered_by FROM turns ORDER BY id")]
    assert said[0] == "joined"
