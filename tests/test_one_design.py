"""One clean design (reliability plan, phase 5): the main window's short menu, the pages behind it,
Settings that start with Basics, one microphone choice, and the big screen in the same look
(ui/web/places.js, ink.css). The older looks keep every button where it was."""
import time

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, initial_state, open_page, send

MENU = """[...document.querySelectorAll('.rail .nav')].filter(node => node.getClientRects().length && node.id !== 'more-button' && !node.closest('#channels'))
    .map(node => node.querySelector('span')?.textContent.trim() || node.textContent.trim())"""
BEHIND = "[...document.querySelectorAll('#more-menu .place')].filter(node => node.getClientRects().length).map(node => node.innerText.trim().split('\\n')[0])"
MOVED = ["#focus-settings", ".more-chats", "#talk-log-button", "#protocols-button", "#everything-button", "#about-button",
         "#activity-button", "#spending-button", "#your-phone-button", "#growth-button"]
PLACE = "name => { const node = document.querySelector(name); return [node.parentElement.id || node.parentElement.className, [...node.parentElement.children].indexOf(node)]; }"
CHATS = [{"id": 1, "started": time.time() - 60, "last": time.time() - 30, "title": "Weekend trip", "messages": 4},
         {"id": 2, "started": time.time() - 90000, "last": time.time() - 90000, "title": "Page replacement", "messages": 2}]


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def open_ink(browser, settings=None, layout=None, **options):
    state = initial_state(settings=(settings or {}) | {"layout": {"scene": "ink"} | (layout or {})}, **options.pop("state", {}))
    page, errors = open_page(browser, reduced=True, state=state, **{"width": 1440, "height": 900} | options)
    page.set_default_timeout(5000)
    return page, errors


@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1440, 900), (1024, 768)])
def test_the_menu_has_six_places_and_a_short_list_for_the_rest(browser, width, height):
    page, errors = open_ink(browser, width=width, height=height)
    assert page.evaluate(MENU) == ["Home", "Tasks", "Library", "History", "Growth", "Settings"]
    page.click("#more-button")
    assert page.evaluate(BEHIND) == ["Let's talk", "Local question", "Private chat", "Simple chat window", "Big screen",
                                     "Mute the microphone", "Big clock", "Mini Jarvis"]
    box = page.locator("#more-menu").bounding_box()
    assert box["x"] >= 0 and box["y"] + box["height"] <= height
    assert page.evaluate("node => node.scrollHeight <= node.clientHeight", page.query_selector("#more-menu")), "nothing is cut off"
    page.keyboard.press("Escape")
    assert page.locator("#more-menu").is_hidden() and not errors
    page.context.close()


def test_every_place_opens_its_page_and_the_menu_shows_where_you_are(browser):
    page, errors = open_ink(browser, answers={"todo_list": {"tasks": [], "error": ""}})
    standing = "document.querySelector('.rail .on-pill')?.id"
    for button, shown in [("#ink-history", "#history"), ("#things-button", "#things"), ("#home-button", "#hero")]:
        page.click(button)
        assert page.locator(shown).is_visible() and page.evaluate(standing) == button[1:]
    page.click("#things-button")
    page.click("#library-more #protocols-button")
    assert page.locator("#protocols").is_visible() and page.locator("#things").is_hidden()
    assert page.evaluate(standing) == "things-button"
    page.click("#ink-history")
    page.click("#history-more #talk-log-button")
    assert page.locator("#talk-log").is_visible()
    page.keyboard.press("Escape")
    page.click("#focus-settings")
    page.click("#settings-places #your-phone-button")
    assert page.locator("#your-phone").is_visible() and page.locator("#settings").is_hidden()
    assert not errors
    page.context.close()


def test_another_look_gets_every_button_back_where_it_was(browser):
    page, errors = open_page(browser, reduced=True, width=1440, height=900)
    before = {name: page.evaluate(PLACE, name) for name in MOVED}
    ids = "[...document.querySelectorAll('[id]')].map(node => node.id).sort().join()"
    every = page.evaluate(ids)
    page.evaluate("chooseLook('ink')")
    assert all(page.evaluate(PLACE, name) != before[name] for name in MOVED)
    page.click("#ink-history")
    for look in ("simple", "ink", "simple", "focus", "ink", "full", "focus"):
        page.evaluate("look => chooseLook(look)", look)
        if look == "simple":
            assert page.locator("#find").is_visible() and page.locator("#history").is_hidden()
    assert {name: page.evaluate(PLACE, name) for name in MOVED} == before
    assert page.evaluate(ids) == every, "never a second copy of a button"
    assert not errors
    page.context.close()


