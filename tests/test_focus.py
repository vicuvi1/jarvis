# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
import time

from tests.test_first_plugins import jarvis, say  # noqa: F401


def focus_with(jarvis, monkeypatch):
    """The focus plugin with its background loop stopped and media control faked (nothing
    really plays). Returns the plugin, the watchers plugin and the media actions pressed."""
    focus = jarvis.manager.plugins["focus"].plugin
    focus.task.cancel()
    watchers = jarvis.manager.plugins["watchers"].plugin
    pressed = []

    async def control(action):
        pressed.append(action)
        return "Playing."

    monkeypatch.setattr(jarvis.manager.plugins["media"].plugin, "control", control)
    return focus, watchers, pressed


async def test_focus_turns_do_not_disturb_on_and_ends_with_what_was_held_back(
        jarvis, monkeypatch):
    focus, watchers, pressed = focus_with(jarvis, monkeypatch)
    reply = await say(jarvis, "Focus for 45 minutes")
    assert reply.startswith("Focus on for 45 minutes, until ")
    assert 44 * 60 < watchers.disturb_until() - time.time() <= 45 * 60
    assert pressed == []
    assert (await say(jarvis, "How long is left on my focus?")).startswith("45 minutes left")
    assert (await say(jarvis, "Start a focus session")).startswith("You're already focusing")

    watchers.ctx.store.execute("INSERT INTO missed VALUES (?, ?)",
                               (time.time(), "New email from Ana: Report."))
    await focus.end_if_due(time.time() + 60)
    assert jarvis.announced == []
    await focus.end_if_due(time.time() + 45 * 60 + 1)
    assert jarvis.announced == ["Focus time is over. While you focused: New email from Ana: Report."]
    assert focus.until() is None
    assert await say(jarvis, "What did I miss?") == "Nothing: no meetings or important email while I was quiet."


async def test_stop_focusing_ends_early_and_turns_do_not_disturb_off(jarvis, monkeypatch):
    focus, watchers, pressed = focus_with(jarvis, monkeypatch)
    await jarvis.manager.update_setting("focus", "music", True)
    reply = await say(jarvis, "Focus for an hour")
    assert reply.startswith("Focus on for 1 hour, until ") and pressed == ["play"]
    assert await say(jarvis, "Stop focusing") == "Focus ended. Nothing came in meanwhile."
    assert watchers.disturb_until() == 0.0 and focus.until() is None
    await focus.end_if_due(time.time() + 2 * 3600)
    assert jarvis.announced == []
    assert await say(jarvis, "Stop focusing") == "You're not in a focus session."


async def test_focus_uses_the_default_length_and_refuses_too_long(jarvis, monkeypatch):
    focus_with(jarvis, monkeypatch)
    assert (await say(jarvis, "Start focusing")).startswith("Focus on for 45 minutes")
    await say(jarvis, "Focus off")
    assert (await say(jarvis, "Focus for 20 hours")).startswith("That's too long")
    assert (await say(jarvis, "Focus for 90 minutes")).startswith(
        "Focus on for 1 hour 30 minutes")


def test_minutes_text():
    from plugins.focus.plugin import minutes_text

    assert minutes_text(0) == "less than a minute"
    assert minutes_text(1) == "1 minute"
    assert minutes_text(125) == "2 hours 5 minutes"
