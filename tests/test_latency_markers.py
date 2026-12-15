"""Phase 04: every latency number says what it measured. Markers per turn, bound to the turn
they belong to, durations only between markers that exist and are in order, and reports that
say what was not measured instead of guessing."""
import sqlite3
import time
from types import SimpleNamespace

from pipecat.frames.frames import (
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
)

from core.db import CORE_STEPS, add_timing_details, connect
from core.latency import breakdown, performance, record_performance, turn_report
from core.migrations import migrate
from core.turns import TurnLog, recent_turns, slow_reason
from tests.test_engine import engine  # noqa: F401
from tests.test_latency_report import Saved, add_turn

HISTORICAL_INSTANT = {"how": "key", "answered_by": "instant: clock", "stt_ms": 283,
                      "audio_ms": 1845, "llm_ms": None, "text": "What time is it?"}


def audio(context_id=None) -> TTSAudioRawFrame:
    return TTSAudioRawFrame(b"\0\0", 16000, 1, context_id=context_id)


def started(engine, **values) -> dict:  # noqa: F811
    engine.turn = engine._new_turn(released=time.perf_counter() - 0.2, **values)
    return engine.turn


class KokoroTTSService:
    """A stand-in voice: the engine names it by its class, like the real one."""

    from_cache = True
    fallback = ""


def schema(db) -> list:
    return db.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()


# The database


