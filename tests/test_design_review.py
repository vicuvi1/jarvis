"""What the design review of 2026-12-30 found in the main window (Ink), each as somebody sees it."""
import time

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import WORKING, answers
from tests.desktop_page import chromium, initial_state, open_page, send

INK, SIMPLE = {"scene": "ink"}, {"scene": "ink", "simple": True}
STYLE = "([where, name, part]) => getComputedStyle(document.querySelector(where), part || null)[name]"
MOVING = """() => document.getAnimations().filter(one => one.playState === 'running')
    .map(one => one.animationName || 'transition of ' + one.transitionProperty)"""


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


@pytest.fixture
def ink(browser):
    """Opens the window and, at the end, checks that no script failed."""
    opened = []

    def start(layout=INK, **options):
        options = {"width": 1180, "height": 800, "reduced": True, "answers": answers(False)} | options
        page, errors = open_page(browser, state=initial_state(settings={"layout": layout}), **options)
        page.set_default_timeout(5000)
        opened.append((page, errors))
        return page

    yield start
    for page, errors in opened:
        page.context.close()
        assert errors == []


def open_a_task(page):
    send(page, {"type": "work", "work": WORKING})
    page.evaluate("if (document.getElementById('desk').hidden) toggleDesk(true)")
    page.evaluate("openTask('task-12')")
    page.wait_for_selector("#desk-thread .step:visible")


def test_the_menu_stays_as_icons_beside_an_open_task(ink):
    """1180 pixels is a common laptop width. Before: the whole menu was gone."""
    page = ink()
    open_a_task(page)
    assert page.locator(".rail").bounding_box()["width"] == 64
    for name in ("home-button", "tasks-button", "things-button", "ink-history", "focus-growth", "focus-settings", "more-button"):
        box = page.locator(f"#{name}").bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= 64, name
        assert page.get_attribute(f"#{name}", "title"), f"{name} says its name under the mouse"
    assert page.locator(".rail .nav span:visible").count() == 0
    page.click("#more-button")
    menu = page.locator("#more-menu").bounding_box()
    assert menu["x"] >= 64 and menu["y"] >= 0 and menu["y"] + menu["height"] <= 800
    page.keyboard.press("Escape")
    page.click("#ink-history")
    assert page.locator("#history").is_visible()


def test_no_button_of_the_icon_menu_is_cut_off(ink):
    page = ink()
    open_a_task(page)
    for button in page.locator(".rail button:visible").all():
        box = button.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= 64, button.get_attribute("id")
        assert button.evaluate("one => one.scrollWidth <= one.clientWidth + 1"), button.get_attribute("id")


def test_a_menu_the_user_hid_stays_hidden_beside_a_task(ink):
    page = ink(INK | {"rail_hidden": True})
    open_a_task(page)
    assert page.locator(".rail").is_hidden() and page.locator("#show-sidebar").is_visible()


def test_the_icon_menu_of_a_small_window_takes_no_more_room_than_icons(ink):
    assert ink(width=760).locator(".rail").bounding_box()["width"] == 64


def test_no_line_runs_down_the_task_column(ink):
    """The dashes between the steps belong to the conversation. Before: one was as tall as the whole column."""
    page = ink()
    send(page, {"type": "user", "text": "Plan a trip"}, {"type": "work", "work": WORKING | {"id": 7, "kind": "now"}})
    open_a_task(page)
    assert page.evaluate(STYLE, ["#desk-thread .step:not(:last-child)", "content", "::after"]) == "none"
    assert page.evaluate(STYLE, [".work-card.now .step:not(:last-child)", "borderLeftStyle", "::after"]) == "dashed"


def test_the_small_light_on_home_has_the_colour_of_the_dot(ink):
    """Green means listening. Before: green at rest and white while listening."""
    page = ink()
    light = ["#headline", "backgroundColor", "::before"]
    seen = {}
    for state in ("idle", "listening", "thinking", "speaking", "muted"):
        send(page, {"type": "status", "value": state})
        seen[state] = page.evaluate(STYLE, light)
    assert seen["idle"] == "rgb(242, 242, 245)" and seen["listening"] == "rgb(92, 230, 184)"
    assert seen["muted"] == "rgb(144, 144, 154)", "quieter than at rest"
    assert len(set(seen.values())) == 5


def test_home_stands_still_when_nothing_happens(ink):
    page = ink(reduced=False, clock=True)
    page.wait_for_timeout(1900)
    assert "kimi-blink" in page.evaluate(MOVING)
    page.clock.run_for(9000)
    assert page.evaluate("document.body.classList.contains('resting')")
    assert page.evaluate(MOVING) == []
    page.evaluate("stayAwake()")
    assert not {"ink-arrive", "kimi-letter-in"} & set(page.evaluate(MOVING)), "waking up doesn't play the arrival again"


@pytest.mark.parametrize("layout", [INK, SIMPLE])
def test_still_means_that_nothing_moves(ink, layout):
    """Before: the settings slid in all the same, and Dot jumped when an answer was ready."""
    page = ink(layout, reduced=False)
    page.evaluate("document.body.dataset.motion = 'still'")
    page.evaluate("openSettings('basics')")
    assert page.locator("#settings").is_visible() and page.evaluate(MOVING) == []
    page.evaluate("closePanels()")
    send(page, {"type": "user", "text": "What time is it?"}, {"type": "assistant_start"},
         {"type": "assistant_text", "text": "Ten past four."}, {"type": "assistant_end"})
    assert page.evaluate(MOVING) == []


