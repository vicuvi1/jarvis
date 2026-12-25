"""The talk log: what the engine writes down about each turn, and what find_problems says."""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import (
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    InputAudioRawFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)

from core.db import connect
from core.turns import (
    KEEP_RECORDINGS,
    TurnLog,
    delete_recordings,
    find_problems,
    load_recording,
    recent_turns,
    save_recording,
    speed_per_ai,
)
from tests.test_engine import engine  # noqa: F401

SOUND = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16).tobytes()


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


def heard(text: str) -> TranscriptionFrame:
    return TranscriptionFrame(text=text, user_id="", timestamp="")


def turn(**values) -> dict:
    empty = dict.fromkeys(("text", "reply", "error", "answered_by", "secs", "stt_ms", "llm_ms",
                           "audio_ms"))
    return {**empty, "ts": 1000.0, "actions": [], "answered_by": "Claude", **values}


def kinds(one: dict, newer: dict | None = None) -> list[str]:
    return [problem["kind"] for problem in find_problems(one, newer, now=5000.0)]


def test_a_spoken_turn_is_logged_from_the_recording_to_the_answer(engine, db, tmp_path):  # noqa: F811
    engine.turns = TurnLog(db, lambda: True, tmp_path / "recordings")
    engine.dictation = SimpleNamespace()
    engine.turn = {"released": time.perf_counter() - 0.5}
    engine._on_recording(InputAudioRawFrame(SOUND, 16000, 1))
    engine._on_heard(heard("Jarvis, open obsidien."))
    engine._on_transcript(heard("Jarvis, open Obsidian."))
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("On it."))
    call = FunctionCallFromLLM("system__open_app", "c1", {"name": "Obsidian"}, None)
    engine._on_llm(FunctionCallsStartedFrame([call]))
    engine._on_tool(FunctionCallsStartedFrame([call]))
    engine._on_llm(LLMFullResponseEndFrame())
    engine._on_tool(FunctionCallResultFrame("system__open_app", "c1", {}, "Error: no such app"))
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("It isn't there."))
    engine._on_llm(LLMFullResponseEndFrame())
    engine._on_audio(TTSAudioRawFrame(b"\0\0", 16000, 1))

    logged = recent_turns(db, folder=tmp_path / "recordings")[0]
    assert logged["how"] == "key" and logged["secs"] == 1.0 and logged["recording"]
    assert logged["heard"] == "Jarvis, open obsidien."
    assert logged["text"] == "Open Obsidian."
    assert logged["answered_by"] == "Claude"
    assert logged["actions"] == [{"id": "c1", "name": "system__open_app",
                                  "args": {"name": "Obsidian"}, "status": "error",
                                  "detail": "Tool failed. Private details omitted."}]
    assert logged["reply"] == "On it. It isn't there."
    assert 500 <= logged["stt_ms"] <= logged["audio_ms"]
    assert [problem["kind"] for problem in logged["problems"]] == ["Action failed"]


def test_dictation_is_never_logged(engine, db, tmp_path):  # noqa: F811
    engine.turns = TurnLog(db, lambda: True, tmp_path / "recordings")
    recording = InputAudioRawFrame(SOUND, 16000, 1)
    recording.metadata["dictated"] = True  # as the gate marks it (voice/push_to_talk.py)
    engine._on_recording(recording)
    engine.waiting_for_words.append((engine.inputs, True))
    engine._on_heard(heard("my secret letter"))
    assert recent_turns(db) == [] and not (tmp_path / "recordings").exists()


def test_tool_results_are_not_kept_unless_they_failed(engine, db, tmp_path):  # noqa: F811
    engine.turns = TurnLog(db, lambda: False, tmp_path)
    engine.turns.begin("typed")
    engine.turns.action("c1", "google__gmail_search", {})
    engine._on_tool(FunctionCallResultFrame("google__gmail_search", "c1", {}, "From: the bank"))
    stored = db.execute("SELECT actions FROM turns").fetchone()[0]
    assert "bank" not in stored and '"ok"' in stored


def test_recordings_can_be_played_are_limited_and_can_be_deleted(tmp_path):
    (tmp_path / "my copy.wav").write_bytes(b"not a turn")
    for turn_id in range(1, KEEP_RECORDINGS + 4):
        save_recording(tmp_path, turn_id, SOUND, 16000)
    assert load_recording(3, tmp_path) is None
    recording = load_recording(KEEP_RECORDINGS + 3, tmp_path)
    assert recording["src"].startswith("data:audio/wav;base64,")
    assert 0.4 < max(recording["peaks"]) < 0.6
    delete_recordings(tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["my copy.wav"]


def test_recordings_are_only_kept_when_the_setting_is_on(db, tmp_path):
    TurnLog(db, lambda: False, tmp_path / "recordings").begin("key", SOUND)
    assert not (tmp_path / "recordings").exists()


def test_problems_the_rules_find():
    assert kinds(turn(text="What time is it?", reply="Ten past three.")) == []
    assert kinds(turn(text=None, secs=2.0)) == ["Nothing understood"]
    assert kinds(turn(text="Open Edge")) == ["No answer"]
    assert kinds(turn(text="Open"), turn(ts=1002.0, text="Edge")) == ["Cut off"]
    assert kinds(turn(text="Stop", answered_by="stop")) == []
    assert kinds(turn(text="Uh shut up", reply="Ha, fair enough.")) == ["Kept talking"]
    assert kinds(turn(text="Open the door.", reply="I can’t open a door."),
                 turn(ts=1004.0, text="I mean open YouTube.")) == ["Couldn't do it",
                                                                   "You corrected it"]
    assert kinds(turn(text="open note pad", reply="Okay."),
                 turn(ts=1010.0, text="Open Notepad")) == ["You repeated it"]
    assert kinds(turn(text="open note pad", reply="Okay."),
                 turn(ts=4000.0, text="Open Notepad")) == []
    slow = find_problems(turn(text="Hi", reply="Hey.", stt_ms=100, llm_ms=2900, audio_ms=3200),
                         None, 5000.0)
    assert slow == [{"kind": "Slow", "text": (
        "3.2 s from the start of the turn until the answer's first sound was ready (model reply, "
        "target 1.0 s): recognising your words 0.1 s; not split: handing your words to the model "
        "and waiting for the model's text 2.8 s; not split: waiting for a whole phrase and "
        "making the voice 0.3 s.")}]


def test_speed_per_ai_counts_instant_commands_together(db):
    for who, ms in (("Claude", 2000), ("Claude", 1000), ("instant: clock", 300),
                    ("instant: system", 500), ("Groq", None)):
        db.execute("INSERT INTO turns (ts, how, answered_by, audio_ms) VALUES (10, 'key', ?, ?)",
                   (who, ms))
    assert speed_per_ai(db, 5) == [{"name": "Instant commands", "ms": 400.0, "turns": 2},
                                   {"name": "Claude", "ms": 1500.0, "turns": 2}]
    assert speed_per_ai(db, 20) == []


def test_a_turn_still_being_answered_is_not_a_problem():
    assert find_problems(turn(text="Open Edge"), None, now=1005.0) == []
