"""An old Telegram message (the PC was off): a command isn't done any more and the user hears that, a
question is still answered, and for that answer nothing but looking up can run."""
import time
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.router import Router
from brain.tool_bridge import make_handler
from core.late import only_asks
from core.plugin import Tool, ToolResult
from tests.test_group_b import jarvis  # noqa: F401
from tests.test_telegram import keys, owner, sent, telegram  # noqa: F401

HOURS_AGO = 5 * 3600


def written(text: str, ago: float, update_id: int = 20, **more) -> dict:
    return {"update_id": update_id, "message": {"chat": {"id": 555, "type": "private"}, "from": {"first_name": "Me"},
                                                "text": text, "date": time.time() - ago, **more}}


@pytest.mark.parametrize("text", [
    "What's the weather?", "Who won the match", "hey Jarvis, when is my next meeting?", "tell me about Rome",
    "How much did I spend today?", "Can you explain black holes?", "Ce vreme e mâine?", "Cât e ceasul?",
    "Când am examen?", "Spune-mi ce am în calendar", "is it going to rain?"])
def test_questions_are_still_answered(text):
    assert only_asks(text)


@pytest.mark.parametrize("text", [
    "Turn off the lights", "Can you turn off the lights?", "Could you send the email to Ana?", "Stinge lumina",
    "Poți să închizi calculatorul?", "remind me to call mom", "yes", "da", "snooze", "good night", "Play some music",
    "Trimite un mesaj mamei", "/approve ab12 4821", "delete it", "please lock the PC", "Isolate the file"])
def test_commands_are_not(text):
    assert not only_asks(text)


async def test_an_old_command_is_not_done_and_the_user_hears_it(owner):  # noqa: F811
    owner.updates[:] = [written("Turn off the lights", HOURS_AGO)]
    for question in await owner.fetch():
        await owner.answer(question)
    assert owner.asked == []
    assert "haven't done it: “Turn off the lights”" in sent(owner)[-1] and "Send it again" in sent(owner)[-1]


async def test_a_command_sent_just_now_runs_as_before(owner):  # noqa: F811
    owner.updates[:] = [written("Turn off the lights", 30)]
    questions = await owner.fetch()
    assert questions == ["Turn off the lights"]
    await owner.answer(questions[0])
    assert owner.asked[0]["text"] == "Turn off the lights" and not owner.asked[0]["late"]


async def test_an_old_question_is_answered_and_marked(owner):  # noqa: F811
    owner.updates[:] = [written("What's the weather?", HOURS_AGO)]
    await owner.answer((await owner.fetch())[0])
    assert owner.asked[0]["text"] == "What's the weather?" and owner.asked[0]["late"] is True
    assert "Sunny" in sent(owner)[-1]


async def test_an_old_slash_command_never_repeats_the_pin(owner, jarvis):  # noqa: F811
    await jarvis.manager.update_setting("telegram", "approval_pin", "4821")
    owner.updates[:] = [written("/approve ab12 4821", HOURS_AGO)]
    await owner.answer((await owner.fetch())[0])
    assert "/approve" in sent(owner)[-1] and "4821" not in sent(owner)[-1]


async def test_an_old_photo_with_a_command_is_not_even_fetched(owner):  # noqa: F811
    owner.updates[:] = [written("", HOURS_AGO, photo=[{"file_id": "p"}], caption="Send this to Ana")]
    await owner.answer((await owner.fetch())[0])
    assert owner.asked == [] and "Send this to Ana" in sent(owner)[-1]
    assert not [call for call in owner.calls if call[0] == "getFile"]


async def test_an_old_voice_message_is_judged_by_its_words(owner, monkeypatch):  # noqa: F811
    async def heard(_voice):
        return "Lock the computer"

    monkeypatch.setattr(owner, "hear", heard)
    owner.updates[:] = [written("", HOURS_AGO, voice={"file_id": "v"})]
    await owner.answer((await owner.fetch())[0])
    assert owner.asked == [] and "Lock the computer" in sent(owner)[-1]


@pytest.mark.parametrize("name,risk,late,runs", [
    ("lights__turn", "safe", True, False), ("google__gmail_send", "confirm", True, False),
    ("weather__forecast", "safe", True, True), ("lights__turn", "safe", False, True)])
async def test_an_answer_to_an_old_question_only_looks_things_up(jarvis, name, risk, late, runs):  # noqa: F811
    ran, told = [], []

    async def run_tool(full_name, _args):
        ran.append(full_name)
        return ToolResult("fine")

    async def callback(result, **_):
        told.append(result)

    source = SimpleNamespace(run_tool=run_tool, db=jarvis.manager.db, current_request={"late": late})
    tool = Tool(name.partition("__")[2], "x", {"type": "object", "properties": {}}, None, risk=risk, confirm_prompt="Do it?")
    handler = make_handler(name, tool, source, SimpleNamespace(request_id="r1"), lambda _: None,
                           late=lambda: source.current_request["late"])
    await handler(SimpleNamespace(arguments={}, result_callback=callback, tool_call_id="c1", context=None, llm=None))
    assert bool(ran) is runs
    assert runs or "nothing is done for it any more" in told[0]


async def test_an_old_question_starts_no_instant_command(jarvis):  # noqa: F811
    router = Router(jarvis.manager, ConfirmGate())
    jarvis.manager.current_request = {"request_id": "r1", "channel": "telegram", "late": True}
    assert await router.answer("What time is it and set a timer for 5 minutes") is None
    assert await router.answer("what time is it") is None
    jarvis.manager.current_request = {}
    assert await router.answer("what time is it")
