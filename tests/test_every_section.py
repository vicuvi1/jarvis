"""One checklist for every section of the window: what it says while its data is late, when it doesn't
come, when there is none yet, and with data; that the keyboard is enough; and that nothing is cut off.
A new section gets a line in SECTIONS."""
import asyncio
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import CUT_OFF, answers
from tests.desktop_page import chromium, initial_state, open_page, send

SIZES = [(1920, 1080), (1440, 900), (1024, 768)]
INK = {"layout": {"scene": "ink"}}
PATIENCE_MS = 15000  # many browsers may run side by side; a page that is right needs none of it


@dataclass
class Section:
    way: list  # the buttons that lead there, one after the other
    where: str  # its box on the page
    asks: list  # the calls its data comes from ("prefs.modes" is prefs("modes"))
    shows: str  # words that stand there when it has data
    empty: str = ""  # words that stand there when there is nothing yet
    kept: str = ""  # its box, when it is already filled at the start: here it begins again


SETTINGS = "#focus-settings"
SECTIONS = {
    "tasks": Section(["#tasks-button"], "#desk", ["tasks_list"], "Find a quiet weekend trip", "No task here", "#desk-list"),
    "one task": Section(["#tasks-button", '[data-task="task-12"]'], "#desk", ["task_thread"], "Main points"),
    "library": Section(["#things-button"], "#things", ["things"], "Ask the landlord about the heating", "None yet."),
    "to-dos": Section(["#things-button"], "#todos-card", ["todo_list"], "Call the bank"),
    "history": Section(["#ink-history"], "#history", ["conversations"], "Weekend trip under 300 euro", "Your conversations show up here", "#runs"),
    "protocols": Section(["#things-button", "#protocols-button"], "#protocols", ["protocols"], "Play lo-fi", "One sentence runs all your steps"),
    "what I can do": Section(["#things-button", "#everything-button"], "#everything", ["everything"], "Set a timer for ten minutes", "Settings"),
    "talk log": Section(["#ink-history", "#talk-log-button"], "#talk-log", ["talk.page"], "Set a chimer for ten minutes", "Nothing"),
    "about you": Section([SETTINGS, "#about-button"], "#about", ["about_you"], "Prefers trains to flying", "Nothing yet. Say it"),
    "activity": Section([SETTINGS, "#activity-button"], "#activity", ["activity"], "weather__forecast", "No answers yet"),
    "spending": Section([SETTINGS, "#spending-button"], "#spending", ["spending"], "Background jobs", "Nothing in this period"),
    "your phone": Section([SETTINGS, "#your-phone-button"], "#your-phone", ["phone"], "Galaxy", "Tailscale on this PC"),
    "updates": Section([SETTINGS, '[data-tab="general"]', "#update-notes-open"], "#whats-new", ["updates"], "All 1 versions", "If something is wrong"),
    "what works": Section([SETTINGS, '[data-tab="connections"]'], "#settings", ["prefs.connections"], "Worked today at 14:05", "Not connected"),
    "plugins": Section([SETTINGS, '[data-tab="plugins"]'], "#settings", ["plugins"], "What Jarvis knows", "What Jarvis knows"),
    "models": Section([SETTINGS, '[data-tab="models"]'], "#settings", ["providers"], "vendor/text-model", "Add a provider"),
    "voice room": Section([SETTINGS, '[data-tab="room"]'], "#settings", ["prefs.room"], "ElevenLabs", "ElevenLabs"),
    "modes": Section([SETTINGS, '[data-tab="modes"]'], "#settings", ["prefs.modes"], "Study", "Study"),
    "backup": Section([SETTINGS, '[data-tab="data"]'], "#settings", ["prefs.care"], "Second PC", "Second PC"),
    "speed": Section([SETTINGS, '[data-tab="speed"]'], "#settings", ["performance"], "Speech recognition", "No new measurements yet"),
}

