"""Dot (the Ink look) reacts to the owner through the talk button's own gesture, hops onto a
step once, doesn't celebrate what went wrong, and "What did you just do?" tells the last finished
operation. The real page in Chromium, with a real mouse at real coordinates (never dispatchEvent
on the picture), and ui/recent.py with made-up saved data."""
import sqlite3
import time
from types import SimpleNamespace

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, open_page, send
from ui.recent import NOTHING, last_activity, without_paths

WIDTHS = [(800, 800, 1.0), (1154, 800, 1.0), (1440, 800, 1.0), (640, 400, 2.0)]  # the last: 1280x800 at 200 % text


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def ink(browser, **how):
    page, errors = open_page(browser, **how)
    page.set_default_timeout(4000)
    page.evaluate("chooseLook('ink')")
    page.wait_for_timeout(50)
    return page, errors


def dot_centre(page) -> tuple[float, float]:
    box = page.locator("#hero .ink-face").bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def mic_calls(page) -> list[str]:
    return page.evaluate("window.calls.map(call => call[0]).filter(name => ['press', 'release'].includes(name))")


def dot_has(page, name: str) -> bool:
    return page.evaluate("name => document.querySelector('#hero .ink-face').classList.contains(name)", name)


@pytest.mark.parametrize("width, height, scale", WIDTHS)
def test_a_tap_where_dot_is_reaches_the_talk_button_and_dot_blinks(browser, width, height, scale):
    page, errors = ink(browser, width=width, height=height, scale=scale)
    x, y = dot_centre(page)
    assert 0 <= x <= width and 0 <= y <= height
    under = page.evaluate("([x, y]) => document.elementFromPoint(x, y).id", [x, y])
    assert under == "talk"  # the picture takes no pointer: the one accessible talk target does
    assert page.evaluate("getComputedStyle(document.querySelector('#hero .ink-face')).pointerEvents") == "none"
    assert page.get_attribute("#hero .ink-face", "aria-hidden") == "true"
    assert page.get_attribute("#talk", "aria-label") == "Hold to talk"
    page.evaluate("window.calls.length = 0")
    page.mouse.move(x, y)
    page.mouse.down()
    assert dot_has(page, "ink-held")
    page.wait_for_timeout(60)
    page.mouse.up()
    assert dot_has(page, "ink-poke") and not dot_has(page, "ink-held")
    assert mic_calls(page) == ["press"]  # the existing gesture: one recording, latched by the quick tap
    page.wait_for_timeout(700)
    assert not dot_has(page, "ink-poke")
    page.mouse.down()  # the second tap ends it, as before
    page.mouse.up()
    assert mic_calls(page) == ["press", "release"]
    assert not errors
    page.context.close()


def test_a_hold_listens_once_and_leans_in_without_a_blink(browser):
    page, errors = ink(browser, width=1154, height=800)
    x, y = dot_centre(page)
    page.evaluate("window.calls.length = 0")
    page.mouse.move(x, y)
    page.mouse.down()
    send(page, {"type": "status", "value": "listening"})
    page.wait_for_timeout(450)  # longer than a tap
    assert dot_has(page, "ink-held") and page.locator("body[data-state=listening]").count()
    page.mouse.move(x + 300, y + 200)  # the pointer leaves the button while held: still held
    assert dot_has(page, "ink-held")
    page.mouse.up()
    assert not dot_has(page, "ink-held") and not dot_has(page, "ink-poke")
    assert mic_calls(page) == ["press", "release"]
    assert not errors
    page.context.close()


def test_a_cancelled_touch_a_lost_window_and_escape_let_dot_go(browser):
    page, errors = ink(browser, width=1154, height=800)
    x, y = dot_centre(page)
    session = page.context.new_cdp_session(page)
    point = [{"x": x, "y": y}]
    session.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": point})
    assert dot_has(page, "ink-held")
    session.send("Input.dispatchTouchEvent", {"type": "touchCancel", "touchPoints": []})
    assert not dot_has(page, "ink-held") and not dot_has(page, "ink-poke")

    page.mouse.move(x, y)
    page.mouse.down()
    assert dot_has(page, "ink-held")
    page.evaluate("window.dispatchEvent(new Event('blur'))")  # another window comes to the front
    assert not dot_has(page, "ink-held")
    page.mouse.up()
    page.mouse.down()
    page.mouse.up()

    page.mouse.down()
    page.keyboard.press("Escape")
    assert not dot_has(page, "ink-held")
    page.mouse.up()
    assert not errors
    page.context.close()


