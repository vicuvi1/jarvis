"""Answers, tasks and approvals 09: the yes card says what the yes will do instead of repeating
the headline, an email that speaks of an attachment says that no file goes with it, and a
decision is taken once, by the card it was shown on."""
import time

import pytest

from plugins.google.plugin import email_preview

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send
from tests.test_desktop_states import APPROVAL, PROMPT, calls, voice_turn

EMAIL = {"to": "ana@example.org", "subject": "Budget", "body": "Hi Ana, the budget is attached. Bye."}


def test_an_email_that_speaks_of_an_attachment_says_no_file_goes_with_it():
    preview = email_preview(EMAIL)
    assert preview.startswith("To: ana@example.org\nSubject: Budget\n\nHi Ana")
    assert preview.endswith("No files attached: this email mentions an attachment, but Jarvis sends text only.")
    assert "No files attached" in email_preview(EMAIL | {"subject": "Atașament", "body": "Vezi fișierul."})
    assert "No files attached" in email_preview(EMAIL | {"body": "See the enclosed plan."})
    plain = email_preview(EMAIL | {"body": "Hi Ana, shall we meet at five? I am attached to that plan."})
    assert "No files attached" in plain  # the word alone is enough to warn: a warning costs nothing
    assert "No files attached" not in email_preview(EMAIL | {"body": "Hi Ana, shall we meet at five?"})


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


@pytest.fixture
def page(browser):
    opened, errors = open_page(browser)
    yield opened
    opened.context.close()
    assert errors == []


def ask(page, approval=APPROVAL, prompt=PROMPT):
    voice_turn(page, "Email Dana")
    send(page, {"type": "approvals", "approvals": [approval | {"expires": time.time() + 60}]},
         {"type": "confirm", "prompt": prompt, "preview": approval["preview"]},
         {"type": "status", "value": "idle"})


def test_the_card_says_what_the_yes_does_and_not_the_headline_again(page):
    """Before: the headline and the card both said "Waiting for your approval" and the button
    said "Yes, do it" for every action."""
    ask(page)
    assert page.inner_text("#headline") == "Waiting for your approval"
    assert page.inner_text("#confirm-label") == "Send this email"
    assert page.inner_text("#confirm-yes") == "Send email"
    assert page.inner_text("#confirm-no") == "Not now" and page.get_attribute("#confirm-no", "title") == "Nothing is done"
    assert "dana@example.org" in page.inner_text("#confirm-target")


def test_an_action_without_a_name_of_its_own_keeps_the_plain_yes(page):
    other = APPROVAL | {"tool": "notes__delete", "summary": "Delete the note about milk?", "target": "milk", "preview": ""}
    ask(page, other, other["summary"] + " Say yes or no.")
    assert page.inner_text("#confirm-label") == "Before I do this"
    assert page.inner_text("#confirm-yes") == "Yes, do it"


def test_enter_in_the_typing_field_never_answers_a_waiting_question(page):
    ask(page)
    page.focus("#ask-input")
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    assert calls(page, "answer_approval") == [] and calls(page, "answer_button") == []
    assert page.locator("#confirm").is_visible()


def test_two_quick_clicks_on_yes_answer_once(page):
    """T04, the window's half (the inbox ends each approval once: tests/test_approvals.py).
    Before: the second click went on to the newest approval still waiting."""
    ask(page)
    page.evaluate("document.getElementById('confirm-yes').click(); document.getElementById('confirm-yes').click()")
    assert calls(page, "answer_approval") == [["answer_approval", "a1", True]]
    assert page.locator("#confirm").is_hidden()


def test_two_wait_one_expires_and_each_keeps_its_own_target(page):
    """T02."""
    second = APPROVAL | {"id": "a2", "summary": "Add lunch with Ana on Friday?", "tool": "google__calendar_add",
                         "target": "Friday 12:00", "preview": "Lunch with Ana"}
    voice_turn(page, "Email Dana and add lunch")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"expires": time.time() + 0.4},
                                                   second | {"expires": time.time() + 60}]},
         {"type": "confirm", "prompt": second["summary"] + " Say yes or no.", "preview": second["preview"]},
         {"type": "status", "value": "idle"})
    assert page.inner_text("#confirm-label") == "Add this to your calendar"
    assert "Friday 12:00" in page.inner_text("#confirm-target")
    page.wait_for_timeout(700)
    assert page.locator("#confirm-yes").is_enabled()
    page.click("#confirm-yes")
    assert calls(page, "answer_approval") == [["answer_approval", "a2", True]]
