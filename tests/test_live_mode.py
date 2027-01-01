# ruff: noqa: F811  (the imported fixture is used as a test argument)
"""Live mode (plugins/tasks/live.py): one job on a pretend screen with a pretend Claude. How fast
the loop is, that it asks first, and that the user can stop it."""
import asyncio
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from core.plugin import ToolResult
from plugins.tasks import computer, live
from plugins.tasks.computer import Computer, same_glance
from tests.test_computer_use import FakeDesktop
from tests.test_first_plugins import claude_says, jarvis, text  # noqa: F401


class LiveDesktop(FakeDesktop):
    """The pretend screen, with named controls in the window in front."""

    def __init__(self):
        super().__init__()
        self.named = [("Save", 400, 200), ("  Night\n light ", 800, 600), ("", 10, 10),
                      ("Other screen", -50, 20), ("Save", 400, 200)]

    def controls(self):
        return self.named


def do(name, call_id="c1", **args):
    return SimpleNamespace(type="tool_use", toolset_name="computer", id=call_id, name=name,
                           input=args)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(computer, "STILL_SECS", 0.05)
    monkeypatch.setattr(computer, "SETTLE_SECS", 0)
    monkeypatch.setattr(computer, "LOOK_EVERY_SECS", 0.01)
    for name in ("LOOK_AGAIN_SECS", "FIRST_CHANGE_SECS", "SHORT_PAUSE_SECS"):
        monkeypatch.setattr(live, name, 0.001)
    monkeypatch.setattr(live, "LONGEST_LOADING_SECS", 0.02)


async def loop(replies, act=None):
    """Run the loop with scripted replies: (answer, finished, what was sent, how often it waited)."""
    sent, waited = [], []

    async def ask(messages):
        sent.append([dict(message) for message in messages])
        return replies.pop(0)

    async def acted(call):
        return "OK", False

    async def look():
        return [{"type": "image", "source": {}}]

    async def loading():
        waited.append(True)

    answer, finished = await live.carry_out("Do it", ask, act or acted, look, loading)
    return answer, finished, sent, waited


def reply(*blocks, stop="tool_use"):
    calls = [block for block in blocks if block.type == "tool_use"]
    words = " ".join(block.text for block in blocks if block.type == "text")
    return SimpleNamespace(content=list(blocks), tool_calls=calls, stop_reason=stop, text=words)


async def test_a_wait_after_an_action_costs_nothing_but_a_wait_alone_is_real():
    did = []

    async def act(call):
        did.append(call.name)
        return "OK", False

    answer, finished, sent, waited = await loop([
        reply(do("left_click"), do("wait", "c2", duration=60), do("screenshot", "c3")),
        reply(do("wait", "c4", duration=60)),
        reply(text("Saved."), stop="end_turn")], act)
    assert (answer, finished, did) == ("Saved.", True, ["left_click"])
    assert len(waited) == 1
    results = sent[1][-1]["content"]
    assert [block.get("tool_use_id") for block in results] == ["c1", "c2", "c3", None]
    assert results[-1]["type"] == "image", "the new screenshot comes without asking"


async def test_after_a_failed_action_the_rest_of_the_turn_does_not_run():
    async def act(call):
        return "I never do that.", True

    _, _, sent, _ = await loop([reply(do("left_click"), do("type", "c2", text="x")),
                                reply(text("Not done."), stop="end_turn")], act)
    assert [block.get("content") for block in sent[1][-1]["content"][:2]] == ["I never do that.",
                                                                        computer.NOT_RUN]


async def test_old_screenshots_are_left_out_and_it_never_runs_for_ever():
    answer, finished, sent, _ = await loop([reply(do("left_click")) for _ in range(live.MOST_TURNS)])
    assert not finished and "ran out of steps" in answer
    pictures = [sum(block["type"] == "image" for message in messages if message["role"] == "user"
                    for block in message["content"]) for messages in sent]
    assert max(pictures) <= live.MOST_SCREENS + 1 and sent[-1][-1]["content"][-1]["type"] == "image"


