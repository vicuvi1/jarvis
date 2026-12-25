"""Everything that goes wrong inside Jarvis ends up in the table `problems` and in the report."""
import logging
import sys
import threading
import time

import pytest
from loguru import logger

from core import log, problems, retention
from core.db import connect, log_tool_call
from core.mistakes import report, review
from core.settings import Settings
from core.talk_undo import reviews


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


@pytest.fixture
def problem_log(db):
    kept = problems.ProblemLog(db, Settings(db))
    yield kept
    kept.waiting.join()
    logger.remove(kept.sink)
    kept.waiting.put(None)


def saved(problem_log) -> list[dict]:
    problem_log.waiting.join()
    return problems.open_problems(problem_log.db)


def test_the_same_problem_is_one_row_with_a_count(problem_log):
    for number in (12, 13, 14):
        logger.warning(f"Background task {number} ended as failed")
    logger.info("All fine")
    [one] = saved(problem_log)
    assert (one["kind"], one["times"]) == ("warning", 3)
    assert one["what"] == "Background task 14 ended as failed" and "test_the_same" in one["place"]


def test_an_error_keeps_where_it_happened_and_no_secrets(problem_log, db):
    try:
        raise ValueError("ana@example.com could not sign in with sk-abcdefghijklmnop")
    except ValueError:
        logger.exception("Sign-in broke")
    [one] = saved(problem_log)
    assert one["kind"] == "error" and one["what"] == "Sign-in broke (ValueError)"
    assert "test_problems.py" in one["trace"] and "[email]" in one["trace"]
    text = report(db)
    assert "## Problems inside Jarvis: 1" in text and "Sign-in broke" in text
    assert "ana@example.com" not in text and "sk-abc" not in text


def test_a_problem_that_comes_back_after_a_review_is_open_again(problem_log, db):
    problem_log.waiting.join()
    problems.save(db, "error", "voice.edge:run", "No sound")
    problems.save(db, "error", "voice.edge:run", "No sound")
    assert review(db) == 1 and "Nothing new." in report(db)
    problems.save(db, "error", "voice.edge:run", "No sound")
    [one] = problems.open_problems(db)
    assert one["times"] == 1 and one["came_back"]
    assert "CAME BACK" in report(db)


def test_undo_opens_the_reviewed_problems_again(db):
    problems.save(db, "error", "a:b", "Old")
    review(db)
    problems.save(db, "error", "a:b", "New")
    put_back = reviews(db, None)
    review(db)
    put_back()
    assert [one["what"] for one in problems.open_problems(db)] == ["New"]


def test_private_chat_saves_nothing_and_without_history_no_words(problem_log, monkeypatch):
    monkeypatch.setattr(log, "PRIVATE_SESSION", True)
    logger.error("Something private")
    monkeypatch.setattr(log, "PRIVATE_SESSION", False)
    assert saved(problem_log) == []
    problem_log.settings.set("keep_history", False)
    try:
        raise KeyError("call my mother")
    except KeyError:
        logger.exception("Lost: call my mother")
    [one] = saved(problem_log)
    assert one["what"] == "KeyError" and "mother" not in one["trace"] and "test_problems.py" in one["trace"]


def test_a_failed_action_counts_also_outside_a_conversation(db):
    log_tool_call(db, "google", "gmail_search", {}, "error", "offline")
    log_tool_call(db, "google", "gmail_search", {}, "ok")
    [one] = problems.open_problems(db)
    assert (one["kind"], one["place"], one["what"]) == ("action", "google__gmail_search", "offline")


def test_errors_nobody_caught_and_libraries_are_logged(problem_log, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(problems.faulthandler, "enable", lambda file: file.close())
    root = logging.getLogger()
    before = root.handlers[:], root.level
    root.handlers = []
    try:
        problems.catch_everything(tmp_path)
        logging.getLogger("googleapiclient").warning("The token of %s is old", "ana@example.com")
        thread = threading.Thread(target=lambda: 1 / 0)
        thread.start()
        thread.join()
    finally:
        root.handlers, root.level = before
    found = {one["what"]: one for one in saved(problem_log)}
    assert "The token of [email] is old" in found
    assert "ZeroDivisionError" in found["Nobody caught this error (ZeroDivisionError)"]["trace"]


def test_deleting_the_talk_log_text_takes_the_details_too(db, tmp_path):
    problems.save(db, "error", "a:b", "Couldn't send: call my mother", "trace with words")
    plan = retention.plan(db, tmp_path, "talk_log_text")
    retention.delete(db, tmp_path, "talk_log_text", plan["token"])
    [one] = problems.open_problems(db)
    assert one["place"] == "a:b" and "mother" not in one["what"] and not one["trace"]


def test_closing_saves_what_was_just_logged(db):
    kept = problems.ProblemLog(db, Settings(db))
    logger.error("The last words")
    kept.close()
    assert problems.open_problems(db)[0]["what"] == "The last words"
    assert problems.open_problems(db)[0]["last"] <= time.time()


def test_the_window_reports_its_errors_and_shows_the_list():
    playwright = pytest.importorskip("playwright.sync_api")
    from tests.desktop_page import chromium, open_page

    found = [{"kind": "error", "place": "voice.edge:run", "what": "No sound <b>here</b>", "trace": "", "first": 1.0,
              "last": 1_790_000_000.0, "times": 3, "build": "abc", "came_back": 1}]
    with playwright.sync_playwright() as started:
        browser = chromium(started)
        page, _ = open_page(browser, answers={"talk.problems": found})
        page.evaluate("setTimeout(() => { throw new Error('broken button'); }, 0); void Promise.reject(new Error('lost answer'))")
        page.wait_for_function("window.calls.filter(call => call[0] === 'page_error').length >= 2")
        told = " ".join(page.evaluate("window.calls.filter(call => call[0] === 'page_error').map(call => call[1])"))
        assert "broken button" in told and "lost answer" in told
        page.evaluate("openTalkLog().then(() => showTalkTab('mistakes'))")
        line = page.locator("#inner-problems li")
        line.wait_for()
        assert "voice.edge:run, 3 times" in line.text_content() and "came back after your review" in line.text_content()
        assert "<b>here</b>" in line.text_content()
        browser.close()
