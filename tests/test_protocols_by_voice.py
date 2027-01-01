"""Protocols the way people talk to them (2027-01-01): changing one by saying what should be different, starting one
in other words without being asked, hearing its answer once, and ending one that waits."""
import json

import pytest

from brain.confirm import is_small
from brain.romanian import translate
from plugins.protocols import drafts, triggers
from plugins.protocols.hands import CantDo
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_protocol_templates import pretend  # noqa: F401
from tests.test_protocols import SPOT, click, pc, settle  # noqa: F401
from tests.test_smart_protocols import tools  # noqa: F401

OUTLOOK = {"do": "open_app", "name": "Outlook"}
SPOTIFY = {"do": "open_app", "name": "Spotify"}


async def test_a_protocol_is_changed_by_saying_so(pc, pretend, jarvis):  # noqa: F811
    number = pc.plugin.save("morning", [OUTLOOK, click("Save"), {"do": "type", "text": "my address"}], extra={"triggers": [
        {"kind": "voice", "phrases": ["start my morning"]}, {"kind": "schedule", "at": "08:00"}]})

    def changed(**over):
        keep = [{"do": "keep", "number": 2}, {"do": "keep", "number": 1}]
        return json.dumps({"name": "morning", "on_error": "stop", "steps": [OUTLOOK, *keep, SPOTIFY],
                           "triggers": [{"kind": "voice", "phrases": ["morning", "start my morning"]},
                                        {"kind": "schedule", "at": "07:30"}]} | over)

    pretend.answers = [changed()]
    made = await pc.plugin.draft_tool({"request": "Half an hour earlier, and open Spotify at the end", "change": "morning protocol"})
    assert made.content.startswith("Changed 'morning': 1. Open Outlook; 2. Type the saved text; 3. Click")
    sent = pretend.prompts[0]
    assert '"do": "keep"' in sent and "my address" not in sent and "Type the saved text" in sent, "what the user types stays here"
    assert pc.plugin.find("morning")["steps"][-1]["do"] == "type", "nothing is saved yet"
    ask = jarvis.manager.tools()["protocols__save_draft"][1]
    assert ask.question({}) == "Change the morning protocol like this?" and "4. Open Spotify" in ask.preview({})

    assert (await pc.plugin.save_draft_tool({})).content == "Changed morning."
    after = pc.plugin.find("morning")
    assert after["id"] == number and [step["do"] for step in after["steps"]] == ["open_app", "type", "click", "open_app"]
    assert after["steps"][1]["text"] == "my address"
    assert [t.get("at") for t in after["triggers"]] == [None, "07:30"] and "start my morning" in after["triggers"][0]["phrases"]

    assert "3. Type" in pc.plugin.earlier_steps({"name": "morning"})
    assert (await pc.plugin.undo_change_tool({"name": "morning"})).content == "morning is as it was before."
    assert [step["do"] for step in pc.plugin.find("morning")["steps"]] == ["open_app", "click", "type"]


async def test_what_the_user_types_is_shown_to_them_and_never_told_to_claude(pc, jarvis):  # noqa: F811
    typed = {"do": "type", "text": "my address"}
    pc.plugin.save("morning", [OUTLOOK, typed, {"do": "if", "test": "1 == 1", "then": [typed], "else": [typed]}])
    told = (await pc.plugin.list_tool({})).content
    assert told.count("Type the saved text") == 3 and "my address" not in told
    assert "my address" in pc.plugin.steps_text("morning"), "the yes card shows what will be typed"


async def test_a_change_can_not_bring_new_clicks_or_a_wrong_name(pc, pretend):  # noqa: F811
    pc.plugin.save("morning", [OUTLOOK])
    assert "No protocol is called 'evening'" in (await pc.plugin.draft_tool({"request": "x", "change": "evening"})).content
    for step, problem in (({"do": "keys", "keys": "ctrl+s"}, "Clicks, typing"), ({"do": "keep", "number": 1}, "no such step")):
        with pytest.raises(CantDo, match=problem):
            drafts.check({"name": "morning", "steps": [OUTLOOK, step]}, set(), [])


