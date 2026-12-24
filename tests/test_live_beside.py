# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Live mode while the user goes on using their mouse (plugins/tasks/beside.py), on a pretend screen
with Jarvis's window (1, on the left) and the user's (2, on the right)."""
import asyncio
import time
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageDraw

from plugins.screen import private_windows
from plugins.tasks import beside, computer
from plugins.tasks.beside import (
    CUT_OFF,
    IN_USE,
    IS_THEIRS,
    LOOKS_DIFFERENT,
    Beside,
    SharedDesktop,
    back_home,
    share_covered,
    window_in,
)
from plugins.tasks.computer import WAS_HERE, Computer, HandsOff
from tests.test_first_plugins import claude_says, jarvis, text  # noqa: F401
from tests.test_live_mode import LiveDesktop, do, quick, screen  # noqa: F401

LEFT, RIGHT, ALL = (0, 0, 1366, 1536), (1366, 0, 2732, 1536), (0, 0, 2732, 1536)
MINE, THEIRS, OTHER, JARVIS = 1, 2, 3, 4


class SharedScreen(LiveDesktop):
    def __init__(self):
        super().__init__()
        self.stack = [(MINE, LEFT), (THEIRS, RIGHT)]
        self.apps = {MINE: "notepad", THEIRS: "winword", OTHER: "chrome", JARVIS: "jarvis"}
        self.window = self.theirs = 0
        self.last_key = float("-inf")
        self.clicked = self.down = self.disturbed = self.own_click = self.listening = False
        self.buttons_named, self.after_click = {}, lambda: None
        self.picture = Image.new("RGB", ALL[2:], "navy")

    def listen(self):
        self.listening = True

    def stop_listening(self):
        self.listening = False

    def buttons(self):
        clicked, self.clicked = self.clicked or self.down, False
        return clicked, self.down

    def front_window(self):
        return self.stack[0][0]

    def windows(self):
        return list(self.stack)

    def window_at(self, x, y):
        return (window_in(self.stack, x, y) or (0,))[0]

    def is_open(self, window):
        return window in [handle for handle, _ in self.stack]

    def program_of(self, window):
        return self.apps[window]

    def foreground_program(self):
        return self.apps[self.front_window()]

    def raise_window(self, window, box=None):
        old = next((one for one in self.stack if one[0] == window), (window, box))
        self.stack = [(window, box or old[1])] + [one for one in self.stack if one[0] != window]

    def bring(self, window):
        if not self.is_open(window):
            return False
        self.raise_window(window)
        self.done.append(("bring", window))
        return True

    def screenshot(self):
        return self.picture.copy()

    def button_name(self, x, y):
        return self.buttons_named.get((x, y), "")

    def press_button(self, x, y, name):
        if (x, y) not in self.buttons_named:
            return False
        self.done.append(("press button", name))
        return True

    def click(self, x, y, button, count, held):
        self.done.append(("click", x, y))
        self.raise_window(self.window_at(x, y))
        self.own_click = self.clicked = True
        self.after_click()

    # What the user does.
    def user_clicks_in(self, window, box=None):
        self.clicked, self.input_time = True, self.input_time + 1
        self.raise_window(window, box)

    def user_types(self):
        self.last_key, self.input_time = time.monotonic(), self.input_time + 1


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(beside, "QUIET_SECS", 0.15)
    monkeypatch.setattr(beside, "WINDOWS_EVERY_SECS", 0)


@pytest.fixture
async def shared():
    desktop, state = SharedScreen(), SimpleNamespace(asked=[], stopped=[], meanwhile=lambda: None)

    async def ask(question):
        state.asked.append(question)
        state.meanwhile()
        return True

    hands = Computer(desktop, ask, state.stopped.append)
    hands.beside, hands.steerable = Beside(desktop), True
    state.hands, state.desktop, state.beside, state.run = hands, desktop, hands.beside, hands.run
    await hands.grant()
    await hands.look()
    yield state
    hands.end()
    assert not desktop.listening


async def noticed():
    await asyncio.sleep(0.08)


async def user_works_in_word(shared):
    shared.desktop.user_clicks_in(THEIRS)
    await noticed()
    await shared.hands.look()
    assert (shared.beside.window, shared.beside.theirs) == (MINE, THEIRS)


async def test_moving_the_mouse_no_longer_stops_it_but_esc_does(shared):
    for step in range(5):
        shared.desktop.mouse = (step * 200, 900)
        shared.desktop.input_time += 1
        await asyncio.sleep(0.02)
    assert shared.hands.active and shared.stopped == []
    assert await shared.run("left_click", {"coordinate": [100, 100]}) == ("OK", False)
    shared.desktop.esc = True
    await noticed()
    assert not shared.hands.active and shared.stopped == ["You pressed Esc."]


async def test_typing_and_clicking_in_another_window_does_not_stop_it(shared):
    await user_works_in_word(shared)
    shared.desktop.user_types()
    await noticed()
    assert shared.hands.active and not shared.beside.changed


async def test_a_button_is_pressed_without_the_mouse_and_by_mouse_the_second_time(shared):
    shared.desktop.buttons_named[(200, 200)] = "Bold"
    for _ in range(2):
        await shared.run("left_click", {"coordinate": [100, 100]})
    assert shared.desktop.done == [("press button", "Bold"), ("click", 200, 200)]


async def test_an_icon_in_a_send_button_asks_too(shared):
    shared.desktop.buttons_named[(200, 200)] = "Send"
    await shared.run("left_click", {"coordinate": [100, 100]})
    assert shared.asked == ["click “Send”"] and shared.desktop.done == [("press button", "Send")]


async def test_words_that_mean_delete_on_a_harmless_button_still_ask(shared):
    shared.desktop.buttons_named[(200, 200)] = "Row 5"
    shared.desktop.names[(200, 200)] = "Delete"
    await shared.run("left_click", {"coordinate": [100, 100]})
    assert shared.asked == ["click “Delete”"]


async def test_the_users_window_gets_the_keyboard_back(shared):
    await user_works_in_word(shared)
    await shared.run("left_click", {"coordinate": [100, 100]})
    assert shared.desktop.done == [("click", 200, 200), ("bring", THEIRS)]
    shared.desktop.done.clear()
    assert await shared.run("type", {"text": "hello"}) == ("OK", False)
    assert shared.desktop.done == [("bring", MINE), ("type", "hello"), ("bring", THEIRS)]
    assert shared.beside.theirs == THEIRS and not shared.beside.changed


async def test_an_open_menu_keeps_the_keyboard(shared):
    await user_works_in_word(shared)
    shared.desktop.after_click = lambda: shared.desktop.stack.insert(0, (MINE, (0, 0, 200, 300)))
    await shared.run("left_click", {"coordinate": [100, 100]})
    assert ("bring", THEIRS) not in shared.desktop.done
    await noticed()
    assert shared.beside.theirs == THEIRS


async def test_nothing_is_ever_clicked_in_the_users_window(shared):
    await user_works_in_word(shared)
    for action in ("left_click", "scroll", "mouse_move", "right_click"):
        args = {"coordinate": [1000, 300], "scroll_direction": "down"}
        assert await shared.run(action, args) == (IS_THEIRS, True)
    drag = {"start_coordinate": [100, 100], "coordinate": [1000, 300]}
    assert await shared.run("left_click_drag", drag) == (IS_THEIRS, True)
    assert shared.desktop.done == []


async def test_a_window_that_moved_or_came_in_between_is_looked_at_again(shared):
    shared.desktop.stack[0] = (MINE, (100, 0, 1366, 1536))
    assert await shared.run("left_click", {"coordinate": [400, 100]}) == (LOOKS_DIFFERENT, True)
    await shared.hands.look()
    shared.desktop.stack.insert(1, (OTHER, (0, 0, 900, 900)))
    assert await shared.run("left_click", {"coordinate": [400, 100]}) == ("OK", False)
    shared.desktop.done.clear()
    shared.desktop.stack.insert(0, (OTHER, (0, 0, 900, 900)))
    assert (await shared.run("left_click", {"coordinate": [200, 100]}))[1]
    assert shared.desktop.done == []


async def test_a_page_the_user_scrolled_is_looked_at_again(shared):
    shared.desktop.input_time += 1
    ImageDraw.Draw(shared.desktop.picture).rectangle((150, 150, 260, 260), fill="white")
    assert await shared.run("left_click", {"coordinate": [100, 100]}) == (LOOKS_DIFFERENT, True)
    assert await shared.run("left_click", {"coordinate": [500, 500]}) == ("OK", False)


async def test_what_the_user_does_in_jarviss_window_means_look_again(shared):
    shared.desktop.user_clicks_in(MINE)
    began = time.monotonic()
    assert await shared.run("left_click", {"coordinate": [100, 100]}) == (WAS_HERE, True)
    assert time.monotonic() - began >= 0.1, "it waits until they are done"
    await shared.hands.look()
    assert await shared.run("left_click", {"coordinate": [100, 100]}) == ("OK", False)


async def test_it_waits_while_its_window_is_covered(shared):
    shared.desktop.user_clicks_in(THEIRS, ALL)
    await noticed()
    assert shared.hands.waiting_for("left_click") == "covered"
    action = asyncio.create_task(shared.run("left_click", {"coordinate": [100, 100]}))
    await noticed()
    assert not action.done()
    shared.desktop.raise_window(THEIRS, RIGHT)
    assert await action == ("OK", False)


async def test_esc_works_while_it_waits(shared):
    shared.desktop.user_clicks_in(THEIRS, ALL)
    await noticed()
    action = asyncio.create_task(shared.run("left_click", {"coordinate": [100, 100]}))
    await noticed()
    shared.desktop.esc = True
    content, is_error = await asyncio.wait_for(action, 1)
    assert is_error and "You pressed Esc" in content and shared.desktop.done == []


async def test_typing_waits_until_the_users_keys_are_quiet(shared):
    await user_works_in_word(shared)
    typing = asyncio.create_task(shared.run("type", {"text": "hello"}))
    for _ in range(6):
        shared.desktop.user_types()
        await asyncio.sleep(0.05)
        assert shared.desktop.done == []
    assert await typing == ("OK", False)


async def test_nothing_is_clicked_in_the_middle_of_the_users_drag(shared):
    shared.desktop.down = True
    shared.desktop.raise_window(THEIRS)
    await noticed()
    click = asyncio.create_task(shared.run("left_click", {"coordinate": [100, 100]}))
    await noticed()
    assert not click.done() and shared.desktop.done == []
    shared.desktop.down = False
    await click


async def test_a_window_the_user_opened_is_theirs_and_one_jarvis_opened_is_jarviss(shared):
    shared.desktop.user_clicks_in(OTHER, RIGHT)
    await noticed()
    assert (shared.beside.window, shared.beside.theirs) == (MINE, OTHER)
    await shared.hands.look()
    shared.desktop.after_click = lambda: shared.desktop.raise_window(5, LEFT)
    shared.desktop.apps[5] = "chrome"
    await shared.run("left_click", {"coordinate": [100, 100]})
    assert (shared.beside.window, shared.beside.theirs) == (5, OTHER)


async def test_a_window_the_user_clicks_while_jarvis_types_never_becomes_jarviss(shared):
    def interrupted(words):
        shared.desktop.user_clicks_in(OTHER, RIGHT)
        shared.desktop.disturbed = True
        raise HandsOff(CUT_OFF)

    shared.desktop.type_text = interrupted
    assert await shared.run("type", {"text": "hello"}) == (CUT_OFF, True)
    assert (shared.beside.window, shared.beside.theirs) == (MINE, OTHER)


async def test_jarviss_own_window_never_becomes_the_one_it_works_in(shared):
    shared.desktop.raise_window(JARVIS, RIGHT)
    await noticed()
    assert (shared.beside.window, shared.beside.theirs) == (MINE, JARVIS)


async def test_after_a_yes_the_place_is_checked_again(shared):
    shared.desktop.names[(200, 200)] = "Send"
    shared.meanwhile = lambda: shared.desktop.stack.insert(0, (OTHER, LEFT))
    content, is_error = await shared.run("left_click", {"coordinate": [100, 100]})
    assert is_error and content in (LOOKS_DIFFERENT, IS_THEIRS) and shared.desktop.done == []
    shared.desktop.stack.pop(0)


async def test_after_a_yes_to_enter_it_goes_to_jarviss_window(shared):
    shared.desktop.apps[MINE] = "outlook"
    await user_works_in_word(shared)
    assert await shared.run("key", {"text": "Return"}) == ("OK", False)
    assert shared.desktop.done == [("bring", MINE), ("bring", THEIRS), ("bring", MINE),
                                   ("press", (), "enter", 1), ("bring", THEIRS)]
    assert len(shared.asked) == 1 and "press Enter in outlook" in shared.asked[0]


@pytest.mark.parametrize("moment", ["buttons", "front_window", "last_input"])
async def test_a_click_at_any_moment_of_a_check_never_gives_jarvis_the_users_window(shared, moment):
    real = getattr(shared.desktop, moment)

    def clicks_first():
        setattr(shared.desktop, moment, real)
        shared.desktop.user_clicks_in(THEIRS)
        return real()

    setattr(shared.desktop, moment, clicks_first)
    for _ in range(3):
        await shared.beside.notice()
        assert shared.beside.window == MINE
    assert shared.beside.theirs == THEIRS


async def test_a_check_that_was_under_way_never_takes_jarviss_switch_for_the_users(shared):
    await user_works_in_word(shared)
    for _ in range(15):
        checks = [asyncio.create_task(shared.beside.notice()) for _ in range(3)]
        await shared.run("left_click", {"coordinate": [100, 100]})
        await asyncio.gather(*checks)
        assert (shared.beside.window, shared.beside.theirs) == (MINE, THEIRS)
        shared.desktop.user_clicks_in(THEIRS)


async def test_when_windows_does_not_answer_the_hands_let_go(shared):
    def broken(*_):
        raise OSError("no answer")

    shared.desktop.windows = broken
    _, is_error = await shared.run("left_click", {"coordinate": [100, 100]})
    assert is_error and not shared.hands.acting and shared.desktop.done == []
    shared.desktop.front_window = broken
    await noticed()
    assert not shared.hands.active and len(shared.stopped) == 1


async def test_the_mouse_is_noticed_while_claude_waits(shared):
    waiting = asyncio.create_task(shared.run("wait", {"duration": 0.3}))
    await noticed()
    shared.desktop.input_time += 1
    await noticed()
    assert shared.beside.moved
    await waiting


async def test_claude_is_told_about_the_black_window(shared):
    await user_works_in_word(shared)
    assert "black in the screenshot" in (await shared.hands.look())[-1]["text"]
    assert shared.desktop.theirs == THEIRS


async def test_a_click_without_a_place_uses_jarviss_pointer_not_the_users(shared):
    await shared.run("mouse_move", {"coordinate": [100, 100]})
    shared.desktop.mouse = (2000, 700)
    await shared.run("left_click", {})
    assert shared.desktop.done == [("click", 200, 200)]


async def test_live_mode_works_beside_the_user_and_says_when_it_waits(screen, monkeypatch):
    desktop, events = SharedScreen(), []
    monkeypatch.setattr("jarvis_plugin_tasks.SharedDesktop", lambda: desktop)
    screen.plugin.ctx.settings.set("free_mouse", True)

    async def collect(event):
        events.append(event["kind"])
        if event["kind"] == "covered":
            desktop.raise_window(THEIRS, RIGHT)

    screen.manager.bus.subscribe("live_indicator", collect)
    screen.answers = [True]
    screen.replies = [claude_says(do("left_click", coordinate=[50, 50]), stop_reason="tool_use"),
                      lambda: (desktop.user_clicks_in(THEIRS, ALL),
                               claude_says(do("left_click", coordinate=[60, 60]),
                                           stop_reason="tool_use"))[1],
                      claude_says(text("Saved."))]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "save it"})
    await screen.plugin.latest.running
    assert "covered" in events and events[-2:] == ["done", "end"]
    assert [one for one in desktop.done if one[0] == "click"] == [("click", 100, 100), ("click", 120, 120)]


async def test_the_yes_card_says_what_stops_it(screen):
    plugin = screen.plugin
    assert "moving the mouse" in plugin.live_preview(None)
    plugin.ctx.settings.set("free_mouse", True)
    assert "Keep using your mouse" in plugin.live_preview(None)
    assert "moving the mouse" not in plugin.live_preview(None)


def test_the_sums():
    windows = [(2, (0, 0, 50, 100)), (1, (0, 0, 100, 100)), (2, (0, 0, 100, 100)), (1, (0, 0, 9, 9))]
    assert window_in(windows, 60, 5) == (1, (0, 0, 100, 100)) and window_in(windows, 200, 5) is None
    assert share_covered(windows, 1, 2) == 0.5
    assert share_covered(windows, 7, 2) == 0 and share_covered(windows[1:], 1, 2) == 0
    assert back_home((10, 10), (500, 500), (500, 500)) == (10, 10)
    assert back_home((10, 10), (500, 500), (507, 497)) == (17, 7), "what the hand moved meanwhile"
    assert back_home((10, 10), (500, 500), (10, 10)) == (10, 10)
    assert back_home((10, 10), (500, 500), (1500, 20)) == (10, 10)


def test_the_users_window_is_black_in_the_picture():
    white = Image.new("RGB", (100, 100), "white")
    windows = [(private_windows.THEIRS, (50, 0, 100, 100), False), ("notepad", (0, 0, 50, 100), True)]
    seen = private_windows.blacked_out(white, [windows])
    assert seen.getpixel((70, 50)) == (0, 0, 0) and seen.getpixel((20, 50)) == (255, 255, 255)


@pytest.fixture
def windows(monkeypatch):
    """SharedDesktop's own code, with stand-ins for Windows."""
    desktop = SharedDesktop.__new__(SharedDesktop)
    desktop.window, desktop.theirs, desktop.listener = MINE, 0, None
    desktop.last_key = desktop.began = float("-inf")
    desktop.own_click = desktop.disturbed = False
    state = SimpleNamespace(desktop=desktop, mouse=(10, 10), did=[], down=False, hand=(0, 0))
    api = MagicMock()

    def place(x, y):
        state.mouse = (x, y)
        state.did.append(("move", x, y))

    def event(flag, *_):
        state.did.append(("button", flag, state.mouse))
        state.mouse = (state.mouse[0] + state.hand[0], state.mouse[1] + state.hand[1])

    api.user32.SetCursorPos.side_effect = place
    api.user32.mouse_event.side_effect = event
    api.user32.GetAsyncKeyState.side_effect = lambda key: 0x8000 if state.down and key == 1 else 0
    monkeypatch.setattr(computer.ctypes, "windll", api, raising=False)
    monkeypatch.setattr(computer.time, "sleep", lambda secs: None)
    desktop.hands = SimpleNamespace(real_pixels=nullcontext, mouse_position=lambda: state.mouse,
                                    wait_for_free_keys=lambda: None, is_down=lambda key: False,
                                    VK_CONTROL=0x11, short=lambda name: name, KEYS={})
    desktop.front_window = lambda: MINE
    desktop.held = lambda names: nullcontext()
    return state


