"""Making a protocol from the user's sentence (roadmap phase 4, slice 7). Scripted Claude."""
import json

from plugins.protocols import drafts
from plugins.protocols.hands import CantDo
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_protocol_templates import pretend  # noqa: F401
from tests.test_protocols import pc  # noqa: F401

ASKED = "Make a protocol: every weekday at 8, tell me the weather and open Outlook."
GOOD = {"name": "Weekday start", "on_error": "skip_and_report",
        "triggers": [{"kind": "schedule", "at": "08:00", "days": "weekdays"}],
        "steps": [{"do": "tool", "tool": "weather__forecast", "args": {}, "save_as": "weather"},
                  {"do": "say", "text": "{weather}"}, {"do": "open_app", "name": "Outlook"}]}


def answer(draft) -> str:
    return "Here it is:\n" + json.dumps(draft)


async def test_a_sentence_becomes_a_draft_and_is_saved_only_with_a_yes(pc, pretend, jarvis):  # noqa: F811
    pretend.answers = [answer(GOOD)]
    made = await pc.plugin.draft_tool({"request": ASKED})
    assert not made.is_error
    assert made.content == ("Draft 'weekday start': 1. Check the weather; 2. Say “{weather}”; "
                            "3. Open Outlook. Runs by itself 08:00 on weekdays. Not saved yet.")
    assert "weather__forecast" in pretend.prompts[0] and ASKED in pretend.prompts[0]
    assert pc.plugin.find("weekday start") is None
    assert jarvis.manager.tools()["protocols__save_draft"][1].risk == "confirm"
    assert jarvis.manager.tools()["protocols__draft"][1].risk == "safe"
    assert pc.plugin.draft_preview({}).startswith("weekday start (runs 08:00 on weekdays)\n1. ")
    saved = await pc.plugin.save_draft_tool({})
    assert saved.content == "Saved weekday start. To change it, just say what should be different."
    protocol = pc.plugin.find("weekday start")
    assert protocol["triggers"][1] == {"kind": "schedule", "at": "08:00", "days": [0, 1, 2, 3, 4],
                                       "catch_up": "run_late:180"}
    assert pc.plugin.versions(protocol["id"])[0]["note"] == "made from your words"
    assert (await pc.plugin.save_draft_tool({})).is_error


async def test_a_wrong_draft_gets_one_chance_to_be_fixed(pc, pretend):  # noqa: F811
    wrong = GOOD | {"steps": [{"do": "tool", "tool": "system__format_disk", "args": {}}]}
    pretend.answers = [answer(wrong), answer(GOOD)]
    made = await pc.plugin.draft_tool({"request": ASKED})
    assert not made.is_error
    assert len(pretend.prompts) == 2


async def test_two_wrong_drafts_save_nothing(pc, pretend):  # noqa: F811
    clicks = GOOD | {"steps": [{"do": "keys", "keys": "ctrl+s"}]}
    pretend.answers = ["I can't do that.", answer(clicks)]
    made = await pc.plugin.draft_tool({"request": ASKED})
    assert made.is_error
    assert made.content == ("I couldn't make a protocol that works: Clicks, typing, keys and "
                            "n8n can't be in a draft: the user adds them on the Protocols page.")
    assert pc.plugin.draft is None
    assert (await pc.plugin.save_draft_tool({})).is_error
    assert pc.plugin.all() == []


def test_what_a_draft_may_not_be():
    tools = {"weather__forecast"}
    for bad in ({"name": "", "steps": GOOD["steps"]},
                GOOD | {"steps": []},
                GOOD | {"steps": [{"do": "if", "test": "__import__('os')", "then": GOOD["steps"]}]},
                GOOD | {"steps": [{"do": "if", "test": "missing == 1", "then": GOOD["steps"]}]},
                GOOD | {"triggers": [{"kind": "schedule", "at": "25:00"}]},
                GOOD | {"steps": [{"do": "tool", "tool": "protocols__delete", "args": {}}]},
                GOOD | {"steps": [{"do": "open_site", "url": "http://example.com"}]}):
        try:
            drafts.check(bad, tools)
        except CantDo:
            continue
        raise AssertionError(f"accepted: {bad}")
    assert drafts.check(GOOD, tools)["name"] == "weekday start"
    try:
        drafts.parse("no json here")
    except CantDo:
        pass
    else:
        raise AssertionError("parsed nothing")
