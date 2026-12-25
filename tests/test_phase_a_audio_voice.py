"""Regression tests for Phase A: WebRTC NS/HPF & AEC flush, WakeWordGate ring buffer &
cancellation, live_words cancellation, bilingual TTS delivery, streaming Colour, and CloudFallback."""
import asyncio
from types import SimpleNamespace

import numpy as np
from pipecat.frames.frames import ErrorFrame, InputAudioRawFrame, TTSAudioRawFrame

from brain.romanian import is_romanian
from tests.test_engine import engine  # noqa: F401
from tests.test_wake_word import FakeTurnModel, make_gate
from voice import colour, edge, speech
from voice.echo import EchoCanceller
from voice.edge import EdgeFirst, EdgeVoice, LocalReplayFrame, Online
from voice.push_to_talk import PushToTalkGate
from voice.reply_cache import ReplyCache
from voice.speech import OPENAI_TTS_INSTRUCTIONS, CloudFallback
from voice.wake_word import RECENT_SECS, SAMPLE_RATE


async def test_echo_canceller_suppresses_room_hum_without_blocking_quiet_follow_ups():
    echo = EchoCanceller()
    await echo.start(16000)
    t = np.arange(32000) / 16000
    hum = np.sin(2 * np.pi * 50 * t) * 800 + np.random.default_rng(0).standard_normal(32000) * 150
    pcm = np.clip(hum, -32768, 32767).astype(np.int16)
    cleaned_parts = []
    for start in range(0, len(pcm), 320):
        out = await echo.filter(pcm[start:start + 320].tobytes())
        cleaned_parts.append(np.frombuffer(out, dtype=np.int16))
    before_rms = float(np.sqrt(np.mean(pcm[16000:].astype(float) ** 2)))
    after_rms = float(np.sqrt(np.mean(np.concatenate(cleaned_parts)[16000:].astype(float) ** 2)))
    assert 20 * np.log10(before_rms / max(after_rms, 1.0)) > 10.0
    assert echo.lost_db() == 0.0


async def test_echo_clear_played_flushes_backlog_and_resets_lost_db():
    echo = EchoCanceller()
    await echo.start(16000)
    echo.played(b"\x10\x00" * 24000, 24000)
    await echo.filter(b"\x01\x00" * 320)
    assert echo.waiting and echo.echo_active_steps > 0
    echo.clear_played()
    assert not echo.waiting
    assert echo.echo_active_steps == 0
    assert echo.lost_db() == 0.0


async def test_echo_canceller_handles_non_10ms_mic_fragments():
    echo = EchoCanceller()
    await echo.start(16000)
    part1 = await echo.filter(b"\x00\x00" * 100)
    assert part1 == b""
    part2 = await echo.filter(b"\x00\x00" * 100)
    assert len(part2) == 320  # one 10 ms frame = 160 samples = 320 bytes
    part3 = await echo.filter(b"\x00\x00" * 120)
    assert len(part3) == 320


def test_engine_flushes_aec_backlog_on_barge_in_and_stop(engine):  # noqa: F811
    cleared = []
    engine.output = SimpleNamespace(echo=SimpleNamespace(clear_played=lambda: cleared.append("clear")),
                                    on_first_write=None)
    engine.speaking = True
    engine._begin_input(False)
    assert cleared == ["clear"]
    engine._drop_stopped_speech()
    assert cleared == ["clear", "clear"]


async def test_wake_word_ring_buffer_keeps_exact_window_and_clears():
    gate = make_gate([], FakeTurnModel())
    total_chunks = (RECENT_SECS * SAMPLE_RATE) // 1600 + 5
    for idx in range(total_chunks):
        chunk = np.full(1600, idx, dtype=np.int16)
        gate.remember(InputAudioRawFrame(audio=chunk.tobytes(), sample_rate=SAMPLE_RATE, num_channels=1))
    recent = gate.recent
    assert len(recent) == RECENT_SECS * SAMPLE_RATE
    assert recent[-1] == total_chunks - 1
    gate.recent = gate.recent[:0]
    assert len(gate.recent) == 0


async def test_check_name_does_not_open_turn_if_muted_or_held_during_transcription():
    events = []
    gate = make_gate(events, FakeTurnModel())
    gate.remember(InputAudioRawFrame(audio=np.full(3200, 500, dtype=np.int16).tobytes(),
                                     sample_rate=SAMPLE_RATE, num_channels=1))
    gate.talking_secs = 0.5

    def slow_transcribe(samples):
        gate.held = True
        return "Jarvis, what time is it?"

    gate.transcribe = slow_transcribe
    await gate.check_name(paused=True)
    assert events == []

    gate.held = False
    def mute_during_transcribe(samples):
        gate.muted = True
        return "Jarvis."

    gate.transcribe = mute_during_transcribe
    await gate.check_name(paused=True)
    assert events == []


