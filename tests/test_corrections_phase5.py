# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Corrections (roadmap phase 5, slice 5): within a sentence, of the last instant command, and
of a background job that is already running or queued."""
import time

import pytest

from brain.confirm import ConfirmGate
from brain.conversation import Conversation, without_repair
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_first_plugins import jarvis, say, tasks_with  # noqa: F401
from tests.test_windows import FIREFOX, NOTEPAD, desk  # noqa: F401


@pytest.mark.parametrize("said, meant", [
    ("Set a timer for five minutes, no, ten minutes.", "Set a timer for ten minutes"),
    ("Timer for 5 minutes actually 15 minutes", "Timer for 15 minutes"),
    ("What's the weather in Bucharest, actually Cluj?", "What's the weather in Cluj"),
    ("What's the weather in Bucharest, no, Cluj?", "What's the weather in Cluj"),
    ("What's the weather in a place with no rain", "What's the weather in a place with no rain"),
    ("Weather in Paris, no, in Rome", "Weather in Rome"),
])
def test_the_last_correction_in_a_sentence_counts(said, meant):
    assert Conversation().repair(said) == meant


def test_a_bare_i_mean_waits_for_the_rest():
    assert Conversation().repair("No, I mean") == ""


@pytest.mark.parametrize("said, rest", [
    ("No, I meant open YouTube.", "open YouTube."),
    ("I mean, what's your name?", "what's your name?"),
    ("No, I meant I said open YouTube and put some easy music.", "open YouTube and put some easy music."),
    ("Open YouTube", "Open YouTube"),
])
def test_the_new_request_after_i_mean(said, rest):
    assert without_repair(said) == rest


async def test_i_meant_runs_the_instant_command_it_names(manager):
    said = []
    processor = router_processor(manager, ConfirmGate(), said)
    assert await processor.handle("No, I meant lights on", local=True) is True
    assert said == ["Lights are on."]


async def test_the_other_window_after_a_switch(jarvis, desk, monkeypatch):
    desk.open.insert(2, (7, "Notes — Mozilla Firefox", "firefox"))
    assert await say(jarvis, "Switch to Firefox") == "Switched to Mozilla Firefox."
    assert desk.front == FIREFOX
    assert await say(jarvis, "No, the other window") == "Switched to Notes — Mozilla Firefox."
    assert desk.front == 7
    assert await say(jarvis, "The other one") == "Switched to Inbox — Mozilla Firefox."
    plugin = jarvis.manager.plugins["windows"].plugin
    handles, shown, _ = plugin.last_switch
    plugin.last_switch = (handles, shown, time.monotonic() - 120)
    assert await say(jarvis, "The other one") is None
    assert desk.front == FIREFOX != NOTEPAD


def two_jobs(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    monkeypatch.setattr(plugin, "pump", lambda: None)
    for goal in ("Research hotels in Bucharest", "Find flights to Rome in May"):
        plugin.ctx.store.execute("INSERT INTO tasks (goal,status,result,started) "
                                 "VALUES (?,'queued','',?)", (goal, time.time()))
    return plugin


def goal(plugin, number):
    return plugin.ctx.store.execute("SELECT goal FROM tasks WHERE id=?", (number,)).fetchone()[0]


async def test_claude_sees_each_job_with_its_id_and_how_to_change_it(jarvis, monkeypatch):
    context = two_jobs(jarvis, monkeypatch).prompt_context()
    assert "task-1" in context and "task-2" in context and "tasks__change" in context


async def test_a_change_by_task_id_reaches_that_job(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    result = await plugin.change({"job": "task-2", "instruction": "only direct flights"})
    assert not result.is_error and "only direct flights" in goal(plugin, 2)
    assert "only direct flights" not in goal(plugin, 1)


async def test_a_change_by_the_jobs_words_reaches_that_job(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    result = await plugin.change({"job": "the hotels", "instruction": "make it Cluj, under €100"})
    assert result.content == "Changed job 1: make it Cluj, under €100"
    assert "Cluj" in goal(plugin, 1) and "Cluj" not in goal(plugin, 2)


async def test_without_saying_which_of_two_jobs_claude_must_ask(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    result = await plugin.change({"instruction": "make it cheaper"})
    assert result.is_error and result.content == "Which job? Give its task ID."


async def test_words_that_fit_both_jobs_equally_ask_too(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    result = await plugin.change({"job": "research find", "instruction": "in May"})
    assert result.is_error and "Which job" in result.content


async def test_a_finished_job_cannot_be_changed(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    plugin.ctx.store.execute("UPDATE tasks SET status='done' WHERE id=1")
    result = await plugin.change({"job": "task-1", "instruction": "make it Cluj"})
    assert result.is_error and result.content == "No matching active job."


async def test_an_instant_question_leaves_the_job_alone(jarvis, monkeypatch):
    plugin = two_jobs(jarvis, monkeypatch)
    assert (await say(jarvis, "What time is it?")).startswith("It's")
    assert plugin.find_job("hotels") == [(1, "Research hotels in Bucharest")]
