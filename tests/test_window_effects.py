"""The effects of the window: new pictures are uncovered, the hologram answers with a ring, rows
show a preview under the mouse, and the name settles out of random letters at the start.

Only that they start when they should and that nothing stays covered; how it looks is for the eye.
"""
import json

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import API_STUB, PAGE, chromium, initial_state, open_page, send

PIXEL = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
BOARD = {"title": "Trips", "sources": [], "cards": [
    {"kind": "picture", "title": "Brașov", "text": "", "picture": PIXEL}]}
MEDIA = {"type": "media", "number": 1, "kind": "image", "name": "cat.png", "src": PIXEL}
# How much of the picture its cover hides: 0 is nothing.
COVER = "getComputedStyle(document.querySelector('.reveal'), '::after').transform"
OPEN = "matrix(1, 0, 0, 0, 0, 0)"


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        try:
            launched = chromium(playwright)
        except Exception as error:  # noqa: BLE001
            pytest.skip(f"no Chromium for Playwright here: {error}")
        yield launched
        launched.close()


def moving(page) -> set:
    return set(page.evaluate("document.getAnimations().map(a => a.animationName)"))


def show(page, where):
    if where == "board":
        page.evaluate("board => showBoard(board)", BOARD)
    else:
        send(page, MEDIA)
    page.wait_for_selector(".reveal", state="attached")


@pytest.mark.parametrize("where", ["board", "chat"])
def test_a_new_picture_is_uncovered_once(browser, where):
    page, errors = open_page(browser)
    page.evaluate("setStage(true)")
    show(page, where)
    assert {"reveal-cover", "reveal-zoom"} <= moving(page)
    page.wait_for_function("!document.getAnimations().some(a => a.animationName?.startsWith('reveal'))")
    assert page.evaluate(COVER) == OPEN
    page.context.close()
    assert errors == []


@pytest.mark.parametrize("quiet", ["reduced", "still", "minimal"])
def test_without_motion_the_picture_is_simply_there(browser, quiet):
    page, errors = open_page(browser, reduced=quiet == "reduced")
    page.evaluate("setStage(true)")
    if quiet == "still":
        page.evaluate("document.body.dataset.motion = 'still'")
    if quiet == "minimal":
        page.evaluate("document.body.dataset.graphics = 'minimal'")
    show(page, "board")
    assert not {"reveal-cover", "reveal-zoom"} & moving(page)
    assert page.evaluate(COVER) == OPEN
    page.context.close()
    assert errors == []


def test_only_a_yes_in_the_window_sends_the_ring(browser):
    page, errors = open_page(browser)
    page.evaluate("window.rings = 0; document.addEventListener('approval-given', () => window.rings++)")
    for answer in ("no", "yes"):
        send(page, {"type": "confirm", "prompt": "Send it?", "preview": ""})
        page.evaluate("answer => answerConfirm(answer)", answer)
    assert page.evaluate("window.rings") == 1
    page.evaluate("answerApproval(4, false); answerApproval(5, true)")
    assert page.evaluate("window.rings") == 2
    page.context.close()
    assert errors == []


THINGS = {"message": "", "has_todos": False, "notes": [], "timers": [], "routines": [],
          "pins": [{"id": 1, "title": "Exam dates", "text": "Algebra on **14 January**"}],
          "projects": [{"id": 1, "name": "Rome trip", "open": False, "items": []}],
          "files": [{"id": "a", "name": "cat.png", "made": 1.0}, {"id": "b", "name": "odd.pdf", "made": 1.0}]}
SHOWN = "document.getElementById('hover-preview').dataset.shown === 'yes'"


@pytest.fixture
def my_things(browser):
    page, errors = open_page(browser, answers={"things": THINGS, "file_preview": {"kind": "picture", "src": PIXEL}})
    page.evaluate("setStage(false); openThings()")
    page.wait_for_selector("#made-list button")
    yield page
    page.context.close()
    assert errors == []


def test_hovering_a_row_shows_its_preview_and_leaving_hides_it(my_things):
    page = my_things
    page.hover("#made-list button >> nth=0")
    page.wait_for_function(SHOWN)
    assert page.locator("#hover-preview img").count() == 1
    page.hover("#pin-list button >> nth=0")
    page.wait_for_function("document.querySelector('#hover-preview strong')?.textContent === '14 January'")
    page.mouse.move(2, 2)
    page.wait_for_function(f"!({SHOWN})")
    page.hover("#made-list button >> nth=0")
    page.wait_for_function(SHOWN)
    asked = [call for call in page.evaluate("window.calls") if call[0] == "file_preview"]
    assert asked == [["file_preview", "a"]]


def test_the_preview_goes_away_when_the_list_is_drawn_again(my_things):
    page = my_things
    page.hover("#made-list button >> nth=0")
    page.wait_for_function(SHOWN)
    page.evaluate("things => renderThings({...things, files: []})", THINGS)
    page.wait_for_function(f"!({SHOWN})")
    assert page.locator("#made-card").is_hidden()


def test_nothing_to_show_means_no_panel(my_things):
    page = my_things
    page.evaluate("window.sampleAnswers.file_preview = {}")
    page.hover("#made-list button >> nth=1")
    page.wait_for_function("window.calls.some(call => call[0] === 'file_preview')")
    page.hover("#projects button >> nth=0")
    page.wait_for_timeout(400)
    assert not page.evaluate(SHOWN)


def test_a_click_opens_the_file(my_things):
    my_things.click("#made-list button >> nth=0")
    assert ["open_made_file", "a"] in my_things.evaluate("window.calls")


NAMES = """window.names = {'.rail h1': [], '.stage-name': []};
document.addEventListener('DOMContentLoaded', () => { for (const [name, seen] of Object.entries(window.names)) {
    const node = document.querySelector(name);
    new MutationObserver(() => seen.push(node.textContent)).observe(node, {childList: true});
}});"""


@pytest.mark.parametrize("reduced", [False, True])
def test_the_name_settles_once_at_the_start_and_on_the_big_screen(browser, reduced):
    context = browser.new_context(reduced_motion="reduce" if reduced else "no-preference")
    page = context.new_page()
    page.add_init_script(f"window.initialState = {json.dumps(initial_state())};")
    page.add_init_script(API_STUB)
    page.add_init_script(NAMES)
    page.goto(PAGE)
    def finish(name):
        if reduced:
            page.wait_for_timeout(300)
        else:
            # A random letter can spell the name one step early; the width is cleared only at the end.
            page.wait_for_function("""name => window.names[name].at(-1) === 'Jarvis' &&
                document.querySelector(name).style.width === ''""", arg=name)

    page.evaluate("window.dispatchEvent(new Event('pywebviewready'))")
    finish(".rail h1")
    assert page.evaluate("window.names['.stage-name']") == []
    page.evaluate("setStage(true)")
    finish(".stage-name")
    seen = page.evaluate("window.names")
    page.evaluate("setStage(false); setStage(true)")
    page.wait_for_timeout(200)
    assert page.evaluate("window.names") == seen
    for name, texts in seen.items():
        assert page.locator(name).text_content() == "Jarvis"
        assert page.evaluate("name => document.querySelector(name).style.width", name) == ""
        if reduced:
            assert texts == []
        else:
            assert texts[-1] == "Jarvis" and texts[0] != "Jarvis" and all(len(text) == 6 for text in texts)
    context.close()
