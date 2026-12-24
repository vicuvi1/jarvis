"""Working in the talk log's table: the real page with the real TalkPage and database behind it."""
import json
import time

import pytest

from tests.desktop_page import chromium, open_page
from tests.test_desktop_app import make_app
from tests.test_talk_log import add

playwright_api = pytest.importorskip("playwright.sync_api")
NOW = time.time()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


class Log:
    """The talk log, open in the window. ids: the turns, newest first (as in the table)."""

    def __init__(self, browser, app, said, **size):
        self.app, self.db = app, app.db
        self.ids = [add(app.db, text, reply, ago=(len(said) - place) * 300, **more)
                    for place, (text, reply, more) in enumerate(said)][::-1]
        self.page, self.errors = open_page(browser, **{"width": 1440, "height": 900} | size)
        self.page.expose_function("realApi", self.call)
        self.page.evaluate("""() => {
          const rest = window.pywebview.api;
          window.pywebview.api = new Proxy({}, {get: (_, name) => name === "then" ? undefined
            : ["talk", "teach", "review_mistakes"].includes(name) ? (...args) => window.realApi(name, args) : rest[name]});
        }""")
        self.page.keyboard.press("Control+l")
        self.page.wait_for_function("document.activeElement.id === 'turns'")

    def call(self, name, args):
        answer = (self.app.talk.do if name == "talk" else getattr(self.app, name))(*args)
        return json.loads(json.dumps(answer))

    def row(self, place: int):
        return self.page.locator(f'.talk-row[data-turn="{self.ids[place]}"]')

    def note(self) -> str:
        return self.page.locator("#talk-note").inner_text()

    def says(self, text: str):
        """Waits until the line above the table says this."""
        self.page.wait_for_function("text => document.getElementById('talk-note').textContent.includes(text)", arg=text)

    def keys(self, *keys):
        for key in keys:
            self.page.keyboard.press(key)

    def value(self, column: str, place: int):
        return self.db.execute(f"SELECT {column} FROM turns WHERE id = ?", (self.ids[place],)).fetchone()[0]


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.recordings = tmp_path / "recordings"
    return app


@pytest.fixture
def log(browser, app):
    logs = []

    def start(*said, **size):
        said = [one if isinstance(one, tuple) else (one, "Done.") for one in said]
        logs.append(Log(browser, app, [(*one, {}) if len(one) == 2 else one for one in said], **size))
        return logs[-1]
    yield start
    for one in logs:
        assert not one.errors
        one.page.context.close()


# Fixing the words

def test_a_half_typed_fix_is_kept_until_it_is_taught_or_thrown_away(log, app):
    log = log("Next song", ("Set a chimer for ten minutes", "I can't set a chimer."))
    log.keys("ArrowDown", "e")
    log.page.keyboard.type("Set a timer for ten minutes")
    log.row(1).click()
    log.says("Not saved yet: “Set a timer for ten minutes”")
    assert "Not saved:" in log.row(0).inner_text()
    assert app.settings.get("corrections") == []

    log.row(0).click()
    field = log.page.locator("#talk-detail .teach input")
    assert field.input_value() == "Set a timer for ten minutes"
    log.keys("e", "Escape")
    assert "Not saved" not in log.row(0).inner_text() and field.input_value() == "Set a chimer for ten minutes"

    log.keys("e")
    log.page.keyboard.type("Set a timer for ten minutes")
    log.page.click("#talk-find")
    assert log.page.evaluate("document.activeElement.id") == "talk-find"
    log.page.click("#talk-note button:has-text('Teach it')")
    log.says("Learned.")
    assert app.settings.get("corrections") == [{"heard": "a chimer", "meant": "a timer", "whole": False}]
    assert "Not saved" not in log.row(0).inner_text()


def test_a_fix_that_cannot_be_learned_stays_open(log):
    log = log("Next song")
    log.keys("ArrowDown", "e", "Enter")
    log.says("That is what Jarvis heard.")
    assert log.row(0).locator(".you input").is_visible()


def test_a_note_is_saved_when_the_log_closes(log):
    log = log("Next song")
    log.keys("ArrowDown", "n")
    log.page.keyboard.type("the other one")
    log.keys("Control+l")
    assert log.page.locator("#talk-log").is_hidden()
    log.page.wait_for_timeout(100)
    assert log.value("note", 0) == "the other one"