async def test_it_looks_once_the_screen_has_changed_and_is_still_again(monkeypatch):
    monkeypatch.setattr(live, "FIRST_CHANGE_SECS", 5)
    screens = iter(["old", "old", "half", "new", "new", "later"])

    async def glance():
        return next(screens)

    await live.settled(glance, before="old")
    assert next(screens) == "later"


def test_a_blinking_cursor_is_not_a_change():
    one = Image.new("L", (320, 180), 200)
    cursor, window = one.copy(), one.copy()
    ImageDraw.Draw(cursor).line((50, 50, 50, 52), fill=0)
    ImageDraw.Draw(window).rectangle((50, 50, 90, 90), fill=0)
    assert same_glance(one, cursor) and not same_glance(one, window)


async def test_claude_gets_the_names_of_the_controls_in_screenshot_pixels():
    desktop = LiveDesktop()
    hands = Computer(desktop, None, None)
    picture, names = await hands.look()
    assert picture["type"] == "image"
    assert names["text"] == "Controls:\nSave [200, 100]\nNight light [400, 300]"
    desktop.controls = lambda: 1 / 0
    assert "doesn't name them" in (await hands.look())[-1]["text"]
    desktop.front = "keepass"
    blocks = await hands.look()
    assert len(blocks) == 1 and "never look at" in blocks[0]["text"]


@pytest.fixture
def screen(jarvis, monkeypatch):
    """Live mode in the real plugin, on a pretend screen with scripted Claude replies."""
    plugin = jarvis.manager.plugins["tasks"].plugin
    desktop, sent, asked, room = LiveDesktop(), [], [], []
    state = SimpleNamespace(plugin=plugin, desktop=desktop, sent=sent, asked=asked, room=room,
                            replies=[], answers=[], manager=jarvis.manager,
                            announced=jarvis.announced)

    async def create(**request):
        sent.append(request)
        answer = state.replies.pop(0)
        return answer() if callable(answer) else answer

    async def close():
        pass

    async def ask_yes(question):
        asked.append(question["prompt"])
        if state.answers.pop(0):
            await question["run"]()
        else:
            question["declined"]()

    async def make_room(_):
        room.append(True)

    plugin.client = SimpleNamespace(messages=SimpleNamespace(create=create), close=close)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr("jarvis_plugin_tasks.WindowsDesktop", lambda: desktop)
    plugin.ctx.settings.set("free_mouse", False)  # with it: tests/test_live_beside.py
    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    jarvis.manager.bus.subscribe("make_room", make_room)
    return state


async def test_live_indicator_only_reports_executed_positions(screen):
    events = []

    async def collect(event):
        events.append(event)

    screen.manager.bus.subscribe("live_indicator", collect)
    screen.replies = [
        claude_says(do("left_click", coordinate=[50, 50]), do("type", "c2", text="private"),
                    stop_reason="tool_use"),
        claude_says(text("Finished."))]
    info, intent, match = screen.manager.match("Jarvis Live: make a Note")
    assert intent.risk == "confirm" and match.groups["goal"] == "make a Note"
    assert screen.manager.match("Skydive open Settings")[1].risk == "confirm"
    assert not screen.desktop.done
    await screen.manager.run_intent(info, intent, match)
    await screen.plugin.latest.running
    assert events[0]["kind"] == "start" and events[-1]["kind"] == "end"
    assert [e["point"] for e in events if e["kind"] == "click"] == [(100, 100)]
    assert "private" not in str(events) and "Note" not in str(events)


async def test_live_mode_asks_first_and_does_the_job(screen):
    tool = screen.manager.tools()["tasks__on_screen"][1]
    assert tool.risk == "confirm", "the bridge asks before the handler ever runs"
    screen.replies = [
        claude_says(do("left_click", coordinate=[50, 50]), do("type", "c2", text="Trip"),
                    stop_reason="tool_use"),
        claude_says(text("The note is saved."))]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "make a note called Trip"})
    await screen.plugin.latest.running
    assert screen.room and screen.desktop.done == [("click", 100, 100, "left", 1, ()),
                                                   ("type", "Trip")]
    assert screen.sent[0]["model"] == "claude-haiku-5-5"
    assert screen.announced[-1] == "The note is saved."
    assert screen.plugin.newest()["status"] == "done"
    assert not screen.plugin.latest.computer.active


