from types import SimpleNamespace

from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame

from voice import edge, speech_plan
from voice.edge import EdgeFirst, EdgeVoice, edge_voice_for
from voice.reply_cache import ReplyCache
from voice.speech_plan import allowed_order, plan_speech, voice_places

SETTINGS = {"language": "en", "tts_engine": "auto", "edge_voice": "en-GB-RyanNeural",
            "edge_voice_ro": "ro-RO-AlinaNeural", "edge_rate": "+10%", "edge_pitch": "-5Hz"}


class StandInEdge(EdgeVoice):
    def __init__(self):
        super().__init__("en-GB-RyanNeural")
        self.fail = None
        self.calls = 0

    async def stream(self, text):
        self.calls += 1
        if self.fail == "late":
            yield b"ed"
        if self.fail:
            raise TimeoutError
        yield b"ed"
        yield b"ge"


class Local:
    def __init__(self):
        self._settings = SimpleNamespace(voice="bm_george", language="en", speed=1)
        self.spoken = []

    async def stop_ttfb_metrics(self):
        pass

    async def run_tts(self, text, context_id):
        self.spoken.append(text)
        yield TTSAudioRawFrame(audio=b"ko", sample_rate=24000, num_channels=1, context_id=context_id)


class Voice(ReplyCache, EdgeFirst, Local):
    def __init__(self, mode="auto", reachable=True):
        super().__init__()
        self.edge, self.online_only = StandInEdge(), mode == "edge"
        self.online = SimpleNamespace(reachable=lambda: reachable, check=lambda: None)

    async def say(self, text, context="reply-1"):
        return [frame async for frame in self.run_tts(text, context)]


def audio(frames):
    return b"".join(f.audio for f in frames if isinstance(f, TTSAudioRawFrame))


async def test_edge_speaks_first():
    voice = Voice()
    assert audio(await voice.say("The weather is fine.")) == b"edge"
    assert voice.spoken == []


async def test_a_failure_hands_the_rest_of_the_reply_to_kokoro_and_the_next_reply_tries_again():
    voice = Voice()
    voice.edge.fail = "first"
    assert audio(await voice.say("First piece.")) == b"ko"
    voice.edge.fail = None
    assert audio(await voice.say("Second piece.")) == b"ko"
    assert voice.edge.calls == 1
    assert audio(await voice.say("Next reply.", "reply-2")) == b"edge"


async def test_a_failure_after_audio_does_not_repeat_the_sentence():
    voice = Voice()
    voice.edge.fail = "late"
    assert audio(await voice.say("Half a sentence.")) == b"ed"
    assert audio(await voice.say("The rest.")) == b"ko"


async def test_offline_goes_straight_to_kokoro():
    voice = Voice(reachable=False)
    assert audio(await voice.say("Hello there.")) == b"ko"
    assert voice.edge.calls == 0


async def test_forced_edge_reports_the_failure_instead_of_kokoro():
    voice = Voice("edge", reachable=False)
    voice.edge.fail = "first"
    frames = await voice.say("Hello there.")
    assert any(isinstance(f, ErrorFrame) for f in frames)
    assert voice.spoken == []


async def test_warm_up_loads_the_local_voice():
    voice = Voice()
    await voice.say("Done.", "warm-up")
    assert voice.spoken == ["Done."] and voice.edge.calls == 0


async def test_cached_phrases_are_kept_per_voice_on_disk(tmp_path):
    voice = Voice()
    voice.cache_dir = tmp_path
    voice.edge.fail = "first"
    await voice.say("Okay.")
    assert not list(tmp_path.iterdir())
    voice.edge.fail = None
    await voice.say("Okay.", "reply-2")
    assert len(list(tmp_path.iterdir())) == 1
    again = Voice()
    again.cache_dir = tmp_path
    assert audio(await again.say("Okay.", "reply-3")) == b"edge"
    assert again.edge.calls == 0


def test_settings_choose_the_voice_and_the_engine(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    assert edge_voice_for(SETTINGS) == "en-GB-RyanNeural"
    assert edge_voice_for(SETTINGS | {"language": "ro"}) == "ro-RO-AlinaNeural"
    assert edge_voice_for(SETTINGS | {"language": "de"}) is None
    assert plan_speech(SETTINGS).voice == "en-GB-RyanNeural" and plan_speech(SETTINGS).places == ("edge", "local")
    assert plan_speech(SETTINGS | {"tts_engine": "kokoro"}).voice is None
    monkeypatch.setenv("TTS_ENGINE", "kokoro")
    assert allowed_order(("edge", "local"))[0] == ("local",)
    monkeypatch.setenv("TTS_ENGINE", "nonsense")
    assert allowed_order(("edge",)) == (("edge",), "")


def test_bad_rate_and_pitch_fall_back_to_normal():
    voice = EdgeVoice("en-GB-RyanNeural", "fast", "100")
    assert (voice.rate, voice.pitch) == ("+0%", "+0Hz")
    assert edge.RATE.fullmatch("-20%") and edge.PITCH.fullmatch("+5Hz")


def test_every_voice_is_offered_and_ready_only_with_its_key(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)

    def keys(have):
        monkeypatch.setattr(speech_plan, "env_var", lambda name: "key" if name == have else None)

    keys(None)
    assert [place for place, one in voice_places().items() if one["ready"]] == ["edge", "local"]
    assert {"cartesia", "elevenlabs", "speechify", "azure", "polly", "openai"} < set(voice_places())
    # Without its key a service is replaced by the voice on this PC, never by another company's
    # online voice (voice settings 02; it used to become "auto", which is edge-tts).
    assert plan_speech(SETTINGS | {"tts_engine": "openai"}).places == ("local",)
    assert plan_speech(SETTINGS | {"tts_engine": "cartesia"}).places == ("local",)
    keys("OPENAI_API_KEY")
    assert voice_places()["openai"]["ready"]
    assert plan_speech(SETTINGS | {"tts_engine": "openai"}).places == ("openai", "local")
    keys("CARTESIA_API_KEY")
    assert voice_places()["cartesia"]["ready"] and not voice_places()["openai"]["ready"]
    assert plan_speech(SETTINGS | {"tts_engine": "cartesia"}).places == ("cartesia", "local")


async def test_an_online_clip_is_keyed_by_the_online_voice_only(tmp_path):
    voice = Voice()
    voice.cache_dir = tmp_path
    await voice.say("Okay.")
    other_local = Voice()
    other_local.cache_dir = tmp_path
    other_local._settings.voice, other_local._settings.speed = "af_heart", 1.2
    other_local.voice_engine = "piper"
    assert audio(await other_local.say("Okay.")) == b"edge"
    assert other_local.edge.calls == 0
    faster = Voice()
    faster.cache_dir = tmp_path
    faster.edge.rate = "+20%"
    await faster.say("Okay.")
    assert faster.edge.calls == 1
