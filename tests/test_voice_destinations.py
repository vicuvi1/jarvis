"""Voice settings 02: "Local voice only" sends what Jarvis says nowhere, in either language;
a service without its key and the environment variable TTS_ENGINE never pick another company.

The engine really starts here (settings, plugin manager, pipeline); the microphone, the
speakers and the speech models are stand-ins, and every online voice that is built or
prepared is written down. tests/conftest.py refuses real connections anyway."""
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import TTSAudioRawFrame

import voice.engine as engine_module
from core.db import connect
from core.plugin_manager import PluginManager
from core.settings import Settings
from tests.test_edge_tts import Local, StandInEdge
from tests.test_whole_engine import PassOn, Speaks
from voice import phone_tts, speech, speech_plan, wake_word
from voice.edge import EdgeFirst
from voice.online_voice import OnlineVoice
from voice.reply_cache import ReplyCache
from voice.speech_plan import PLACES, plan_speech

BASE = {"language": "en", "tts_engine": "kokoro", "edge_voice": "en-GB-RyanNeural",
        "edge_voice_ro": "ro-RO-EmilNeural", "edge_rate": "+0%", "edge_pitch": "+0Hz"}
ENGLISH, ROMANIAN = "It is five.", "Este ora cinci."


class LocalWithSecond(EdgeFirst, Speaks):
    """What make_tts gives: a local voice with the online ones it got in front of it."""


@pytest.fixture
def started(tmp_path, monkeypatch):
    """start(**settings) -> the running engine, its voice and the ledger of online voices."""
    ledger = []
    engines = []

    class Recorded(OnlineVoice):
        place = "edge"

        def __init__(self, voice, rate, pitch):
            self.voice = voice
            ledger.append(("built", voice))

        def sounds(self, text=""):
            return self.voice

        def prepare(self):
            ledger.append(("prepared", self.voice))

    def probe(*args):
        ledger.append(("probe", "speech server"))
        return SimpleNamespace(reachable=lambda: True)

    def start(**values):
        db = connect(tmp_path / f"jarvis{len(engines)}.db")
        settings = Settings(db)
        for key, value in {"follow_up": False, "barge_in": False, "quiet_music": False, **values}.items():
            settings.set(key, value)
        (tmp_path / "plugins").mkdir(exist_ok=True)
        manager = PluginManager(settings, db, plugins_dir=tmp_path / "plugins",
                                data_dir=tmp_path / "data")
        voice = LocalWithSecond()
        made = []

        async def no_warm_up(tts):
            pass

        def make_tts(*args):
            made.append(args)
            voice.order = args[3]
            voice.edge = next(iter(args[3]), None)
            return voice

        monkeypatch.setattr(engine_module, "EchoCancellingTransport", lambda params: SimpleNamespace(
            input=PassOn, output=PassOn,
            echo=SimpleNamespace(lost_db=lambda: 0.0, set_headset_mode=lambda on: None)))
        monkeypatch.setattr(engine_module, "device_pair", lambda index: "Mic / Speakers")
        monkeypatch.setattr(engine_module, "input_devices", lambda: [{"index": 0, "name": "Fake"}])
        monkeypatch.setattr(engine_module, "load_ears", lambda parakeet: wake_word.load_turn_model())
        monkeypatch.setattr(engine_module, "make_stt", lambda *args: PassOn())
        monkeypatch.setattr(engine_module, "make_tts", make_tts)
        monkeypatch.setattr(engine_module, "warm_up", no_warm_up)
        for module in (engine_module, speech):
            monkeypatch.setattr(module, "EdgeVoice", Recorded)
        monkeypatch.setattr(engine_module, "Online", probe)
        engine = engine_module.VoiceEngine(lambda event: None, manager, mcp=None)
        engines.append(engine)
        engine.run(manager.load_all())
        engine.plugins_loaded = True
        engine.run(engine._restart(settings.all(), "key"))
        return SimpleNamespace(engine=engine, voice=voice, made=made, ledger=ledger)

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    yield start
    for engine in engines:
        engine.run(engine._stop())
        engine.run(engine.manager.teardown_all())
        engine.loop.call_soon_threadsafe(engine.loop.stop)


@pytest.mark.parametrize("language", ["en", "ro"])
def test_local_only_with_both_languages_builds_and_prepares_no_online_voice(started, language):
    """A01. Before: the other language got an edge-tts voice (ro-RO-EmilNeural for English)."""
    running = started(tts_engine="kokoro", both_languages=True, language=language, stt="parakeet-multi")
    assert running.engine.both
    for text in (ENGLISH, ROMANIAN, ""):
        running.engine._prepare_voice(text)
    assert running.ledger == []
    assert running.voice.second is None and running.voice.online is None
    assert running.made[0][3:5] == ((), False)
    assert running.engine.speech_plan.places == ("local",)