def test_every_look_can_be_chosen_from_every_other_one(browser):
    """From Orbit or Dawn to Ink stopped halfway: they keep the projects in a menu of their own, and Ink
    looked for them where they usually are. The menu then stayed broken until the next start."""
    page, errors = open_page(browser, reduced=True, width=1440, height=900)
    looks = ["focus", "orbit", "dawn", "ink", "full", "simple", "conversation"]
    where = """() => [...document.querySelectorAll('[id]')].map(node => node.id + ' in ' + (node.parentElement.id || node.parentElement.localName)).sort().join('\\n')"""
    first = {}
    for look in looks:
        page.evaluate("look => chooseLook(look)", look)
        first[look] = page.evaluate(where)
        page.evaluate("chooseLook('focus')")
    for before in looks:
        for after in looks:
            page.evaluate("look => chooseLook(look)", before)
            page.evaluate("look => chooseLook(look)", after)
            assert page.evaluate("lookNow()") == after
            assert page.evaluate(where) == first[after], f"{before} -> {after}: every piece stands where this look has it"
    assert not errors
    page.context.close()


def test_history_finds_a_chat_and_opens_it(browser):
    page, errors = open_ink(browser, answers={"conversations": CHATS, "questions": [{"key": "q", "kind": "misheard", "heard": "chimer", "meant": "timer"}],
                                              "open_conversation": [{"ts": time.time(), "role": "user", "text": "Weekend trip", "channel": ""}]})
    page.keyboard.press("Control+f")
    assert page.locator("#history").is_visible() and page.is_visible("#find:focus")
    assert page.locator("#history .run").count() == 2
    page.evaluate("$('bar-questions').textContent = '1 question'; countMore()")
    assert page.inner_text("#history-news") == "1" and page.inner_text("#more-news") == ""
    page.locator("#history .run", has_text="Page replacement").click()
    page.wait_for_function("window.calls.some(call => call[0] === 'open_conversation' && call[1] === 2)")
    page.wait_for_selector("#chat .message")
    assert not errors
    page.context.close()


def test_the_big_screen_is_the_same_window_made_big(browser):
    page, errors = open_ink(browser)
    ground = "getComputedStyle(document.body).backgroundColor"
    window = page.evaluate(ground)
    for look in ("ink", "simple"):
        page.evaluate("look => chooseLook(look)", look)
        page.keyboard.press("F11")
        assert page.evaluate(ground) == window
        assert page.locator("#holo-light").is_hidden() and page.locator(".room").is_hidden()
        assert page.evaluate("getComputedStyle($('stage-orb'), '::before').width") > "100px"
        page.keyboard.press("F11")
        assert page.locator("#stage").is_hidden()
        assert page.evaluate(ground) == window, "the simple chat has the same colours"
        assert page.locator(".room").is_hidden() and page.locator("#holo-light").is_hidden()
    assert not page.evaluate("document.body.classList.contains('focus')"), "back in the simple chat"
    assert not errors
    page.context.close()


def test_the_light_theme_is_light_everywhere_but_for_the_morning_alarm(browser):
    """Before: the light window had another look's violet, and the big screen's states were too pale to read."""
    page, errors = open_ink(browser, layout={"theme": "light", "accent": "sky"})
    colour = "name => getComputedStyle(document.body).getPropertyValue(name).trim()"
    window = {name: page.evaluate(colour, name) for name in ("--bg", "--accent", "--warning", "--success")}
    assert window["--bg"] == "#fafafa" and window["--accent"] == "#141416"
    page.keyboard.press("F11")
    assert {name: page.evaluate(colour, name) for name in window} == window
    page.evaluate("document.body.classList.add('waking')")
    assert page.evaluate(colour, "--bg") == "#111112"
    assert not errors
    page.context.close()


def test_a_failure_is_said_once_with_the_button_under_it(browser):
    page, errors = open_ink(browser)
    why = "Google Calendar took too long to answer."
    step = {"id": "c1", "title": "Calendar", "detail": why, "status": "error", "reason": "timeout", "secs": 2.0}
    send(page, {"type": "status", "value": "listening"}, {"type": "user", "text": "What's on tomorrow?", "spoken": True},
         {"type": "work", "work": {"id": 5, "kind": "now", "goal": "What's on tomorrow?", "status": "failed", "steps": [step],
                                   "result": "", "started": time.time(), "secs": 2.0, "counts": {}, "plan": []}},
         {"type": "assistant", "text": why}, {"type": "assistant_end"}, {"type": "status", "value": "idle"})
    page.wait_for_timeout(200)
    said = page.inner_text("#chat")
    assert said.count(why) == 1 and said.count("Failed") == 1 and "Action failed" not in said
    answer, button = page.locator("#chat .message.jarvis").bounding_box(), page.get_by_role("button", name="Ask again").bounding_box()
    assert button["y"] >= answer["y"] + answer["height"]
    page.click("#chat .step.error summary")
    assert page.inner_text("#chat").count(why) == 2, "a click still shows what happened"
    assert not errors
    page.context.close()