def test_a_click_borrows_the_pointer_and_keeps_the_users_hand(windows):
    windows.hand = (2, 0)
    windows.desktop.click(300, 400, "left", 1, [])
    presses = [one for one in windows.did if one[0] == "button"]
    assert presses[0] == ("button", 0x0002, (300, 400)) and presses[1][1] == 0x0004
    assert windows.mouse == (14, 10) and windows.desktop.own_click


def test_a_drag_of_the_user_is_never_interrupted(windows):
    windows.down = True
    with pytest.raises(HandsOff, match=IN_USE):
        windows.desktop.click(300, 400, "left", 1, [])
    assert windows.mouse == (10, 10) and windows.desktop.disturbed
    assert not [one for one in windows.did if one[0] == "button"]


def test_scrolling_and_dragging_bring_the_pointer_back(windows):
    windows.desktop.scroll(300, 400, "down", 3, [])
    assert windows.mouse == (10, 10)
    windows.desktop.drag((300, 400), (600, 700), [])
    assert windows.mouse == (10, 10)
    assert windows.did[-2] == ("button", 0x0004, (600, 700))


@pytest.mark.parametrize("what", ["key", "mouse", "window"])
def test_typing_stops_at_the_first_thing_the_user_does(windows, what):
    typed = []

    @contextmanager
    def pressed(*_):
        yield

    def letter(character):
        typed.append(character)
        if len(typed) == 3:
            if what == "key":
                windows.desktop.key_pressed(None, injected=False)
                windows.desktop.last_key += 1
            elif what == "mouse":
                windows.down = True
            else:
                windows.desktop.front_window = lambda: OTHER

    keys = SimpleNamespace(type=letter, pressed=pressed, tap=lambda key: None)
    windows.desktop.keys = lambda: SimpleNamespace(Controller=lambda: keys,
                                                   Key=SimpleNamespace(shift="shift"))
    with pytest.raises(HandsOff):
        windows.desktop.type_text("hello there")
    assert "".join(typed) == "hel" and windows.desktop.disturbed


