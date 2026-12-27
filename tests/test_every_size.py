"""The screens people use most fit at the three window sizes: nothing beside the window, nothing pushed down."""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

SIZES = [(1920, 1080), (1440, 900), (1024, 768)]
OUTSIDE = """(selector) => [...document.querySelectorAll(selector)].filter(node => {
  const box = node.getBoundingClientRect();
  return node.checkVisibility() && box.width && (box.right > innerWidth + 1 || box.left < -1);
}).map(node => node.id || node.textContent.trim())"""


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_short_settings_start_at_the_top(browser, width, height):
    page, errors = open_page(browser, width=width, height=height)
    page.evaluate("openSettings('connections')")
    page.wait_for_timeout(300)
    assert page.locator('.settings-tabs [data-tab="general"]').bounding_box()["y"] < 200
    assert not errors
    page.context.close()


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_the_big_screens_buttons_are_all_there(browser, width, height):
    page, errors = open_page(browser, width=width, height=height)
    page.evaluate("setStage(true)")
    page.wait_for_timeout(500)
    assert page.evaluate(OUTSIDE, ".stage-top button, .stage-bottom button, #signal-compose") == []
    assert page.locator("#stage-exit").is_visible() and not errors
    page.context.close()


def test_the_broken_page_comes_and_goes(browser):
    page, _ = open_page(browser, width=1440, height=900)
    send(page, {"type": "broken", "error": "OSError", "message": "The disk is full."})
    page.wait_for_timeout(200)
    assert page.locator("#broken-what").inner_text() == "The disk is full."
    # Since audio state 08 only a new start that finished takes the fault away ("loading", then
    # "idle", as the engine sends them): an "idle" alone may have been on its way already.
    send(page, {"type": "status", "value": "idle"})
    page.wait_for_timeout(200)
    assert page.locator("#broken").is_visible()
    send(page, {"type": "status", "value": "loading"}, {"type": "status", "value": "idle"})
    page.wait_for_timeout(200)
    assert not page.locator("#broken").is_visible()
    page.context.close()