# The section's own calls wait for ever, fail, or answer as usual, whatever window.dataMode says now
SWITCH = """asks => { const usual = window.pywebview.api; window.dataMode = 'real';
  window.pywebview = { api: new Proxy({}, { get(_, name) { if (name === 'then') return undefined; return (...args) => {
    if (window.dataMode !== 'real' && (asks.includes(name) || asks.includes(`${name}.${args[0]}`)))
      return window.dataMode === 'late' ? new Promise(() => {}) : Promise.reject(new Error('broken on purpose'));
    return usual[name](...args); }; } }) }; }"""


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def first_day(folder) -> dict:
    """What Jarvis really answers on its first day: the real app with every plugin and an empty profile."""
    import keyring

    from core.db import connect
    from tests.conftest import MemoryKeyring
    from tests.test_desktop_app import FakeTray

    with pytest.MonkeyPatch.context() as patch:
        import ui.app

        keyring.set_keyring(MemoryKeyring())
        patch.setattr(ui.app, "connect", lambda: connect(folder / "jarvis.db"))
        patch.setattr(ui.app, "Tray", FakeTray)
        patch.setattr(ui.app, "RECORDINGS_DIR", folder / "recordings")
        patch.setattr("plugins.companion.connect.find_tailscale", lambda: None)
        patch.setattr("ui.things.made_files.made_folders", lambda plugin: [])
        app = ui.app.JarvisApp()
        app.manager.data_dir = folder / "plugins"
        api = ui.app.Api(app)
        given = {}

        async def ask():
            await app.manager.load_all()
            for section in SECTIONS.values():
                for call in section.asks:
                    name, *args = call.split(".")
                    if name == "spending":
                        args = [0]
                    if name == "talk":
                        args.append({})
                    if name not in ("task_thread", "phone", "updates"):
                        given[call] = getattr(api, name)(*args)
            given["phone"] = await app.plugin("companion").panel()
            given["updates"] = app.plugin("updates").state() | {"versions": [], "history": []}
            await app.manager.teardown_all()

        # Playwright already runs a loop in this thread
        with ThreadPoolExecutor(1) as thread:
            thread.submit(asyncio.run, ask()).result()
    return {"tasks_list": [], **json.loads(json.dumps(given, default=str))}


@pytest.fixture(scope="module")
def nothing_yet(tmp_path_factory):
    return first_day(tmp_path_factory.mktemp("first-day"))


def open_it(browser, section, width=1440, height=900, given=None, mode="real"):
    given = sample() if given is None else given
    page, errors = open_page(browser, width=width, height=height, reduced=True, answers=given, state=initial_state(settings=INK))
    page.set_default_timeout(PATIENCE_MS)
    page.evaluate(SWITCH, section.asks)
    if section.way == SECTIONS["one task"].way:
        page.click(section.way[0])
        page.wait_for_selector(section.way[1])
    page.evaluate("mode => { window.dataMode = mode; }", mode)
    if section.kept and mode != "real":
        page.evaluate("box => forgetSection(document.querySelector(box))", section.kept)
    for button in section.way if section.way != SECTIONS["one task"].way else section.way[1:]:
        page.click(button)
    return page, errors


usual_answers = cache(answers)


def sample():
    note = {"version": "0.7.6", "date": "2026-12-20", "items": ["Timers: a new sound."], "changes": [], "installed": 0, "state": "current"}
    given = usual_answers()
    # The sample's timer runs nine minutes from the moment the tests were loaded: a whole test run takes longer
    given["dashboard"] = given["dashboard"] | {"timers": [{"id": 1, "label": "Pasta", "kind": "timer", "due": time.time() + 540}]}
    return given | {"updates": {
        "version": "0.7.6", "build": "", "why_not": "", "checked": 0, "latest": "0.7.6", "newer": False, "has_installer": False, "size_mb": 0,
        "stage": "idle", "busy": False, "message": "", "reply": "", "done_mb": 0, "percent": 0, "speed_mb": 0, "left_secs": 0, "target": "",
        "in_the_way": "", "log": "", "back": "", "unseen": [], "versions": [note], "history": []}}


@pytest.mark.parametrize("name", SECTIONS)
def test_when_its_data_does_not_come_it_says_so_and_tries_again(browser, name):
    section = SECTIONS[name]
    page, errors = open_it(browser, section, mode="broken")
    again = page.locator(f"{section.where} .load-line:visible", has_text="didn't load").first
    again.wait_for(timeout=PATIENCE_MS)
    assert again.get_attribute("role") == "alert"
    page.evaluate("window.dataMode = 'real'")
    again.locator("button").click()
    page.locator(section.where).get_by_text(section.shows).locator("visible=true").first.wait_for(timeout=PATIENCE_MS)
    assert page.locator(f"{section.where} .load-line:visible").count() == 0
    assert errors == []
    page.context.close()