def test_the_keyboard_talks_through_the_same_button(browser):
    page, errors = ink(browser, width=1154, height=800)
    page.evaluate("window.calls.length = 0")
    page.focus("#talk")
    page.keyboard.press("Enter")
    assert dot_has(page, "ink-poke") and mic_calls(page) == ["press"]
    page.keyboard.press("Enter")
    assert mic_calls(page) == ["press", "release"]
    assert page.evaluate("document.querySelector('#hero .ink-face').tabIndex") == -1  # one target, not two
    assert not errors
    page.context.close()


def test_muted_failed_and_listening_look_different_and_a_muted_dot_is_not_pressed(browser):
    page, errors = ink(browser, width=1154, height=800, reduced=True)
    look = "(() => { const s = getComputedStyle(document.querySelector('#hero .ink-face')); return [s.opacity, s.backgroundColor, s.boxShadow].join('|'); })()"
    seen = {}
    send(page, {"type": "status", "value": "listening"})
    seen["listening"] = page.evaluate(look)
    send(page, {"type": "status", "value": "error"})
    seen["error"] = page.evaluate(look)
    send(page, {"type": "status", "value": "idle"})
    seen["idle"] = page.evaluate(look)
    send(page, {"type": "muted", "value": True}, {"type": "status", "value": "idle"})
    seen["muted"] = page.evaluate(look)
    assert len(set(seen.values())) == 4, seen
    assert page.locator("body[data-state=muted]").count() and page.is_disabled("#talk")
    page.evaluate("window.calls.length = 0")
    x, y = dot_centre(page)
    page.mouse.click(x, y)
    assert mic_calls(page) == [] and not dot_has(page, "ink-held") and not dot_has(page, "ink-poke")
    assert not errors
    page.context.close()


def step_animation(page) -> str:
    return page.eval_on_selector(".work-card.now .step.running", "n => getComputedStyle(n, '::before').animationName")


def work_with(*steps, status="working", secs=1):
    return {"type": "work", "work": {"kind": "now", "id": 42, "status": status, "goal": "Review", "secs": secs,
                                     "steps": list(steps)}}


def test_dot_hops_onto_a_step_once_however_often_it_is_drawn(browser):
    page, errors = ink(browser, width=1154, height=800)
    send(page, {"type": "user", "text": "Check the voice pipeline"}, {"type": "status", "value": "thinking"})
    read = {"id": "a", "status": "running", "title": "Read a file", "detail": "voice/engine.py", "secs": 0}
    send(page, work_with(read))
    assert "ink-hop" in step_animation(page)
    for secs in (1.2, 2.4, 3.6):  # the same step, only its time moved on
        send(page, work_with(read | {"secs": secs}, secs=secs))
        assert "ink-hop" not in step_animation(page) and "ink-read" in step_animation(page)
        assert page.inner_text(".step.running .ink-file") == "engine.py"
    search = {"id": "b", "status": "running", "title": "Search the web", "detail": "", "secs": 0}
    send(page, work_with(read | {"status": "ok"}, search))
    assert "ink-hop" in step_animation(page)  # the next step: one hop
    send(page, work_with(read | {"status": "ok"}, search | {"secs": 2}))
    assert "ink-hop" not in step_animation(page) and "ink-search" in step_animation(page)
    assert not errors
    page.context.close()


def test_without_motion_the_file_and_the_status_stay(browser):
    page, errors = ink(browser, width=1154, height=800, reduced=True)
    x, y = dot_centre(page)
    page.mouse.click(x, y)  # a tap still works; nothing has to move
    assert mic_calls(page)[-1] == "press"
    assert page.evaluate("getComputedStyle(document.querySelector('#hero .ink-face')).animationName") == "none"
    page.mouse.click(x, y)
    send(page, {"type": "user", "text": "Check"}, {"type": "status", "value": "thinking"})
    read = {"id": "a", "status": "running", "title": "Read a file", "detail": "voice/engine.py", "secs": 0}
    send(page, work_with(read), work_with(read | {"secs": 2}))
    assert step_animation(page) == "none"
    assert page.inner_text(".step.running .ink-file") == "engine.py"
    assert "Read a file" in page.inner_text(".step.running .step-head")
    assert not errors
    page.context.close()


