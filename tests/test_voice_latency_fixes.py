"""Tests for v0.9.6 response & TTS latency fixes: finalized segmented transcripts,
EdgeVoice WebSocket pre-warming, faster first-sentence flushing, and speech_chunking migration."""
import asyncio
from types import SimpleNamespace

import aiohttp
import numpy as np
from pipecat.frames.frames import TranscriptionFrame

from core.db import connect
from core.settings import Settings
from tests.test_engine import engine  # noqa: F401
from voice import edge, parakeet, speech
from voice.edge import EdgeFirst, EdgeVoice
from voice.online_voice import OnlineVoice


async def test_parakeet_and_engine_mark_segmented_transcripts_finalized(monkeypatch, engine):  # noqa: F811
    monkeypatch.setattr(parakeet, "load_parakeet", lambda: object())
    monkeypatch.setattr(parakeet, "with_doubts", lambda samples, model=None: ("Open Chrome", []))
    svc = parakeet.ParakeetSTTService()
    frames = [f async for f in svc.run_stt(np.zeros(3200, dtype=np.int16).tobytes())]
    assert len(frames) == 1 and isinstance(frames[0], TranscriptionFrame)
    assert frames[0].finalized is True

    # Any other segmented STT (e.g. Whisper/Moonshine) gets finalized=True in _on_heard
    engine.words_dictated = False
    other = TranscriptionFrame("Hello Jarvis", "", "0", finalized=False)
    engine._on_heard(other)
    assert other.finalized is True


def test_speed_upgrade_migrates_old_whole_reply_chunking_once(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    s = Settings(db)
    s.set("speech_chunking", "current")
    s.update_old_defaults()
    # A saved choice stays (voice settings 02): it can't be told from an old default. Profiles
    # that saved nothing get the new default.
    assert s.get("speech_chunking") == "current"
    assert Settings(connect(tmp_path / "new.db")).get("speech_chunking") == "first_clause"
    # User explicitly switching back stays respected
    s.set("speech_chunking", "current")
    s.update_old_defaults()
    assert s.get("speech_chunking") == "current"


async def test_phrase_aggregator_flushes_short_complete_first_sentence_immediately():
    agg = speech.PhraseAggregator()
    got = []
    for token in ("Got ", "it. ", "I opened ", "Chrome ", "for you."):
        async for piece in agg.aggregate(token):
            got.append(piece.text)
    if tail := await agg.flush():
        got.append(tail.text)
    assert got == ["Got it.", "I opened Chrome for you."]


async def test_edge_voice_prewarmed_websocket_streams_audio_and_closes_cleanly(monkeypatch):
    class FakeDecoder:
        def feed(self, data):
            return data or b""

    class FakeWS:
        def __init__(self):
            self.closed = False
            self.sent = []
            audio_hdr = b"X-RequestId:1\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n"
            binary_payload = len(audio_hdr).to_bytes(2, "big") + audio_hdr + b"PCM!"
            self._msgs = iter([
                SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=binary_payload),
                SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data="Path:turn.end\r\n\r\n"),
            ])

        async def send_str(self, payload):
            self.sent.append(payload)

        async def receive(self):
            return next(self._msgs)

        async def close(self):
            self.closed = True

    ws = FakeWS()
    voice = EdgeVoice("en-US-AndrewMultilingualNeural")
    monkeypatch.setattr(edge, "Mp3Decoder", FakeDecoder)

    async def fake_open():
        return ws, edge.time.monotonic()

    monkeypatch.setattr(voice, "_open_configured_ws", fake_open)
    voice.prepare()
    await asyncio.sleep(0)
    assert voice._warm_task is not None and voice._warm_task.done()

    chunks = [pcm async for pcm in voice.stream("Hello there.")]
    assert chunks == [b"PCM!"]
    assert ws.closed is True
    assert any("Hello there." in s for s in ws.sent)
    await voice.aclose()


def test_engine_prepare_voice_picks_primary_or_romanian_second(engine):  # noqa: F811
    prepared = []

    class Recorded(OnlineVoice):
        def __init__(self, name):
            self.name = name

        def prepare(self):
            prepared.append(self.name)

    engine.tts = EdgeFirst()
    engine.tts.edge, engine.tts.second = Recorded("en"), Recorded("ro")
    engine.tts.second_for = lambda text: "român" in text.lower() or "ceasul" in text.lower()
    engine.tts.online = SimpleNamespace(reachable=lambda: True)
    engine._prepare_voice("What time is it?")
    engine._prepare_voice("Cât e ceasul acum?")
    assert prepared == ["en", "ro"]

    # Offline skips pre-connect
    engine.tts.online = SimpleNamespace(reachable=lambda: False)
    engine._prepare_voice("Hello")
    assert prepared == ["en", "ro"]