async def test_one_that_only_reads_and_speaks_starts_without_a_question(pc, tools, jarvis):  # noqa: F811
    pc.plugin.save("day", [{"do": "tool", "tool": "weather__forecast", "save_as": "weather"}, {"do": "say", "text": "{weather}"}])
    pc.plugin.save("mail", [{"do": "tool", "tool": "google__gmail_send", "args": {"to": "ana"}}])
    pc.plugin.save("job", [{"do": "start_job", "goal": "find a flight"}])
    run = jarvis.manager.tools()["protocols__run"][1]
    manager = jarvis.manager
    assert [is_small("protocols__run", {"name": name}, manager, run) for name in ("day", "mail", "job", "nothing")] == [
        True, False, False, False]
    manager.app_settings.set("confirm_simple", True)
    assert not is_small("protocols__run", {"name": "day"}, manager, run)
    manager.app_settings.set("confirm_simple", False)
    manager.current_request = {"channel": "phone"}
    assert not is_small("protocols__run", {"name": "day"}, manager, run), "the phone has its PIN for that"


async def test_its_words_are_the_answer_once(pc, tools, jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pc.plugin.ctx, "safe_tools", pc.plugin.ctx.agent_tools)
    tools.results["weather__forecast"] = "Sunny, 20 degrees."
    pc.plugin.save("day", [{"do": "tool", "tool": "weather__forecast", "save_as": "weather"}, {"do": "say", "text": "{weather}"}])
    assert await pc.plugin.run_and_tell("day", "voice") == "Sunny, 20 degrees."
    assert jarvis.announced == []
    assert pc.plugin.runs(pc.plugin.find("day")["id"])[0]["report"] == "Day: done.", "the history still says how it went"


async def test_what_another_branch_would_have_saved_is_never_read_out(pc, tools, jarvis):  # noqa: F811
    pc.plugin.save("day", [
        {"do": "if", "test": "1 == 2", "then": [{"do": "ai", "prompt": "Plan", "save_as": "plan"}]},
        {"do": "say", "text": "Good morning. {plan}"}])
    pc.plugin.start("day")
    await settle(pc)
    assert jarvis.announced == ["Good morning."]


async def test_stop_ends_one_that_waits_for_a_yes(pc, tools, jarvis):  # noqa: F811
    pc.plugin.save("mail", [{"do": "tool", "tool": "google__gmail_send", "args": {"to": "ana"}}])
    pc.plugin.start("mail")
    await settle(pc)
    assert pc.plugin.start("mail").startswith("The mail protocol is still waiting for your yes or no.")
    await jarvis.manager.bus.publish("heard", "Stop the protocol.")
    await pc.plugin.running
    assert tools.sent == [] and pc.plugin.runs(pc.plugin.find("mail")["id"])[0]["status"] == "cancelled"


async def test_what_protocols_there_are_needs_no_claude(pc, jarvis):  # noqa: F811
    assert (await say(jarvis, "What protocols do I have?")).startswith("You have no protocols yet.")
    pc.plugin.save("work", [OUTLOOK])
    pc.plugin.save("focus time", [OUTLOOK])
    assert await say(jarvis, "List my protocols") == "You have 2 protocols: focus time and work."


def test_romanian_starts_them_too():
    assert translate("Pornește protocolul focus time")[0].lower() == "run the focus time protocol"
    assert translate("protocolul work, te rog")[0].lower() == "run the work protocol"
    assert translate("pornește Spotify")[0] == "open Spotify"


@pytest.mark.parametrize("trigger, words", [
    ({"source": "email", "match": {"from": "Ana", "subject": "rent", "important": True}}, "when an important email from Ana about “rent” comes"),
    ({"source": "calendar", "match": {"minutes_before": 15}}, "15 minutes before a meeting"),
    ({"source": "calendar", "match": {"title": "Gym"}}, "when “Gym” is coming up"),
    ({"source": "idle", "match": {"state": "away"}}, "when you leave the PC"),
    ({"source": "app", "match": {"name": "chrome", "state": "closed"}}, "when chrome closes"),
    ({"source": "job", "match": {"status": "failed"}}, "when a task ends as failed"),
    ({"source": "weather", "match": {"kind": "rain"}}, "when rain is coming")])
def test_what_starts_it_in_words(trigger, words):
    assert triggers.event_text(trigger) == words


def test_names_inside_lists_are_filled():
    from plugins.protocols.runner import fill_args
    assert fill_args({"rows": [["{a}", 1]], "more": {"x": "{a}!"}}, {"a": "yes"}) == {"rows": [["yes", 1]], "more": {"x": "yes!"}}