@pytest.mark.parametrize("layout", [INK, SIMPLE])
def test_plain_text_is_not_bold(ink, layout):
    page = ink(layout)
    page.evaluate("openSettings('basics')")
    page.wait_for_selector("#settings .note:visible")
    heavy = page.evaluate("""() => [...document.querySelectorAll('#settings :is(p, .note, small)')]
        .filter(node => node.checkVisibility() && node.textContent.trim() && getComputedStyle(node).fontWeight > 400)
        .map(node => node.textContent.trim().slice(0, 40))""")
    assert heavy == []
    assert int(page.evaluate(STYLE, ["#settings h2", "fontWeight"])) >= 600


def test_the_first_start_shows_which_window_is_chosen(ink):
    page = ink()
    page.evaluate("openGuide()")
    look = "name => getComputedStyle([...document.querySelectorAll('#first-start-body button')].find(one => one.textContent === name)).backgroundColor"
    assert page.evaluate(look, "The whole window") != page.evaluate(look, "Only the chat")
    chosen = page.evaluate(look, "The whole window")
    page.click("#first-start-body button:text-is('Only the chat')")
    assert page.evaluate(look, "Only the chat") == chosen != page.evaluate(look, "The whole window")


@pytest.mark.parametrize("panel", ["activity", "spending"])
def test_the_numbers_stand_on_plain_tiles(ink, panel):
    page = ink()
    tiles = page.evaluate("panel => [...document.querySelectorAll(`#${panel} .stat`)].map(one => getComputedStyle(one)).map(one => [one.backgroundImage, one.backgroundColor])", panel)
    assert len(tiles) == 3 and {tuple(tile) for tile in tiles} == {("none", tiles[0][1])}


def ask(page, question, target):
    waiting = {"id": "a1", "source": "voice", "tool": "notes__delete", "summary": question, "target": target,
               "preview": "", "expires": time.time() + 60}
    send(page, {"type": "approvals", "approvals": [waiting]}, {"type": "confirm", "prompt": question + " Say yes or no.", "preview": ""})


def test_the_yes_card_names_a_thing_once(ink):
    page = ink()
    ask(page, "Delete Buy milk?", "Buy milk")
    assert page.locator("#confirm").is_visible() and page.locator("#confirm-target").is_hidden()
    ask(page, "Delete this note?", "Buy milk")
    assert "Buy milk" in page.inner_text("#confirm-target"), "what the question leaves out is still said"


def test_the_more_menu_stands_beside_the_places(ink):
    page = ink()
    page.click("#more-button")
    menu = page.locator("#more-menu").bounding_box()
    home = page.locator("#home-button").bounding_box()
    search = page.locator(".search").bounding_box()
    assert menu["x"] >= home["x"] + home["width"]
    assert menu["x"] >= search["x"] + search["width"] - 1
    page.keyboard.press("Escape")


def test_the_menu_shrinks_when_the_tasks_are_open(ink):
    page = ink()
    page.click("#tasks-button")
    page.wait_for_selector("#desk:visible")
    assert page.locator(".rail").bounding_box()["width"] == 64
    assert page.locator("#ask").is_visible()


def test_library_cards_stay_above_the_box_to_type(ink):
    page = ink()
    page.click("#things-button")
    page.wait_for_selector("#things .thing-card")
    files = page.locator("#made-card").bounding_box()
    pane = page.locator("#things").bounding_box()
    ask = page.locator("#ask").bounding_box()
    assert files["y"] + files["height"] <= pane["y"] + pane["height"] + 1, "the files card is fully on the page"
    page.locator("#things").evaluate("box => box.scrollTop = box.scrollHeight")
    lowest = page.evaluate("() => Math.max(...[...document.querySelectorAll('#things .thing-card')].map(card => card.getBoundingClientRect().bottom))")
    pane = page.locator("#things").bounding_box()
    ask = page.locator("#ask").bounding_box()
    assert pane["y"] + pane["height"] <= ask["y"] + 1
    assert lowest <= pane["y"] + pane["height"] + 1


def test_the_more_menu_leaves_the_box_to_type_free(ink):
    page = ink()
    page.click("#more-button")
    menu = page.locator("#more-menu").bounding_box()
    ask = page.locator("#ask").bounding_box()
    apart = (menu["x"] + menu["width"] <= ask["x"] + 1 or ask["x"] + ask["width"] <= menu["x"] + 1
             or menu["y"] + menu["height"] <= ask["y"] + 1 or ask["y"] + ask["height"] <= menu["y"] + 1)
    assert apart
    page.keyboard.press("Escape")


def test_growth_says_when_it_did_not_load(ink):
    page = ink()
    page.click("#focus-growth")
    page.wait_for_function("document.getElementById('growth-error').textContent.includes(\"didn't load\")")
    assert page.locator("#growth-tabs").is_hidden()
    assert page.locator("#growth-run").is_hidden()
    assert "didn't load" in page.inner_text("#growth-error")


def test_a_history_chat_opens(ink):
    page = ink()
    page.click("#ink-history")
    page.wait_for_selector("#history .run")
    page.locator("#history .run").first.click()
    page.wait_for_selector("#chat .message")
    assert "weekend trip" in page.inner_text("#chat").lower()
