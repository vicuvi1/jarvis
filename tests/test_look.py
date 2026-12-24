"""The window as a whole: theme, folded menu, keys, right clicks, the big screen's cards, My things,
protocol cards, the tray menu, Mini Jarvis and Windows notifications with buttons."""
import time
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from core.plugin_manager import PluginManager
from tests.test_desktop_app import make_app
from ui import tray
from ui.mini import MiniJarvis
from ui.toast import Toasts, answer_of, toast_xml


@pytest.fixture
def app(tmp_path, monkeypatch):
    return make_app(tmp_path, monkeypatch)


# Windows notifications with buttons

def test_a_notification_is_safe_xml_with_its_buttons():
    text = toast_xml("Yes?", 'Send "<b>hi</b>" to A&B?', [("Yes", 'yes:a"1'), ("No", "no:a")])
    toast = ElementTree.fromstring(text)
    assert [node.text for node in toast.iter("text")] == ["Yes?", 'Send "<b>hi</b>" to A&B?']
    assert [node.get("arguments") for node in toast.iter("action")] == ['yes:a"1', "no:a"]


@pytest.mark.parametrize("argument, answer", [
    ("yes:a12", ("a12", True)), ("no:a12", ("a12", False)), ("open", None), ("yes:", None), ("", None), ("maybe:a", None)])
def test_only_the_two_buttons_answer(argument, answer):
    assert answer_of(argument) == answer


class FakeToasts(Toasts):
    def ready(self):
        self.notifier = self.notifier or SimpleNamespace(show=lambda toast: None, hide=self.hidden.append)
        return True

    def make(self, approval):
        return approval["id"]


async def test_a_waiting_yes_is_notified_only_while_the_window_is_hidden(app, monkeypatch):
    answers, told = [], []
    toasts = FakeToasts(Path("x.ico"), lambda *answer: answers.append(answer), lambda: answers.append("open"))
    toasts.hidden = []
    app.toasts = toasts
    monkeypatch.setattr(app.tray, "notify", told.append)
    job = {"id": "a1", "summary": "Send it?", "preview": "", "job_id": "task-1"}
    spoken = {"id": "a2", "summary": "Volume?", "preview": "", "job_id": None}
    app.visible = True
    await app.show_approvals([job, spoken])
    assert not toasts.open
    app.visible = False
    await app.show_approvals([job, spoken])
    await app.show_approvals([job, spoken])
    assert set(toasts.open) == {"a1"} and not told, "a spoken question has Mini Jarvis"
    toasts.clicked("yes:a1")
    toasts.clicked("open")
    assert answers == [("a1", True), "open"]
    await app.show_approvals([])
    assert toasts.hidden == ["a1"] and not toasts.open


async def test_without_toasts_the_tray_says_it(app, monkeypatch):
    told = []
    monkeypatch.setattr(app.tray, "notify", told.append)
    app.visible = False
    await app.show_approvals([{"id": "a1", "summary": "Send it?", "preview": "", "job_id": "task-1"}])
    assert told == ["Send it?"], "this isn't Windows, so there are no toasts"


# The tray

def test_the_tray_menu_shows_the_last_answer_and_the_protocols(monkeypatch):
    made, ran = {}, []
    monkeypatch.setattr(tray.pystray, "Icon", lambda name, image, title, menu: made.update(menu=menu))
    monkeypatch.setattr(tray.Image, "open", lambda path: None)
    facts = {"private": False, "answer": "Light rain,  nine degrees. " * 5, "protocols": ["study", "good night"]}
    tray.Tray(Path("x"), lambda: None, lambda: None, lambda: False, lambda: None, lambda: facts, lambda: None, ran.append)
    shown = {item.text: item for item in made["menu"].items if item.visible}
    assert any(text.startswith("Last: Light rain, nine") and len(text) <= 60 for text in shown)
    protocols = shown["Protocols"].submenu.items
    assert [item.text for item in protocols] == ["study", "good night"]
    protocols[1](None)
    assert ran == ["good night"]
    facts |= {"answer": "", "protocols": []}
    assert not any(item.text.startswith(("Last", "Protocols")) for item in made["menu"].items if item.visible)


def test_the_last_answer_leaves_the_tray_in_private_chat(app):
    app.remember({"type": "user", "text": "Weather?"})
    app.remember({"type": "assistant", "text": "Rain.\n---\n| a |"})
    app.remember({"type": "assistant_end"})
    assert app.tray_facts()["answer"] == "Rain."
    app.manager.private = True
    assert app.tray_facts()["answer"] == ""
    app.send({"type": "privacy", "on": True})
    assert app.last_answer == ""


# Mini Jarvis

def test_mini_jarvis_opens_where_it_was_left_if_that_is_on_the_screen():
    settings = {"mini_place": [100, 50], "mini_corner": "bottom-right", "mini_seconds": 6, "mini_mode": "all"}
    mini = MiniJarvis("", None, None, None)
    keeper = SimpleNamespace(get=settings.get, set=settings.__setitem__)
    mini.configure(keeper)
    area = SimpleNamespace(left=0, top=0, right=1000, bottom=800)
    size = SimpleNamespace(left=0, top=0, right=396, bottom=176)
    assert mini.dragged_place(area, size) == (100, 50)
    settings["mini_place"] = [900, 50]
    assert mini.dragged_place(area, size) is None, "half of it would be outside"
    settings["mini_place"] = [100, 50]
    settings["mini_corner"] = "top-left"
    mini.configure(keeper)
    assert settings["mini_place"] is None, "choosing a corner beats the old place"


# Protocol cards