def answer(page, *before_the_end):
    send(page, {"type": "user", "text": "Do it"}, {"type": "status", "value": "thinking"}, *before_the_end,
         {"type": "assistant", "text": "Here you are."}, {"type": "assistant_end"})
    return page.locator(".message.jarvis.ink-land").count()


def test_only_an_answer_that_ended_well_lands_with_a_flourish(browser):
    page, errors = ink(browser, width=1154, height=800)
    assert answer(page) == 1
    page.wait_for_timeout(900)
    failed = {"id": "a", "status": "error", "title": "Send an email", "detail": "No connection", "reason": "offline"}
    assert answer(page, work_with(failed, status="failed")) == 0
    stopped = {"id": "a", "status": "unknown", "title": "Send an email", "detail": ""}
    assert answer(page, work_with(stopped, status="uncertain")) == 0
    assert answer(page, {"type": "status", "value": "error"}) == 0
    assert not errors
    page.context.close()


TASK = {"title": "Compare three laptops", "when": 1798370000, "result": "Done: a table with prices",
        "open": {"kind": "task", "id": 7}}


def open_recent(browser, found, **how):
    page, errors = ink(browser, width=1154, height=800, answers={"recent": found} if found is not None else {}, **how)
    page.click("#ink-actions")
    page.get_by_role("menuitem", name="What did you just do?").click()
    page.wait_for_selector("#recent-card:popover-open")
    return page, errors


def test_what_did_you_just_do_shows_the_last_finished_task_and_opens_it(browser):
    page, errors = open_recent(browser, TASK)
    assert page.inner_text("#recent-title") == "Compare three laptops"
    assert page.inner_text("#recent-result") == "Done: a table with prices"
    assert page.get_attribute("#recent-when", "datetime").startswith("2026-12-2")
    assert page.inner_text("#recent-when").strip()
    assert page.inner_text("#recent-open") == "Open the task" and page.locator("#recent-open:focus").count()
    page.click("#recent-open")
    calls = page.evaluate("window.calls")
    assert ["look_at_task", "7"] in calls and ["task_thread", "7"] in calls  # the task's own thread is asked for
    assert page.is_hidden("#recent-card")
    assert not errors
    page.context.close()


def test_a_review_leads_to_since_you_left_in_growth(browser):
    review = {"title": "Reviewed Jarvis", "when": 1798370000, "result": "Finished, but not everything was checked",
              "open": {"kind": "growth", "id": "run-9"}}
    page, errors = open_recent(browser, review)
    assert page.inner_text("#recent-open") == "See it in Growth"
    page.click("#recent-open")
    page.wait_for_selector("#growth:visible")
    assert page.evaluate("window.calls.some(call => call[0] === 'growth' && call[1] === 'overview')")
    assert page.is_hidden("#recent-card")
    assert not errors
    page.context.close()


@pytest.mark.parametrize("found", [None, NOTHING])
def test_nothing_recorded_says_so(browser, found):
    page, errors = open_recent(browser, found)
    assert page.inner_text("#recent-title") == "No recorded activity"
    assert page.is_hidden("#recent-open") and page.is_hidden("#recent-result") and page.is_hidden("#recent-when")
    page.keyboard.press("Escape")
    assert page.is_hidden("#recent-card") and page.locator("#ink-actions:focus").count()
    assert not errors
    page.context.close()


def test_private_chat_never_asks_the_pc_what_it_did(browser):
    page, errors = ink(browser, width=1154, height=800, answers={"recent": TASK})
    send(page, {"type": "private", "enabled": True})
    page.evaluate("state.private = true; window.calls.length = 0")
    page.evaluate("showRecent()")
    assert page.inner_text("#recent-title") == "No recorded activity"
    assert not page.evaluate("window.calls.some(call => call[0] === 'recent')")
    assert not errors
    page.context.close()


