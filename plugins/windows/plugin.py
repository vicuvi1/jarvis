"""Window control: put the window in front on the left or right half of its screen,
maximize, minimize or restore it, switch to another app's window, and close it.

Everything but closing is "safe": it loses nothing and is undone in a second. Closing can
lose unsaved work, so Jarvis asks first. The window is found with the system plugin's
open_windows(), which never lists Jarvis's own window.
"""
import asyncio
import ctypes
import re
import threading
import time
from ctypes import wintypes

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.system.plugin import BROWSERS, ask_to_close, open_windows, windows_of
from plugins.windows.layouts import Layouts

SW_MAXIMIZE = 3
SW_MINIMIZE = 6
SW_RESTORE = 9
SHOW = {"maximize": SW_MAXIMIZE, "minimize": SW_MINIMIZE, "restore": SW_RESTORE}
DONE = {"left": "On the left.", "right": "On the right.", "maximize": "Maximized.",
        "minimize": "Minimized.", "restore": "Back to its normal size."}
MONITOR_NEAREST = 2
ALT = 0x12
KEY_UP = 2
DESKTOP_TITLE = "Program Manager"
CLOSE_WAIT_SECS = 2.0
THIS = r"(?:this|that|it|the|this window|that window|the window|my window)"
NOT_IN_AN_APP = "No other app's window is in front."
APP_NAMES = {"code": "VS Code", "winword": "Word", "powerpnt": "PowerPoint", "msedge": "Edge",
             "windowsterminal": "Terminal", "calculatorapp": "Calculator", "applicationframehost": ""}
SPOKEN_APPS = 6
NOT_SWITCHED = "Windows didn't let me switch; look for the flashing button in the taskbar."


class MonitorInfo(ctypes.Structure):
    """What GetMonitorInfoW fills in; rcWork is the screen without the taskbar."""

    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def user32():
    return ctypes.windll.user32


def window_in_front() -> tuple[int, str] | None:
    """(handle, title) of the app window the user is in. None when it is Jarvis's own
    window, the desktop or the taskbar."""
    front = user32().GetForegroundWindow()
    for handle, title, _ in open_windows():
        if handle == front and title != DESKTOP_TITLE:
            return handle, title
    return None


def work_area(window: int) -> tuple[int, int, int, int]:
    """The screen the window is on, without the taskbar: left, top, width, height."""
    info = MonitorInfo()
    info.cbSize = ctypes.sizeof(info)
    monitor = user32().MonitorFromWindow(window, MONITOR_NEAREST)
    user32().GetMonitorInfoW(monitor, ctypes.byref(info))
    area = info.rcWork
    return area.left, area.top, area.right - area.left, area.bottom - area.top


