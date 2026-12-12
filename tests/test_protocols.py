"""Protocols: the user's own steps. No test here touches the real mouse or keyboard."""
import sys
from types import SimpleNamespace

import pytest

from core.plugin import ToolResult
from plugins.protocols import hands
from plugins.protocols.hands import CantDo
from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401
from ui.protocols import ProtocolPage

SPOT = {"x": 10, "y": 20, "width": 800, "height": 600, "program": "notes", "title": "Notes",
        "maximized": False}


def click(label: str) -> dict:
    return {"do": "click", "spot": SPOT, "label": label}


@pytest.fixture
def pc(jarvis, monkeypatch):  # noqa: F811
    """The protocols plugin on a pretend PC, which writes down everything done to it."""
    plugin = jarvis.manager.plugins["protocols"].plugin
    module = sys.modules[type(plugin).__module__]
    pc = SimpleNamespace(plugin=plugin, module=module, jarvis=jarvis, did=[], asked=[],
                         mouse=(0, 0), esc=False, name_there="", front=(1, "Notes"),
                         password=False, tool_error="", after=lambda what: None)

    def do(what):
        pc.did.append(what)
        pc.after(what)

    def click_there(x, y, button):
        pc.mouse = (x, y)
        do(f"click {button}")

    async def run_tool(name, args):
        do(f"{name} {next(iter(args.values()))}")
        return ToolResult(pc.tool_error or "ok", is_error=bool(pc.tool_error))

    async def on_ask(question):
        pc.asked.append(question)

    for name, fake in {
        "mouse_position": lambda: pc.mouse, "is_down": lambda key: pc.esc,
        "go_to": lambda spot: (spot["x"], spot["y"]), "click": click_there,
        "name_at": lambda x, y: pc.name_there, "in_password_field": lambda: pc.password,
        "press": lambda keys: do(f"press {keys}"), "type_piece": lambda text: do(f"type {text}"),
        "bring_to_front": lambda window: do(f"front {window}"),
    }.items():
        monkeypatch.setattr(hands, name, fake)
    monkeypatch.setattr(module, "window_in_front", lambda: pc.front)
    monkeypatch.setattr(module, "MOUSE_STILL_SECS", 0)
    monkeypatch.setattr(module, "BETWEEN_STEPS_SECS", 0)
    monkeypatch.setattr(plugin.ctx, "run_tool", run_tool)
    jarvis.manager.bus.subscribe("ask_yes", on_ask)
    return pc


async def run(pc, *steps):
    pc.plugin.save("work", list(steps))
    pc.plugin.start("work")
    await pc.plugin.running


async def test_steps_run_in_order(pc):
    await run(pc, {"do": "open_app", "name": "Code"}, {"do": "open_site", "url": "github.com"},
              click("New note"), {"do": "type", "text": "Hello"}, {"do": "keys", "keys": "Ctrl + S"},
              {"do": "wait", "seconds": 0})
    assert pc.did == ["system__open_app Code", "system__open_website https://github.com",
                      "click left", "type Hello", "press ctrl+s"]
    assert pc.jarvis.announced == ["Work: done."]
    assert pc.plugin.find("work")["last_result"] == "done"


async def test_a_protocol_with_clicks_asks_once_by_voice_and_shows_its_steps(pc):
    pc.plugin.save("Work protocol", [click("New note")])
    assert "Start the work protocol?" in await say(pc.jarvis, "start the work protocol")
    assert pc.jarvis.gate.pending.preview == "1. Click “New note” in Notes"
    assert pc.did == []
    assert await confirm(pc.jarvis) == "Starting work."
    await pc.plugin.running
    assert pc.did == ["click left"]


async def test_without_clicks_it_starts_at_once(pc):
    pc.plugin.save("movie night", [{"do": "volume", "level": 60}])
    for words in ("movie night protocol", "start movie night", "Movie night.", "protocol movie night"):
        assert await say(pc.jarvis, words) == "Starting movie night."
        await pc.plugin.running


async def test_a_short_name_alone_or_a_deleted_one_starts_nothing(pc):
    pc.plugin.save("work", [{"do": "volume", "level": 10}])
    assert await say(pc.jarvis, "work") is None
    pc.plugin.delete(pc.plugin.find("work")["id"])
    assert await say(pc.jarvis, "work protocol") is None


async def test_the_first_failing_step_stops_everything(pc):
    pc.tool_error = "I can't find Code."
    await run(pc, {"do": "open_app", "name": "Code"}, {"do": "type", "text": "secret plans"})
    assert pc.did == ["system__open_app Code"]
    assert pc.jarvis.announced == ["Work stopped at step 1, Open Code. I can't find Code."]


@pytest.mark.parametrize(("change", "reason"), [
    (lambda pc: setattr(pc, "mouse", (500, 500)), "You moved the mouse."),
    (lambda pc: setattr(pc, "esc", True), "You pressed Esc."),
])
async def test_the_user_takes_over(pc, change, reason):
    pc.after = lambda what: change(pc)
    await run(pc, click("New note"), {"do": "type", "text": "Hello"})
    assert pc.did == ["click left"]
    assert pc.jarvis.announced == [f"Stopped. {reason}"]