def test_push_to_talk_at_pause_respects_chunk_sample_rate():
    gate = PushToTalkGate(gain="off")
    rate = 24000
    speech = np.full(int(0.5 * rate), 4000, dtype=np.int16)
    silence = np.zeros(int(0.4 * rate), dtype=np.int16)
    combined = np.concatenate([speech, silence])
    gate.chunks = [InputAudioRawFrame(audio=combined.tobytes(), sample_rate=rate, num_channels=1)]
    samples, heard = gate.at_pause(0, pause_ms=350)
    assert samples is not None and heard >= int(0.45 * rate)


def test_engine_cancels_live_words_task_on_turn_end(engine):  # noqa: F811
    async def check():
        engine.live_words_task = asyncio.create_task(asyncio.sleep(10))
        engine._after_turn(False)
        await asyncio.sleep(0)
        assert engine.live_words_task is None

    engine.run(check())


class RecordingEdge(EdgeVoice):
    def __init__(self, voice_name, payload=b"ed", fail=False):
        super().__init__(voice_name)
        self.payload = payload
        self.fail = fail
        self.seen = []

    async def stream(self, text):
        self.seen.append(text)
        if self.fail:
            raise TimeoutError
        yield self.payload


class RecordingLocal:
    def __init__(self):
        self._settings = SimpleNamespace(voice="bm_george", language="en", speed=1)
        self.seen = []

    async def stop_ttfb_metrics(self):
        pass

    async def run_tts(self, text, context_id):
        self.seen.append(text)
        yield TTSAudioRawFrame(audio=b"ko", sample_rate=24000, num_channels=1, context_id=context_id)


class BilingualVoice(ReplyCache, EdgeFirst, RecordingLocal):
    def __init__(self, reachable=True):
        super().__init__()
        self.english_delivery = True
        self.edge = RecordingEdge("en-GB-RyanNeural", b"en")
        self.second = RecordingEdge("ro-RO-EmilNeural", b"ro")
        self.second_for = is_romanian
        self.edge_mode = "auto"
        self.online = SimpleNamespace(reachable=lambda: reachable, check=lambda: None)

    async def say(self, text, context="ctx-1"):
        return [f async for f in self.run_tts(text, context)]


async def test_online_bilingual_tts_does_not_mangle_romanian_or_english_text():
    voice = BilingualVoice()
    await voice.say("Bună ziua din București la 10:30.")
    assert voice.second.seen == ["Bună ziua din București la 10:30."]
    assert voice.edge.seen == []

    await voice.say("Meeting in Chișinău at 10:30.", "ctx-2")
    assert voice.edge.seen == ["Meeting in Chișinău at 10:30."]

    # Local fallback for English still applies spoken_english
    voice.edge.fail = True
    await voice.say("Meeting in Chișinău at 10:30.", "ctx-3")
    assert voice.seen == ["Meeting in Kee shee now at ten thirty A M."]


async def test_reply_cache_separates_primary_and_second_edge_voices():
    voice = BilingualVoice()
    voice.second_for = lambda text: "ro" in text.lower()
    # Both "Done." with primary vs forced second voice get separate speaker keys
    assert voice.speaker("c", "Done.").startswith("edge:en-GB-RyanNeural")
    voice.second_for = lambda text: True
    assert voice.speaker("c", "Done.").startswith("edge:ro-RO-EmilNeural")
    frames_ro = await voice.say("Done.", "c-ro")
    assert b"".join(f.audio for f in frames_ro) == b"ro"
    voice.second_for = lambda text: False
    frames_en = await voice.say("Done.", "c-en")
    assert b"".join(f.audio for f in frames_en) == b"en"


async def test_colour_streams_frames_immediately_when_polish_is_off():
    yielded_second = False

    class StreamingKokoro:
        def __init__(self):
            self._settings = SimpleNamespace(voice="mix", speed=1.0)

        async def run_tts(self, text, context_id):
            nonlocal yielded_second
            yield TTSAudioRawFrame(audio=b"\x01\x00" * 120, sample_rate=24000, num_channels=1,
                                   context_id=context_id)
            yielded_second = True
            yield TTSAudioRawFrame(audio=b"\x02\x00" * 120, sample_rate=24000, num_channels=1,
                                   context_id=context_id)

    class StreamColoured(colour.Colour, StreamingKokoro):
        pass

    tts = StreamColoured()
    stream = tts.run_tts("Hello there.", "c")
    first = await anext(stream)
    assert isinstance(first, TTSAudioRawFrame)
    assert yielded_second is False  # first frame arrived before second frame was even generated
    rest = [f async for f in stream]
    assert yielded_second is True and len(rest) >= 2