def test_jarviss_own_keys_are_not_the_users(windows):
    windows.desktop.key_pressed("a", injected=True)
    assert windows.desktop.last_key == float("-inf")
    windows.desktop.key_pressed("a", injected=False)
    assert windows.desktop.last_key > 0
    assert "a" not in [value for value in vars(windows.desktop).values() if isinstance(value, str)]


def button(name="Save", kind=50000, patterns=(10000,), enabled=True):
    element = MagicMock(CurrentName=name, CurrentControlType=kind, CurrentIsEnabled=enabled,
                        CurrentIsPassword=False)
    found = {number: MagicMock() for number in patterns}
    element.GetCurrentPattern.side_effect = lambda number: found.get(number)
    element.invoke = found[10000].QueryInterface.return_value.Invoke if 10000 in found else MagicMock()
    return element


@pytest.mark.parametrize(("element", "works"), [
    (button(), True), (button(name="Delete"), False), (button(patterns=()), False),
    (button(patterns=(10000, 10015)), False), (button(enabled=False), False),
    (button(kind=50005), False)])
def test_only_the_same_enabled_plain_button_is_pressed(windows, element, works):
    windows.desktop.button_element = lambda x, y: (element, MagicMock())
    assert windows.desktop.press_button(5, 5, "Save") is works
    assert element.invoke.called is works


def test_a_button_whose_app_does_not_answer_is_not_pressed_twice(windows):
    element = button()
    element.invoke.side_effect = OSError("timeout")
    windows.desktop.button_element = lambda x, y: (element, MagicMock())
    assert windows.desktop.press_button(5, 5, "Save") is True
