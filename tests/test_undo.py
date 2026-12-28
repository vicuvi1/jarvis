import sys
import time

from tests.test_first_plugins import (  # noqa: F401
    FakeSpeakers,
    confirm,
    jarvis,
    say,
    selection_with,
)

STEPS = [{"tool": "notes__add_note", "args": {"text": "focus"}}]


def undo_plugin(jarvis):  # noqa: F811
    return jarvis.manager.plugins["undo"].plugin


async def test_nothing_to_undo_is_said(jarvis):  # noqa: F811
    assert await say(jarvis, "Undo that.") == "There is nothing to undo."
    result = await jarvis.manager.run_tool("undo__last", {})
    assert result.content.startswith("Nothing can be undone")


async def test_volume_and_mute_are_undone_through_a_yes_and_only_once(jarvis):  # noqa: F811
    jarvis.manager.app_settings.set("confirm_simple", True)
    FakeSpeakers.level, FakeSpeakers.muted = 0.5, 0
    assert await say(jarvis, "Set the volume to 80") == "Set the volume to 80 percent? Say yes or no."
    assert await confirm(jarvis) == "Volume 80."
    assert await say(jarvis, "Undo that") is None
    assert round(FakeSpeakers.level * 100) == 80
    told = await jarvis.manager.run_tool("undo__last", {})
    number = jarvis.manager.plugins["system"].plugin.undo_number
    assert told.content == ('Not undone yet. To undo it, call system__restore_speakers with '
                            f'{{"undo": {number}}} now. The app asks the user for a yes.')
    assert round(FakeSpeakers.level * 100) == 80
    assert (await jarvis.manager.run_safe_tool("system__restore_speakers",
                                               {"undo": number})).is_error
    assert round(FakeSpeakers.level * 100) == 80
    assert await say(jarvis, "Undo") == "There is nothing to undo."

    assert await say(jarvis, "Mute") == "Mute the speakers? Say yes or no."
    assert await confirm(jarvis) == "Muted."
    assert await say(jarvis, "Take that back") is None
    told = await jarvis.manager.run_tool("undo__last", {})
    assert "system__restore_speakers" in told.content and FakeSpeakers.muted == 1
    assert await say(jarvis, "Take that back") == "There is nothing to undo."


async def test_only_the_newest_action_is_kept_and_it_expires(jarvis):  # noqa: F811
    jarvis.manager.app_settings.set("confirm_simple", True)
    FakeSpeakers.level, FakeSpeakers.muted = 0.5, 0
    await say(jarvis, "Volume up")
    await confirm(jarvis)
    await say(jarvis, "Mute")
    await confirm(jarvis)
    told = await jarvis.manager.run_tool("undo__last", {})
    assert '"undo": 2' in told.content
    assert round(FakeSpeakers.level * 100) == 60 and FakeSpeakers.muted == 1

    FakeSpeakers.muted = 0
    await say(jarvis, "Volume up")
    await confirm(jarvis)
    undo_plugin(jarvis).step_at = time.monotonic() - 301
    assert await say(jarvis, "Undo that") == "There is nothing to undo."
    assert round(FakeSpeakers.level * 100) == 70


async def test_do_not_disturb_goes_back_to_how_it_was(jarvis):  # noqa: F811
    watchers = jarvis.manager.plugins["watchers"].plugin
    await say(jarvis, "Do not disturb")
    assert await say(jarvis, "Undo that") == "Undone: do not disturb is off again."
    assert watchers.disturb_until() == 0.0

    await say(jarvis, "Do not disturb for 2 hours")
    await say(jarvis, "Do not disturb off")
    assert undo_plugin(jarvis).step["args"] == {"on": True, "minutes": 120}
    assert await say(jarvis, "Undo that") == "Undone: do not disturb is on again."
    assert 119 * 60 < watchers.disturb_until() - time.time() <= 120 * 60


