"""The pages that stand in the place of the conversation (My things, Protocols, What I can do, Growth):
nothing of the conversation stays on them, and an error that is only news goes away."""
import time

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

ANSWERS = {"growth": {"enabled": False}, "things": {"message": "", "has_todos": False, "notes": [], "pins": [], "timers": [], "projects": [], "routines": []},
           "everything": [], "todo_list": {"tasks": [], "error": ""}}
OPEN = {"growth": "$('growth-button').click()", "things": "openThings()", "protocols": "openProtocols()", "everything": "openEverything()"}
NOT_HEARD = {"type": "error", "message": "Didn't catch that. Try again.", "outcome": "not_heard"}
# How many pixels of the hologram's canvas are lit, in the whole window or in one part of it
LIT = """([x, y, w, h]) => {
  const canvas = document.getElementById('holo-light'), k = canvas.width / innerWidth;
  const data = canvas.getContext('2d').getImageData(x * k, y * k, w * k, h * k).data;
  return data.filter((value, i) => i % 4 === 3 && value > 12).length; }"""
BOARD = {"title": "Trips", "sources": [], "cards": [{"kind": "text", "title": "Brașov", "text": "By train"}]}


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


@pytest.mark.parametrize("reduced", [False, True])
@pytest.mark.parametrize("name", OPEN)
def test_the_hologram_does_not_stay_on_a_page(browser, name, reduced):
    page, errors = open_page(browser, classic=True, answers=ANSWERS, reduced=reduced)
    window = [0, 0, 1280, 820]
    page.wait_for_function(f"({LIT})({window}) > 0")
    page.evaluate(OPEN[name])
    page.wait_for_function(f"({LIT})({window}) === 0", timeout=3000)
    page.evaluate("goHome()")
    page.wait_for_function(f"({LIT})({window}) > 0", timeout=3000)
    assert not errors
    page.context.close()


def test_a_report_has_the_hologram_in_its_corner(browser):
    page, errors = open_page(browser, reduced=True)
    page.evaluate("setStage(true)")
    middle = [320, 200, 640, 300]
    page.wait_for_function(f"({LIT})({middle}) > 0")
    page.evaluate("board => showBoard(board)", BOARD)
    page.wait_for_function(f"({LIT})({middle}) === 0", timeout=3000)
    assert page.evaluate(LIT, [1100, 660, 180, 160]) > 0
    assert not errors
    page.context.close()


@pytest.mark.parametrize("name", OPEN)
def test_the_make_buttons_close_with_the_conversation(browser, name):
    page, errors = open_page(browser, answers=ANSWERS)
    page.click("#make-button")
    assert page.locator("#makes").is_visible()
    page.evaluate(OPEN[name])
    assert page.locator("#makes").is_hidden()
    assert page.get_attribute("#make-button", "aria-expanded") == "false"
    assert not errors
    page.context.close()


def test_not_heard_goes_away_by_itself_and_a_real_error_stays(browser):
    page, errors = open_page(browser, clock=True)
    send(page, NOT_HEARD)
    page.clock.run_for(3000)
    assert page.locator("#banner").is_visible()
    page.clock.run_for(6000)
    assert page.locator("#banner").is_hidden() and page.evaluate("outcome") is None
    send(page, NOT_HEARD)
    page.clock.run_for(5000)
    send(page, {"type": "error", "message": "I'm offline.", "reason": "offline"})
    page.clock.run_for(20000)
    assert page.inner_text("#banner") == "I'm offline."
    send(page, NOT_HEARD | {"message": "That isn't a real microphone.", "reason": "wrong_microphone"})
    page.clock.run_for(20000)
    assert page.locator("#banner").is_visible()
    assert not errors
    page.context.close()


@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1440, 900), (1024, 768)])
@pytest.mark.parametrize(("name", "title"), [("growth", "#growth h2"), ("things", "#things h2"), ("protocols", "#protocols h2"), ("everything", "#everything h2")])
def test_a_timer_and_an_error_stand_above_the_title(browser, name, title, width, height):
    page, errors = open_page(browser, width=width, height=height, answers=ANSWERS, reduced=True)
    page.evaluate(OPEN[name])
    page.evaluate("""() => {
      timers = [{id: 1, label: "Pasta", kind: "timer", due: Date.now() / 1000 + 529}];
      renderTimers();
    }""")
    send(page, {"type": "error", "message": "I'm offline.", "reason": "offline"})
    timer, error, heading = (page.locator(one).first.bounding_box() for one in (".glance-chip", "#banner", title))
    assert timer["y"] > 0 and timer["y"] + timer["height"] <= error["y"]
    assert error["y"] + error["height"] <= heading["y"]
    assert not errors
    page.context.close()


@pytest.mark.parametrize("full_screen", [False, True])
@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1440, 900), (1024, 768)])
def test_the_whole_yes_button_is_in_sight(browser, width, height, full_screen):
    page, errors = open_page(browser, width=width, height=height)
    if full_screen:
        page.evaluate("setStage(true)")
    email = "To: dana@example.org\nSubject: Budget\n\n" + "The numbers are attached.\n" * 30
    approval = {"id": "a1", "summary": "Send the email to Dana?", "preview": email, "source": "voice", "job_id": None,
                "tool": "google__gmail_send", "target": "dana@example.org", "expires": time.time() + 60}
    send(page, {"type": "user", "text": "Email Dana that the numbers are attached"},
         {"type": "approvals", "approvals": [approval]},
         {"type": "confirm", "prompt": "Send the email to Dana? Say yes or no.", "preview": email},
         {"type": "status", "value": "idle"})
    page.wait_for_timeout(1200)
    under = page.evaluate("""() => {
      const yes = document.querySelector("#confirm-yes").getBoundingClientRect();
      return document.querySelector("#chat").getBoundingClientRect().bottom - yes.bottom;
    }""")
    assert under >= 0
    assert errors == []