async def test_a_protocol_card_knows_its_next_run_and_can_be_copied(app, tmp_path):
    from ui.protocols import ProtocolPage

    manager = PluginManager(app.settings, app.db, data_dir=tmp_path / "d")
    manager.discover()
    await manager.load("protocols") if hasattr(manager, "load") else await manager.load_all()
    app.manager = manager
    page = ProtocolPage(app)
    daily = {"kind": "schedule", "at": "17:00", "days": [0, 1, 2, 3, 4, 5, 6]}
    page.save(None, "study", [{"do": "say", "text": "Good luck"}], [daily])
    card = page.all()["protocols"][0]
    assert 0 < card["next"] - time.time() <= 86400 and card["runs"] == []
    answer = page.copy(card["id"])
    assert answer["message"] == "Copied as “study 2”."
    copy = next(one for one in answer["protocols"] if one["name"] == "study 2")
    assert copy["words"] == card["words"] and copy["next"] is None, "a copy starts nothing by itself"
    assert page.copy(999)["error"]
    await manager.teardown_all()


# In the window

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import PROTOCOLS, answers
from tests.desktop_page import chromium, open_page, send


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def calls(page, name):
    return page.evaluate("name => window.calls.filter(call => call[0] === name).map(call => call.slice(1))", name)


BACKGROUND = "getComputedStyle(document.body).backgroundColor"


def test_the_light_theme_stops_at_the_big_screen(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    dark = page.evaluate(BACKGROUND)
    page.evaluate("openSettings()")
    page.select_option("#theme", "light")
    assert page.evaluate(BACKGROUND) == "rgb(244, 245, 249)"
    assert calls(page, "save_layout") == [[{"theme": "light"}]]
    page.evaluate("closePanels(); setStage(true)")
    assert page.evaluate(BACKGROUND) == dark
    assert not errors


def test_the_menu_folds_and_every_place_has_a_key(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.keyboard.press("Control+b")
    assert page.locator(".rail").bounding_box()["width"] == 64
    assert page.locator("#things-button").get_attribute("title") == "My things"
    page.keyboard.press("Control+m")
    assert page.locator("#things").is_visible()
    page.keyboard.press("Control+j")
    assert page.locator("#desk").is_visible()
    page.keyboard.press("Control+,")
    assert page.locator("#settings").is_visible()
    page.keyboard.press("Escape")
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("?")
    assert "Talk log" in page.locator("#keys-sheet").inner_text()
    page.keyboard.press("Escape")
    page.click("#ask-input")
    page.keyboard.type("really?")
    assert page.input_value("#ask-input") == "really?" and page.locator("#keys-sheet").is_hidden()
    assert not errors


def test_my_things_by_kind_and_by_word(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.click("#things-button")
    page.wait_for_selector("#things-kinds button")
    page.locator("#things-kinds").get_by_text("Timers 2").click()
    assert page.locator(".thing-card:visible").count() == 1
    page.locator("#things-kinds").get_by_text("All").click()
    page.fill("#things-find", "landlord")
    assert page.locator("#notes .memory").count() == 1 and page.locator("#timers-card").is_hidden()
    page.fill("#things-find", "")
    page.select_option("#things-sort", "old")
    assert "Book idea" in page.locator("#notes .memory").first.inner_text()
    page.locator("#notes .memory").first.click(button="right")
    page.locator("#context-menu").get_by_text("Make it a to-do").click()
    assert calls(page, "send_text") == [["Add Book idea: Thinking in Systems to my to-do list"]]
    assert not errors


def test_the_big_screen_shows_the_chosen_cards_and_the_last_lines(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers())
    page.evaluate("setStage(true)")
    page.wait_for_selector(".stage-widget")
    assert "Call the bank" in page.locator("#stage-widgets").inner_text()
    page.evaluate("document.querySelectorAll('#widget-choice button')[1].click()")
    assert "Call the bank" not in page.locator("#stage-widgets").inner_text()
    for line in ("One.", "Two.", "Three."):
        send(page, {"type": "user", "text": "Next"}, {"type": "assistant", "text": line}, {"type": "assistant_end"})
    assert page.locator("#stage-earlier p").all_inner_texts() == ["Two.", "Three."]
    assert not errors


def test_steps_are_dragged_and_a_card_shows_its_runs(browser):
    page, errors = open_page(browser, width=1440, height=1500, answers=answers())
    page.click("#protocols-button")
    page.wait_for_selector(".protocol-runs")
    assert "Next:" in page.locator(".protocol-runs").inner_text() and "✗" in page.locator(".protocol-runs").inner_text()
    page.evaluate("editProtocol(window.sampleAnswers.protocols.protocols[0])")
    kinds = [step["do"] for step in PROTOCOLS["protocols"][0]["steps"]]
    grip, last = page.locator(".step-grip").first.bounding_box(), page.locator(".protocol-step").last.bounding_box()
    page.mouse.move(grip["x"] + 5, grip["y"] + 5)
    page.mouse.down()
    page.mouse.move(last["x"] + 40, last["y"] + last["height"] - 4, steps=6)
    page.mouse.up()
    assert page.evaluate("editing.steps.map(step => step.do)") == [*kinds[1:], kinds[0]]
    assert not errors


def test_an_empty_page_offers_one_example(browser):
    page, errors = open_page(browser, width=1440, height=900, answers={"things": {
        "message": "", "has_todos": False, "notes": [], "pins": [], "timers": [], "projects": [], "routines": [], "files": []}})
    page.click("#things-button")
    page.locator("#notes .empty-help button").click()
    assert calls(page, "send_text") == [["Take a note: call the landlord"]]
    assert not errors
