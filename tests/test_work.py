"""Work mode: the steps the window shows on the right while Jarvis does something bigger."""
from pipecat.frames.frames import (
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)

from brain.tool_bridge import ANOTHER_ACTION_WAITING, WAITING_FOR_CONFIRMATION
from core.work import DETAIL_CHARS, Work, step_detail, step_title
from tests.test_engine import engine  # noqa: F401


def hear(engine, text):  # noqa: F811
    engine._on_transcript(TranscriptionFrame(text=text, user_id="", timestamp=""))


def claude_calls(engine, *calls):  # noqa: F811
    frame = FunctionCallsStartedFrame(
        [FunctionCallFromLLM(name, call_id, args, None) for call_id, name, args in calls])
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(frame)
    engine._on_tool(frame)
    engine._on_llm(LLMFullResponseEndFrame())


def tool_returns(engine, call_id, result="fine"):  # noqa: F811
    engine._on_tool(FunctionCallResultFrame("tool", call_id, {}, result))


def claude_answers(engine, text):  # noqa: F811
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame(text))
    engine._on_llm(LLMFullResponseEndFrame())


def works(engine) -> list[dict]:  # noqa: F811
    return [event["work"] for event in engine.events if event["type"] == "work"]


OPEN_CODE = ("c1", "system__open_app", {"name": "VS Code"})
SET_TIMER = ("c2", "timers__set_timer", {"minutes": 25})
CLOSE_TAB = ("c3", "system__close_app", {"name": "YouTube"})


def test_an_answer_without_tools_shows_no_steps(engine):  # noqa: F811
    hear(engine, "how are you")
    claude_answers(engine, "Fine.")
    assert works(engine) == []


def test_one_tool_shows_one_step(engine):  # noqa: F811
    hear(engine, "open VS Code")
    claude_calls(engine, OPEN_CODE)
    tool_returns(engine, "c1")
    claude_answers(engine, "Opened.")
    assert [step["status"] for step in works(engine)[-1]["steps"]] == ["ok"]


def test_every_step_is_shown_and_the_answer_ends_the_work(engine):  # noqa: F811
    hear(engine, "get my desk ready")
    claude_calls(engine, OPEN_CODE)
    tool_returns(engine, "c1")
    claude_calls(engine, SET_TIMER)
    started = works(engine)[-1]
    assert (started["goal"], started["status"]) == ("get my desk ready", "working")
    assert [(s["title"], s["detail"], s["status"]) for s in started["steps"]] == [
        ("Open an app", "VS Code", "ok"), ("Set a timer", "25", "running")]
    tool_returns(engine, "c2", "Error: no such timer")
    assert works(engine)[-1]["status"] == "working"
    claude_answers(engine, "Partly done.")
    last = works(engine)[-1]
    assert last["status"] == "done"
    assert (last["steps"][1]["status"], last["steps"][1]["detail"]) == ("error", "no such timer")


def ask_to_close(engine):  # noqa: F811
    hear(engine, "start a timer and close YouTube")
    claude_calls(engine, SET_TIMER, CLOSE_TAB)
    tool_returns(engine, "c2")
    tool_returns(engine, "c3", WAITING_FOR_CONFIRMATION.format(prompt="Close YouTube?"))


def test_a_yes_continues_the_same_work(engine):  # noqa: F811
    ask_to_close(engine)
    asked = works(engine)[-1]
    assert (asked["status"], asked["steps"][1]["status"]) == ("needs_you", "asking")
    hear(engine, "Yes.")
    engine._on_handled("confirmed", "Close YouTube?")
    assert works(engine)[-1]["steps"][1]["status"] == "running"
    engine._on_handled("ran", "Closed YouTube.")
    claude_answers(engine, "All set.")
    last = works(engine)[-1]
    assert last["id"] == asked["id"] and last["status"] == "done"
    assert [step["status"] for step in last["steps"]] == ["ok", "ok"]


