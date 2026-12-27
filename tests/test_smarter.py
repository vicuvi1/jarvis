"""The "Smarter" group: own instant commands, follow-ups, why this AI, memories an answer used."""
import json
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.intelligence import NEVER_FOR_THIS, choose, never_again
from brain.router import Router, follow_ups
from core import instant
from core.db import connect
from core.plugin import ToolResult
from core.settings import Settings
from plugins.memory.plugin import used_in
from tests.test_first_plugins import jarvis  # noqa: F401


@pytest.fixture
def db(tmp_path):
    return connect(tmp_path / "jarvis.db")


def test_a_sentence_becomes_an_idea_after_three_times_on_two_days(db):
    settings = Settings(db)
    ran = [("quick__calculate", {"text": "2+2"}, ToolResult("4"))]
    for _ in range(3):
        instant.notice(db, "The usual sum, please?", ran)
    assert instant.ideas(db, settings) == []
    db.execute("UPDATE instant_ideas SET days = ?", (json.dumps(["2026-12-01"]),))
    instant.notice(db, "the usual sum please", ran)
    assert instant.ideas(db, settings) == [{"said": "the usual sum please", "tool": "quick__calculate", "times": 4}]
    instant.forget(db, ["The usual sum, please?"])
    assert instant.ideas(db, settings) == []


@pytest.mark.parametrize("ran", [
    [], [("a__b", {}, ToolResult("x", untrusted=True))], [("a__b", {}, ToolResult("no", is_error=True))],
    [("a__b", {}, ToolResult("1")), ("a__c", {}, ToolResult("2"))], [("a__b", {}, ToolResult("x" * 500))]])
def test_only_one_short_answer_of_jarvis_itself_counts(db, ran):
    instant.notice(db, "how is it", [("a__b", {}, ToolResult("Fine"))])
    instant.notice(db, "how is it", ran)
    assert db.execute("SELECT COUNT(*) FROM instant_ideas").fetchone() == (0,)


async def test_an_own_instant_command_runs_only_a_safe_tool(jarvis):  # noqa: F811
    router, settings = Router(jarvis.manager, ConfirmGate()), jarvis.manager.app_settings
    settings.set(instant.SETTING, {"my magic sum": {"tool": "quick__calculate", "args": {"expression": "2+2"}},
                                   "mute the thing": {"tool": "system__set_mute", "args": {"muted": True}}})
    assert router.route("My magic sum?") == "instant"
    reply = await router.answer("Jarvis, my magic sum please")
    assert reply and "4" in reply.text and reply.plugin == "quick"
    assert await router.answer("Mute the thing") is None


@pytest.mark.parametrize("before, text, means", [
    ("What's on my list today?", "and tomorrow?", ["What's on my list tomorrow"]),
    ("Set a timer for 10 minutes", "and one for 5 minutes", ["Set a timer for 5 minutes"]),
    ("What time is it in Tokyo?", "What about Paris?", ["What time is it in Paris"]),
    ("What time is it?", "and then he left", []), ("What time is it?", "tomorrow", [])])
def test_what_a_follow_up_means(before, text, means):
    assert follow_ups(before, text) == means


async def test_a_follow_up_stays_with_the_same_plugin(jarvis):  # noqa: F811
    router = Router(jarvis.manager, ConfirmGate())
    first = await router.answer("What time is it in Tokyo?")
    second = await router.answer("And in Paris?")
    assert first.plugin == second.plugin == "clock" and "Paris" in second.text
    assert await router.answer("And tomorrow?") is None


def test_a_kind_of_question_can_stay_with_haiku(db):
    settings = Settings(db)
    settings.set("intelligence", "adaptive")
    question = "Compare renting and buying"
    assert choose(question, settings, 0).kind == "deep"
    never_again(settings, "deep")
    assert choose(question, settings, 0).model == "claude-haiku-5-5"
    never_again(settings, "deep", never=False)
    assert choose(question, settings, 0).kind == "deep"
    assert NEVER_FOR_THIS.match("Never use Sonnet for this kind of question")
    assert not NEVER_FOR_THIS.match("Never use a bigger pan for this")


def test_memories_an_answer_used():
    rows = [{"id": 1, "text": "The algorithms exam is on 14 January"}, {"id": 2, "text": "Allergic to peanuts"},
            {"id": 3, "text": "Lives in Copenhagen near the harbour"}]
    used = used_in(rows, "When should I start studying?", "Your algorithms exam is on 14 January, so start this week.")
    assert [row["id"] for row in used] == [1]
    assert used_in(rows, "Is the algorithms exam on 14 January?", "Yes, the algorithms exam, 14 January.") == []


async def test_jarvis_offers_and_makes_it_instant_by_voice(jarvis):  # noqa: F811
    """The sentence goes to Claude through the router, Claude's one tool call through the bridge,
    and the engine ends the answer with its request id (more cases: tests/test_instant_offer.py)."""
    from brain.pipeline import RouterProcessor
    from brain.tool_bridge import make_handler

    manager, said, gate = jarvis.manager, [], ConfirmGate()
    processor = RouterProcessor(Router(manager, gate), gate, said.append)
    processor.on_handled = lambda *args: None

    async def say(text, reply):
        said.append(reply)

    async def nowhere(*frame):
        pass

    processor.say, processor.push_frame = say, nowhere
    manager.app_settings.set("keep_history", True)
    manager.db.execute("INSERT INTO instant_ideas VALUES ('is it fine', 'quick__calculate', ?, 2, ?, 0)",
                       (json.dumps({"expression": "1 + 1"}), json.dumps(["2026-12-01"])))
    processor.incoming_request_id = "request-1"
    assert not await processor.handle("Is it fine?", local=True)
    handler = make_handler("quick__calculate", manager.tools()["quick__calculate"][1], manager, gate, said.append)
    await handler(SimpleNamespace(arguments={"expression": "1 + 1"}, result_callback=nowhere,
                                  tool_call_id="call", context=None, llm=None))
    await processor.answered("request-1")
    assert "make it instant" in jarvis.announced[-1]
    assert await processor.model_command("Make it instant")
    assert "is it fine" in manager.app_settings.get(instant.SETTING) and "Done." in said[-1]