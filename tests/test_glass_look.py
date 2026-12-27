"""The glass look (ui/web/glass.css, glass.js, accents.css): the pill under what is chosen, titles
that come up letter by letter, numbers that count up, the accents and the search key."""
import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, initial_state, open_page, send

ANSWERS = {"todo_list": {"tasks": [], "error": None}}  # My things asks for it

# Whether the pill of a group lies exactly under the button that is chosen
UNDER = """([group, button]) => {
  const pill = document.querySelector(group + ' > .pill')?.getBoundingClientRect();
  const under = document.querySelector(button).getBoundingClientRect();
  return Boolean(pill) && ['left', 'top', 'right', 'bottom'].every((side) => Math.abs(pill[side] - under[side]) < 1);
}"""


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def wait_under(page, group, button):
    page.wait_for_function(UNDER, arg=[group, button], timeout=5000)
    assert page.locator(f"{group} > .pill").count() == 1


def test_the_room_has_no_layer_of_its_own(browser):
    """A full-screen layer under the hologram is mixed in again for every frame (no graphics card)."""
    page, _ = open_page(browser, classic=True, width=1440, height=900)
    session = page.context.new_cdp_session(page)
    layers = []
    session.on("LayerTree.layerTreeDidChange", lambda event: layers.append(event.get("layers", [])))
    session.send("DOM.enable")
    session.send("LayerTree.enable")
    names = []
    for _ in range(20):  # a busy PC needs longer
        page.wait_for_timeout(500)
        owners = [session.send("DOM.describeNode", {"backendNodeId": layer["backendNodeId"]})["node"]
                  for layer in (layers[-1] if layers else []) if layer.get("backendNodeId")]
        names = [" ".join(owner.get("attributes", [])) for owner in owners]
        if any("holo-light" in name for name in names):
            break
    assert any("holo-light" in name for name in names), "the hologram's layer shows that the list is right"
    assert not any("room" in name.split() for name in names)
    page.context.close()


# What the hologram drew outside the part of its canvas that is shown, in pixels
CUT_OFF = """() => {
  const canvas = document.getElementById('holo-light'), { width, height } = canvas, scale = width / canvas.clientWidth;
  const [top, right, bottom, left] = canvas.style.clipPath.match(/[\\d.]+/g).map((px) => px * scale);
  const drawn = canvas.getContext('2d').getImageData(0, 0, width, height).data;
  let inside = 0, cut = 0;
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    if (!drawn[(y * width + x) * 4 + 3]) continue;
    if (x >= left && x < width - right && y >= top && y < height - bottom) inside++; else cut++;
  }
  return { inside, cut, shown: (width - left - right) * (height - top - bottom) / (width * height) };
}"""


def test_only_the_strip_around_the_hologram_is_shown_and_nothing_is_cut_off(browser):
    page, errors = open_page(browser, classic=True, width=1440, height=900)
    page.wait_for_function("document.getElementById('holo-light').style.clipPath !== ''")
    for state in ("idle", "listening", "thinking", "speaking"):
        send(page, {"type": "status", "value": state})
        page.evaluate("holo.level(1)")
        page.wait_for_timeout(500)
        found = page.evaluate(CUT_OFF)
        assert found["inside"] > 1000 and found["cut"] == 0, state
        assert found["shown"] < 0.5
    page.evaluate("setStage(true)")
    page.wait_for_function("document.getElementById('holo-light').style.clipPath === ''")
    page.evaluate("setStage(false)")
    page.wait_for_function("document.getElementById('holo-light').style.clipPath !== ''")
    for _ in range(6):  # on its way back to its place
        assert page.evaluate(CUT_OFF)["cut"] == 0
        page.wait_for_timeout(60)
    assert errors == []
    page.context.close()


def test_the_pill_follows_what_is_chosen(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=ANSWERS)
    wait_under(page, ".rail", "#home-button")
    page.click("#things-button")
    wait_under(page, ".rail", "#things-button")
    page.click("#home-button")
    wait_under(page, ".rail", "#home-button")
    page.set_viewport_size({"width": 1100, "height": 760})
    wait_under(page, ".rail", "#home-button")
    page.click("#more-button")
    page.click("#settings-button")
    page.click('.settings-tabs [data-tab="voice"]')
    wait_under(page, ".settings-tabs", '.settings-tabs [data-tab="voice"]')
    assert errors == []


def test_quick_clicks_end_at_the_last_one(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=ANSWERS)
    for button in ["#things-button", "#home-button"] * 4 + ["#things-button"]:
        page.click(button)
    wait_under(page, ".rail", "#things-button")
    assert page.locator(".on-pill:visible").evaluate_all("all => all.filter(one => one.closest('.rail')).length") == 1
    assert errors == []


def test_without_motion_everything_is_there_at_once(browser):
    page, _ = open_page(browser, width=1440, height=900, reduced=True)
    page.click("#things-button")
    assert page.evaluate(UNDER, [".rail", "#things-button"])
    page.evaluate("countTo($('rail-spent-now'), '$1.25')")
    assert page.text_content("#rail-spent-now") == "$1.25"


def test_a_number_ends_at_exactly_what_it_should_say(browser):
    page, _ = open_page(browser, width=1440, height=900)
    page.evaluate("$('rail-spent').hidden = false; countTo($('rail-spent-now'), '$1.25')")
    page.wait_for_function("$('rail-spent-now').textContent === '$1.25'", timeout=5000)


def test_a_title_is_read_as_one_text(browser):
    page, _ = open_page(browser, width=1440, height=900)
    page.click("#things-button")
    title = page.locator("#things-title")
    assert title.get_attribute("aria-label") == title.text_content() == "Library"


def test_the_accent_is_kept_and_shown_again(browser):
    page, _ = open_page(browser, width=1440, height=900)
    page.evaluate("pickAccent('gold')")
    assert ["save_layout", {"accent": "gold"}] in page.evaluate("window.calls")
    page, _ = open_page(browser, state=initial_state(settings={"layout": {"accent": "sky"}}))
    assert page.evaluate("document.documentElement.dataset.accent") == "sky"
    assert page.locator("#accent [data-pick=sky]").get_attribute("aria-pressed") == "true"


def test_ctrl_k_opens_the_search(browser):
    page, errors = open_page(browser, width=1440, height=900)
    page.keyboard.press("Control+k")
    assert page.locator("#command-palette").is_visible()
    assert errors == []