async def test_live_mode_still_asks_before_a_send_button(screen):
    events = []

    async def collect(event):
        events.append(event["kind"])

    screen.manager.bus.subscribe("live_indicator", collect)
    screen.desktop.names[(100, 100)] = "Send"
    screen.answers = [False]
    screen.replies = [claude_says(do("left_click", coordinate=[50, 50]), stop_reason="tool_use"),
                      claude_says(text("The email is written but not sent."))]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "answer the email"})
    await screen.plugin.latest.running
    assert screen.asked == ["May I click “Send”?"] and screen.desktop.done == []
    assert "approve" in events and "click" not in events and events[-1] == "end"


async def test_the_user_moving_the_mouse_stops_it_before_the_next_action(screen):
    def moves_the_mouse():
        screen.desktop.mouse = (900, 900)
        screen.plugin.latest.computer.stop("You moved the mouse.")
        return claude_says(do("left_click", coordinate=[50, 50]), stop_reason="tool_use")

    screen.replies = [moves_the_mouse]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "click around"})
    await screen.plugin.latest.running
    assert screen.desktop.done == [] and len(screen.sent) == 1
    assert screen.plugin.newest()["status"] == "cancelled"


async def test_opening_an_app_is_not_the_user_taking_over(screen, monkeypatch):
    opened = []

    async def run_agent_tool(name, args):
        opened.append((name, args))
        screen.desktop.input_time += 1
        await asyncio.sleep(0.05)
        return ToolResult("Notepad is open and in front.")

    monkeypatch.setattr(screen.plugin.ctx, "run_agent_tool", run_agent_tool)
    call = SimpleNamespace(type="tool_use", id="o1", name="open_app", input={"name": "Notepad"})
    screen.replies = [claude_says(call, stop_reason="tool_use"), claude_says(text("It's open."))]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "open Notepad"})
    await screen.plugin.latest.running
    assert opened == [("system__open_app", {"name": "Notepad"})]
    result = screen.sent[1]["messages"][2]["content"][0]
    assert "toolset_name" not in result and not result["is_error"]
    assert screen.plugin.newest()["status"] == "done"


async def test_input_of_jarvis_during_a_look_is_not_the_user(monkeypatch):
    desktop = LiveDesktop()
    hands = computer.Computer.__new__(computer.Computer)
    hands.desktop, hands.beside, hands.steerable, hands.acting = desktop, None, False, False
    hands.expected, hands.last_input = desktop.mouse_position(), desktop.last_input()
    hands.stopped, hands.until, hands.watcher = "", float("inf"), None
    hands.on_stop = lambda reason: None
    looks = []

    def look():
        looks.append(True)
        if len(looks) == 1:  # Jarvis begins to type right in the middle of this look
            hands.acting = True
            desktop.input_time += 1
        return desktop.input_time

    monkeypatch.setattr(desktop, "last_input", look)
    watching = asyncio.create_task(hands.watch())
    while not looks:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    assert not hands.stopped
    hands.acting = False  # without our own input, the same change is the user's
    await asyncio.wait_for(watching, 2)
    assert hands.stopped == "You used the keyboard or the mouse."


async def test_one_at_a_time_and_never_resumed_after_a_restart(screen, monkeypatch):
    screen.plugin.active[99] = SimpleNamespace(live=True, computer=SimpleNamespace(active=True))
    result = await screen.plugin.on_screen({"goal": "click"})
    assert result.is_error and "busy" in result.content
    del screen.plugin.active[99]
    number = screen.plugin.ctx.store.execute(
        "INSERT INTO tasks (goal,status,result,started,checkpoint,scope) "
        "VALUES ('click', 'working', '', 1, '{}', '{\"live\": true}')").lastrowid
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    screen.plugin.launch(number, "click", "recovering", None, None, "{}")
    await screen.plugin.active[number].running
    assert screen.plugin.ctx.store.execute(
        "SELECT status FROM tasks WHERE id=?", (number,)).fetchone()[0] == "cancelled"
    assert screen.desktop.done == []
