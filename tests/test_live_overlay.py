# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""What Jarvis shows on the screen in live and guide mode (ui/live_overlay.py, live_pictures.py), the
yes card there, and password managers being black in every screenshot."""
import asyncio
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from PIL import Image

from core.paths import PROJECT_DIR
from plugins.screen import private_windows
from plugins.tasks import computer
from plugins.tasks.computer import Computer
from tests.test_first_plugins import claude_says, jarvis, text  # noqa: F401
from tests.test_live_mode import LiveDesktop, do, quick, screen  # noqa: F401
from ui import live_overlay, live_pictures
from ui.live_overlay import LiveOverlay, LiveView

SEND = {"id": "a1", "job_id": "task-7", "summary": "May I click “Send”?", "preview": ""}


def view(*events, scale=1.0, motion=True):
    seen = LiveView(1920, 1080, scale, lambda: (100, 100), motion)
    for event in ({"kind": "start"}, *events):
        seen.take({"job": 7, **event}, 0.0)
    return seen


def asking(scale=1.0):
    return view({"kind": "ask", "id": "a1", "question": SEND["summary"]}, scale=scale)


def middle_of(button, seen):
    left, top, right, bottom = live_pictures.buttons(seen.question["question"])[button]
    return round((left + right) / 2 * seen.scale), round((top + bottom) / 2 * seen.scale)


def test_the_colours_are_the_windows_own():
    css = (PROJECT_DIR / "ui" / "web" / "tokens.css").read_text(encoding="utf-8").split("body.light")[0]
    tokens = dict(re.findall(r"--([\w-]+):\s*(#\w+);", css))
    names = {"TOP": "surface-3", "BOTTOM": "surface-1", "BUTTON": "surface-2", "TEXT": "text",
             "MUTED": "muted", "INK": "ink", "ACCENT": "accent", "LISTENING": "listening",
             "THINKING": "thinking", "WARNING": "warning", "SUCCESS": "success", "DANGER": "danger"}
    assert {name: getattr(live_pictures, name) for name in names} == {
        name: tokens[token] for name, token in names.items()}


@pytest.mark.parametrize("kind", live_overlay.LOOKS)
def test_every_kind_has_a_bar(kind):
    picture, left, top = view({"kind": kind}).bar(1.0)
    assert left + picture.width // 2 == 960 and top == 0


def test_the_pointer_glides_from_the_mouse_and_arrives_exactly():
    seen = view({"kind": "work", "point": (900, 500)})
    assert seen.place(0.0) == (100, 100)
    assert 100 < seen.place(0.05)[0] < 900
    assert seen.place(live_overlay.GLIDE_SECS) == (900, 500)
    picture, left, top = seen.pointer(1.0)
    tip = (900 - left, 500 - top)
    assert tip == (picture.width // 2, picture.height // 2), "the tip is on the place itself"
    assert view({"kind": "work", "point": (900, 500)}, motion=False).place(0.0) == (900, 500)


def test_the_click_ring_waits_until_the_pointer_is_there():
    seen = view({"kind": "work", "point": (900, 500)})
    seen.take({"job": 7, "kind": "click", "point": (900, 500)}, 0.05)
    assert seen.tapped == live_overlay.GLIDE_SECS and seen.place(0.1) != (900, 500)


def test_the_bar_makes_room_for_what_happens_at_the_top():
    assert view({"kind": "click", "point": (900, 60)}).bar(1.0)[2] > 900
    assert view({"kind": "click", "point": (900, 1000)}).bar(1.0)[2] == 0


def test_finished_stays_for_a_moment_and_a_stop_disappears_at_once():
    done = view({"kind": "done"}, {"kind": "end"})
    assert done.bar(0.5) and done.bar(live_overlay.STAYS_SECS) is None
    assert view({"kind": "think"}, {"kind": "end"}).bar(0.0) is None


def test_events_of_another_job_change_nothing():
    seen = view({"kind": "think"})
    seen.take({"job": 8, "kind": "ask", "id": "x", "question": "Pay?"}, 0.0)
    seen.take({"job": 8, "kind": "end"}, 0.0)
    assert seen.kind == "think" and not seen.question and seen.bar(0.0)


@pytest.mark.parametrize("scale", [1.0, 1.5])
@pytest.mark.parametrize("button", ["yes", "no"])
def test_a_click_on_a_button_answers_that_question_once(button, scale):
    seen = asking(scale)
    place = middle_of(button, seen)
    seen.press(*place, now=5.0)
    assert seen.release(*place) == ("a1", button == "yes")
    assert seen.release(*place) is None and not seen.question


def test_only_a_whole_click_on_one_button_counts():
    seen = asking()
    yes, no = middle_of("yes", seen), middle_of("no", seen)
    seen.press(*yes, now=0.2)
    assert seen.release(*yes) is None, "the card has only just appeared under the mouse"
    seen.press(*no, now=5.0)
    assert seen.release(*yes) is None
    seen.press(20, 20, now=5.0)
    assert seen.release(*yes) is None and seen.question


def test_a_yes_is_only_possible_when_the_whole_question_can_be_read():
    assert live_pictures.fits(SEND["summary"])
    assert not live_pictures.fits("word " * 100) and not live_pictures.fits("w" * 200)
    assert not live_pictures.fits("")


def test_only_the_question_of_the_job_on_the_screen_becomes_a_card():
    overlay = LiveOverlay()
    overlay.job, overlay.thread = 7, SimpleNamespace(is_alive=lambda: True)
    other = {**SEND, "id": "a2", "job_id": "task-8"}
    assert overlay.show_question([other]) == ""
    assert overlay.show_question([{**SEND, "preview": "the whole email"}]) == ""
    assert overlay.events.empty()
    assert overlay.show_question([other, SEND]) == "a1"
    assert overlay.events.get()["question"] == SEND["summary"]
    assert overlay.show_question([other]) == "" and overlay.events.get()["kind"] == "answered"
    overlay.thread = SimpleNamespace(is_alive=lambda: False)
    assert overlay.show_question([SEND]) == "", "nothing can be drawn: the notification asks"


def test_after_the_answer_it_no_longer_says_waiting():
    seen = view({"kind": "approve"}, {"kind": "ask", "id": "a1", "question": SEND["summary"]})
    seen.take({"job": 7, "kind": "answered"}, 1.0)
    assert seen.kind == "work" and not seen.question


class FakeWindows:
    """Stands in for win32gui: remembers the windows and hands clicks to the card."""

    def __init__(self):
        self.classes, self.windows, self.shown, self.clicks = {}, {}, {}, []
        self.closed = []

    def __getattr__(self, name):
        return lambda *args: 1

    def GetCursorPos(self):
        return 5, 5

    def RegisterClass(self, window):
        self.classes[window.lpszClassName] = window.lpfnWndProc

    def CreateWindowEx(self, flags, name, *_):
        handle = len(self.windows) + 1
        self.windows[handle] = (flags, name)
        return handle

    def UpdateLayeredWindow(self, handle, _, place, size, *__):
        self.shown[handle] = (place, size)

    def ShowWindow(self, handle, how):
        if not how:
            self.shown.pop(handle, None)

    def DestroyWindow(self, handle):
        self.closed.append(handle)

    def PumpWaitingMessages(self):
        if self.clicks:
            message, x, y = self.clicks.pop(0)
            if message is None:
                raise KeyboardInterrupt
            next(iter(self.classes.values()))[message](3, message, 0, y << 16 | x)


def test_the_windows_are_drawn_clicked_and_closed(monkeypatch):
    windows = FakeWindows()
    names = {"WS_EX_LAYERED": 0x80000, "WS_EX_TOOLWINDOW": 0x80, "WS_EX_TOPMOST": 8, "WS_POPUP": 0,
             "IDC_HAND": 1, "WM_LBUTTONDOWN": 0x201, "WM_LBUTTONUP": 0x202, "WM_MOUSEACTIVATE": 0x21}
    windows.WNDCLASS = SimpleNamespace
    monkeypatch.setitem(sys.modules, "win32gui", windows)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(**names))
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetSystemMetrics=lambda n: (2880, 1620)[n]))
    dll = MagicMock()
    dll.user32.GetDpiForWindow.return_value = 144
    monkeypatch.setattr(live_overlay.ctypes, "windll", dll, raising=False)
    monkeypatch.setattr(live_overlay, "STEADY_SECS", 0)
    answers, scenes = [], []

    def answer(approval, yes):
        answers.append((approval, yes))
        windows.clicks.append((None, 0, 0))

    overlay = LiveOverlay(answer)
    pump = windows.PumpWaitingMessages

    def pumping():
        scenes.append(dict(windows.shown))
        if len(scenes) == 40:
            overlay.events.put({"job": 7, "kind": "ask", "id": "a1", "question": SEND["summary"]})
        if len(scenes) == 60:
            place = middle_of("yes", asking(1.5))
            windows.clicks += [(0x201, *place), (0x202, *place)]
        assert len(scenes) < 200, "the click never became an answer"
        pump()

    windows.PumpWaitingMessages = pumping
    overlay.events.put({"job": 7, "kind": "start"})
    overlay.events.put({"job": 7, "kind": "work", "point": (1000, 800)})
    with pytest.raises(KeyboardInterrupt):
        overlay.render()
    flags = [flags for flags, _ in windows.windows.values()]
    assert [bool(one & 0x20) for one in flags] == [True, True, False], "only the card takes clicks"
    assert all(one & 0x08000000 for one in flags), "none of them ever takes the keyboard"
    assert set(scenes[39]) == {1, 2} and set(scenes[59]) == {2, 3}, "the card stands in for the bar"
    (left, top), (width, height) = scenes[39][2]
    assert (left + width // 2, top + height // 2) == (1000, 800)
    assert answers == [("a1", True)] and windows.closed == [1, 2, 3]


async def test_the_pointer_is_at_the_button_before_the_question(screen):
    events = []

    async def collect(event):
        events.append((event["kind"], event["point"]))

    screen.manager.bus.subscribe("live_indicator", collect)
    screen.desktop.names[(100, 100)] = "Send"
    screen.answers = [True]
    screen.replies = [claude_says(do("left_click", coordinate=[50, 50]), stop_reason="tool_use"),
                      claude_says(text("Sent."))]
    await screen.manager.run_tool("tasks__on_screen", {"goal": "send it"})
    await screen.plugin.latest.running
    kinds = [kind for kind, _ in events]
    assert events.index(("work", (100, 100))) < kinds.index("approve") < events.index(("click", (100, 100)))
    assert kinds[-2:] == ["done", "end"]


@pytest.fixture
async def hands():
    desktop, state = LiveDesktop(), SimpleNamespace(meanwhile=lambda: None)

    async def ask(question):
        state.meanwhile()
        return True

    state.computer, state.desktop = Computer(desktop, ask, lambda reason: None), desktop
    await state.computer.grant()
    yield state
    state.computer.end()


async def test_after_a_yes_another_button_there_is_not_clicked(hands):
    hands.desktop.names[(100, 100)] = "Send"
    hands.meanwhile = lambda: hands.desktop.names.update({(100, 100): "Delete"})
    content, is_error = await hands.computer.run("left_click", {"coordinate": [50, 50]})
    assert is_error and content == computer.CHANGED_MEANWHILE and hands.desktop.done == []


@pytest.mark.parametrize("keys", ["Return", "alt+F4"])
async def test_after_a_yes_keys_never_go_to_another_app(hands, keys):
    hands.desktop.front = "outlook"
    hands.meanwhile = lambda: setattr(hands.desktop, "front", "chrome")
    content, is_error = await hands.computer.run("key", {"text": keys})
    assert is_error and content == computer.CHANGED_MEANWHILE and hands.desktop.done == []


async def test_aiming_never_fails_whatever_claude_sends(hands):
    aim = hands.computer.aim
    assert aim("left_click", {"coordinate": [50, 50]}) == (100, 100)
    for args in ({}, {"coordinate": [9999, 1]}, {"coordinate": "here"}, {"coordinate": ["a", None]}):
        assert aim("left_click", args) is None
    assert aim("zoom", {"coordinate": [50, 50]}) is None
    await asyncio.sleep(0)


def test_password_managers_are_black_but_what_covers_them_stays():
    white = Image.new("RGB", (100, 100), "white")
    windows = [("chrome", (50, 0, 100, 100), True), ("bitwarden", (20, 20, 80, 80), True),
               ("explorer", (0, 0, 100, 100), True)]
    seen = private_windows.blacked_out(white, [windows, windows])
    assert seen.getpixel((30, 30)) == seen.getpixel((49, 79)) == (0, 0, 0)
    assert seen.getpixel((60, 50)) == seen.getpixel((10, 10)) == seen.getpixel((30, 80)) == (255, 255, 255)
    assert white.getpixel((30, 30)) == (255, 255, 255)


def test_a_see_through_window_covers_nothing_and_a_late_one_counts():
    white = Image.new("RGB", (100, 100), "white")
    secret = ("keepassxc", (0, 0, 50, 50), True)
    overlay = ("jarvis", (0, 0, 100, 100), False)
    assert private_windows.blacked_out(white, [[overlay, secret]]).getpixel((10, 10)) == (0, 0, 0)
    assert private_windows.blacked_out(white, [[], [secret]]).getpixel((10, 10)) == (0, 0, 0)
    # The second screen begins left of the main one.
    moved = private_windows.blacked_out(white, [[("1password", (-50, 0, -40, 10), True)]], (-50, 0))
    assert moved.getpixel((5, 5)) == (0, 0, 0) and moved.getpixel((15, 5)) == (255, 255, 255)
    assert private_windows.blacked_out(white, [[overlay]]) is white