async def test_saying_stop_ends_it(pc):
    pc.plugin.save("work", [{"do": "wait", "seconds": 60}])
    pc.plugin.start("work")
    while not pc.plugin.guard:
        await pc.module.asyncio.sleep(0)
    await pc.jarvis.manager.bus.publish("heard", "Stop it, please.")
    await pc.plugin.running
    assert "You said stop" in pc.plugin.find("work")["last_result"]


@pytest.mark.parametrize("step", [
    click("Send"), click("Buy now"), {"do": "keys", "keys": "ctrl+enter"},
    {"do": "keys", "keys": "delete"}, {"do": "volume", "level": 5, "ask": True}])
async def test_risky_steps_need_their_own_yes(pc, step):
    await run(pc, {"do": "wait", "seconds": 0}, step, {"do": "type", "text": "after"})
    assert pc.did == []
    [question] = pc.asked
    assert question["prompt"].startswith("Work, step 2:")
    await question["run"]()
    await pc.plugin.running
    assert len(pc.did) == 3
    assert pc.did[0] == "front 1"
    assert pc.did[-1] == "type after"


async def test_the_real_name_of_the_button_counts_not_the_saved_one(pc):
    pc.name_there = "Delete account"
    await run(pc, click("the blue one"))
    assert pc.did == []
    assert len(pc.asked) == 1


async def test_enter_in_a_chat_window_asks(pc):
    await run(pc, {"do": "keys", "keys": "enter"})
    assert pc.did == ["press enter"]
    pc.front = (2, "WhatsApp")
    pc.plugin.start("work")
    await pc.plugin.running
    assert len(pc.asked) == 1


async def test_never_types_into_a_password_field(pc):
    pc.password = True
    await run(pc, {"do": "type", "text": "hunter2"})
    assert pc.did == []
    assert "password" in pc.jarvis.announced[0]


async def test_stops_typing_when_another_window_comes_up(pc):
    pc.after = lambda what: setattr(pc, "front", (9, "Popup"))
    await run(pc, {"do": "type", "text": "a long text that needs more than one piece"})
    assert len(pc.did) == 1


@pytest.mark.parametrize("step", [
    {"do": "format_disk"}, {"do": "open_site", "url": "http://example.com"},
    {"do": "open_site", "url": "file:///c:/x"}, {"do": "click", "label": "x"}, click(""),
    {"do": "keys", "keys": "ctrl+banana"}, {"do": "wait", "seconds": 9999},
    {"do": "wait", "seconds": "nan"}, {"do": "arrange", "how": "sideways"},
    {"do": "type", "text": "x" * 2001}])
def test_wrong_steps_are_not_saved(pc, step):
    with pytest.raises(CantDo, match="Step 1"):
        pc.plugin.save("work", [step])
    assert pc.plugin.all() == []


def test_names_are_unique_and_a_change_keeps_the_rest(pc):
    pc.plugin.save("work", [{"do": "wait", "seconds": 1}])
    with pytest.raises(CantDo, match="already"):
        pc.plugin.save("Work protocol", [{"do": "wait", "seconds": 1}])
    pc.plugin.save("office", [{"do": "wait", "seconds": 2}], pc.plugin.find("work")["id"])
    assert [one["name"] for one in pc.plugin.all()] == ["office"]


async def test_claude_can_start_one_but_only_after_a_yes(pc):
    [tool] = pc.plugin.tools()
    assert tool.risk == "confirm"
    assert (await tool.handler({"name": "party"})).is_error


async def test_trying_one_step(pc):
    assert await pc.plugin.try_step({"do": "keys", "keys": "enter"}) is None
    assert "Choose the spot" in await pc.plugin.try_step({"do": "click", "label": "x"})
    assert pc.did == ["press enter"]


def test_keys():
    assert hands.parse_keys("Control + Shift + N") == (
        [hands.MODIFIERS["ctrl"], hands.MODIFIERS["shift"]], "n")
    assert hands.key_names("ctrl++") == ["ctrl", "+"]
    assert hands.parse_keys("Enter") == ([], hands.KEYS["enter"])


def test_the_page(pc, monkeypatch):
    done = []
    app = SimpleNamespace(
        plugin=lambda name: pc.plugin, window=SimpleNamespace(minimize=lambda: done.append("away")),
        show_window=lambda: done.append("back"), manager=pc.jarvis.manager,
        engine=SimpleNamespace(loop=None))
    page = ProtocolPage(app)
    monkeypatch.setattr("ui.protocols.asyncio.run_coroutine_threadsafe",
                        lambda coroutine, loop: coroutine.close())
    monkeypatch.setattr("ui.protocols.pick_spot", lambda: SPOT)
    assert page.pick() == {"spot": SPOT, "error": ""}
    assert done == ["away", "back"]
    assert page.save(None, "", [])["error"] == "Give it a short name, like work."
    saved = page.save(None, "work", [click("New note")])
    assert saved["protocols"][0]["words"] == ["Click “New note” in Notes"]
    assert page.delete(saved["protocols"][0]["id"])["protocols"] == []
    app.plugin = lambda name: None
    assert page.all()["error"]