@pytest.mark.parametrize("name", SECTIONS)
def test_while_its_data_is_late_it_says_so(browser, name):
    section = SECTIONS[name]
    page, errors = open_it(browser, section, mode="late")
    page.locator(f"{section.where} .load-line:visible", has_text="One moment…").first.wait_for(timeout=PATIENCE_MS)
    assert page.evaluate("document.activeElement !== document.body")
    assert errors == []
    page.context.close()


@pytest.mark.parametrize("name", [name for name, section in SECTIONS.items() if section.empty])
def test_on_the_first_day_it_says_what_belongs_there(browser, nothing_yet, name):
    section = SECTIONS[name]
    page, errors = open_it(browser, section, given=nothing_yet)
    page.locator(section.where).get_by_text(section.empty).locator("visible=true").first.wait_for(timeout=PATIENCE_MS)
    words = page.locator(section.where).inner_text()
    assert not re.search(r"\b(undefined|null|NaN|n/a|Invalid Date)\b", words)
    assert page.locator(f"{section.where} .load-line:visible").count() == 0
    assert errors == []
    page.context.close()


NAMELESS = """box => [...document.querySelectorAll(`${box} :is(button, input, select, textarea, a[href], [role=button])`)].filter(node =>
  node.checkVisibility() && node.type !== 'hidden' && !(node.getAttribute('aria-label') || node.title || node.placeholder || node.innerText?.trim()
    || node.labels?.[0]?.innerText.trim() || document.getElementById(node.getAttribute('aria-labelledby'))?.textContent.trim())
  ).map(node => node.outerHTML.slice(0, 120))"""
# Clicked with the mouse only: nothing else inside or around it takes the keyboard
MOUSE_ONLY = """box => [...document.querySelectorAll(`${box} *`)].filter(node => node.checkVisibility() && getComputedStyle(node).cursor === 'pointer'
  && getComputedStyle(node.parentElement).cursor !== 'pointer' && !node.closest('button, a[href], select, input, label, summary, [tabindex], [role=separator]')
  && !node.querySelector('button, a[href], input, select')).map(node => node.outerHTML.slice(0, 120))"""


@pytest.mark.parametrize("name", SECTIONS)
def test_the_keyboard_is_enough(browser, name):
    """Every step there by keyboard, everything in it has a name and can be reached, and Escape leads out."""
    section = SECTIONS[name]
    page, errors = open_page(browser, width=1440, height=900, reduced=True, answers=sample(), state=initial_state(settings=INK))
    page.set_default_timeout(PATIENCE_MS)
    for button in section.way:
        page.wait_for_selector(button)
        page.focus(button)
        page.keyboard.press("Enter")
    page.locator(section.where).get_by_text(section.shows).locator("visible=true").first.wait_for(timeout=PATIENCE_MS)
    assert page.evaluate(NAMELESS, section.where) == []
    assert page.evaluate(MOUSE_ONLY, section.where) == []
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement !== document.body && document.activeElement.checkVisibility()")
    for _ in section.way:
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
    assert not page.locator(section.where).is_visible(), "Escape doesn't lead out"
    assert page.evaluate("document.activeElement !== document.body"), "the keyboard is lost"
    assert errors == []
    page.context.close()


@pytest.mark.parametrize("name", SECTIONS)
def test_it_fits_at_every_window_size(browser, name):
    section = SECTIONS[name]
    page, errors = open_it(browser, section, *SIZES[0])
    page.locator(section.where).get_by_text(section.shows).locator("visible=true").first.wait_for(timeout=PATIENCE_MS)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(250)
        assert page.evaluate(CUT_OFF) == [], (width, height)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, height)
    assert errors == []
    page.context.close()


def test_plugins_nobody_uses_are_folded_away_but_stay_on(browser):
    plugins = [one | {"used": 1.7e9 if one["name"] == "weather" else 0} for one in sample()["plugins"]]
    page, errors = open_it(browser, SECTIONS["plugins"], given=sample() | {"plugins": plugins})
    fold = page.locator("#plugins-unused")
    fold.wait_for(timeout=PATIENCE_MS)
    card = fold.locator("#plugin-habits")
    assert page.locator("#plugins > #plugin-weather").is_visible() and card.is_hidden()
    assert page.locator("#plugins > #plugin-telegram").is_visible(), "it works by itself, so nobody asks for it"
    fold.locator("> summary").click()
    assert card.locator("input[type=checkbox]").first.is_checked(), "folded away, not switched off"
    assert errors == []
    page.context.close()