# ui/recent.py with saved data

def app_with(tmp_path, *, private=False, tasks=(), runs=(), tools=()):
    main = sqlite3.connect(tmp_path / "main.db", isolation_level=None)
    main.execute("CREATE TABLE tool_calls (id INTEGER PRIMARY KEY, ts REAL, plugin TEXT, tool TEXT, args TEXT, status TEXT)")
    main.executemany("INSERT INTO tool_calls (ts, plugin, tool, args, status) VALUES (?, ?, ?, ?, ?)", tools)
    jobs = sqlite3.connect(tmp_path / "tasks.db", isolation_level=None)
    jobs.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, goal TEXT, status TEXT, result TEXT, finished REAL)")
    jobs.executemany("INSERT INTO tasks (goal, status, result, finished) VALUES (?, ?, ?, ?)", tasks)
    growth = sqlite3.connect(tmp_path / "growth.db", isolation_level=None)
    growth.execute("CREATE TABLE runs (run_id TEXT, kind TEXT, outcome TEXT, finished REAL)")
    growth.executemany("INSERT INTO runs VALUES (?, ?, ?, ?)", runs)
    plugins = {"tasks": SimpleNamespace(ctx=SimpleNamespace(store=jobs)),
               "growth": SimpleNamespace(ctx=SimpleNamespace(store=growth))}
    return SimpleNamespace(manager=SimpleNamespace(private=private), db=main, plugin=plugins.get)


def test_the_newest_finished_thing_wins_and_says_how_it_ended(tmp_path):
    now = time.time()
    app = app_with(tmp_path, tasks=[("Compare three laptops", "done", "A table.", now - 300),
                                    ("Still going", "working", "", None)],
                   runs=[("run-1", "review", "incomplete", now - 60), ("run-2", "review", None, None)],
                   tools=[(now - 900, "timers", "set_timer", '{"secret": 1}', "ok"),
                          (now - 5, "google", "gmail_send", "{}", "asked for a yes")])
    found = last_activity(app)
    assert found == {"title": "Reviewed Jarvis", "when": now - 60, "result": "Finished, but not everything was checked",
                     "open": {"kind": "growth", "id": "run-1"}}
    app.plugin("growth").ctx.store.execute("DELETE FROM runs")
    found = last_activity(app)
    assert found["title"] == "Compare three laptops" and found["result"] == "Done: A table."
    assert found["open"] == {"kind": "task", "id": 1}
    app.plugin("tasks").ctx.store.execute("DELETE FROM tasks")
    found = last_activity(app)  # a question that only waits for a yes is not something done
    assert found["when"] == now - 900 and found["result"] == "Done" and found["open"] is None
    assert "secret" not in str(found) and "set_timer" not in str(found)


def test_nothing_saved_or_private_is_no_recorded_activity(tmp_path):
    assert last_activity(app_with(tmp_path)) == NOTHING
    (tmp_path / "p").mkdir()
    private = app_with(tmp_path / "p", private=True, tasks=[("Secret job", "done", "x", time.time())])
    assert last_activity(private) == NOTHING and NOTHING["text"] == "No recorded activity"


@pytest.mark.parametrize("text, shown", [
    (r"Saved to C:\Users\victor\Documents\Jarvis\Laptops.xlsx.", "Saved to Laptops.xlsx."),
    ("Wrote /home/victor/notes/plan.md and /tmp/x/y.txt", "Wrote plan.md and y.txt"),
    (r"See \\nas\share\report.pdf", "See report.pdf"),
    ("Three options,\n  all under 900.", "Three options, all under 900."),
    ("9/11 and 24/7 stay", "9/11 and 24/7 stay"),
])
def test_a_result_never_shows_a_path_of_this_pc(text, shown):
    assert without_paths(text) == shown


def test_a_failed_task_shows_no_result_text_and_long_ones_are_cut(tmp_path):
    now = time.time()
    app = app_with(tmp_path, tasks=[("Book it", "failed", r"Traceback in C:\Users\victor\app.py line 3", now)])
    assert last_activity(app)["result"] == "Failed"
    assert len(without_paths("word " * 100)) <= 160
