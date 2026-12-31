"""Ink and the simple chat stay readable and whole: colours, a full menu, a narrow window, timers and a voice that stopped."""
import re
from pathlib import Path

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, initial_state, open_page, send
from tests.test_phone_page import contrast

WEB = Path(__file__).parent.parent / "ui" / "web"
INK = {"layout": {"scene": "ink"}}
SIMPLE = {"layout": {"scene": "ink", "simple": True}}
BOX = "name => { const box = document.querySelector(name).getBoundingClientRect(); return [box.left, box.top, box.right, box.bottom]; }"


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def timer(page, label="Pasta"):
    page.evaluate("label => { timers = [{id: 1, label, due: Date.now() / 1000 + 500, kind: 'timer', secs: 600}]; renderTimers(); }", label)


def many_projects(page):
    page.evaluate("""() => {
      const box = document.querySelector("#channels");
      box.replaceChildren(...Array.from({length: 24}, (_, n) => make("button", "nav", `Învățare automată ${n}`)));
    }""")


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("look", [INK, SIMPLE], ids=["ink", "simple"])
def test_inks_words_can_be_read_on_every_surface(browser, look, theme):
    page, errors = open_page(browser, state=initial_state(settings={"layout": {**look["layout"], "theme": theme}}))

    def colour(name):
        return page.evaluate("name => getComputedStyle(document.body).getPropertyValue(name).trim()", name)

    assert (colour("--bg") == "#fafafa") == (theme == "light")
    for ground in ("--bg", "--rail", "--surface-1", "--surface-2", "--surface-3"):
        for word in ("--text", "--soft", "--muted", "--faint"):
            assert contrast(colour(word), colour(ground)) >= 4.5, (word, ground)
    assert not errors
    page.context.close()


@pytest.mark.parametrize("size", [(1440, 900), (1024, 700)])
def test_the_foot_of_the_menu_stays_with_many_projects(browser, size):
    page, errors = open_page(browser, width=size[0], height=size[1], state=initial_state(settings=INK))
    many_projects(page)
    assert page.evaluate("(rail => rail.scrollHeight > rail.clientHeight)(document.querySelector('.rail'))")
    for name in ("#ink-keys", "#ink-audio", "#ink-updates"):
        assert page.evaluate(BOX, name)[3] <= size[1], name
    page.evaluate("showUpdateButton({newer: true, has_installer: true, latest: '9.9.9'})")
    tools, update = page.evaluate(BOX, ".ink-tools"), page.evaluate(BOX, "#rail-update")
    assert update[3] <= size[1] and tools[3] <= update[1] + 1
    page.click("#ink-audio")  # nothing lies over it
    playwright_api.expect(page.locator("#settings")).to_be_visible()
    assert not errors
    page.context.close()


def test_a_narrow_window_has_a_narrow_menu(browser):
    page, errors = open_page(browser, width=740, height=600, state=initial_state(settings=INK))
    left, _, right, _ = page.evaluate(BOX, ".rail")
    assert right - left <= 64
    page.click("#things-button")
    assert page.locator("#things").is_visible()
    assert not errors
    page.context.close()


@pytest.mark.parametrize("size", [(1440, 900), (1024, 768)])
def test_a_timer_never_covers_the_simple_chat(browser, size):
    page, errors = open_page(browser, width=size[0], height=size[1], state=initial_state(settings=SIMPLE))
    assert page.evaluate("document.body.classList.contains('simple')")
    timer(page, "Paste cu sos de roșii")
    chip = page.evaluate(BOX, "#timers .glance-chip")
    assert chip[2] <= page.evaluate(BOX, "#simple-top")[0], "beside the buttons"
    assert chip[3] <= page.evaluate(BOX, "#hero")[1]
    page.click("#things-button")
    assert chip[3] <= page.evaluate(BOX, "#things-title")[1]
    assert not errors
    page.context.close()


def test_the_big_screen_says_when_the_voice_stopped(browser):
    page, errors = open_page(browser, width=1024, height=768, state=initial_state(settings=INK))
    page.evaluate("setStage(true)")
    words = page.locator("#stage-state")
    send(page, {"type": "status", "value": "idle"})
    playwright_api.expect(words).to_have_text("Ready when you are")
    send(page, {"type": "broken", "message": "Windows didn't give Jarvis the microphone."})
    playwright_api.expect(words).to_have_text("Voice unavailable")
    assert page.locator("#stage-tags").is_hidden(), "the card stands where the tasks are"
    send(page, {"type": "status", "value": "loading"})
    playwright_api.expect(words).to_have_text("Starting the voice again…")
    send(page, {"type": "status", "value": "idle"})
    playwright_api.expect(words).to_have_text("Ready when you are")
    assert not errors
    page.context.close()


def test_nothing_is_drawn_over_the_name_while_listening(browser):
    page, errors = open_page(browser, width=1440, height=900, state=initial_state(settings=INK))
    send(page, {"type": "status", "value": "listening"})
    page.wait_for_timeout(400)
    assert page.evaluate("getComputedStyle(document.querySelector('#voice-wave')).opacity") == "0"
    assert not errors
    page.context.close()


def test_the_keyboard_reaches_more_where_it_stands(browser):
    page, errors = open_page(browser, width=1440, height=900, state=initial_state(settings=INK))
    order = page.evaluate("[...document.querySelectorAll('.rail button')].map(button => button.id)")
    assert order[0] == "more-button", "it stands at the top of the menu"
    assert not errors
    page.context.close()


def test_the_guide_is_as_long_as_settings_says():
    steps = re.search(r"const GUIDE = \[(.*?)\n\];", (WEB / "prefs.js").read_text(encoding="utf-8"), re.DOTALL).group(1)
    number = {4: "four", 5: "five", 6: "six"}[len(re.findall(r"^  \[\"", steps, re.MULTILINE))]
    assert f"in {number} short steps" in (WEB / "index.html").read_text(encoding="utf-8")