def test_a_button_that_leads_to_nothing_says_so(browser):
    page, _ = open_page(browser, width=1440, height=900, reduced=True, answers=sample(), state=initial_state(settings=INK))
    page.evaluate(SWITCH, ["leave_conversation"])
    page.evaluate("window.dataMode = 'broken'")
    page.click("#ink-history")
    page.click("#home-button")
    page.locator("#action-note", has_text="That didn't work. Try again.").wait_for(timeout=PATIENCE_MS)
    page.context.close()


def test_an_older_turn_that_does_not_load_ends_the_search_for_it(browser):
    """It once asked again and again, for ever."""
    section = SECTIONS["talk log"]
    page, _ = open_it(browser, section)
    page.locator(section.where).get_by_text(section.shows).first.wait_for(timeout=PATIENCE_MS)
    page.evaluate("window.dataMode = 'broken'")
    assert page.evaluate("(async () => { talkMore = true; return await loadMoreTalk(); })()") is False
    page.locator("#talk-log").get_by_text("Older turns didn't load.").wait_for(timeout=PATIENCE_MS)
    page.context.close()


def test_a_running_timer_keeps_the_keyboard_on_its_cross(browser):
    """The chip was drawn again each second, so the keyboard fell off it and a slow click was lost."""
    page, errors = open_page(browser, width=1440, height=900, reduced=True, answers=sample(), state=initial_state(settings=INK))
    page.set_default_timeout(PATIENCE_MS)
    time_left = page.locator("#timers .glance-time").first
    before = time_left.inner_text()
    page.locator("#timers button").first.focus()
    page.wait_for_function("before => document.querySelector('#timers .glance-time').textContent !== before", arg=before)
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "Cancel Pasta"
    page.evaluate("window.sampleAnswers.cancel_timer = []")
    page.keyboard.press("Enter")
    page.wait_for_function("!document.querySelector('#timers .glance-chip') && !document.querySelector('#stage-timers .glance-chip')")
    assert errors == []
    page.context.close()


@pytest.mark.parametrize("size", SIZES, ids=lambda size: str(size[0]))
@pytest.mark.parametrize("layout", [{"scene": "ink"}, {"scene": "ink", "simple": True}], ids=["window", "simple"])
def test_an_error_on_the_start_page_leaves_the_top_line_free(browser, layout, size):
    page, errors = open_page(browser, width=size[0], height=size[1], reduced=True, answers=sample(), state=initial_state(settings={"layout": layout}))
    page.locator(".glance-chip").first.wait_for(timeout=PATIENCE_MS)
    for box, event in (("#banner", {"type": "error", "message": "I'm offline.", "reason": "offline"}),
                       ("#broken", {"type": "broken", "message": "Windows didn't give Jarvis the microphone. " * 3})):
        send(page, event)
        page.locator(box).wait_for(timeout=PATIENCE_MS)
        card, chip = page.locator(box).bounding_box(), page.locator(".glance-chip").first.bounding_box()
        assert card["y"] >= chip["y"] + chip["height"] + 4, box
        assert card["x"] + card["width"] <= size[0] - 12, box
    assert errors == []
    page.context.close()


def test_every_file_of_a_task_stays_in_sight(browser):
    given = sample()
    files = [{"id": f"f{n}", "name": name} for n, name in enumerate(["Lecture 9.docx", "Cards.xlsx", "A very long name for the summary of all lectures.docx", "Plan.md"])]
    given["task_thread"] = given["task_thread"] | {"files": files}
    page, errors = open_it(browser, SECTIONS["one task"], 1024, 768, given=given)
    tabs = page.locator("#desk-tabs .tab")
    tabs.nth(4).wait_for(timeout=PATIENCE_MS)
    assert all(box["x"] + box["width"] <= 1024 for box in (tabs.nth(n).bounding_box() for n in range(5)))
    assert tabs.nth(3).get_attribute("title") == files[2]["name"]
    assert errors == []
    page.context.close()
