import sys

import pytest

from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401

NOTEPAD, FIREFOX, WORD, DESKTOP, JARVIS = 1, 2, 3, 9, 50
OPEN = [(NOTEPAD, "Untitled - Notepad", "notepad"),
        (FIREFOX, "Inbox — Mozilla Firefox", "firefox"),
        (WORD, "Report.docx - Word", "winword"),
        (DESKTOP, "Program Manager", "explorer")]


class FakeUser32:
    """Records what would have been done to real windows. One screen of 1920x1040 without
    the taskbar, starting at x = 100 (a second monitor)."""

    def __init__(self):
        self.front = NOTEPAD
        self.minimized = set()
        self.calls = []
        self.locked = False

    def GetForegroundWindow(self):
        return self.front

    def MonitorFromWindow(self, window, flags):
        return 77

    def GetMonitorInfoW(self, monitor, info):
        area = info._obj.rcWork
        area.left, area.top, area.right, area.bottom = 100, 0, 2020, 1040
        return 1

    def ShowWindow(self, window, how):
        self.calls.append(("show", window, how))
        self.minimized.discard(window)

    def MoveWindow(self, window, x, y, width, height, repaint):
        self.calls.append(("move", window, x, y, width, height))

    def IsIconic(self, window):
        return window in self.minimized

    def GetWindowThreadProcessId(self, window, process_id):
        return 1000 + window

    def AttachThreadInput(self, own, other, attach):
        self.calls.append(("attach", other, attach))

    def keybd_event(self, key, scan, flags, extra):
        self.calls.append(("key", key, flags))

    def SetForegroundWindow(self, window):
        if not self.locked:
            self.front = window


@pytest.fixture
def desk(jarvis, monkeypatch):  # noqa: F811
    """The windows plugin over a fake desktop: no real window is read, moved or closed.
    `asked` lists the windows that were asked to close."""
    module = sys.modules[type(jarvis.manager.plugins["windows"].plugin).__module__]
    fake = FakeUser32()
    fake.open, fake.asked = list(OPEN), []

    def obey(handle):
        fake.asked.append(handle)
        fake.open[:] = [window for window in fake.open if window[0] != handle]

    monkeypatch.setattr(module, "user32", lambda: fake)
    monkeypatch.setattr(module, "open_windows", lambda: list(fake.open))
    monkeypatch.setattr(module, "ask_to_close", obey)
    monkeypatch.setattr(module, "CLOSE_WAIT_SECS", 0.3)
    fake.module = module
    return fake


async def test_left_and_right_half_of_the_windows_own_screen(jarvis, desk):  # noqa: F811
    assert await say(jarvis, "Put this on the left half.") == "On the left."
    assert desk.calls == [("show", NOTEPAD, 9), ("move", NOTEPAD, 100, 0, 960, 1040)]
    desk.calls.clear()
    assert await say(jarvis, "Move this window to the right side of the screen") == "On the right."
    assert desk.calls[-1] == ("move", NOTEPAD, 1060, 0, 960, 1040)
    done = await jarvis.manager.run_tool("windows__arrange", {"how": "left"})
    assert done.content == "On the left." and desk.calls[-1][2] == 100


async def test_maximize_minimize_restore(jarvis, desk):  # noqa: F811
    assert await say(jarvis, "Maximize this") == "Maximized."
    assert await say(jarvis, "Make this full screen") == "Maximized."
    assert await say(jarvis, "Minimise this window") == "Minimized."
    assert await say(jarvis, "Restore this window") == "Back to its normal size."
    assert desk.calls == [("show", NOTEPAD, 3), ("show", NOTEPAD, 3), ("show", NOTEPAD, 6),
                          ("show", NOTEPAD, 9)]
    assert (await jarvis.manager.run_tool("windows__arrange", {"how": "sideways"})).is_error
    assert len(desk.calls) == 4