def test_a_confirmed_action_that_fails_is_not_ticked(engine):  # noqa: F811
    ask_to_close(engine)
    hear(engine, "yes")
    engine._on_handled("confirmed", "Close YouTube?")
    engine._on_handled("ran", "Error: it isn't open")
    assert works(engine)[-1]["steps"][1]["status"] == "error"


def test_a_no_or_another_request_leaves_the_step_undone(engine):  # noqa: F811
    ask_to_close(engine)
    hear(engine, "no")
    engine._on_handled("declined", "Close YouTube?")
    assert works(engine)[-1]["status"] == "done"
    assert works(engine)[-1]["steps"][1]["status"] == "stopped"
    ask_to_close(engine)
    hear(engine, "what's the weather")
    assert works(engine)[-1]["status"] == "cancelled"


def test_talking_over_it_stops_the_work(engine):  # noqa: F811
    """Phase 10: steps that were running when the user talked over Jarvis may still finish,
    so they are "unknown" and the work "uncertain", never "not done" (was: cancelled/stopped)."""
    hear(engine, "get my desk ready")
    claude_calls(engine, OPEN_CODE, SET_TIMER)
    engine._stop_work()
    assert works(engine)[-1]["status"] == "uncertain"
    assert {step["status"] for step in works(engine)[-1]["steps"]} == {"unknown"}
    hear(engine, "get my desk ready")
    claude_calls(engine, OPEN_CODE)
    tool_returns(engine, "c1")
    engine._stop_work()
    assert works(engine)[-1]["status"] == "cancelled"
    assert [step["status"] for step in works(engine)[-1]["steps"]] == ["ok"]


def test_a_second_question_at_once_is_shown_as_not_done(engine):  # noqa: F811
    hear(engine, "close both")
    claude_calls(engine, OPEN_CODE, CLOSE_TAB)
    tool_returns(engine, "c3", ANOTHER_ACTION_WAITING)
    assert works(engine)[-1]["steps"][1]["status"] == "error"


def test_starting_a_background_job_is_not_a_step_of_its_own(engine):  # noqa: F811
    hear(engine, "research microphones")
    claude_calls(engine, ("c1", "tasks__start", {"goal": "x"}), OPEN_CODE)
    assert [step["title"] for step in works(engine)[-1]["steps"]] == ["Open an app"]


def test_step_words():
    assert step_title("web__search") == "Search the web"
    assert step_title("homeserver__list_lights") == "List lights"
    assert step_detail({"query": "cheap mics", "count": 3, "extra": [1]}) == "cheap mics, 3"
    assert len(step_detail({"text": "a" * 500})) == DETAIL_CHARS + 1


def test_every_named_step_is_a_real_tool():
    from core.paths import PROJECT_DIR
    from core.work import STEP_NAMES
    hands = (PROJECT_DIR / "plugins" / "tasks" / "computer.py").read_text("utf-8")
    for tool in STEP_NAMES:
        plugin, name = tool.split("__")
        if plugin == "computer":
            assert f"async def do_{name}(" in hands, tool
            continue
        assert f'"{name}"' in (PROJECT_DIR / "plugins" / plugin / "plugin.py").read_text("utf-8"), tool


def test_finishing_keeps_the_time():
    work = Work("background", "x")
    work.started -= 5
    work.finish("done", "Found it.")
    assert work.snapshot()["secs"] >= 5 and not work.open


def test_the_window_knows_every_status():
    import re
    from pathlib import Path

    from core.work import ACTIVE, STATUSES
    script = (Path(__file__).parent.parent / "ui" / "web" / "activity.js").read_text(encoding="utf-8")
    table = script.split("const TASK_STATUS = {", 1)[1].split("};", 1)[0]
    assert tuple(re.findall(r"(\w+): \"", table)) == STATUSES
    open_list = script.split("const OPEN_STATUSES = [", 1)[1].split("]", 1)[0]
    assert set(re.findall(r"\"(\w+)\"", open_list)) == ACTIVE


def test_an_unknown_status_still_has_an_announcement():
    from core.work import Outcome
    assert Outcome("review", "x").announcement == "Background task finished."
    assert Outcome("done", "x").announcement == "Background task done."
