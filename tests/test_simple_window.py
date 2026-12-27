"""The two looks of the window: the full one (hologram, tasks, files) and the simple chat
(ui/web/simple.js), and working on a file together with Jarvis (ui/web/files.js)."""
import time

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send

MOVED = ["#talk-freely", "#find", "#runs", "#settings-button", "#things-button", "#clock", "#desk-button",
         "#mute-button", "#bar-brain", "#bar-mic", "#bar-mode", "#pick-file", "#ask-main"]
PLACE = "name => { const node = document.querySelector(name); return [node.parentElement.className, [...node.parentElement.children].indexOf(node)]; }"


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def saved(page) -> list:
    return [call[1] for call in page.evaluate("window.calls") if call[0] == "save_layout"]


def test_the_simple_window_has_everything_at_hand_and_gives_it_back(browser):
    page, errors = open_page(browser, classic=True, width=1440, height=900)
    before = {name: page.evaluate(PLACE, name) for name in MOVED}
    page.fill("#ask-input", "half a thought")
    page.click("#more-button")
    page.click("#simple-button")
    for name in MOVED:
        assert page.locator(name).is_visible(), name
    assert page.locator("#holo-light").is_hidden() and page.locator("#desk").is_hidden()
    assert page.input_value("#ask-input") == "half a thought"
    page.click("#desk-button")
    assert page.locator("#desk").is_visible()
    page.click("#full-button")
    assert {name: page.evaluate(PLACE, name) for name in MOVED} == before
    assert page.locator("#holo-light").is_visible() and page.locator("#desk").is_visible()
    assert saved(page) == [{"simple": True}, {"simple": None}]
    assert not errors
    page.context.close()


def test_the_choice_is_kept_and_the_big_screen_stays_the_big_screen(browser):
    page, errors = open_page(browser, width=1440, height=900, state=None)
    page.evaluate("layout = {simple: true}; document.dispatchEvent(new Event('layout-ready'))")
    simple = "document.body.classList.contains('simple')"
    assert page.evaluate(simple) and page.input_value("#window-look") == "simple"
    page.keyboard.press("F11")
    assert not page.evaluate(simple) and page.locator("#stage").is_visible()
    page.keyboard.press("F11")
    assert page.evaluate(simple)
    page.keyboard.press("Control+Shift+S")
    assert not page.evaluate(simple)
    assert not errors
    page.context.close()


@pytest.mark.parametrize("tasks_open", [False, True])
@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1440, 900), (1024, 768), (760, 560)])
def test_the_choices_under_the_box_never_overlap(browser, width, height, tasks_open):
    page, errors = open_page(browser, width=width, height=height)
    page.evaluate("chooseSimple(true)")
    page.evaluate("open => toggleDesk(open)", tasks_open)
    page.evaluate("""() => {
      for (const pick of document.querySelectorAll(".more-picks select")) {
        pick.closest("label").hidden = false;
        pick.replaceChildren(new Option("Microphone (USB Webcam C920 High Definition)"));
      }
    }""")
    page.wait_for_timeout(700)
    boxes = page.evaluate("""() => [...document.querySelectorAll("#pick-file, .more-picks select, #ask-main")]
      .map((one) => one.getBoundingClientRect()).filter((box) => box.width)
      .map((box) => [box.left, box.top, box.right, box.bottom])""")
    card = page.locator("#ask").bounding_box()
    assert len(boxes) == 5
    assert len({top for _, top, _, _ in boxes[1:4]}) <= 2, "two lines at most"
    for number, (left, top, right, bottom) in enumerate(boxes):
        assert card["x"] <= left < right <= card["x"] + card["width"]
        for other in boxes[number + 1:]:
            assert right <= other[0] or other[2] <= left or bottom <= other[1] or other[3] <= top
    assert not errors
    page.context.close()


def test_you_and_jarvis_work_on_one_file(browser):
    job = {"id": "task-1", "kind": "background", "goal": "Write the report", "status": "done", "started": time.time(),
           "secs": 60, "priority": 0, "result": "It's ready.", "receipts": [], "sources": [], "step": "", "steps": [],
           "plan": [], "counts": {}, "done": 1, "total": 1, "reviewed": False, "board": False}
    lines = [{"kind": "head", "text": "Report"}, {"kind": "text", "text": "Three runs."}, {"kind": "text", "text": "The end."}]
    page, errors = open_page(browser, classic=True, width=1440, height=900, answers={
        "tasks_list": [job], "message_task": {"error": ""},
        "task_thread": {"id": "task-1", "goal": "Write the report", "messages": [{"who": "user", "text": "Write it", "ts": 1}],
                        "files": [{"id": "f1", "name": "Report.docx"}], "steps": []},
        "file.read": {"kind": "page", "lines": lines, "can_undo": False,
                      "changes": [{"id": 4, "line": 1, "old": "Three runs.", "new": "Two runs.", "why": "One was cut"}]},
        "file.keep": {"kind": "page", "lines": [lines[0], {"kind": "text", "text": "Two runs."}, lines[2]],
                      "can_undo": True, "changes": []},
        "file.write": {"kind": "page", "lines": lines, "can_undo": True, "changes": [], "problem": "That line changed."}})
    send(page, {"type": "work", "work": job})
    page.click('[data-task="task-1"]')
    change = page.locator(".file-change")
    assert change.locator("del").inner_text() == "Three runs." and change.locator("ins").inner_text() == "Two runs."
    change.get_by_role("button", name="Keep").click()
    page.wait_for_selector(".file-change", state="detached")
    page.locator(".file-line", has_text="The end.").click()
    page.keyboard.type(" Really.")
    page.keyboard.press("Enter")
    page.wait_for_function("document.getElementById('desk-error').textContent === 'That line changed.'")
    page.locator(".file-line", has_text="Report").click()
    page.get_by_role("button", name="Tell Jarvis about it").click()
    page.keyboard.type("Make it shorter")
    page.keyboard.press("Enter")
    page.wait_for_function("window.calls.some(call => call[0] === 'message_task')")
    made = page.evaluate("window.calls.filter(call => ['file', 'message_task'].includes(call[0]) && call[1] !== 'read')")
    assert ["file", "keep", "f1", 4] in made and ["file", "write", "f1", 2, "The end.", "The end. Really."] in made
    assert made[-1] == ["message_task", "task-1", "In “Report.docx”, the line “Report”: Make it shorter"]
    assert not errors
    page.context.close()
