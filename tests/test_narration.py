# ruff: noqa: F811  (the imported fixture is used as a test argument)
"""Spoken progress of background jobs (roadmap phase 5, slice 7)."""
from plugins.tasks.narration import Narrator, progress_line
from tests.test_first_plugins import jarvis  # noqa: F401


def job(started=0.0, status="working", **extra):
    return {"id": "task-1", "goal": "Research hotels in Cluj under 100 euros for next weekend",
            "status": status, "started": started,
            "plan": [{"text": "Search booking sites", "done": True},
                     {"text": "Compare prices.", "done": False}],
            "counts": {"sources": 3}} | extra


def test_the_line_says_the_job_the_step_and_what_was_found():
    assert progress_line(job()) == ("Still on research hotels in Cluj under 100 euros: "
                                    "compare prices, 3 sources so far.")
    assert progress_line(job(plan=[], counts={})) == "Still on research hotels in Cluj under 100 euros."


def test_at_most_once_a_minute_after_twenty_seconds_and_only_while_quiet():
    now = [10.0]
    narrator = Narrator(lambda: now[0])
    assert narrator.line(job()) is None
    now[0] = 30
    assert narrator.line(job()) is None
    now[0] = 61
    assert narrator.line(job()).startswith("Still on")
    now[0] = 100
    assert narrator.line(job()) is None
    now[0] = 125
    narrator.voice = "speaking"
    assert narrator.line(job()) is None
    narrator.voice = "idle"
    assert narrator.line(job(status="waiting")) is None
    assert narrator.line(job()) is not None


async def test_the_setting_and_private_mode_keep_it_quiet(jarvis, monkeypatch):
    plugin = jarvis.manager.plugins["tasks"].plugin
    plugin.narrator = Narrator(lambda: 1000.0)
    await plugin.narrate(job())
    assert jarvis.announced == ["Still on research hotels in Cluj under 100 euros: compare prices, 3 sources so far."]
    plugin.narrator = Narrator(lambda: 1000.0)
    jarvis.manager.private = True
    await plugin.narrate(job())
    jarvis.manager.private = False
    plugin.ctx.settings.set("spoken_progress", False)
    await plugin.narrate(job())
    assert len(jarvis.announced) == 1