def test_the_migration_only_adds_columns_and_can_run_again(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_turn(db, "key", "instant: clock", stt_ms=283, audio_ms=1845)
    db.execute("INSERT INTO performance (ts, stt_ms, total_ms) VALUES (1, 90, 335)")
    before = (schema(db), db.execute("SELECT * FROM turns").fetchall(),
              db.execute("SELECT * FROM performance").fetchall())
    add_timing_details(db)
    add_timing_details(db)
    migrate(db, "core", CORE_STEPS)
    db.close()
    db = connect(tmp_path / "jarvis.db")
    after = (schema(db), db.execute("SELECT * FROM turns").fetchall(),
             db.execute("SELECT * FROM performance").fetchall())
    assert after == before
    columns = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    assert {"answer_ms", "filler_ms", "route", "build", "tts_engine", "cache_hit", "fallback",
            "language"} <= columns
    assert not {"heard_text", "device", "api_key"} & columns
    old = db.execute("SELECT stt_ms, audio_ms, answer_ms, route FROM turns").fetchone()
    assert old == (283, 1845, None, None)
    assert recent_turns(db)[0]["audio_ms"] == 1845
    db.close()


def test_a_database_from_before_the_phase_still_gives_a_report():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE turns (id INTEGER PRIMARY KEY, ts REAL, how TEXT, answered_by TEXT, "
               "stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER)")
    db.execute("INSERT INTO turns (ts, how, answered_by, stt_ms, audio_ms) "
               "VALUES (1, 'key', 'instant: clock', 283, 1845)")
    rows = {row["name"]: row for row in turn_report(db)}
    assert rows["Instant reply, first sound"]["p50"] == 1845
    assert rows["Instant reply, first sound"]["count"] == 1


# Durations


def test_durations_tell_missing_zero_and_out_of_order_apart(tmp_path):
    db = connect(tmp_path / "speed.db")
    record_performance(db, {"stt": 90, "audio": 300, "output": 335, "cpu": 3})
    record_performance(db, {"stt": 90, "synthesis": 300, "audio": 300, "output": 300})
    record_performance(db, {"endpoint": 200, "request": 500, "llm": 400, "audio": 600,
                            "output": 650, "turn_id": 7, "route": "model"})
    rows = db.execute("SELECT model_ms, tts_ms, output_ms, total_ms, total_basis, invalid, turn_id, "
                      "route FROM performance ORDER BY id").fetchall()
    assert rows[0] == (None, None, 35, 335, "release_to_write", None, None, None)
    assert rows[1] == (None, 0, 0, 300, "release_to_write", None, None, None)
    assert rows[2] == (None, None, 50, 850, "speech_end_to_write", "request>llm", 7, "model")
    assert [row["basis"] for row in performance(db)["rows"]] == [
        "speech_end_to_write", "release_to_write", "release_to_write"]
    db.close()


def test_the_historical_instant_example_has_no_invented_model_time():
    reason = slow_reason({**HISTORICAL_INSTANT, "audio_ms": 2845})
    assert "model" not in reason and "working out" not in reason
    assert "instant reply" in reason and "recognising your words 0.3 s" in reason
    assert "not split" in reason
    parts = breakdown(HISTORICAL_INSTANT)
    assert parts["route"] == "instant" and parts["total"] == 1845
    assert sum(part["ms"] for part in parts["parts"]) == 1845
    assert [part["state"] for part in parts["parts"]] == ["measured", "unknown"]


def test_markers_rebuild_the_total_without_counting_anything_twice():
    turn = {"how": "voice", "route": "model+tools", "endpoint_ms": 300, "stt_ms": 200,
            "request_ms": 230, "tool_ms": 700, "tool_done_ms": 1900, "answer_text_ms": 2300,
            "answer_synthesis_ms": 2400, "answer_ms": 2700, "audio_ms": 1000, "output_ms": 1050}
    parts = breakdown(turn)
    assert parts["total"] == 2700 + 300
    assert sum(part["ms"] for part in parts["parts"]) == parts["total"]
    labels = {part["label"]: part["ms"] for part in parts["parts"]}
    assert labels["using tools"] == 1200
    assert labels["waiting for the model's text"] == 2300 - 230 - 1200
    assert labels["waiting for the end of your sentence"] == 300
    assert "sending it to the speakers" not in labels
    assert all(part["state"] == "measured" for part in parts["parts"])


def test_the_answer_written_to_the_speakers_is_part_of_the_total():
    turn = {"how": "key", "route": "model", "stt_ms": 200, "request_ms": 220,
            "answer_text_ms": 700, "answer_synthesis_ms": 760, "answer_ms": 1100,
            "audio_ms": 1100, "output_ms": 1140}
    parts = breakdown(turn)
    assert parts["total"] == 1140 and sum(p["ms"] for p in parts["parts"]) == 1140
    assert "was sent to the speakers" in slow_reason({**turn, "output_ms": 2600, "audio_ms": 2560,
                                                      "answer_ms": 2560})


def test_missing_output_and_markers_out_of_order_are_said():
    no_output = {"how": "key", "route": "instant", "stt_ms": 200, "router_ms": 210,
                 "answer_synthesis_ms": 230, "answer_ms": 2600, "audio_ms": 2600}
    assert "was ready" in slow_reason(no_output)
    backwards = {"how": "key", "route": "model", "stt_ms": 200, "request_ms": 220,
                 "answer_text_ms": 900, "answer_synthesis_ms": 800, "answer_ms": 2700,
                 "audio_ms": 2700}
    parts = breakdown(backwards)
    assert any(part["state"] == "invalid" for part in parts["parts"])
    assert sum(part["ms"] or 0 for part in parts["parts"]) == parts["total"]


def test_the_report_has_units_counts_and_targets_per_route(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    for ms in (300, 400, 450, 700):
        add_turn(db, "key", "instant: clock", stt_ms=100, audio_ms=ms, output_ms=ms)
    add_turn(db, "voice", "Claude", stt_ms=150, llm_ms=600, audio_ms=800, output_ms=860,
             answer_ms=1800)
    add_turn(db, "voice", "Claude", endpoint_ms=250, stt_ms=150, llm_ms=600, audio_ms=900,
             output_ms=950, answer_ms=900)
    add_turn(db, "key", "Claude", stt_ms=150, error="timeout")
    rows = {row["name"]: row for row in turn_report(db)}
    instant = rows["Instant reply, first sound"]
    assert instant["unit"] == "ms" and instant["count"] == 4 and instant["p95"] == 700
    assert instant["met"] == 75 and instant["p50_target"] == 500
    useful = rows["Claude reply, first sound of the useful answer"]
    assert useful["count"] == 2 and useful["missing"] == 1 and useful["failed"] == 1
    assert useful["release_only"] == 1 and useful["p50_target"] == 1000
    assert rows["Using tools"]["count"] == 0 and rows["Using tools"]["missing"] == 0
    db.close()


# The engine


def test_late_sound_of_an_earlier_turn_is_not_the_next_turns(engine):  # noqa: F811
    engine.turns = Saved()
    first = started(engine, stt=50)
    engine._on_synthesis("ctx-1")
    second = started(engine, stt=60)
    engine._on_audio(audio("ctx-1"))
    assert "audio" not in first and "audio" not in second
    engine._on_synthesis("ctx-2")
    engine._on_audio(audio("ctx-2"))
    assert "audio" in second and "audio" not in first
    assert first["seq"] < second["seq"]


def test_a_late_window_sign_does_not_time_the_next_turn(engine):  # noqa: F811
    engine.turns = Saved()
    first = started(engine, stt=50)
    started(engine, stt=60)
    engine._mark_ack(first)
    assert "ack" not in engine.turn and "ack" not in first
    engine._mark_ack(engine.turn)
    assert "ack" in engine.turn


def test_an_instant_reply_is_timed_without_a_model(engine):  # noqa: F811
    engine.turns = Saved()
    engine.tts = KokoroTTSService()
    started(engine, stt=50)
    engine._on_reply("It's three o'clock.")
    engine._on_synthesis("ctx-1")
    engine._on_audio(audio("ctx-1"))
    saved = engine.turns.values
    assert saved["route"] == "instant" and saved["request_ms"] is None
    assert saved["answer_text_ms"] <= saved["answer_synthesis_ms"] <= saved["answer_ms"]
    assert saved["tts_engine"] == "kokoro" and saved["cache_hit"] is True
    assert saved["build"] and saved["language"] == "en" and saved["fallback"] is None


def test_an_acknowledgement_never_completes_the_answer_timer(engine):  # noqa: F811
    engine.turns = Saved()
    turn = started(engine, stt=50)
    call = FunctionCallFromLLM("weather__now", "c1", {}, None)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Let me check."))
    engine._on_synthesis("ctx-1")
    engine._on_audio(audio("ctx-1"))
    engine._on_llm(FunctionCallsStartedFrame([call]))
    assert "answer" not in turn and turn["filler"] == turn["audio"]
    engine._on_tool(FunctionCallResultFrame("weather__now", "c1", {}, "Sunny"))
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("It's sunny."))
    engine._on_synthesis("ctx-2")
    engine._on_audio(audio("ctx-2"))
    assert turn["answer"] >= turn["tool_done"] >= turn["tool"] >= turn["filler"]
    assert engine.turns.values["route"] == "model+tools"


def test_an_acknowledgement_heard_after_the_tool_started_is_still_filler(engine):  # noqa: F811
    engine.turns = Saved()
    turn = started(engine, stt=50)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("One moment."))
    engine._on_synthesis("ctx-1")
    engine._on_llm(FunctionCallsStartedFrame([FunctionCallFromLLM("web__search", "c1", {}, None)]))
    engine._on_audio(audio("ctx-1"))
    assert "filler" in turn and "answer" not in turn


