"""Protocols: the user's own steps. No test here touches the real mouse or keyboard."""
import sys
from types import SimpleNamespace

import pytest

from core.plugin import ToolResult
from plugins.protocols import hands, recorder, steps
from plugins.protocols.hands import CantDo, NotYet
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
        "go_to": lambda spot, last_try=True: (spot["x"], spot["y"]), "click": click_there,
        "name_at": lambda x, y: pc.name_there, "in_password_field": lambda: pc.password,
        "press": lambda keys: do(f"press {keys}"), "type_piece": lambda text: do(f"type {text}"),
        "bring_to_front": lambda window: do(f"front {window}"),
    }.items():
        monkeypatch.setattr(hands, name, fake)
    monkeypatch.setattr(module, "window_in_front", lambda: pc.front)
    monkeypatch.setattr(steps, "MOUSE_STILL_SECS", 0)
    monkeypatch.setattr(steps, "BETWEEN_STEPS_SECS", 0)
    monkeypatch.setattr(plugin.ctx, "run_tool", run_tool)
    jarvis.manager.bus.subscribe("ask_yes", on_ask)
    return pc


async def run(pc, *steps):
    pc.plugin.save("work", list(steps))
    pc.plugin.start("work")
    await settle(pc)


async def settle(pc):
    """Until the protocol ends, or waits for the user's yes."""
    asked = len(pc.asked)
    while not pc.plugin.running.done() and len(pc.asked) == asked:
        await pc.module.asyncio.sleep(0)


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
    pc.plugin.save("movie night", [{"do": "tool", "tool": "notes__add_note", "args": {"text": "60"}}])
    for words in ("movie night protocol", "start movie night", "Movie night.", "protocol movie night"):
        assert await say(pc.jarvis, words) == "Movie night: done."


async def test_a_short_name_alone_or_a_deleted_one_starts_nothing(pc):
    pc.plugin.save("work", [{"do": "tool", "tool": "notes__add_note", "args": {"text": "10"}}])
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


@pytest.mark.parametrize("phrase", ["Stop it, please.", "Okay, stop.", "Abort protocol"])
async def test_saying_stop_ends_it(pc, phrase):
    pc.plugin.save("work", [{"do": "wait", "seconds": 60}])
    pc.plugin.start("work")
    while not pc.plugin.guard:
        await pc.module.asyncio.sleep(0)
    await pc.jarvis.manager.bus.publish("heard", phrase)
    await pc.plugin.running
    assert "You said stop" in pc.plugin.find("work")["last_result"]


@pytest.mark.parametrize("step", [
    click("Send"), click("Buy now"), {"do": "keys", "keys": "ctrl+enter"},
    {"do": "keys", "keys": "delete"},
    {"do": "tool", "tool": "notes__add_note", "args": {"text": "x"}, "ask": True}])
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
    await settle(pc)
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
    [tool] = [tool for tool in pc.plugin.tools() if tool.name == "run"]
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


async def test_a_click_waits_for_a_button_that_is_still_loading(pc, monkeypatch):
    tries = []

    def go_to(spot, last_try=True):
        tries.append(last_try)
        if len(tries) < 3:
            raise NotYet("not there")
        return 1, 2

    monkeypatch.setattr(hands, "go_to", go_to)
    monkeypatch.setattr(pc.module, "LOOK_AGAIN_SECS", 0)
    await run(pc, click("Send"), click("New note"))
    pc.asked[0]["declined"]()
    await pc.plugin.running
    assert await pc.plugin.try_step(click("New note")) is None
    assert tries == [False, False, False]


