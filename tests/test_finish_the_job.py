"""Reliability plan, phase 3: Jarvis finishes what it began when the user talks meanwhile, and says
only what is true. Looking something up ends with the turn; a song, a document or an app goes on."""
import asyncio
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    FunctionCallsStartedFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMMessagesTransformFrame,
)
from pipecat.services.llm_service import FunctionCallFromLLM

import voice.engine as engine_module
from brain.tool_bridge import make_handler
from brain.unfinished import LOOKUPS, STILL_RUNNING, is_lookup, with_results
from core.plugin import Tool, ToolResult
from core.receipts import receipt
from core.turns import TurnLog
from tests.test_brain import FakeParams, manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_stop_reliability import Room, settle

SONG, SEARCH, REPORT = "media__play_song", "web__search", "documents__make_pdf"


@pytest.fixture
def room(engine, manager, monkeypatch):  # noqa: F811
    """The engine and the router, with tools that end when the test says so."""
    engine.manager, engine.turns = manager, TurnLog(manager.db, lambda: False)
    made = Room(engine, manager)
    made.ends, made.ran, made.told = {}, [], []
    made.router.confirm.unfinished.on_over = engine._action_over

    async def run_tool(name, args):
        made.ran.append(name)
        made.ends[name] = asyncio.get_running_loop().create_future()
        return await made.ends[name]

    monkeypatch.setattr(manager, "run_tool", run_tool)

    async def announce(text):
        made.told.append(str(text))

    manager.bus.subscribe("announce", announce)
    engine.left_works.clear()
    return made


async def call(room, name, call_id="c1", args=None):
    """Claude calls this tool; returns the task Pipecat would cancel, and what Claude got."""
    voice = room.engine
    if not voice.work or not voice.work.open:
        voice._begin_work("do it")
    calls = FunctionCallsStartedFrame(function_calls=[FunctionCallFromLLM(name, call_id, args or {}, None)])
    voice._on_llm(LLMFullResponseStartFrame())
    voice._on_llm(calls)
    voice._on_tool(calls)
    params = FakeParams(args or {})
    params.tool_call_id = call_id
    tool = Tool(name=name.split("__")[1], description="", input_schema={}, handler=None)
    handler = make_handler(name, tool, room.router.router.manager, room.router.confirm, room.said.append)
    task = asyncio.ensure_future(handler(params))
    await settle()
    return task, params


async def talk_over(room, *tasks):
    """The user starts to talk: the engine hears it, and Pipecat cancels the tool calls."""
    room.open_by_voice()
    for task in tasks:
        task.cancel()
    await settle()


async def over(room, name, result):
    room.ends[name].set_result(result)
    for _ in range(12):
        await asyncio.sleep(0)


def steps(room):
    shown = [event["work"] for event in room.engine.events if event["type"] == "work"]
    return shown[-1]["status"], [step["status"] for step in shown[-1]["steps"]]


def results_for_claude(room, call_id="c1"):
    messages = [{"role": "tool", "tool_call_id": call_id, "content": "CANCELLED"}]
    for sent in room.sent:
        if isinstance(sent, LLMMessagesTransformFrame):
            messages = sent.transform(messages)
    return messages[0]["content"]


# Actions go on, lookups end


