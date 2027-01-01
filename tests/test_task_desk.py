# ruff: noqa: F811  (the imported fixture is used as a test argument)
"""What the user does with a job on the Tasks list: pause it, run it again, give it a file, order
the waiting ones, repeat it, find an old one; what a job cost and the question before a dear one."""
import asyncio
import json

import pytest

from plugins.tasks.desk import estimate, price_question
from plugins.tasks.plugin import similar
from tests.test_first_plugins import (  # noqa: F401
    claude_says,
    jarvis,
    say,
    tasks_with,
    text,
    tool_call,
)


async def until(found, tries=200):
    for _ in range(tries):
        if found():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")


def finished(db, goal, spent, secs, status="done"):
    db.execute("INSERT INTO tasks (goal, status, result, started, finished, checkpoint, scope) "
               "VALUES (?, ?, 'x', 1, 2, ?, '{}')", (goal, status, json.dumps({"spent": spent, "secs": secs})))


async def test_a_paused_job_waits_with_everything_it_knows_and_gives_up_its_place(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [])
    gate, answers = asyncio.Event(), [
        claude_says(tool_call("notes__list_notes", {}), stop_reason="tool_use"), claude_says(text("All read."))]

    async def reply(**request):
        sent.append(request)
        await gate.wait()
        return answers.pop(0)

    plugin.client.beta.messages.create = reply
    await plugin.start({"goal": "Read my hotel notes"})
    job = plugin.latest
    await until(lambda: sent)
    assert await say(jarvis, "Pause the hotel job") == "Paused. It keeps what it has."
    gate.set()
    await until(lambda: job.progress.steps and job.progress.steps[0]["status"] == "ok")
    await asyncio.sleep(0.05)
    assert len(sent) == 1, "after the step it was on, it asks nothing more"
    assert plugin.overview()[0]["status"] == "paused" and plugin.places_taken() == 0
    before = job.worked()
    await asyncio.sleep(0.05)
    assert job.worked() == before, "a pause is not working time"
    assert json.loads(jarvis_checkpoint(plugin, 1))["paused"] is True

    assert await say(jarvis, "Go on with the hotel job") == "Going on with it."
    await asyncio.wait_for(job.running, 5)
    assert plugin.overview()[0]["status"] == "done" and len(sent[-1]["messages"]) == 3


def jarvis_checkpoint(plugin, number):
    return plugin.ctx.store.execute("SELECT checkpoint FROM tasks WHERE id=?", (number,)).fetchone()[0]


async def test_pause_is_only_for_a_working_job(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(text("Done."))])
    await plugin.start({"goal": "Find a hotel"})
    await plugin.latest.running
    assert await plugin.desk.do("pause", "task-1") and await plugin.desk.do("resume", "task-1")
    with pytest.raises(ValueError):
        await plugin.desk.do("plugin")
    assert await say(jarvis, "Pause the music") != "Paused. It keeps what it has."


async def test_an_ended_job_keeps_its_steps_time_and_runs_again_with_new_words(jarvis, monkeypatch):
    plugin, _sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__list_notes", {}), stop_reason="tool_use"), claude_says(text("Read.")),
        claude_says(text("Read again."))])
    await plugin.start({"goal": "Read my notes"})
    await plugin.latest.running
    thread = plugin.thread("task-1")
    assert [(step["title"], step["status"]) for step in thread["steps"]] == [("Read your notes", "ok")]
    assert plugin.overview()[0]["worked"] is not None
    assert await plugin.desk.do("again", "task-1", "Read my notes and count them") == ""
    await plugin.latest.running
    assert [job["goal"] for job in plugin.overview()] == ["Read my notes and count them", "Read my notes"]
    assert await plugin.desk.do("again", "task-9", "x")


