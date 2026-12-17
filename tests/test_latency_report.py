"""Roadmap phase 5, slice 1: every turn records its timings, and the report gives p50/p90."""
import time
from types import SimpleNamespace

from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TTSAudioRawFrame

from core.db import connect
from core.latency import percentile, turn_report
from tests.test_engine import engine  # noqa: F401
from tests.test_follow_up import FakeGate


class Saved:
    """Stands in for the talk log: remembers every timing the engine saves."""

    def __init__(self):
        self.values = {}

    def set(self, **values):
        self.values.update(values)

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def add_turn(db, how, answered_by, **timings):
    columns = ", ".join(["ts", "how", "answered_by", *timings])
    marks = ", ".join("?" * (3 + len(timings)))
    db.execute(f"INSERT INTO turns ({columns}) VALUES ({marks})",
               (time.time(), how, answered_by, *timings.values()))


def test_percentiles():
    assert percentile([], 0.5) is None
    assert percentile([5], 0.9) == 5
    values = list(range(1, 101))
    assert percentile(values, 0.5) == 50 and percentile(values, 0.9) == 90
    assert percentile([10, 20, 30, 40, 50, 60], 0.5) == 30
    assert percentile(list(range(1, 11)), 0.9) == 9


def test_the_report_adds_the_wait_for_the_end_of_a_hands_free_turn(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_turn(db, "key", "instant: clock", ack_ms=40, stt_ms=200, router_ms=230, audio_ms=300,
             output_ms=350)
    add_turn(db, "voice", "Claude", endpoint_ms=300, ack_ms=30, stt_ms=150, llm_ms=600,
             audio_ms=800, output_ms=860, interrupt_ms=210)
    add_turn(db, "typed", "Claude", llm_ms=500, audio_ms=700, output_ms=740)
    rows = {row["name"]: row for row in turn_report(db)}
    assert rows["Window shows it heard you"]["p90"] == 330
    assert rows["Instant reply, first sound"]["p50"] == 350
    assert rows["Claude reply, first sound"]["p50"] == 1160
    assert rows["Typed question, first sound"]["p50"] == 740
    assert rows["Talking over Jarvis until it is silent"]["count"] == 1
    assert rows["Claude reply, first sound"]["p90_target"] == 1500


def test_a_typed_question_is_timed_too(engine):  # noqa: F811
    engine.turns = Saved()
    engine.turn = {"released": time.perf_counter() - 0.2, "typed": True}
    engine._on_audio(TTSAudioRawFrame(audio=b"\0\0", sample_rate=16000, num_channels=1))
    assert engine.turns.values["audio_ms"] >= 200
    assert "latency" not in [event["type"] for event in engine.events]


def test_an_instant_reply_and_the_windows_sign_are_timed(engine):  # noqa: F811
    engine.turns = Saved()
    engine.turn = {"released": time.perf_counter() - 0.1, "stt": 50}
    engine._on_reply("It's three o'clock.")
    engine._mark_ack()
    assert engine.turns.values["router_ms"] >= 100 and engine.turns.values["ack_ms"] >= 100


async def test_talking_over_jarvis_is_timed_until_it_is_silent(engine):  # noqa: F811
    engine.turns = Saved()
    engine.gate = FakeGate()
    engine.dictation = SimpleNamespace(on=False)
    engine._on_audio(BotStartedSpeakingFrame())
    engine._on_wake()
    engine._on_audio(BotStoppedSpeakingFrame())
    assert engine.turns.values["interrupt_ms"] >= 160
