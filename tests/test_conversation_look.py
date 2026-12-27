"""Desktop 05: the Conversation look, a third value of the look switch. It is the simple chat
window made calmer (ui/web/conversation.css), so every button is the page's own, moved, never
a copy. Geometry counts here say how much is on screen, not how usable it is."""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

CONTROLS = """() => [...document.querySelectorAll('button, input, select, textarea, a')].filter(node => {
  const box = node.getBoundingClientRect(), style = getComputedStyle(node);
  return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && !node.closest('[hidden]')
    && box.right > 0 && box.bottom > 0 && box.left < innerWidth && box.top < innerHeight; }).map(node => node.id || node.className)"""
SIZES = [(800, 720), (1024, 768), (1280, 820), (1440, 900)]
MICS = ["#talk", "#ask-main", "#stage-talk", "#voice-mode", "#stage-button"]


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def look(page, name):
    page.evaluate(f"chooseLook('{name}')")
    page.wait_for_timeout(50)


def box(page, selector):
    return page.locator(selector).bounding_box()


@pytest.mark.parametrize("width, height", SIZES)
def test_a_first_look_has_one_way_to_talk_a_place_to_type_and_no_task_column(browser, width, height):
    """D01."""
    page, errors = open_page(browser, width=width, height=height, reduced=True)
    look(page, "simple")
    simple = len(page.evaluate(CONTROLS))
    look(page, "conversation")
    assert [name for name in MICS if page.locator(name).is_visible()] == ["#ask-main"]
    assert page.locator("#ask-input").is_visible() and page.locator("#mute-button").is_visible()
    assert page.locator("#desk").is_hidden() and page.locator("#holo-light").is_hidden()
    assert len(page.evaluate(CONTROLS)) < simple
    typing = box(page, "#ask-input")
    assert typing["y"] + typing["height"] <= height and typing["width"] <= 760
    for target in ("#ask-main", "#mute-button", "#pick-file", "#brief-button"):
        size = box(page, target)
        assert size["width"] >= 44 and size["height"] >= 44, target
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors
    page.context.close()


def test_the_start_shows_one_idea_until_today_is_opened(browser):
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    page.evaluate("""$('ideas').replaceChildren(...['Play some music', 'What is on today?', 'Set a timer'].map(text => {
      const idea = document.createElement('button'); idea.className = 'idea'; idea.textContent = text; return idea; }))""")
    look(page, "conversation")
    assert page.locator("#ideas .idea:visible").count() == 1
    assert page.get_attribute("#brief-button", "aria-expanded") == "false"
    page.click("#brief-button")
    assert page.locator("#ideas .idea:visible").count() == 3
    assert page.get_attribute("#brief-button", "aria-expanded") == "true"
    look(page, "full")
    assert page.locator("#brief-button").is_hidden() and page.locator("#ideas .idea:visible").count() == 3
    assert not errors
    page.context.close()


def test_one_keyboard_way_to_tasks_and_growth_and_back_keeps_the_draft(browser):
    """D02 (the files of a draft are the page's own state and are not touched by a look)."""
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    look(page, "conversation")
    page.fill("#ask-input", "half a thought\nand a second line")
    page.focus("#desk-button")
    page.keyboard.press("Enter")
    assert page.locator("#desk").is_visible()
    page.keyboard.press("Enter")
    assert page.locator("#desk").is_hidden()
    page.focus("#growth-button")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    page.keyboard.press("Escape")
    page.evaluate("showHome(false)")
    assert page.input_value("#ask-input") == "half a thought\nand a second line"
    assert page.evaluate("document.body.classList.contains('calm')")
    assert not errors
    page.context.close()


def test_a_five_line_draft_leaves_the_last_line_stop_and_a_yes_card_in_reach(browser):
    """D03."""
    page, errors = open_page(browser, width=800, height=720, reduced=True)
    look(page, "conversation")
    send(page, {"type": "user", "text": "Email Ana", "spoken": False},
         {"type": "assistant", "text": "Here is the draft."}, {"type": "assistant_end"},
         {"type": "confirm", "prompt": "Send the email to Ana?"})
    page.fill("#ask-input", "one\ntwo\nthree\nfour\nfive")
    page.wait_for_timeout(100)
    for target in ("#ask-input", "#ask-main", "#mute-button"):
        place = box(page, target)
        assert place and place["y"] >= 0 and place["y"] + place["height"] <= 720, target
    assert page.locator("#confirm, .confirm, #approvals").first.count()
    assert not errors
    page.context.close()


def test_ten_changes_of_look_send_a_typed_question_once(browser):
    """D04: the buttons are moved, never made again, so each still has its one listener."""
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    for _ in range(5):
        look(page, "conversation")
        look(page, "full")
    look(page, "conversation")
    page.fill("#ask-input", "What time is it?")
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    sent = [call for call in page.evaluate("window.calls") if call[0] == "send_text"]
    assert len(sent) == 1 and sent[0][1] == "What time is it?"
    page.click("#mute-button")
    assert len([call for call in page.evaluate("window.calls") if call[0] == "toggle_mute"]) == 1
    assert len(page.query_selector_all("#ask-main")) == 1 and len(page.query_selector_all("#mute-button")) == 1
    assert not errors
    page.context.close()


def test_in_a_narrow_window_the_places_are_a_menu_that_escape_closes(browser):
    page, errors = open_page(browser, width=800, height=720, reduced=True)
    look(page, "conversation")
    assert page.locator(".rail").is_hidden() and page.locator("#places-button").is_visible()
    page.focus("#places-button")
    page.keyboard.press("Enter")
    assert page.locator(".rail").is_visible() and page.locator("#settings-button").is_visible()
    assert page.get_attribute("#places-button", "aria-expanded") == "true"
    page.keyboard.press("Escape")
    assert page.locator(".rail").is_hidden()
    assert page.evaluate("document.activeElement.id") == "places-button"
    look(page, "full")
    assert page.locator("#places-button").is_hidden()
    assert not errors
    page.context.close()


def test_the_choice_is_kept_and_an_older_jarvis_reads_it_as_the_simple_window(browser):
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    look(page, "conversation")
    saves = [call[1] for call in page.evaluate("window.calls") if call[0] == "save_layout"]
    assert saves[-1] == {"simple": True, "calm": True}
    assert page.input_value("#window-look") == "conversation"
    page.evaluate("layout = {simple: true}; document.dispatchEvent(new Event('layout-ready'))")
    assert page.input_value("#window-look") == "simple"
    assert not page.evaluate("document.body.classList.contains('calm')")
    look(page, "full")
    saves = [call[1] for call in page.evaluate("window.calls") if call[0] == "save_layout"]
    assert saves[-1] == {"simple": None, "classic": True}
    assert not errors
    page.context.close()


def test_every_place_of_the_full_window_is_still_reachable(browser):
    """No feature leaves with the hologram: each destination has a visible button or is in the
    list of places (opened with Menu in a narrow window)."""
    places = ["#things-button", "#protocols-button", "#your-phone-button", "#growth-button", "#activity-button",
              "#everything-button", "#about-button", "#talk-log-button", "#spending-button", "#settings-button",
              "#talk-freely", "#find", "#desk-button", "#alerts-button", "#full-button", "#privacy-button"]
    page, errors = open_page(browser, width=1280, height=820, reduced=True)
    look(page, "conversation")
    missing = [name for name in places if not page.locator(name).count()]
    hidden = [name for name in places if page.locator(name).count() and not page.locator(name).is_visible()]
    assert missing == [] and hidden == []
    assert not errors
    page.context.close()