def test_a_turn_without_an_answer_has_no_answer_time(engine):  # noqa: F811
    engine.turns = Saved()
    turn = started(engine, stt=50)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(FunctionCallsStartedFrame([FunctionCallFromLLM("web__search", "c1", {}, None)]))
    assert "answer" not in turn and "audio" not in turn
    assert not [event for event in engine.events if event["type"] in ("latency", "performance")]


def test_a_typed_question_gets_the_answer_markers_but_no_spoken_events(engine):  # noqa: F811
    engine.turns = Saved()
    turn = started(engine, typed=True)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Hello."))
    engine._on_synthesis("ctx-1")
    engine._on_audio(audio("ctx-1"))
    assert "answer" in turn and engine.turns.values["route"] == "model"
    assert "latency" not in [event["type"] for event in engine.events]


def test_private_timings_are_marked_private(engine):  # noqa: F811
    engine.turns = Saved()
    engine.private = True
    engine.output = SimpleNamespace()
    engine.cpu_started = time.process_time()
    turn = started(engine, stt=50)
    engine._on_synthesis("ctx-1")
    engine._on_audio(audio("ctx-1"))
    engine.output.on_first_write()
    timings = [event for event in engine.events if event["type"] in ("latency", "performance")]
    assert len(timings) == 2 and all(event.get("private") for event in timings)
    assert "released" not in timings[-1] and timings[-1]["output"] == turn["output"]


def test_the_first_write_is_counted_once(engine):  # noqa: F811
    engine.turns = Saved()
    engine.output = SimpleNamespace()
    engine.cpu_started = time.process_time()
    turn = started(engine, stt=50)
    engine._on_audio(audio())
    write = engine.output.on_first_write
    write()
    first = turn["output"]
    time.sleep(0.01)
    write()
    assert turn["output"] == first
    assert len([event for event in engine.events if event["type"] == "performance"]) == 1


def test_a_spoken_tool_turn_is_saved_with_its_markers(engine, tmp_path):  # noqa: F811
    db = connect(tmp_path / "jarvis.db")
    engine.turns = TurnLog(db, lambda: False, tmp_path)
    engine.turns.begin("key")
    started(engine, stt=50)
    engine.turn["turn_id"] = engine.turns.current_id()
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("On it."))
    engine._on_synthesis("ctx-1")
    engine._on_audio(audio("ctx-1"))
    engine._on_llm(FunctionCallsStartedFrame([FunctionCallFromLLM("web__search", "c1", {}, None)]))
    engine._on_tool(FunctionCallResultFrame("web__search", "c1", {}, "results"))
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Found it."))
    engine._on_synthesis("ctx-2")
    engine._on_audio(audio("ctx-2"))
    engine.turns.save()
    row = db.execute("SELECT route, filler_ms, tool_ms, tool_done_ms, answer_ms, audio_ms "
                     "FROM turns").fetchone()
    assert row[0] == "model+tools" and row[1] == row[5]
    assert row[4] >= row[3] >= row[2]
    assert engine.turn["turn_id"] == db.execute("SELECT id FROM turns").fetchone()[0]
    db.close()