class FakeCloudBackend:
    def __init__(self, steps=None):
        self._settings = SimpleNamespace(model="gpt-4o-mini-tts", voice="ash",
                                         instructions=OPENAI_TTS_INSTRUCTIONS["plain"])
        self.steps = list(steps) if steps is not None else [b"cl", b"oud"]
        self.calls = 0
        self.seen_instructions = []

    async def stop_ttfb_metrics(self):
        pass

    async def on_turn_context_created(self, context_id):
        pass

    async def process_frame(self, frame, direction=None):
        context_id = f"replay-{self.calls}"
        await self.on_turn_context_created(context_id)
        self.replay_frames = [f async for f in self.run_tts(frame.text, context_id)]

    async def run_tts(self, text, context_id):
        self.calls += 1
        self.seen_instructions.append(self._settings.instructions)
        for step in self.steps:
            if isinstance(step, Exception):
                raise step
            if isinstance(step, ErrorFrame):
                yield step
            elif step is None:
                yield None
            else:
                yield TTSAudioRawFrame(audio=step, sample_rate=24000, num_channels=1,
                                       context_id=context_id)


class FakeCachedOpenAI(ReplyCache, CloudFallback, FakeCloudBackend):
    def __init__(self, steps=None, reachable=True):
        super().__init__(steps=steps)
        self.cloud_name = "openai"
        self.voice_engine = "openai"
        self.online = SimpleNamespace(reachable=lambda: reachable, check=lambda: None)
        self.local_built = 0
        self.local_spoken = []
        self.failures = []
        self.on_speech_failed = lambda *args: self.failures.append(args)
        self.mood_instructions = OPENAI_TTS_INSTRUCTIONS
        self.local_factory = self._build_local

    def _build_local(self):
        self.local_built += 1
        parent = self

        class Local:
            async def run_tts(self, text, context_id):
                parent.local_spoken.append(text)
                yield TTSAudioRawFrame(audio=b"loc", sample_rate=24000, num_channels=1,
                                       context_id=context_id)

        return Local()


async def test_cloud_fallback_caches_adapts_mood_and_falls_back_lazily(tmp_path):
    tts = FakeCachedOpenAI()
    tts.cache_dir = tmp_path

    # Normal reply: lazy local never built, mood adapts to serious and restores
    frames = [f async for f in tts.run_tts("I'm sorry, that failed.", "c1")]
    assert b"".join(f.audio for f in frames) == b"cloud"
    assert tts.local_built == 0
    assert tts.seen_instructions[-1] == OPENAI_TTS_INSTRUCTIONS["serious"]
    assert tts._settings.instructions == OPENAI_TTS_INSTRUCTIONS["plain"]

    # Common phrase is cached on disk and in memory
    await_frames = [f async for f in tts.run_tts("Done.", "c2")]
    assert b"".join(f.audio for f in await_frames) == b"cloud"
    calls_before = tts.calls
    cached = [f async for f in tts.run_tts("Done.", "c3")]
    assert b"".join(f.audio for f in cached) == b"cloud" and tts.calls == calls_before and tts.from_cache

    # Error before audio lazily builds local and speaks locally for rest of context
    tts.steps = [RuntimeError("boom")]
    fallback = [f async for f in tts.run_tts("First.", "c4")]
    assert b"".join(f.audio for f in fallback) == b"loc"
    assert tts.local_built == 1 and tts.local_spoken == ["First."]
    tts.steps = [b"cl"]
    rest = [f async for f in tts.run_tts("Second.", "c4")]
    assert b"".join(f.audio for f in rest) == b"loc" and tts.local_spoken == ["First.", "Second."]

    # Mid-stream failure offers local replay without repeating automatically
    tts.steps = [b"cl", RuntimeError("drop")]
    cut = [f async for f in tts.run_tts("Cut phrase.", "c5")]
    assert b"".join(f.audio for f in cut) == b"cl"
    assert tts.failures == [("c5", "Cut phrase.", "error", True)]
    await tts.process_frame(LocalReplayFrame("Cut phrase."))
    assert b"".join(f.audio for f in tts.replay_frames) == b"loc"


async def test_cartesia_non_streaming_cloud_fallback_handles_ws_errors():
    tts = FakeCachedOpenAI(steps=[None])
    tts.cloud_name = "cartesia"
    tts.streams_audio = False
    frames = [f async for f in tts.run_tts("Hello.", "c1")]
    assert frames == [] and tts.phrase_complete and tts.local_built == 0

    tts.steps = [ErrorFrame(error="ws closed")]
    fallback = [f async for f in tts.run_tts("Hello again.", "c2")]
    assert b"".join(f.audio for f in fallback) == b"loc" and tts.local_built == 1


def test_tighter_timeouts_and_custom_online_host():
    assert edge.FIRST_AUDIO_TIMEOUT == 2.5
    assert edge.GAP_TIMEOUT == 3.0
    assert Online("api.openai.com").host == "api.openai.com"
    assert speech.OPENAI_TTS_INSTRUCTIONS["plain"]