def test_the_online_voice_first_setting_still_gets_both_online_voices(started):
    """The same start with "auto": the ledger does see online voices when they are allowed."""
    running = started(tts_engine="auto", both_languages=True, language="en", stt="parakeet-multi")
    running.engine._prepare_voice(ROMANIAN)
    built = [entry[1] for entry in running.ledger if entry[0] == "built"]
    assert built == ["en-US-BrianMultilingualNeural", "ro-RO-EmilNeural"]
    assert ("prepared", "ro-RO-EmilNeural") in running.ledger


class Voice(ReplyCache, EdgeFirst, Local):
    """A local voice with the reply cache, set up from a plan the way the engine does it."""

    def __init__(self, plan):
        super().__init__()
        self.edge = StandInEdge() if plan.voice else None
        self.second = StandInEdge() if plan.second else None
        self.second_for = lambda text: text == ROMANIAN
        self.online = SimpleNamespace(reachable=lambda: True, check=lambda: None)

    async def say(self, text, context):
        return b"".join(frame.audio for frame in [f async for f in self.run_tts(text, context)]
                        if isinstance(frame, TTSAudioRawFrame))


async def test_two_phrases_and_a_repeated_one_stay_local_though_the_network_is_there(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    voice = Voice(plan_speech(BASE, both=True))
    assert [voice.speaker("c1", text) for text in (ENGLISH, ROMANIAN)] == ["local", "local"]
    assert await voice.say(ENGLISH, "c1") == b"ko" and await voice.say(ROMANIAN, "c2") == b"ko"
    assert await voice.say("Done.", "c3") == b"ko" and await voice.say("Done.", "c4") == b"ko"
    assert voice.edge is None and voice.second is None
    online = Voice(plan_speech(BASE | {"tts_engine": "auto"}, both=True))
    assert online.speaker("c1", ROMANIAN).startswith("edge:")


def test_a_service_without_its_key_never_becomes_another_company(monkeypatch):
    """A02. Before: OpenAI or Cartesia without a key became "auto", which is Microsoft's voices."""
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: None)
    for service, name in (("openai", "OpenAI"), ("cartesia", "Cartesia")):
        plan = plan_speech(BASE | {"tts_engine": service}, both=True)
        assert (plan.voice, plan.second, plan.places) == (None, None, ("local",))
        assert plan.lines()[0] == "What Jarvis says stays on this PC."
        assert plan.lines()[1].startswith(f"{name} has no key on this PC")
    monkeypatch.setattr(speech_plan, "env_var", lambda name: "key")
    assert plan_speech(BASE | {"tts_engine": "openai"}).places == ("openai", "local")


@pytest.mark.parametrize("saved, forced, places", [
    ("kokoro", "auto", ("local",)),
    ("kokoro", "openai", ("local",)),
    ("auto", "openai", ("edge", "local")),
    ("openai", "edge", ("openai", "local")),
    ("auto", "edge", ("edge",)),
    ("auto", "kokoro", ("local",)),
    ("edge", "kokoro", ("local",)),
])
def test_the_environment_variable_can_narrow_the_choice_but_never_widen_it(monkeypatch, saved, forced, places):
    monkeypatch.setenv("TTS_ENGINE", forced)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: "key")
    plan = plan_speech(BASE | {"tts_engine": saved})
    assert plan.places == places
    assert any("TTS_ENGINE" in note for note in plan.notes)
    assert ("ignored" in plan.notes[0]) == (places == PLACES[saved])


def test_what_the_page_says_about_each_choice(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    assert plan_speech(BASE | {"tts_engine": "auto"}).lines() == [
        "What Jarvis says goes to Microsoft's online voices. The voice on this PC takes over when that fails."]
    assert plan_speech(BASE | {"tts_engine": "edge"}).lines() == [
        "What Jarvis says goes to Microsoft's online voices. Without them the answer is only written, because the voice "
        "on this PC isn't in your order."]
    local = plan_speech(BASE, both=True).lines()
    assert local[0] == "What Jarvis says stays on this PC."
    assert local[1].startswith("Romanian sentences are spoken by the same voice")
    assert plan_speech(BASE | {"tts_engine": "auto", "language": "de"}).places == ("local",)


async def test_the_phones_voice_follows_the_same_choice(monkeypatch):
    """Before: with "Local voice only" a phone or Telegram answer still went to edge-tts, and
    OpenAI's failure fell back to it."""
    calls = []

    async def edge(text, voice, **tuned):
        calls.append(("edge", voice))
        return b"mp3"

    async def openai(text, settings):
        calls.append(("openai",))
        raise OSError("down")

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(phone_tts, "_edge_mp3", edge)
    monkeypatch.setattr(phone_tts, "_openai_mp3", openai)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: "key")
    assert await phone_tts.speak_mp3(ROMANIAN, BASE) == b"" and calls == []
    assert await phone_tts.speak_mp3(ENGLISH, BASE | {"tts_engine": "openai"}) == b""
    assert calls == [("openai",)]
    assert await phone_tts.speak_ogg_opus(ENGLISH, BASE) == (b"", "")
    assert await phone_tts.speak_mp3(ENGLISH, {"tts_engine": "auto"}) == b"mp3"
    assert await phone_tts.speak_mp3(ENGLISH, {}) == b"mp3"
