"""Jarvis offers to make a sentence instant (core/instant.py) only for the answer Claude really
gave to that very question: the router's turn identity (RouterProcessor.model_turn), the bridge's
tool results and the engine's completion hook, with a made-up Claude and a made-up calendar."""
import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.pipeline import RouterProcessor
from brain.router import Router
from brain.tool_bridge import make_handler
from core import instant
from core.plugin import ToolResult
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_turns import ready, wait

QUESTION = "Is the sum still right?"
SUM = {"expression": "2 + 2"}


class Calendar:
    """Stands in for datetime.date in core/instant.py: the test chooses the day."""
    day = date(2026, 12, 1)

    @classmethod
    def today(cls):
        return cls.day


class Desk:
    """A router with every real plugin, and a stand-in for Claude that calls tools through the
    real bridge handler and then ends its answer the way the engine does."""

    def __init__(self, jarvis, monkeypatch):  # noqa: F811
        monkeypatch.setattr(instant, "date", Calendar)
        Calendar.day = date(2026, 12, 1)
        self.manager, self.said, self.announced = jarvis.manager, [], jarvis.announced
        self.manager.app_settings.set("keep_history", True)
        self.gate = ConfirmGate()
        self.processor = RouterProcessor(Router(self.manager, self.gate), self.gate, self.said.append)
        self.processor.claude = True
        self.number = 0

        async def nowhere(frame, direction=None):
            pass

        self.processor.push_frame = nowhere

    async def hear(self, text: str, **how) -> tuple[str, bool]:
        """The user's sentence reaches the router. Returns its request id and whether the router
        answered it itself (True) or left it to Claude (False)."""
        self.number += 1
        request_id = f"request-{self.number}"
        self.processor.incoming_request_id = request_id
        return request_id, await self.processor.handle(text, **(how or {"local": True}))

    def tool(self, name: str = "quick__calculate", wait_for: asyncio.Event | None = None):
        """Claude's call of a tool: a function to await. wait_for: the tool itself takes until
        then (a slow tool whose result comes back late)."""
        manager = self.manager

        class Source:
            db = manager.db

            async def run_tool(self, full_name, args):
                if wait_for:
                    await wait_for.wait()
                return await manager.run_tool(full_name, args)

        handler = make_handler(name, manager.tools()[name][1], Source(), self.gate, self.said.append)

        async def done(text):
            pass

        params = SimpleNamespace(arguments=dict(SUM), result_callback=done, tool_call_id="call",
                                 context=None, llm=None)
        return lambda: handler(params)

    async def claude_answers(self, text: str = QUESTION, tools: int = 1) -> str:
        """One whole eligible turn: heard, left to Claude, the tool calls, the complete answer."""
        request_id, handled = await self.hear(text)
        assert not handled
        for _ in range(tools):
            await self.tool()()
        await self.processor.answered(request_id)
        return request_id

    def idea(self):
        return self.manager.db.execute("SELECT tool, times, days, offered FROM instant_ideas WHERE said = ?",
                                       (instant.plain(QUESTION),)).fetchone()

    def offers(self) -> list[str]:
        return [text for text in self.announced if "make it instant" in text]


@pytest.fixture
def desk(jarvis, monkeypatch):  # noqa: F811
    return Desk(jarvis, monkeypatch)


async def test_the_third_real_answer_offers_once_and_the_next_one_needs_no_claude(desk):
    await desk.claude_answers()
    await desk.claude_answers()
    assert desk.idea()[1] == 2 and not desk.offers()  # three times, but on one day only: no offer
    Calendar.day = date(2026, 12, 2)
    await desk.claude_answers()
    assert len(desk.offers()) == 1 and "3 times" in desk.offers()[0]
    assert desk.idea()[0] == "quick__calculate" and desk.idea()[3] == 1
    Calendar.day = date(2026, 12, 3)
    await desk.claude_answers()
    assert len(desk.offers()) == 1  # offered once, never again

    _, handled = await desk.hear("Make it instant")
    assert handled and "Done." in desk.said[-1]
    assert desk.manager.app_settings.get(instant.SETTING) == {
        instant.plain(QUESTION): {"tool": "quick__calculate", "args": SUM}}
    before = desk.idea()
    _, handled = await desk.hear(QUESTION)
    assert handled and desk.said[-1] == "4" and desk.processor.model_turn is None
    assert desk.idea() == before  # the instant answer is not another answer of Claude's