async def test_undoing_a_note_needs_a_yes_so_it_goes_through_claude(jarvis):  # noqa: F811
    notes = jarvis.manager.plugins["notes"].plugin
    assert await say(jarvis, "Note: buy milk") == "Noted."
    assert await say(jarvis, "Undo that") is None
    assert notes.count() == 1
    told = await jarvis.manager.run_tool("undo__last", {})
    note_id = notes.newest(1)[0][0]
    assert told.content == (f'Not undone yet. To undo it, call notes__delete_note with '
                            f'{{"id": {note_id}}} now. The app asks the user for a yes.')
    assert notes.count() == 1
    assert jarvis.manager.tools()["notes__delete_note"][1].risk == "confirm"
    assert (await jarvis.manager.run_safe_tool("notes__delete_note", {"id": note_id})).is_error
    assert await say(jarvis, "Undo that") == "There is nothing to undo."


async def test_a_new_timer_offers_its_cancel_which_asks(jarvis):  # noqa: F811
    await say(jarvis, "Set a timer for five minutes")
    timers = jarvis.manager.plugins["timers"].plugin
    step = undo_plugin(jarvis).step
    assert step["tool"] == "timers__cancel" and step["args"] == {"id": timers.alarms()[0][0]}
    assert await say(jarvis, "Undo that") is None
    assert len(timers.alarms()) == 1
    assert jarvis.manager.tools()["timers__cancel"][1].risk == "confirm"


async def test_protocol_saved_replaced_and_deleted_offer_the_opposite(jarvis):  # noqa: F811
    run, undo = jarvis.manager.run_tool, undo_plugin(jarvis)
    await run("protocols__save", {"name": "Work mode", "steps": STEPS})
    assert undo.step["tool"] == "protocols__delete" and undo.step["args"] == {"name": "work mode"}

    louder = [{"tool": "notes__add_note", "args": {"text": "focus harder"}}]
    await run("protocols__save", {"name": "work mode", "steps": louder})
    assert undo.step["tool"] == "protocols__save"
    assert undo.step["args"] == {"name": "work mode", "steps": STEPS}

    await run("protocols__delete", {"name": "work mode"})
    assert undo.step["args"] == {"name": "work mode", "steps": louder}
    assert await say(jarvis, "Undo that") is None
    told = await run("undo__last", {})
    assert "call protocols__save with" in told.content
    tools = jarvis.manager.tools()
    assert tools["protocols__save"][1].risk == tools["protocols__delete"][1].risk == "confirm"
    await run("protocols__delete", {"name": "nothing here"})
    assert undo.step is None


async def test_replaced_text_is_undone_with_ctrl_z_in_the_same_window_once(
        jarvis, monkeypatch):  # noqa: F811
    app = selection_with(jarvis, monkeypatch, "give me the report now")
    module = sys.modules[type(jarvis.manager.plugins["selection"].plugin).__module__]
    pressed = []
    paste = module.press_ctrl
    monkeypatch.setattr(module, "press_ctrl",
                        lambda letter: pressed.append(letter) if letter == "z" else paste(letter))
    run = jarvis.manager.run_tool
    assert jarvis.manager.tools()["selection__undo_replace"][1].risk == "safe"
    assert (await run("selection__undo_replace", {})).is_error

    await run("selection__read", {})
    await run("selection__replace", {"text": "Could you send me the report?"})
    app["window"] = 7
    assert await say(jarvis, "Undo that") == "I couldn't undo that."
    assert pressed == []

    app["window"] = 42
    await run("selection__read", {})
    await run("selection__replace", {"text": "Could you send me the report?"})
    assert await say(jarvis, "Undo that") == "Undone: the old text is back."
    assert pressed == ["z"]
    assert (await run("selection__undo_replace", {})).is_error and pressed == ["z"]

    await run("selection__read", {})
    await run("selection__replace", {"text": "again"})
    module.keys_released = lambda: False
    held = await run("selection__undo_replace", {})
    assert held.is_error and pressed == ["z"]
