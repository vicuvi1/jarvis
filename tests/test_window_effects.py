"""The two effects of the window: new pictures are uncovered, and the hologram answers with a ring.

Only that they start when they should and that nothing stays covered; how it looks is for the eye.
"""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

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