async def test_a_second_end_of_the_same_answer_counts_once(desk):
    request_id = await desk.claude_answers()
    await desk.processor.answered(request_id)
    await desk.processor.answered(request_id)
    assert desk.idea()[1] == 1


async def test_an_end_without_its_request_id_changes_nothing(desk):
    request_id, _ = await desk.hear(QUESTION)
    await desk.tool()()
    await desk.processor.answered()
    await desk.processor.answered("somebody-else")
    assert desk.idea() is None and desk.processor.model_turn[0] == request_id
    await desk.processor.answered(request_id)
    assert desk.idea()[1] == 1


async def test_a_stopped_answer_is_not_an_answer(desk):
    request_id, _ = await desk.hear(QUESTION)
    await desk.tool()()
    _, handled = await desk.hear("Stop")
    assert handled
    await desk.processor.answered(request_id)
    assert desk.idea() is None


async def test_a_late_end_after_the_next_question_seeds_neither(desk):
    first, _ = await desk.hear(QUESTION)
    back = asyncio.Event()
    running = asyncio.ensure_future(desk.tool(wait_for=back)())  # Claude's call for the first question
    await asyncio.sleep(0)
    second, handled = await desk.hear("And is the other sum right too?")
    assert not handled
    back.set()  # the result comes back after the second question began
    await running
    assert desk.gate.ran == []
    await desk.processor.answered(first)  # the first answer's end, late
    assert desk.processor.model_turn[0] == second
    await desk.processor.answered(second)
    rows = desk.manager.db.execute("SELECT said FROM instant_ideas").fetchall()
    assert rows == []  # the first was cut off, the second ran no tool of its own


async def test_an_instant_reply_between_never_ends_claudes_turn_for_it(desk):
    await desk.claude_answers()
    request_id, handled = await desk.hear("What time is it?")
    assert handled
    await desk.processor.answered(request_id)  # the engine publishes instant replies too
    assert desk.idea()[1] == 1


async def test_private_chat_keeps_nothing(desk):
    desk.processor.private = True
    request_id, handled = await desk.hear(QUESTION)
    assert not handled and desk.processor.model_turn is None
    await desk.processor.answered(request_id)
    assert desk.idea() is None and not desk.offers()


async def test_without_history_nothing_is_noted(desk):
    desk.manager.app_settings.set("keep_history", False)
    await desk.claude_answers()
    assert desk.idea() is None and desk.gate.ran == []


async def test_research_handed_to_a_job_is_no_answer_of_claudes(desk, monkeypatch):
    started = []

    async def run_tool(name, args):
        started.append(name)
        return ToolResult("Started.")

    monkeypatch.setattr(desk.manager, "run_tool", run_tool)
    monkeypatch.setattr("brain.pipeline.choose", lambda *args: SimpleNamespace(mode="research"))
    request_id, handled = await desk.hear("Research the best laptops for students")
    assert handled and started == ["tasks__start"] and desk.processor.model_turn is None
    await desk.processor.answered(request_id)
    assert desk.manager.db.execute("SELECT count(*) FROM instant_ideas").fetchone()[0] == 0


async def test_think_harder_is_not_counted_for_the_question_before(desk):
    await desk.claude_answers()
    request_id, handled = await desk.hear("Think harder")
    assert not handled and desk.processor.model_turn == (request_id, "")
    await desk.tool()()
    await desk.processor.answered(request_id)
    assert desk.idea()[1] == 1 and desk.gate.ran == []


async def test_two_tools_or_none_take_the_idea_away(desk):
    await desk.claude_answers()
    await desk.claude_answers(tools=2)
    assert desk.idea() is None


def test_the_engine_ends_an_answer_with_the_request_it_belongs_to(engine):  # noqa: F811
    voice, ended = ready(engine), []

    async def answered(request_id=""):
        ended.append(request_id)

    voice.brain = SimpleNamespace(router=SimpleNamespace(answered=answered))
    voice.request = {"request_id": "pc-7", "channel": "voice"}
    voice.loop.call_soon_threadsafe(voice._tell_reply, "Four.")
    wait(voice)
    voice.run(voice._publish_reply("Heard at the PC.", {"request_id": "phone-3", "channel": "phone"}))
    assert ended == ["pc-7", "phone-3"]
    assert [reply["request_id"] for reply in voice.replies] == ["pc-7", "phone-3"]
    asyncio.set_event_loop(None)