@pytest.mark.parametrize(("fits", "there", "places", "last_try", "result"), [
    (True, "Open", [], False, (110, 120)),
    (True, "Other", [(500, 500), (120, 130)], False, (120, 130)),
    (False, "", [(500, 500)], False, (500, 500)),
    (False, "", [(500, 500), (120, 130)], True, CantDo),
    (True, "Other", [], False, NotYet),
    (True, "Other", [], True, (110, 120)),
    (False, "", [], True, NotYet),
])
def test_the_name_finds_the_button(monkeypatch, fits, there, places, last_try, result):
    spot = {**SPOT, "name": "Open", "kind": 50000, "inside": [0.5, 0.5]}
    monkeypatch.setattr(hands, "box", lambda window: (100, 100, 800, 600))
    monkeypatch.setattr(hands, "same_size", lambda window, spot: fits)
    monkeypatch.setattr(hands, "control_at", lambda x, y: {"name": there, "kind": 50000})
    monkeypatch.setattr(hands, "find_control", lambda window, spot: places)
    if isinstance(result, tuple):
        assert hands.place_in(1, spot, last_try) == result
    else:
        with pytest.raises(result):
            hands.place_in(1, spot, last_try)


@pytest.fixture
def desk(monkeypatch):
    """A pretend desktop for the recorder: which windows are open, and what is in them."""
    desk = SimpleNamespace(windows=[(1, "Inbox - Mail", "mail"), (2, "Web", "chrome")],
                           front=(1, "Inbox - Mail"), field="text", name="Reply", clock=1000.0)

    def spot_at(x, y):
        if x < 0:
            raise CantDo("not an app")
        named = {"name": desk.name, "kind": 50000, "inside": [0.5, 0.5]} if desk.name else {}
        return {**SPOT, "label": desk.name, **named}

    monkeypatch.setattr(recorder, "open_windows", lambda: desk.windows)
    monkeypatch.setattr(recorder, "window_in_front", lambda: desk.front)
    monkeypatch.setattr(recorder.time, "monotonic", lambda: desk.clock)
    monkeypatch.setattr(hands, "spot_at", spot_at)
    monkeypatch.setattr(hands, "field_in_focus", lambda program="": desk.field)
    desk.recorder = recorder.Recorder({"ctrl+1"})
    return desk


def type_in(desk, text: str, late: float = 0):
    for char in text:
        desk.recorder.typed(char, desk.clock - late)


def recorded(desk) -> list[str]:
    desk.recorder.end_text()
    return [" ".join(str(value) for key, value in step.items() if key not in ("do", "spot"))
            for step in desk.recorder.steps]


def test_clicks_typing_and_shortcuts_become_steps(desk):
    desk.recorder.press(5, 5, "left", desk.clock)
    desk.recorder.release(5, 5, "left", desk.clock)
    type_in(desk, "Helloo")
    desk.recorder.shortcut("backspace", desk.clock)
    desk.recorder.shortcut("ctrl+s", desk.clock)
    desk.recorder.shortcut("ctrl+1", desk.clock)
    desk.recorder.shortcut("alt+tab", desk.clock)
    assert recorded(desk) == ["Reply left", "Hello", "ctrl+s"]
    assert "label" not in desk.recorder.steps[0]["spot"]


@pytest.mark.parametrize(("field", "late", "kept"), [
    ("password", 0, []), ("unknown", 0, [""]), ("text", 2, [""])])
def test_typed_text_is_only_kept_from_a_text_field(desk, field, late, kept):
    desk.recorder.press(5, 5, "left", desk.clock)
    type_in(desk, "h")
    desk.field = field
    type_in(desk, "unter2", late)
    assert recorded(desk) == ["Reply left", *kept]
    assert desk.recorder.notes


def test_a_password_stays_out_when_the_field_changes_before_the_end(desk):
    desk.field = "password"
    type_in(desk, "hunter")
    desk.field = "text"
    type_in(desk, "2")
    assert recorded(desk) == []


@pytest.mark.windows_only
def test_double_clicks_and_drags(desk):
    desk.recorder.press(5, 5, "left", desk.clock)
    desk.recorder.press(6, 5, "left", desk.clock + 0.1)
    assert recorded(desk) == ["Reply double"]
    desk.clock += 5
    desk.recorder.press(50, 50, "left", desk.clock)
    desk.recorder.release(200, 50, "left", desk.clock)
    assert recorded(desk) == ["Reply double"]
    assert desk.recorder.notes == [recorder.DRAG_NOTE]