def put_on_half(window: int, side: str):
    """Move and resize the window to the left or right half of its screen. A maximized
    window is restored first, because Windows doesn't move those."""
    left, top, width, height = work_area(window)
    user32().ShowWindow(window, SW_RESTORE)
    x = left if side == "left" else left + width // 2
    user32().MoveWindow(window, x, top, width // 2, height, True)


def arrange(window: int, how: str):
    if how in SHOW:
        user32().ShowWindow(window, SHOW[how])
    else:
        put_on_half(window, how)


def bring_to_front(window: int) -> bool:
    """Make the window the one in front. Windows only lets the app that has the keyboard
    hand it over, so for the moment of the switch our thread joins that app's input
    (AttachThreadInput). If that isn't enough, a tap on Alt is: Windows allows the switch right
    after a key press. True when the window really is in front afterwards."""
    api = user32()
    if api.IsIconic(window):
        api.ShowWindow(window, SW_RESTORE)
    front_thread = api.GetWindowThreadProcessId(api.GetForegroundWindow(), None)
    own_thread = threading.get_native_id()
    api.AttachThreadInput(own_thread, front_thread, True)
    api.SetForegroundWindow(window)
    api.AttachThreadInput(own_thread, front_thread, False)
    if api.GetForegroundWindow() != window:
        api.keybd_event(ALT, 0, 0, 0)
        api.keybd_event(ALT, 0, KEY_UP, 0)
        api.SetForegroundWindow(window)
    return api.GetForegroundWindow() == window


OTHER_WINDOW_SECS = 60


def matching_windows(name: str, windows: list[tuple[int, str, str]]) -> list[int]:
    """Handles of the named app's windows, topmost first; any browser for "browser"."""
    wanted = name.strip().lower()
    if wanted in ("browser", "web browser"):
        return [handle for handle, _, program in windows if program in BROWSERS]
    return windows_of(wanted, windows)


def find_window(name: str, windows: list[tuple[int, str, str]]) -> tuple[int, str] | None:
    """(handle, title) of the window to switch to: the topmost one of the named app."""
    handles = matching_windows(name, windows)
    titles = {handle: title for handle, title, _ in windows}
    return (handles[0], titles[handles[0]]) if handles else None


def app_name(title: str) -> str:
    """ "Inbox - Mozilla Firefox" -> "Mozilla Firefox": the part short enough to say."""
    return re.split(r" [-\u2013\u2014] ", title)[-1].strip()


class WindowsPlugin(BasePlugin):
    """Instant intents for the common phrases, and the same actions as tools for Claude."""

    async def setup(self):
        self.layouts = Layouts(self.ctx.store)

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[(rf"(?:put|move|snap|dock) {THIS}(?: window)? (?:on|to|onto) the "
                           r"(?P<how>left|right)(?: half| side)?(?: of (?:the|my) screen)?"),
                          r"snap (?P<how>left|right)"],
                handler=self.arrange_intent,
                examples=["Put this on the left half", "Move this window to the right"],
            ),
            Intent(
                patterns=[rf"(?P<how>maximi[sz]e|minimi[sz]e|restore)(?: {THIS})?(?: window)?",
                          rf"make {THIS}(?: window)? (?P<how>full ?screen)"],
                handler=self.arrange_intent,
                examples=["Maximize this", "Minimize this", "Make this full screen"],
            ),
            Intent(
                patterns=[r"(?:switch to |go to )?(?:the )?(?P<direction>next|previous) tab"],
                handler=self.tab_intent,
                examples=["Next tab", "Switch to the previous tab"],
            ),
            Intent(
                patterns=[r"(?:no,? )?(?:not (?:that|this) one,? )?(?:the )?other (?:one|window)",
                          r"(?:no,? )?not (?:that|this) (?:one|window)"],
                handler=self.other_window_intent,
                examples=["No, the other window"],
            ),
            Intent(
                patterns=[(r"(?:what|which) (?:windows|apps|programs) (?:are open|are running|do i have open)"
                           r"(?: right now)?"),
                          r"what(?:'s| is) open(?: right now)?", r"(?:list|show me) (?:the |my )?open (?:windows|apps)"],
                handler=self.open_apps_intent,
                examples=["What windows are open?"],
            ),
            Intent(
                patterns=[r"switch(?: over)? to (?:the |my )?(?P<app>.+?)(?: window| app)?"],
                handler=self.switch_intent,
                examples=["Switch to the browser", "Switch to Notepad"],
            ),
            Intent(
                patterns=[r"(?:save|remember) (?:this|my|the|these) (?:window )?(?:layout|windows|window positions) as (?P<name>[\w -]{2,30})"],
                handler=self.save_layout_intent,
                examples=["Save this window layout as study"],
            ),
            Intent(
                patterns=[r"(?:restore|open|load|use|go to) (?:my |the )?(?P<name>[\w -]{2,30}?) (?:window )?layout",
                          r"put my windows back(?: (?:like|to|as) (?:my |the )?(?P<name>[\w -]{2,30}?)(?: layout)?)?"],
                handler=self.layout_intent,
                examples=["Restore my study layout"],
            ),
            Intent(
                patterns=[r"close (?:this|that|it|the window|this window|that window)"],
                handler=self.close_intent,
                risk="confirm", prepare=self.what_to_close,
                preview=lambda match: match.targets[0][1],
                confirm_prompt="Close the window in front?",
                examples=["Close this window", "Close this"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="arrange",
                 description="Move or resize the window the user is working in: left or "
                             "right half of the screen, maximize, minimize, or restore "
                             "(normal size).",
                 input_schema={
                     "type": "object",
                     "properties": {"how": {"type": "string", "enum": list(DONE)}},
                     "required": ["how"]},
                 handler=self.arrange_tool),
            Tool(name="switch_to",
                 description="Bring an open app's window to the front, by app name or a "
                             "word from its title; \"browser\" means whichever browser is "
                             "open. It does not start apps: for that use system__open_app.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}},
                               "required": ["name"]},
                 handler=self.switch_tool),
            Tool(name="list",
                 description="The open windows, topmost first, as title and program name.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.list_tool),
            Tool(name="save_layout",
                 description="Remember where all open windows are now, under a short name, to restore it later.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                 handler=self.save_layout_tool),
            Tool(name="restore_layout",
                 description="Put the open windows back where they were in a saved layout. Without a name: which there are. "
                             "Apps that aren't open are named; open them first with system__open_app.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string", "default": ""}}},
                 handler=self.restore_layout_tool),
            Tool(name="delete_layout", description="Forget a saved window layout.", risk="confirm",
                 check_first=lambda args: None if args["name"].strip().lower() in self.layouts.names()
                 else "There is no layout with that name.",
                 confirm_prompt="Forget the window layout {name}?",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
                 handler=self.delete_layout_tool),
            Tool(name="close_front",
                 description="Close only the window the user is working in, like clicking "
                             "its X. To close an app by name use system__close_app.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.close_tool,
                 risk="confirm", target=self.close_target,
                 confirm_prompt="Close the window in front?"),
        ]

    def save_layout(self, name: str) -> str:
        count = self.layouts.save(name.strip().lower(), open_windows())
        return f"Saved {count} window{'s' if count != 1 else ''} as {name.strip().lower()}." if count else "There are no open windows to remember."

    def restore_layout(self, name: str) -> str | None:
        """None for a layout nobody saved."""
        found = self.layouts.restore(name.strip().lower(), open_windows())
        if not found:
            return None
        put_back, missing = found
        gone = f" Not open: {', '.join(missing)}." if missing else ""
        return (f"Put {put_back} window{'s' if put_back != 1 else ''} back." if put_back else "None of those apps are open.") + gone

    async def save_layout_intent(self, match: IntentMatch) -> str:
        return self.save_layout(match.groups["name"])

    async def layout_intent(self, match: IntentMatch) -> str | None:
        names = self.layouts.names()
        return self.restore_layout(match.groups.get("name") or (names[0] if len(names) == 1 else ""))

    async def save_layout_tool(self, args: dict) -> ToolResult:
        return ToolResult(self.save_layout(args["name"]))

    async def restore_layout_tool(self, args: dict) -> ToolResult:
        done = self.restore_layout(args.get("name") or "")
        return ToolResult(done or f"Saved layouts: {', '.join(self.layouts.names()) or 'none'}.", is_error=bool(args.get("name")) and not done)

    async def delete_layout_tool(self, args: dict) -> ToolResult:
        gone = self.layouts.delete(args["name"].strip().lower())
        return ToolResult("Forgotten.") if gone else ToolResult("There is no layout with that name.", is_error=True)

    def arrange_front(self, how: str) -> str | None:
        """Arrange the window in front and return what to say; None when there is none."""
        front = window_in_front()
        if not front:
            return None
        arrange(front[0], how)
        return DONE[how]

    async def arrange_intent(self, match: IntentMatch) -> str:
        said = match.groups["how"].lower().replace("ise", "ize")
        how = "maximize" if said.startswith("full") else said
        return self.arrange_front(how) or NOT_IN_AN_APP

    async def arrange_tool(self, args: dict) -> ToolResult:
        if args["how"] not in DONE:
            return ToolResult(f"how must be one of: {', '.join(DONE)}.", is_error=True)
        done = self.arrange_front(args["how"])
        return ToolResult(done or NOT_IN_AN_APP, is_error=not done)

    async def tab_intent(self, match: IntentMatch) -> str:
        api = user32()
        handle = api.GetForegroundWindow()
        app = next((app for hwnd, _, app in open_windows() if hwnd == handle), "")
        trusted = {name.strip().lower() for name in self.ctx.settings.get("tab_apps").split(",")}
        if app not in BROWSERS or app not in trusted:
            return "Focus a trusted browser first. You can choose browsers in Window settings."
        if api.GetForegroundWindow() != handle:
            return "The focused window changed. I skipped the shortcut."
        # Ctrl+Tab or Ctrl+Shift+Tab. Never release a key the user is holding.
        if any(api.GetAsyncKeyState(key) & 0x8000 for key in (9, 16, 17, 18, 91, 92)):
            return "Release the modifier keys and try again."
        keys = [17, 9] if match.groups["direction"] == "next" else [17, 16, 9]
        pressed = []
        try:
            for key in keys:
                api.keybd_event(key, 0, 0, 0)
                pressed.append(key)
        finally:
            for key in reversed(pressed):
                api.keybd_event(key, 0, KEY_UP, 0)
        return "Tab shortcut sent."

    async def switch_intent(self, match: IntentMatch) -> str | None:
        """No such window: None lets Claude answer (it may open the app instead)."""
        windows = open_windows()
        found = find_window(match.groups["app"], windows)
        if not found:
            return None
        self.last_switch = (matching_windows(match.groups["app"], windows), 0, time.monotonic())
        if not bring_to_front(found[0]):
            return NOT_SWITCHED
        return f"Switched to {app_name(found[1])}."

    async def other_window_intent(self, match: IntentMatch) -> str | None:
        """ "No, the other window" right after a switch: the next window of that app. Otherwise
        None: Claude works out what "the other one" means."""
        handles, shown, at = getattr(self, "last_switch", None) or ([], 0, 0.0)
        if time.monotonic() - at > OTHER_WINDOW_SECS:
            return None
        titles = {handle: title for handle, title, _ in open_windows()}
        others = [handle for handle in handles[shown + 1:] + handles[:shown] if handle in titles]
        if not others:
            return "That's the only window it has."
        self.last_switch = (handles, handles.index(others[0]), time.monotonic())
        if not bring_to_front(others[0]):
            return NOT_SWITCHED
        return f"Switched to {titles[others[0]]}."

    async def switch_tool(self, args: dict) -> ToolResult:
        found = find_window(args["name"], open_windows())
        if not found:
            return ToolResult(f"No open window matches {args['name']!r}.", is_error=True)
        if not bring_to_front(found[0]):
            return ToolResult(NOT_SWITCHED, is_error=True)
        return ToolResult("That window is in front now.")

    async def open_apps_intent(self, match: IntentMatch) -> str:
        """Only the apps' names: a window's title can be long or private."""
        names = list(dict.fromkeys(APP_NAMES.get(program, program.capitalize()) or title
                                   for _, title, program in open_windows() if title != DESKTOP_TITLE))
        if not names:
            return "No windows are open."
        said, more = names[:SPOKEN_APPS], len(names) - SPOKEN_APPS
        if more > 0:
            said.append(f"{more} more")
        return f"{said[0]} is open." if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]} are open."

    async def list_tool(self, args: dict) -> ToolResult:
        lines = [f"{title} ({program})" for _, title, program in open_windows()]
        return ToolResult("\n".join(lines) or "No windows are open.", untrusted=True)

    to_close: tuple[int, str] | None = None

    def what_to_close(self, match: IntentMatch) -> str | None:
        """Before the question: the window the user means. It is closed after the yes even when
        another one (or Jarvis's own, for a click on Yes) is in front by then."""
        front = window_in_front()
        if not front:
            return NOT_IN_AN_APP
        match.targets = (front,)
        return None

    async def close_target(self, args: dict) -> str:
        """The same for the tool; the bridge asks again after the yes and stops when another
        app's window is in front."""
        front = window_in_front()
        if front:
            self.to_close = front
        elif not self.to_close:
            return ""
        return f"{app_name(self.to_close[1])} (window {self.to_close[0]})"

    async def close(self, window: tuple[int, str] | None) -> tuple[bool, str]:
        """Ask a window to close, then look again: it is only called closed when it is
        really gone (with unsaved work it stays open and asks to save)."""
        if not window:
            return False, NOT_IN_AN_APP
        handle, title = window
        if all(handle != open_ for open_, _, _ in open_windows()):
            return False, "That window is already closed."
        ask_to_close(handle)
        waited = 0.0
        while waited < CLOSE_WAIT_SECS and any(handle == open_ for open_, _, _ in open_windows()):
            await asyncio.sleep(0.2)
            waited += 0.2
        if any(handle == open_ for open_, _, _ in open_windows()):
            return False, "It didn't close; it may be asking to save your work."
        return True, f"Closed {app_name(title)}."

    async def close_intent(self, match: IntentMatch) -> str:
        return (await self.close(match.targets[0] if match.targets else window_in_front()))[1]

    async def close_tool(self, args: dict) -> ToolResult:
        window, self.to_close = window_in_front() or self.to_close, None
        closed, said = await self.close(window)
        return ToolResult("Closed." if closed else said, is_error=not closed)
