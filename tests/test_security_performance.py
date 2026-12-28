"""Regression checks for local approvals, protected diagnostics and output timing."""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import TTSAudioRawFrame
from pipecat.transports.local.audio import LocalAudioOutputTransport

from brain.tool_bridge import make_handler
from core.db import connect, log_tool_call, recent_tool_calls
from core.latency import performance, record_performance
from core.turns import TurnLog
from tests.test_brain import FakeParams
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from voice.echo import EchoCancellingOutput
from voice.push_to_talk import trailing_quiet_ms


def test_secrets_stay_out_of_tool_logs(tmp_path):
    db = connect(tmp_path / "logs.db")
    log = TurnLog(db, lambda: False)
    log.begin("key")
    args = {"body": "private", "text": "private", "nested": {"value": "private"}}
    log_tool_call(db, "google", "gmail_send", args, "asked for a yes")
    log.action("1", "google__gmail_send", args)
    log.action_result("1", "error", "private")
    assert "private" not in str(recent_tool_calls(db))
    assert "private" not in db.execute("SELECT actions FROM turns").fetchone()[0]
    assert args["body"] == "private"
    db.close()


@pytest.mark.parametrize("name", ["todo__delete", "google__calendar_delete_event"])
async def test_verified_deletes_recheck_before_running(jarvis, monkeypatch, name):  # noqa: F811
    info, tool = jarvis.manager.tools()[name]
    task = {"id": "123", "content": "Real name"}
    event = {"id": "123", "summary": "Real name", "start": {"date": "2026-12-13"}}
    calls = []

    async def todo(method, path):
        calls.append(method)
        return task

    async def service(*args, **kwargs):
        return SimpleNamespace(events=lambda: SimpleNamespace(
            get=lambda **query: SimpleNamespace(execute=lambda: event)))

    if name == "todo__delete":
        monkeypatch.setattr(info.plugin, "call", todo)
        monkeypatch.setattr(info.plugin, "not_ready", lambda: None)
        args = {"id": "123", "name": "Wrong name"}
    else:
        monkeypatch.setattr(info.plugin, "service", service)
        args = {"event_id": "123", "title": "Wrong name"}

    async def unexpected_write(*args):
        pytest.fail("The changed item must never be deleted")

    monkeypatch.setattr(jarvis.manager, "run_tool", unexpected_write)
    spoken = []
    handler = make_handler(name, tool, jarvis.manager, jarvis.gate, spoken.append)
    await handler(FakeParams(args))
    assert "Real name" in spoken[0] and "Wrong name" not in spoken[0]
    task["content"] = event["summary"] = "Changed"
    assert "Nothing was done" in await jarvis.gate.take().run()
    assert "DELETE" not in calls
    task["id"] = event["id"] = "456"
    await handler(FakeParams(args))
    assert jarvis.gate.pending is None


def test_stage_timings_are_durations_and_missing_stages_remain_empty(tmp_path):
    db = connect(tmp_path / "speed.db")
    assert performance(db)["rows"] == []
    record_performance(db, {"endpoint": 120, "stt": 150, "request": 170, "llm": 720,
                            "synthesis": 800, "audio": 1100, "output": 1120, "cpu": 15})
    record_performance(db, {"stt": 90, "audio": 300, "output": 335, "cpu": 3})
    db.execute("INSERT INTO audio_events VALUES (?, 'cut')", (time.time(),))
    db.execute("INSERT INTO audio_events VALUES (0, 'gap')")
    data = performance(db)
    assert data["cuts"] == 1 and data["gaps"] == 0
    instant, model = data["rows"]
    assert instant["model"] is None and instant["tts"] is None
    assert model == {"endpoint": 120, "stt": 150, "model": 550, "tts": 300,
                     "output": 20, "total": 1240, "cpu": 15, "basis": "speech_end_to_write"}
    assert instant["basis"] == "release_to_write"
    db.close()


def test_quiet_tail_is_estimated_and_silence_is_unknown():
    silence = np.zeros(3200, dtype=np.int16)
    assert trailing_quiet_ms(silence, 16000) is None
    assert trailing_quiet_ms(np.r_[silence + 1024, silence], 16000) == 200


async def test_device_write_only_counts_once_after_success(monkeypatch):
    results = iter([False, True, True])
    calls = []

    async def write(self, frame):
        return next(results)

    monkeypatch.setattr(LocalAudioOutputTransport, "write_audio_frame", write)
    out = object.__new__(EchoCancellingOutput)
    out.echo = SimpleNamespace(played=lambda *args: None)
    out.last_write = None
    out.on_first_write = lambda: calls.append("write")
    out.on_gap = lambda: calls.append("gap")
    frame = TTSAudioRawFrame(bytes(960), 24000, 1)
    await out.write_audio_frame(frame)
    assert not calls
    await out.write_audio_frame(frame)
    out.last_write -= 0.3
    await out.write_audio_frame(frame)
    assert calls == ["write", "gap"]


def test_first_write_belongs_to_the_current_turn(engine):  # noqa: F811
    engine.output = SimpleNamespace()
    engine.cpu_started = time.process_time()
    engine.turn = {"released": time.perf_counter() - 0.3, "stt": 100}
    engine._mark("synthesis")
    engine._on_audio(TTSAudioRawFrame(bytes(960), 24000, 1))
    callback = engine.output.on_first_write
    callback()
    assert engine.events[-1]["type"] == "performance"
    assert engine.events[-1]["output"] >= engine.turn["audio"] >= engine.turn["synthesis"]
    engine.turn = {}
    callback()
    assert len([e for e in engine.events if e["type"] == "performance"]) == 1


async def test_protocol_stop_does_not_capture_timer_commands(jarvis):  # noqa: F811
    protocols = jarvis.manager.plugins["protocols"].plugin
    protocols.guard = SimpleNamespace(said_stop=False)
    await protocols.on_heard("Stop the timer")
    assert not protocols.guard.said_stop
    await protocols.on_heard("Okay, stop.")
    assert protocols.guard.said_stop


def test_confirmation_prompt_is_visible_but_not_persisted(engine, tmp_path):  # noqa: F811
    db = connect(tmp_path / "confirm.db")
    engine.turns = TurnLog(db, lambda: False)
    engine.turns.begin("key")
    prompt = "Send private text?"
    engine._on_confirm(prompt)
    engine._on_reply(prompt)
    assert any(e.get("private") and e["text"] == prompt for e in engine.events)
    assert "private" not in db.execute("SELECT reply FROM turns").fetchone()[0]
    db.close()
