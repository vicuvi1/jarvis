"""Smaller bugs found when the whole code was read (December 2026), each with what must happen now."""
import asyncio
from types import SimpleNamespace

import pytest

from brain.confirm import is_yes, needs_no_answer
from brain.intelligence import SPEND
from brain.navigation import Navigation
from brain.romanian import is_romanian
from brain.router import fix_sound_alikes
from core.plugin import Intent, IntentMatch
from core.plugin_manager import OFFLINE_REPLY, OUTWARD_UNKNOWN, PluginInfo, PluginManager
from tests.desktop_page import open_page, send
from tests.test_look import browser  # noqa: F401
from ui.mini import MiniApi


@pytest.mark.parametrize("text, dollars", [
    ("Research laptops, spend up to $2 on this", 2.0), ("spend up to $0.50 on this: research laptops", 0.5),
    ("Spend at most $50 on a gift for Ana, what could it be?", None), ("What can I buy if I spend up to $50?", None),
    ("Is it fine to spend up to $20 on this gift?", None)])
def test_only_money_for_this_job_is_a_budget(text, dollars):
    found = SPEND.search(text)
    assert (float(found["dollars"]) if found else None) == dollars


async def test_play_the_first_one_without_a_list_goes_to_claude():
    nothing = SimpleNamespace(tools=dict, app_settings={})
    assert await Navigation(nothing, None).handle("Play the first one") is None


@pytest.mark.parametrize("text, typed, quiet", [
    ("Explain vitamin A", False, False), ("Is it plan B or plan A?", False, False), ("Tell me about vitamin A.", False, False),
    ("Play a", False, True), ("Search for lofi beats and", False, True), ("What rhymes with the", True, False),
    ("thanks", True, True)])
def test_a_sentence_that_ends_in_a_name_or_was_typed_is_not_cut_off(text, typed, quiet):
    assert needs_no_answer(text, False, typed) == quiet


def test_yes_with_the_verb_counts_when_the_question_began_with_a_doubt():
    question = "I'm not sure I heard “Dana” right. Send the email to Dana?"
    assert is_yes("Yes, send it", question)
    assert not is_yes("Yes, delete it", question)


@pytest.mark.parametrize("text", ["Take care.", "Wi-Fi connected.", "10 minute timer set.", "Good grade!"])
def test_english_with_words_that_romanian_has_too(text):
    assert not is_romanian(text)


def test_romanian_is_still_romanian():
    assert is_romanian("Am pornit timerul de 10 minute.") and is_romanian("Sunt 4 grade afară.")


def test_a_stove_timer_keeps_its_name():
    assert fix_sound_alikes("Cancel the stove timer") == "Cancel the stove timer"
    assert fix_sound_alikes("Stove the music") == "stop the music"


@pytest.mark.parametrize("risk, reply", [("confirm", OUTWARD_UNKNOWN), ("safe", OFFLINE_REPLY)])
async def test_an_approved_action_that_broke_off_is_never_offered_again(monkeypatch, risk, reply):
    monkeypatch.setattr("core.plugin_manager.TOOL_TIMEOUT_SECS", 0.01)

    async def slow_then_gone(match):
        await asyncio.sleep(0.05)
        raise ConnectionResetError

    intent = Intent(patterns=["x"], handler=slow_then_gone, risk=risk, confirm_prompt="Do it?")
    manager = object.__new__(PluginManager)
    assert await manager.run_intent(PluginInfo("test"), intent, IntentMatch(text="x", groups={})) == reply


def test_the_small_window_answers_the_question_it_showed():
    answered = []
    MiniApi(None, lambda *answer: answered.append(answer), None, None).answer("a7", True)
    assert answered == [("a7", True)]


def test_after_not_heard_a_typed_question_starts_fresh(browser):  # noqa: F811
    page, errors = open_page(browser)
    send(page, {"type": "status", "value": "listening"},
         {"type": "error", "message": "I didn't catch that.", "outcome": "not_heard"},
         {"type": "status", "value": "idle"})
    assert page.evaluate("outcome.kind") == "not_heard"
    send(page, {"type": "user", "text": "What time is it?", "spoken": False})
    assert page.evaluate("outcome") is None and not errors


def test_not_meant_for_jarvis_is_told_under_the_sentence(browser):  # noqa: F811
    page, errors = open_page(browser)
    send(page, {"type": "user", "text": "Pass me the salt", "spoken": True}, {"type": "overheard"})
    assert "I stayed quiet" in page.locator(".message.overheard").inner_text()
    send(page, {"type": "stranger"})
    assert "didn't sound like you" in page.locator("#announcer").text_content() and not errors
