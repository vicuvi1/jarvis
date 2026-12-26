"""The four smaller issues the final review of phases 08-13 left open
(documentation/phases/final-review.md, "Found but not fixed").

1. "Ask again" after a failed safe write (a Gmail draft that timed out) could make a second one.
2. "Delete talk log text" while a turn was open: the turn wrote its words back when it saved.
3. The phase 09 listening key sat next to the blind score sheet.
4. An error that belonged to no turn (a plugin problem) showed "Something went wrong" until the
   next turn began.
"""
from pathlib import Path

import pytest
from pipecat.frames.frames import (
    ErrorFrame,
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseStartFrame,
)

from core import retention
from core import work as work_module
from core.db import connect
from core.turns import TurnLog
from core.work import Work
from scripts import speech_bench as bench_script
from tests.desktop_page import send
from tests.test_desktop_states import (  # noqa: F401
    browser,
    failed_turn,
    page,
    step,
    voice_turn,
    work,
)
from tests.test_engine import engine  # noqa: F401
from voice import speech_bench as bench

MARKER = "zqxreview4410"
DRAFT_TIMEOUT = "Gmail took too long to answer. Try again in a minute."


# 1. A failed write is never offered again.

@pytest.mark.parametrize(("tool", "writes"), [
    ("google__calendar_list", False), ("google__gmail_search", False), ("weather__forecast", False),
    ("clock__now", False), ("google__gmail_draft", True), ("notes__add_note", True),
    ("documents__make_pdf", True), ("todo__add", True),
])
def test_a_step_knows_whether_its_tool_writes(tool, writes):
    assert work_module.only_reads(tool) is not writes
    made = Work("now", "goal")
    made.add_step("c1", tool, {})
    assert made.snapshot()["steps"][0]["writes"] is writes


def test_the_engine_marks_a_failed_draft_as_a_write(engine):  # noqa: F811
    engine._begin_work("draft a reply to Dana")
    calls = FunctionCallsStartedFrame(function_calls=[
        FunctionCallFromLLM("google__gmail_draft", "c1", {}, None)])
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(calls)
    engine._on_tool(calls)
    engine._on_tool(FunctionCallResultFrame(function_name="google__gmail_draft", tool_call_id="c1",
                                            arguments={}, result="Error: " + DRAFT_TIMEOUT))
    made = [event for event in engine.events if event["type"] == "work"][-1]["work"]["steps"][0]
    assert made["status"] == "error" and made["writes"] is True


@pytest.mark.parametrize("reason", ["timeout", "offline", "service_down", "bad_answer"])
def test_ask_again_is_never_offered_after_a_failed_write(page, reason):  # noqa: F811
    voice_turn(page, "Draft a reply to Dana")
    failing = step("error", reason, detail=DRAFT_TIMEOUT) | {"title": "Gmail draft", "writes": True}
    send(page, work(7, "working", [step("running") | {"writes": True}], goal="Draft a reply to Dana"),
         work(7, "failed", [failing], goal="Draft a reply to Dana"),
         {"type": "assistant_end"}, {"type": "status", "value": "idle"})
    page.evaluate("setStage(true)")
    assert "Gmail draft failed" in page.locator("#stage-outcome").text_content()
    assert page.locator("#stage-outcome button").all_text_contents() == []


def test_a_failed_read_still_offers_ask_again(page):  # noqa: F811
    failed_turn(page)
    page.evaluate("setStage(true)")
    assert page.locator("#stage-outcome button").all_text_contents() == ["Ask again"]


# 2. Deleting talk log text holds for the turn that is still open.

def test_deleting_text_while_a_turn_is_open_keeps_it_deleted(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    folder = tmp_path / "recordings"
    turns = TurnLog(db, lambda: False, folder)
    turns.begin("key")
    turns.set(heard=f"say {MARKER}", text=f"say {MARKER}")
    turns.add_reply(f"you said {MARKER}")
    turns.save()
    plan = retention.plan(db, folder, "talk_log_text")
    assert retention.delete(db, folder, "talk_log_text", plan["token"])["deleted"] == 1
    turns.set(stt_ms=250)
    turns.action("c1", "clock__now", {"place": MARKER})
    turns.add_reply(" and more")
    turns.save()
    row = db.execute("SELECT heard, text, reply, actions, stt_ms, text_kept FROM turns").fetchone()
    assert tuple(row) == (None, None, None, "[]", 250, 0)
    turns.begin("key")
    turns.set(heard="the next turn keeps its words")
    assert db.execute("SELECT heard FROM turns ORDER BY id DESC").fetchone()[0] == (
        "the next turn keeps its words")


# 3. The listening key is kept away from the score sheet.

def test_the_listening_key_is_not_in_the_score_sheet_folder():
    sheet = Path("documentation/phases/phase-09-listening")
    assert not (sheet / "listening-key.md").exists()
    assert (sheet / "listening-score-sheet.md").exists()
    key = bench.key_path(sheet)
    assert key.parent != sheet and key.exists()


def test_the_script_writes_the_key_to_its_own_folder(tmp_path, monkeypatch):
    sheet = tmp_path / "listening"
    monkeypatch.setattr("sys.argv", ["speech_bench.py", "--sheet", str(sheet)])
    bench_script.main()
    assert [path.name for path in sheet.iterdir()] == ["listening-score-sheet.md"]
    assert bench.key_path(sheet).read_text(encoding="utf-8").startswith("# Listening key")


# 4. Only a turn's own error becomes the turn's outcome.

def test_an_error_outside_a_turn_is_not_marked_as_the_turns(engine):  # noqa: F811
    engine._on_error(ErrorFrame("Weather plugin failed", processor=object()))
    assert engine.events[-1] == {"type": "error", "message": "Weather plugin failed"}


def test_an_error_while_jarvis_answers_belongs_to_the_turn(engine):  # noqa: F811
    engine.speaking = True
    engine._on_error(ErrorFrame("TTS broke", processor=object()))
    assert engine.events[-1] == {"type": "error", "message": "TTS broke", "turn": True}


def test_an_error_outside_a_turn_shows_only_the_banner(page):  # noqa: F811
    page.evaluate("setStage(true)")
    send(page, {"type": "status", "value": "idle"},
         {"type": "error", "message": "The files plugin is off. Turn it on in Settings."})
    assert page.locator("#banner").is_visible()
    assert page.locator("#stage-outcome").is_hidden()
    assert "Something went wrong" not in page.locator("#stage-state").text_content()


def test_a_turns_own_error_still_shows_what_went_wrong(page):  # noqa: F811
    page.evaluate("setStage(true)")
    voice_turn(page, "What's the weather?")
    send(page, {"type": "error", "message": "TTS broke", "turn": True},
         {"type": "status", "value": "idle"})
    assert page.locator("#banner").is_visible()
    assert "Something went wrong" in page.locator("#stage-state").text_content()
