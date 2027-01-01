"""Phase 05: when the online voice breaks off, what was already said is never repeated by
itself, the cut phrase can be spoken again locally on request, and nothing the user asked for
(a command, a tool, a model request, a yes) ever runs a second time."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    ErrorFrame,
    LLMRunFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)

from tests.test_engine import engine  # noqa: F401
from voice import edge
from voice.edge import EdgeFirst, EdgeVoice
from voice.reply_cache import ReplyCache


class ScriptedEdge(EdgeVoice):
    """edge-tts stand-in. Each script step: bytes (one PCM piece), an exception to raise, or
    "hang" (wait until cancelled). It counts calls and how often its stream was closed."""

    def __init__(self, *steps):
        super().__init__("en-GB-RyanNeural")
        self.steps = list(steps) or [b"ed", b"ge"]
        self.calls = 0
        self.closed = 0
        self.reached = asyncio.Event()

    async def stream(self, text):
        self.calls += 1
        try:
            for step in self.steps:
                if step == "hang":
                    self.reached.set()
                    await asyncio.Event().wait()
                elif isinstance(step, (BaseException, type)):
                    raise step
                else:
                    yield step
        finally:
            self.closed += 1


class Local:
    """The local voice (Kokoro or Piper): "ko" per phrase, or an error when told to fail."""

    def __init__(self):
        self._settings = SimpleNamespace(voice="bm_george", language="en", speed=1)
        self.spoken = []
        self.fail = False

    async def stop_ttfb_metrics(self):
        pass

    async def on_turn_context_created(self, context_id):
        pass

    async def process_frame(self, frame, direction=None):
        """Like Pipecat: a TTSSpeakFrame gets a fresh context of its own, then is spoken."""
        context_id = f"speak-{len(self.spoken)}"
        await self.on_turn_context_created(context_id)
        self.frames = [f async for f in self.run_tts(frame.text, context_id)]

    async def run_tts(self, text, context_id):
        self.spoken.append(text)
        if self.fail:
            raise RuntimeError("the local voice broke")
        yield TTSAudioRawFrame(audio=b"ko", sample_rate=24000, num_channels=1, context_id=context_id)


class Voice(ReplyCache, EdgeFirst, Local):
    def __init__(self, *steps, mode="auto"):
        super().__init__()
        self.edge, self.online_only = ScriptedEdge(*steps), mode == "edge"
        self.online = SimpleNamespace(reachable=lambda: True, check=lambda: None)
        self.failures = []
        self.on_speech_failed = lambda *failure: self.failures.append(failure)

    async def say(self, text, context="reply-1"):
        return [frame async for frame in self.run_tts(text, context)]


def audio(frames):
    return b"".join(f.audio for f in frames if isinstance(f, TTSAudioRawFrame))


# The online voice, phrase by phrase


async def test_one_frame_then_a_timeout_keeps_what_was_said_and_offers_a_local_replay():
    voice = Voice(b"ed", TimeoutError)
    assert audio(await voice.say("Your email to Ana is sent.")) == b"ed"
    assert voice.spoken == []
    assert voice.failures == [("reply-1", "Your email to Ana is sent.", "stall", True)]
    assert voice.fallback == "stall" and voice.edge.closed == 1
    assert audio(await voice.say("Anything else?")) == b"ko"
    assert voice.spoken == ["Anything else?"] and voice.edge.calls == 1
    assert voice.fallback == "earlier_failure"


async def test_no_audio_in_time_speaks_the_same_text_locally_once():
    voice = Voice(TimeoutError)
    assert audio(await voice.say("It's sunny.")) == b"ko"
    assert voice.spoken == ["It's sunny."] and voice.edge.calls == 1
    assert voice.fallback == "timeout" and voice.failures == []


async def test_an_error_before_audio_speaks_the_same_text_locally_once():
    voice = Voice(ConnectionResetError("closed"))
    assert audio(await voice.say("It's sunny.")) == b"ko"
    assert voice.spoken == ["It's sunny."] and voice.fallback == "error"


async def test_an_empty_stream_is_no_audio_not_a_spoken_phrase():
    voice = Voice(*[])
    voice.edge.steps = []
    assert audio(await voice.say("It's sunny.")) == b"ko"
    assert voice.spoken == ["It's sunny."] and voice.fallback == "no_audio"


async def test_a_normal_phrase_completes_without_a_fallback():
    voice = Voice()
    assert audio(await voice.say("It's sunny.")) == b"edge"
    assert voice.phrase_complete and voice.fallback == "" and voice.failures == []
    assert voice.edge.closed == 1


async def test_forced_online_still_reports_the_failure_and_offers_no_local_replay():
    voice = Voice(b"ed", TimeoutError, mode="edge")
    frames = await voice.say("Half a sentence.")
    assert audio(frames) == b"ed" and any(isinstance(f, ErrorFrame) for f in frames)
    assert voice.spoken == []
    assert voice.failures == [("reply-1", "Half a sentence.", "stall", False)]


async def test_a_failed_local_fallback_is_text_only_and_never_loops():
    voice = Voice(TimeoutError)
    voice.fail = True
    frames = await voice.say("It's sunny.")
    assert audio(frames) == b""
    assert voice.spoken == ["It's sunny."] and voice.edge.calls == 1
    assert voice.failures == [("reply-1", "It's sunny.", "local_failed", False)]


async def test_a_healthy_next_reply_chooses_the_online_voice_again():
    voice = Voice(b"ed", TimeoutError)
    await voice.say("Cut short.")
    voice.edge.steps = [b"ed", b"ge"]
    assert audio(await voice.say("A new answer.", "reply-2")) == b"edge"
    assert voice.edge.calls == 2 and voice.spoken == []


# Stop wins


async def test_stop_before_any_audio_cancels_without_fallback_or_retry():
    voice = Voice("hang")
    task = asyncio.create_task(voice.say("A long answer."))
    await voice.edge.reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert voice.spoken == [] and voice.failures == []
    assert voice.edge.calls == 1 and voice.edge.closed == 1


async def test_stop_after_the_first_frame_closes_the_online_stream():
    voice = Voice(b"ed", "hang")
    speech = voice.run_tts("A long answer.", "reply-1")
    first = await anext(speech)
    assert first.audio == b"ed"
    await speech.aclose()
    assert voice.edge.closed == 1
    assert voice.spoken == [] and voice.failures == []
    assert not voice.phrase_complete


# The cut phrase never reaches the reply cache


async def test_a_cut_common_phrase_is_kept_in_neither_cache(tmp_path):
    voice = Voice(b"ed", TimeoutError)
    voice.cache_dir = tmp_path
    await voice.say("Let me check.")
    assert not voice._replies and not list(tmp_path.iterdir())
    voice.edge.steps = [b"ed", b"ge"]
    assert audio(await voice.say("Let me check.", "reply-2")) == b"edge"
    assert len(voice._replies) == 1 and len(list(tmp_path.iterdir())) == 1


async def test_a_cut_phrase_stopped_midway_is_not_cached(tmp_path):
    voice = Voice(b"ed", "hang")
    voice.cache_dir = tmp_path
    speech = voice.run_tts("Let me check.", "reply-1")
    await anext(speech)
    await speech.aclose()
    assert not voice._replies and not list(tmp_path.iterdir())


# The replay frame is spoken by the local voice


async def test_a_local_replay_frame_is_spoken_by_the_local_voice_only():
    voice = Voice(b"ed", TimeoutError)
    await voice.say("Your email to Ana is sent.")
    voice.edge.steps = [b"ed", b"ge"]
    await voice.process_frame(edge.LocalReplayFrame("Your email to Ana is sent."))
    assert voice.spoken == ["Your email to Ana is sent."]
    assert audio(voice.frames) == b"ko" and voice.edge.calls == 1
    await voice.process_frame(TTSSpeakFrame("Timer done."))
    assert voice.edge.calls == 2


# edge-tts's own stream: deadlines


class Decoder:
    def feed(self, data):
        return data or b""


def fake_communicate(chunks, closed):
    class Communicate:
        def __init__(self, *args, **kwargs):
            pass

        async def stream(self):
            try:
                for chunk in chunks:
                    if chunk == "hang":
                        await asyncio.Event().wait()
                    elif chunk == "tick":
                        await asyncio.sleep(0.02)
                        yield {"type": "WordBoundary"}
                    else:
                        yield {"type": "audio", "data": chunk}
            finally:
                closed.append(True)

    return Communicate


async def read(voice, text="Hello."):
    return [piece async for piece in voice.stream(text)]


async def test_metadata_alone_does_not_hold_off_the_first_audio_deadline(monkeypatch):
    closed = []
    monkeypatch.setattr(edge, "FIRST_AUDIO_TIMEOUT", 0.15)
    monkeypatch.setattr(edge, "Mp3Decoder", Decoder)
    monkeypatch.setattr(edge.edge_tts, "Communicate", fake_communicate(["tick"] * 200, closed))
    with pytest.raises(edge.FirstAudioTimeout):
        await asyncio.wait_for(read(EdgeVoice("en-GB-RyanNeural")), 2)
    assert closed == [True]


async def test_a_gap_after_audio_is_a_stall_not_a_first_audio_timeout(monkeypatch):
    closed = []
    monkeypatch.setattr(edge, "GAP_TIMEOUT", 0.05)
    monkeypatch.setattr(edge, "Mp3Decoder", Decoder)
    monkeypatch.setattr(edge.edge_tts, "Communicate", fake_communicate([b"ab", "hang"], closed))
    voice = EdgeVoice("en-GB-RyanNeural")
    pieces = []
    with pytest.raises(edge.StallTimeout):
        async for piece in voice.stream("Hello."):
            pieces.append(piece)
    assert pieces == [b"ab"] and closed == [True]


async def test_an_empty_online_stream_ends_with_no_pieces(monkeypatch):
    closed = []
    monkeypatch.setattr(edge, "Mp3Decoder", Decoder)
    monkeypatch.setattr(edge.edge_tts, "Communicate", fake_communicate([], closed))
    assert await read(EdgeVoice("en-GB-RyanNeural")) == [] and closed == [True]


# The engine: the replay offer, Stop, and actions that must not run twice


@pytest.fixture
def pushed(engine):  # noqa: F811
    frames = []

    async def push_frame(frame, direction=None):
        frames.append(frame)

    engine.brain = SimpleNamespace(router=SimpleNamespace(push_frame=push_frame), llm=None)
    return frames


def answered(engine, actions):  # noqa: F811
    """A typed request whose tool ran once and whose spoken answer then broke off."""
    engine.turn = engine._new_turn(released=time.perf_counter() - 0.3, typed=True)
    engine.contexts["ctx-1"] = engine.turn
    actions.append("sent the email")
    engine._on_speech_failed("ctx-1", "Your email to Ana is sent.", "stall", True)


def test_the_cut_phrase_is_offered_once_and_replayed_from_its_text_only(engine, pushed):  # noqa: F811
    actions = []
    answered(engine, actions)
    assert engine.events[-1] == {"type": "speech_failed", "category": "stall", "replay": True}
    engine.run(engine._replay_speech())
    engine.run(engine._replay_speech())
    assert len(pushed) == 1
    frame = pushed[0]
    assert isinstance(frame, edge.LocalReplayFrame) and frame.text == "Your email to Ana is sent."
    assert frame.append_to_context is False
    assert not any(isinstance(f, (LLMRunFrame, TranscriptionFrame)) for f in pushed)
    assert actions == ["sent the email"]
    assert {"type": "replay_gone"} in engine.events


def test_the_offer_carries_no_text_to_the_window(engine, pushed):  # noqa: F811
    answered(engine, [])
    assert all("Ana" not in str(event) for event in engine.events)


def test_stop_wins_over_the_replay(engine, pushed):  # noqa: F811
    answered(engine, [])
    engine._begin_input(False)
    assert engine.events[-1] == {"type": "replay_gone"}
    engine.run(engine._replay_speech())
    assert pushed == []


def test_a_failure_that_arrives_after_stop_offers_nothing(engine, pushed):  # noqa: F811
    engine.turn = engine._new_turn(released=time.perf_counter() - 0.3, typed=True)
    engine.contexts["ctx-1"] = engine.turn
    engine._begin_input(False)
    engine._on_speech_failed("ctx-1", "Half an answer.", "stall", True)
    engine.run(engine._replay_speech())
    assert pushed == []
    assert not any(event["type"] == "speech_failed" for event in engine.events)


def test_a_failure_of_an_older_turn_offers_nothing(engine, pushed):  # noqa: F811
    old = engine._new_turn(released=time.perf_counter() - 2, typed=True)
    engine.contexts["ctx-old"] = old
    engine.turn = engine._new_turn(released=time.perf_counter() - 0.1, typed=True)
    engine._on_speech_failed("ctx-old", "Old answer.", "stall", True)
    assert not any(event["type"] == "speech_failed" for event in engine.events)


def test_a_new_question_clears_the_offer(engine, pushed):  # noqa: F811
    answered(engine, [])
    engine._new_reply()
    engine.run(engine._replay_speech())
    assert pushed == []


def test_a_failure_without_a_replay_says_the_answer_is_only_written(engine, pushed):  # noqa: F811
    engine.turn = engine._new_turn(released=time.perf_counter() - 0.3, typed=True)
    engine.contexts["ctx-1"] = engine.turn
    engine._on_speech_failed("ctx-1", "It's sunny.", "local_failed", False)
    assert engine.events[-1] == {"type": "speech_failed", "category": "local_failed", "replay": False}
    engine.run(engine._replay_speech())
    assert pushed == []


def test_the_window_has_a_keyboard_reachable_replay_button():
    from pathlib import Path

    app = Path(__file__).parent.parent / "ui" / "web" / "app.js"
    source = app.read_text(encoding="utf-8")
    assert 'event.type === "speech_failed"' in source and 'event.type === "replay_gone"' in source
    assert "replay_speech" in source and 'metaButton("Say it again"' in source
    from ui.app import Api

    assert hasattr(Api, "replay_speech")