async def test_a_song_goes_on_when_the_user_talks(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    assert task.cancelled() and not room.ends[SONG].cancelled()
    assert steps(room) == ("working", ["running"]), "never shown as stopped"
    await room.words("What time is it in Tokyo and in Lima?")
    assert results_for_claude(room) == STILL_RUNNING, "so Claude doesn't start it twice"
    room.engine._on_llm(LLMFullResponseStartFrame())
    await over(room, SONG, ToolResult("Playing Zebra Song."))
    assert steps(room) == ("done", ["ok"]) and results_for_claude(room) == "Playing Zebra Song."
    assert room.ran == [SONG] and room.told == [], "the user hears the song"


async def test_a_lookup_ends_when_the_user_talks(room):
    task, _ = await call(room, SEARCH)
    await talk_over(room, task)
    await settle()
    assert room.ends[SEARCH].cancelled() and room.router.confirm.unfinished.actions == []
    assert steps(room) == ("cancelled", ["stopped"])


async def test_stop_ends_the_action_too(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    await room.words("Stop.")
    for _ in range(12):
        await asyncio.sleep(0)
    assert room.ends[SONG].cancelled()
    assert steps(room) == ("uncertain", ["unknown"]) and room.told == []


async def test_a_file_that_was_made_is_told_once_it_is_quiet(room, monkeypatch):
    monkeypatch.setattr(engine_module, "QUIET_WAIT_SECS", 5)
    task, _ = await call(room, REPORT)
    await talk_over(room, task)
    await room.words("What's two plus two?")
    room.engine.status = "listening"
    await over(room, REPORT, ToolResult("Saved.", receipt=receipt("file_written", "a.pdf", "zebras.pdf, 2 pages", True)))
    assert room.told == [], "never while somebody talks"
    room.engine.status = "idle"
    room.engine.claude_busy = False
    await asyncio.sleep(0.6)
    assert room.told == ["That's done: zebras.pdf, 2 pages."]


async def test_what_failed_is_always_told(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    await room.words("Never you mind the zebra.")
    room.engine.status, room.engine.claude_busy = "idle", False
    await over(room, SONG, ToolResult("I couldn't find that on YouTube.", is_error=True))
    assert steps(room) == ("failed", ["error"])
    assert room.told == ["I couldn't finish this: play a song. I couldn't find that on YouTube."]


async def test_the_talk_log_of_the_earlier_turn_says_how_it_ended(room):
    room.engine.turns.begin("voice")
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    room.engine.turns.begin("voice")
    await over(room, SONG, ToolResult("Playing."))
    saved = [row[0] for row in room.engine.turns.db.execute("SELECT actions FROM turns ORDER BY id DESC LIMIT 2")]
    assert '"status": "ok"' in saved[1] and SONG not in (saved[0] or "")


# A noise is nobody talking


async def test_after_a_noise_claude_answers_once_the_action_is_over(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    await room.nothing()
    assert room.model_calls == 0, "it still runs"
    room.engine.status = "idle"
    await over(room, SONG, ToolResult("Playing Zebra Song."))
    assert room.model_calls == 1 and results_for_claude(room) == "Playing Zebra Song."
    assert room.ran == [SONG] and room.told == []


async def test_two_actions_and_a_noise_are_one_answer(room):
    first, _ = await call(room, SONG)
    second, _ = await call(room, REPORT, "c2")
    await talk_over(room, first, second)
    await room.nothing()
    room.engine.status = "idle"
    await over(room, SONG, ToolResult("Playing."))
    assert room.model_calls == 0
    await over(room, REPORT, ToolResult("Saved."))
    assert room.model_calls == 1


async def test_a_noise_right_when_the_action_ends_asks_once(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    room.engine.status = "listening"
    await over(room, SONG, ToolResult("Playing."))
    await room.nothing()
    room.engine.status = "idle"
    await asyncio.sleep(0.6)
    assert room.model_calls == 1 and room.told == []


async def test_a_noise_during_a_lookup_looks_it_up_again(room):
    task, _ = await call(room, SEARCH)
    await talk_over(room, task)
    await room.nothing()
    assert room.model_calls == 1


# Instant commands


@pytest.mark.parametrize("spoke", [True, False])
async def test_an_instant_command_goes_on_too(room, monkeypatch, spoke):
    unfinished, reply = room.router.confirm.unfinished, asyncio.get_running_loop().create_future()

    async def play():
        return await reply

    task = asyncio.ensure_future(room.router.router.go_on(play(), "media__some_music", "Put on some music"))
    await settle()
    await talk_over(room, task)
    assert task.cancelled() and len(unfinished.left) == 1
    await (room.words("And how are you today, zebra?") if spoke else room.nothing())
    room.engine.status, room.engine.claude_busy = "idle", False
    room.sent.clear()
    reply.set_result("It needs a click on play.")
    for _ in range(12):
        await asyncio.sleep(0)
    if spoke:
        assert room.spoken == [] and {"type": "assistant", "text": "It needs a click on play."} in room.engine.events
    else:
        assert room.spoken == ["It needs a click on play."]
    assert any(isinstance(sent, LLMMessagesAppendFrame) for sent in room.sent)


# The phone's question never runs twice


async def test_a_phone_question_with_an_action_is_not_asked_again(room):
    replies = []

    async def heard(reply):
        replies.append(reply)

    voice = room.engine
    voice.manager.bus.subscribe("reply", heard)
    request = {"text": "play a song", "request_id": "p1", "channel": "phone"}
    voice.manager.current_request = {"request_id": "p1", "channel": "phone"}
    voice.remote_turn = request
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    assert list(voice.remote_queue) == [] and voice.remote_turn is None
    await over(room, SONG, ToolResult("Playing."))
    assert [(one["request_id"], one["text"]) for one in replies] == [("p1", "Done: play a song.")]

    voice.remote_turn = {"text": "what's new", "request_id": "p2", "channel": "phone"}
    room.router.confirm.ran = [(SEARCH, {}, ToolResult("..."))]
    voice._remote_waits()
    assert [one["request_id"] for one in voice.remote_queue] == ["p2"], "looking something up can be asked again"

    voice.remote_queue.clear()
    voice.remote_turn = {"text": "note milk", "request_id": "p3", "channel": "phone"}
    room.router.confirm.ran = [("notes__add_note", {}, ToolResult("Saved."))]
    voice._remote_waits()
    await settle()
    assert list(voice.remote_queue) == [] and replies[-1]["request_id"] == "p3"


# The lists


def test_every_lookup_is_a_tool_that_changes_nothing(jarvis):  # noqa: F811
    tools = jarvis.manager.tools()
    assert LOOKUPS <= set(tools), LOOKUPS - set(tools)
    assert all(tools[name][1].risk == "safe" for name in LOOKUPS)
    for name in (SONG, REPORT, "system__open_app", "tasks__start", "timers__set_timer", "calls__place", "google__gmail_send"):
        assert not is_lookup(name)


def test_only_the_named_results_change():
    messages = [{"role": "user", "content": "hi"}, {"role": "tool", "tool_call_id": "a", "content": "CANCELLED"},
                {"role": "tool", "tool_call_id": "b", "content": "12"}]
    assert with_results(messages, {"a": "Done."}) == [messages[0], {**messages[1], "content": "Done."}, messages[2]]


async def test_private_chat_tells_nothing(room):
    task, _ = await call(room, SONG)
    await talk_over(room, task)
    room.engine.private = True
    await over(room, SONG, ToolResult("I couldn't find that on YouTube.", is_error=True))
    assert room.told == [] and results_for_claude(room) == "CANCELLED"


def test_no_brain_means_nothing_unfinished(engine):  # noqa: F811
    engine.brain = SimpleNamespace(router=None)
    assert engine._unfinished().actions == []