def test_the_timer_stands_in_the_top_line_and_the_wave_in_your_bubble(browser):
    pasta = {"id": 1, "kind": "timer", "label": "Pasta", "due": time.time() + 500}
    start = {"timers": [pasta], "weather": None, "google": None, "todos": [], "name": "", "noticed": 0, "routines": [], "task": None,
             "briefing": None, "pins": [], "today": {"questions": 0, "spent": None, "limit": 3}, "setup": []}
    page, errors = open_ink(browser, width=1024, height=768, answers={"dashboard": start})
    send(page, {"type": "user", "text": "Set a timer", "spoken": True}, {"type": "assistant", "text": "Done."}, {"type": "assistant_end"})
    chip, line = page.locator("#timers .glance-chip").bounding_box(), page.locator("#headline").bounding_box()
    assert chip["y"] >= line["y"] and chip["y"] + chip["height"] <= line["y"] + line["height"]
    wave, bubble = page.locator(".message.user .say-wave").bounding_box(), page.locator(".message.user .bubble").bounding_box()
    assert bubble["x"] <= wave["x"] and wave["x"] + wave["width"] <= bubble["x"] + 38
    assert abs((wave["y"] + wave["height"] / 2) - (bubble["y"] + bubble["height"] / 2)) < 6
    send(page, {"type": "audio_profile", "speakers": True, "bluetooth_hfp": False, "pair": "Webcam / Speakers", "reason": "default"})
    assert page.locator("#mic-health-pill").is_hidden(), "a microphone that is fine says nothing"
    send(page, {"type": "audio_profile", "speakers": False, "bluetooth_hfp": True, "pair": "Buds / Buds", "reason": "favourite"})
    assert page.locator("#mic-health-pill").is_visible()
    assert not errors
    page.context.close()


BASICS = ["listen-mode", "input-device", "mic-check", "language", "basic-voice", "confirm-simple", "theme", "window-look", "start-with-windows"]


def test_settings_start_with_the_basics(browser):
    page, errors = open_ink(browser)
    page.click("#focus-settings")
    shown = "[...document.querySelectorAll('.card[data-tab]')].filter(card => card.getClientRects().length).map(card => card.dataset.tab)"
    assert set(page.evaluate(shown)) == {"basics"}
    for name in BASICS:
        node = page.locator(f"#{name}")
        node.scroll_into_view_if_needed()
        assert node.evaluate("node => node.closest('.card').dataset.tab") == "basics"
    assert "Brian" in page.inner_text("#basic-voice-now")
    page.click("#basic-voice")
    page.wait_for_selector(".voice-item")
    assert set(page.evaluate(shown)) == {"room"} and page.locator("#edge-voice").is_visible()
    assert not errors
    page.context.close()


def test_there_is_one_microphone_choice_and_it_remembers_the_name(browser):
    here = [{"index": 1, "name": "Webcam microphone"}, {"index": 4, "name": "Headset (Buds)"}]
    page, errors = open_ink(browser, settings={"favourite_mic": "Headset (Buds)", "input_device": None}, state={"devices": here[:1]})
    assert page.locator("#bar-mic option:checked").text_content() == "Headset (Buds) (not connected)"
    page.evaluate("devices => { sampleAnswers['prefs.microphones'] = devices; sampleAnswers.save_settings = state.settings; return openSettings(); }", here)
    names = page.locator("#input-device option").all_text_contents()
    assert names == ["Windows' default", "Webcam microphone", "Headset (Buds)"], "the earbuds came back meanwhile"
    assert page.input_value("#input-device") == "4"
    page.select_option("#input-device", "1")
    page.wait_for_function("window.calls.some(call => call[0] === 'save_settings')")
    assert page.evaluate("window.calls.findLast(call => call[0] === 'save_settings')[1].input_device") == 1
    page.evaluate("showSettingsTab('voice')")
    assert "Favourite microphone" not in page.inner_text("#settings")
    assert not errors
    page.context.close()