def test_going_to_another_app(desk):
    type_in(desk, "a")
    desk.recorder.press(-1, 0, "left", desk.clock)
    desk.front = (2, "Web")
    type_in(desk, "b")
    desk.recorder.press(-1, 0, "left", desk.clock)
    desk.windows.append((3, "Untitled - Notepad", "notepad"))
    desk.front = (3, "Untitled - Notepad")
    type_in(desk, "c")
    assert desk.recorder.steps == [
        {"do": "switch", "name": "Mail"}, {"do": "type", "text": "a"},
        {"do": "switch", "name": "Web"}, {"do": "type", "text": "b"},
        {"do": "open_app", "name": "Notepad"}]
    assert recorded(desk)[-1] == "c"


def test_a_window_that_a_click_opened_is_waited_for(desk):
    desk.recorder.press(5, 5, "left", desk.clock)
    desk.windows.append((4, "Save As", "mail"))
    desk.front = (4, "Save As")
    type_in(desk, "notes")
    assert recorded(desk) == ["Reply left", "Save As", "notes"]
    assert desk.recorder.steps[1]["do"] == "wait_window"


def test_the_start_menu_is_not_recorded(desk):
    desk.windows.append((5, "Search", "searchhost"))
    desk.front = (5, "Search")
    type_in(desk, "notepad")
    desk.recorder.shortcut("enter", desk.clock)
    assert recorded(desk) == []


def test_a_click_without_a_name_gets_a_note(desk):
    desk.name = ""
    desk.recorder.press(5, 5, "left", desk.clock)
    assert desk.recorder.steps[0]["label"] == recorder.UNNAMED
    assert desk.recorder.notes == [recorder.UNNAMED_NOTE]


@pytest.mark.windows_only
def test_keys_as_the_user_means_them(desk):
    key, code = recorder.keyboard.Key, recorder.keyboard.KeyCode
    press = desk.recorder.key_event
    assert press(key.space) == ("typed", " ")
    assert press(key.enter) == ("shortcut", "enter")
    assert press(code(vk=97)) == ("typed", "1")
    desk.recorder.held = {"ctrl", "shift"}
    assert press(code(vk=0x53, char="\x13")) == ("shortcut", "ctrl+shift+s")
    desk.recorder.held = {"ctrl", "altgr"}
    assert press(code(vk=0x53, char="ș"))[1].lower() == "ș"
    desk.recorder.held = {"shift"}
    assert press(key.enter) == ("typed", "\n")


def test_recorded_steps_can_be_saved(pc):
    spot = {**SPOT, "name": "Open", "kind": 50000, "inside": [0.5, 2]}
    pc.plugin.save("work", [{"do": "click", "spot": spot, "label": "Open", "button": "left"}])
    assert pc.plugin.find("work")["steps"][0]["spot"] == {**spot, "inside": [0.5, 1]}


def test_the_page_records_and_comes_back(pc, monkeypatch):
    done = []
    app = SimpleNamespace(
        plugin=lambda name: pc.plugin, window=SimpleNamespace(minimize=lambda: done.append("away")),
        show_window=lambda: done.append("back"), manager=pc.jarvis.manager,
        settings={"dictation_key": "2", "explain_key": "off", "stop_key": "off"}, engine=SimpleNamespace(loop=None))
    monkeypatch.setattr("ui.protocols.asyncio.run_coroutine_threadsafe",
                        lambda coroutine, loop: coroutine.close())
    monkeypatch.setattr("ui.protocols.Recorder", lambda keys: SimpleNamespace(
        run=lambda: {"steps": [], "notes": sorted(keys)}))
    assert ProtocolPage(app).record() == {
        "steps": [], "notes": ["ctrl+1", "ctrl+2", "ctrl+off"], "error": "Nothing was recorded."}
    assert done == ["away", "back"]