async def test_only_the_job_that_got_a_file_may_read_it(jarvis, monkeypatch, tmp_path):
    secret = tmp_path / "budget.txt"
    secret.write_text("Rent 300", encoding="utf-8")
    monkeypatch.setattr("jarvis_plugin_files.default_folders", list)
    read = tool_call("files__read", {"path": str(secret)})
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(text("First.")), claude_says(read, stop_reason="tool_use"), claude_says(text("Rent is 300.")),
        claude_says(read, stop_reason="tool_use"), claude_says(text("I can't read it."))])
    await plugin.start({"goal": "Look at my budget"})
    await plugin.latest.running
    assert await plugin.desk.do("give_file", "task-1", str(secret)) == ""
    await plugin.latest.running
    assert "Rent 300" in json.dumps(sent[2]["messages"][-1]["content"], default=str)
    await plugin.start({"goal": "Look at another thing"})
    await plugin.latest.running
    assert "Rent 300" not in json.dumps(sent[4]["messages"][-1]["content"], default=str)
    assert await plugin.desk.do("give_file", "task-1", str(tmp_path))
    files = jarvis.manager.plugins["files"].plugin
    assert files.given == [], "it is not given to the conversation"


async def test_waiting_jobs_run_in_the_order_they_were_dragged_to(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    monkeypatch.setattr(plugin, "full", lambda: True)
    for goal in ("One", "Two", "Three"):
        await plugin.start({"goal": goal})
    await plugin.desk.do("order", ["task-3", "task-1", "task-2"])
    rows = plugin.ctx.store.execute("SELECT goal FROM tasks ORDER BY priority DESC, id").fetchall()
    assert [goal for (goal,) in rows] == ["Three", "One", "Two"]


async def test_old_jobs_are_found_by_words_and_repeated_on_a_schedule(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    finished(plugin.ctx.store, "Compare laptops", 0.1, 60)
    finished(plugin.ctx.store, "Find a hotel", 0.1, 60)
    assert plugin.overview() == [], "too old for the list"
    assert [job["goal"] for job in await plugin.desk.do("find", "LAPTOPS compare")] == ["Compare laptops"]
    assert await plugin.desk.do("find", "nothing like it") == []
    assert await plugin.desk.do("repeat", "task-1", "08:30", ["mon", "fri"]) == ""
    lines = jarvis.manager.plugins["routines"].plugin.schedule_lines()
    assert len(lines) == 1 and "08:30" in lines[0] and "Compare laptops" in lines[0]
    assert await plugin.desk.do("repeat", "task-1", "08:30", ["someday"])


async def test_the_price_is_guessed_from_jobs_like_it(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    db = plugin.ctx.store
    assert estimate(db, "Compare hotels", similar) is None
    finished(db, "Compare hotels in Rome", 0.40, 300)
    finished(db, "Write a poem", 0.02, 20)
    assert estimate(db, "Anything", similar) is None, "two jobs say nothing about another kind"
    finished(db, "Compare hotels in Vienna", 0.60, 420)
    finished(db, "Compare hotels in Paris", 9.0, 900, status="failed")
    assert estimate(db, "Compare hotels in Prague", similar) == {"dollars": 0.5, "secs": 360, "jobs": 2, "alike": True}
    guess = estimate(db, "Translate the letter", similar)
    assert guess["jobs"] == 3 and not guess["alike"]
    assert price_question({"dollars": 0.5, "secs": 360}, "Compare hotels\nmore") == \
        "“Compare hotels” will probably cost about 50 cents and take 6 minutes. Start it?"


async def test_a_dear_job_starts_only_after_a_yes(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Rome.")), claude_says(text("Cheap."))])
    for city in ("Rome", "Vienna"):
        finished(plugin.ctx.store, f"Compare hotels in {city}", 0.60, 300)
    questions = []

    async def ask(question):
        questions.append(question)

    jarvis.manager.bus.subscribe("ask_yes", ask)
    await plugin.start({"goal": "Compare hotels in Prague"})
    await asyncio.sleep(0.02)
    plugin.pump()
    await asyncio.sleep(0.02)
    assert len(questions) == 1 and "60 cents" in questions[0]["prompt"] and not sent
    assert plugin.overview()[0]["estimate"]["dollars"] == 0.6
    await questions[0]["run"]()
    await plugin.latest.running
    assert plugin.overview()[0]["status"] == "done"

    await plugin.start({"goal": "Compare hotels in Madrid"})
    await asyncio.sleep(0.02)
    questions[1]["declined"]()
    assert plugin.overview()[0]["status"] == "cancelled" and len(sent) == 1
    plugin.ctx.settings.set("ask_above", 0)
    await plugin.start({"goal": "Compare hotels in Oslo"})
    await plugin.latest.running
    assert len(questions) == 2 and len(sent) == 2


# In the window

playwright_api = pytest.importorskip("playwright.sync_api")
from scripts.ui_tour import APPROVAL, JOBS, answers
from tests.desktop_page import chromium, open_page, press, send


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def calls(page, name):
    return page.evaluate("name => window.calls.filter(call => call[0] === name).map(call => call.slice(1))", name)


def test_the_list_says_yes_finds_and_changes_jobs(browser):
    page, errors = open_page(browser, classic=True, width=1440, height=900, answers=answers() | {"task": ""})
    page.wait_for_selector("#desk-list [data-task]")
    box = page.locator("#desk").bounding_box()
    # 14 px around the sheet of glass (--gap)
    assert (box["x"] + box["width"], box["y"], box["height"]) == (1426, 14, 872), "it stands beside the conversation"
    assert page.locator(".main").bounding_box()["y"] == 14
    assert page.locator('#desk-list [data-job="task-12"]').get_attribute("title").startswith("6 min · $0.12")
    send(page, {"type": "approvals", "approvals": [APPROVAL | {"job_id": "task-13", "source": "job"}]})
    page.locator('#desk-list [data-job="task-13"]').get_by_text("See it").click()
    page.locator("#desk-messages .desk-approval").get_by_role("button", name="Yes").click()
    page.click("#desk-back")
    assert calls(page, "answer_approval") == [["a1", True]]

    page.locator('#desk-list [data-job="task-12"]').click(button="right")
    page.locator("#context-menu").get_by_text("Pause").click()
    assert calls(page, "task") == [["pause", "task-12"]]

    if not page.locator('[data-task="task-10"]').is_visible():
        page.click("[data-group=Finished] .group")
    page.click('[data-task="task-10"]')
    page.locator("#desk-tabs").get_by_text("Steps and thinking").click()
    page.wait_for_selector("#desk-messages .step")
    assert "Made a Word document" in page.locator("#desk-messages").inner_text()
    page.locator("#desk-actions").get_by_role("button", name="More").click()
    page.locator("#context-menu").get_by_text("Run again…").click()
    page.wait_for_selector("#desk-send[aria-label='Start it again']")
    assert page.input_value("#desk-input")
    page.fill("#desk-input", "Summarise lecture 10")
    page.click("#desk-send")
    page.wait_for_selector("#desk-list:not([hidden])")
    assert calls(page, "task")[-1] == ["again", "task-10", "Summarise lecture 10"] and not calls(page, "message_task")

    assert not errors


def test_one_place_for_jobs_and_a_panel_keeps_its_width(browser):
    page, errors = open_page(browser, width=1440, height=900, answers=answers() | {"automation": {"jobs": JOBS, "quiet": {
        "available": False, "on": False, "until": None}}})
    press(page, "#activity-button")
    assert page.locator(".queue-job:not([data-approval])").count() == 0
    page.wait_for_function("document.getElementById('job-summary').textContent.startsWith('3 tasks going')")
    before = page.locator("#activity").bounding_box()["width"]
    page.locator("#activity .panel-edge").focus()
    page.keyboard.press("ArrowLeft")
    assert round(page.locator("#activity").bounding_box()["width"]) == round(before) + 20
    assert [round(one[0]["width_activity"]) for one in calls(page, "save_layout")] == [round(before) + 20]
    page.click("#open-tasks")
    assert page.locator("#desk").is_visible() and page.locator("#activity").is_hidden()
    assert not errors