async def test_jarvis_own_window_and_the_desktop_are_never_touched(jarvis, desk):  # noqa: F811
    for front in (JARVIS, DESKTOP, 0):
        desk.front = front
        assert await say(jarvis, "Maximize this") == "No other app's window is in front."
        assert await say(jarvis, "Put this on the left") == "No other app's window is in front."
        assert (await jarvis.manager.run_tool("windows__arrange", {"how": "minimize"})).is_error
        assert await say(jarvis, "Close this window") == "No other app's window is in front."
    assert desk.calls == [] and desk.asked == []


async def test_switch_to_an_app_or_the_browser(jarvis, desk):  # noqa: F811
    desk.minimized.add(FIREFOX)
    assert await say(jarvis, "Switch to the browser") == "Switched to Mozilla Firefox."
    assert desk.front == FIREFOX
    assert desk.calls == [("show", FIREFOX, 9), ("attach", 1000 + NOTEPAD, True),
                          ("attach", 1000 + NOTEPAD, False)]
    assert await say(jarvis, "Switch to Word.") == "Switched to Word."
    assert desk.front == WORD
    assert await say(jarvis, "Switch to Spotify") is None
    assert desk.front == WORD
    switched = await jarvis.manager.run_tool("windows__switch_to", {"name": "notepad"})
    assert not switched.is_error and desk.front == NOTEPAD
    missing = await jarvis.manager.run_tool("windows__switch_to", {"name": "Spotify"})
    assert missing.is_error

    desk.locked = True
    assert (await say(jarvis, "Switch to Word")).startswith("Windows didn't let me switch")
    assert (await jarvis.manager.run_tool("windows__switch_to", {"name": "Word"})).is_error


async def test_close_this_window_asks_and_reports_what_really_happened(jarvis, desk):  # noqa: F811
    tools = jarvis.manager.tools()
    assert tools["windows__close_front"][1].risk == "confirm"
    assert {tools[f"windows__{name}"][1].risk for name in ("arrange", "switch_to", "list")} == {
        "safe"}

    jarvis.manager.app_settings.set("confirm_simple", True)
    assert await say(jarvis, "Close this window") == "Close the window in front? Say yes or no."
    assert desk.asked == []
    assert await confirm(jarvis) == "Closed Notepad."
    assert desk.asked == [NOTEPAD]

    desk.front = WORD
    desk.module.ask_to_close = desk.asked.append
    assert await say(jarvis, "Close this") == "Close the window in front? Say yes or no."
    assert await confirm(jarvis) == "It didn't close; it may be asking to save your work."
    assert desk.asked == [NOTEPAD, WORD]
    stuck = await jarvis.manager.run_tool("windows__close_front", {})
    assert stuck.is_error
    jarvis.manager.app_settings.set("confirm_simple", False)
    assert await say(jarvis, "Close this") == "It didn't close; it may be asking to save your work."


def test_close_by_name_still_belongs_to_the_system_plugin(jarvis):  # noqa: F811
    """Only looks at which intent matches; nothing is run."""
    assert jarvis.manager.match("Close Notepad")[0].name == "system"
    assert jarvis.manager.match("Close this window")[0].name == "windows"
    assert jarvis.manager.match("Close that")[0].name == "windows"


async def test_window_list_is_untrusted(jarvis, desk):  # noqa: F811
    listed = await jarvis.manager.run_tool("windows__list", {})
    assert listed.untrusted and listed.content.startswith("Untitled - Notepad (notepad)\n")


async def test_tabs_only_in_trusted_foreground_browser(jarvis, desk):  # noqa: F811
    assert "trusted browser" in await say(jarvis, "Next tab")
    assert not desk.calls
    desk.front = FIREFOX
    desk.GetAsyncKeyState = lambda key: 0
    assert await say(jarvis, "Switch to the previous tab") == "Tab shortcut sent."
    assert desk.calls == [("key", key, 0) for key in (17, 16, 9)] + [
        ("key", key, 2) for key in (9, 16, 17)]
    jarvis.manager.plugins["windows"].plugin.ctx.settings.set("tab_apps", "chrome")
    assert "trusted browser" in await say(jarvis, "Next tab")