def test_the_title_after_loading_counts(desk):
    desk.recorder.press(5, 5, "left", desk.clock)
    desk.windows.append((6, "127.0.0.1_/", "msedge"))
    desk.front = (6, "127.0.0.1_/")
    desk.recorder.look_in_front()
    desk.front = (6, "My page")
    desk.recorder.look_in_front()
    type_in(desk, "x")
    desk.recorder.end_text()
    desk.front = (6, "Another page")
    desk.recorder.look_in_front()
    assert desk.recorder.steps[1] == {"do": "wait_window", "name": "My page"}


async def test_a_button_that_is_gone_is_looked_for_once(pc, monkeypatch):
    tries = []

    def go_to(spot, last_try=True):
        tries.append(last_try)
        if not last_try:
            raise NotYet("not there")
        return 1, 2

    monkeypatch.setattr(hands, "go_to", go_to)
    monkeypatch.setattr(pc.module, "FIND_WITHIN_SECS", 0.1)
    await run(pc, click("Old one"))
    assert pc.did == ["click left"]
    assert tries[-2:] == [True, True]


@pytest.fixture
async def n8n_server():
    """A pretend n8n on this PC, which answers with the status it is told to."""
    from aiohttp import web

    server = SimpleNamespace(status=200, got=[])

    async def answer(request):
        server.got.append((await request.json(), request.headers.get("X-Jarvis-Key")))
        if server.status == 302:
            return web.Response(status=302, headers={"Location": "/webhook/other"})
        return web.Response(status=server.status)

    app = web.Application()
    app.router.add_post("/webhook/{name}", answer)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    server.url = f"http://127.0.0.1:{port}/webhook/row"
    yield server
    await runner.cleanup()


async def test_n8n_gets_the_text_and_the_key_once(pc, n8n_server, monkeypatch):
    monkeypatch.setattr(type(pc.plugin.ctx.settings), "get",
                        lambda self, key: "secret-key" if key == "n8n_key" else None)
    await run(pc, {"do": "n8n", "name": "Add a row", "url": n8n_server.url, "text": "Standup"})
    assert n8n_server.got == [({"text": "Standup"}, "secret-key")]
    assert pc.jarvis.announced == ["Work: done."]


@pytest.mark.parametrize(("status", "says"), [
    (401, "key"), (404, "Publish"), (500, "failed"), (302, "failed")])
async def test_n8n_problems_stop_the_protocol(pc, n8n_server, status, says):
    n8n_server.status = status
    await run(pc, {"do": "n8n", "name": "Add a row", "url": n8n_server.url},
              {"do": "volume", "level": 5})
    assert says in pc.jarvis.announced[0]
    assert len(n8n_server.got) == 1
    assert pc.did == []


async def test_n8n_that_is_not_running(pc):
    problem = await pc.plugin.try_step(
        {"do": "n8n", "name": "Add a row", "url": "http://localhost:9/webhook/x"})
    assert problem == "I can't reach n8n. Is it running?"


@pytest.mark.parametrize("url", [
    "http://example.com/webhook/x", "http://localhost.example.com/webhook/x", "localhost:5678/x",
    "https://me:pw@example.com/webhook/x", "file:///c:/webhook/x", "http://[bad/webhook/x",
    "http://localhost:5678/webhook-test/x"])
def test_n8n_addresses_that_are_refused(pc, url):
    with pytest.raises(CantDo):
        pc.plugin.save("work", [{"do": "n8n", "name": "Add a row", "url": url}])


async def test_n8n_asks_before_it_starts_and_again_for_sending(pc, n8n_server):
    pc.plugin.save("sheet", [{"do": "n8n", "name": "Add a row", "url": n8n_server.url}])
    assert "Start the sheet protocol?" in await say(pc.jarvis, "start the sheet protocol")
    assert pc.jarvis.gate.pending.preview == "1. Run Add a row in n8n"
    await run(pc, {"do": "n8n", "name": "Send the report", "url": n8n_server.url})
    assert len(pc.asked) == 1
    assert n8n_server.got == []
