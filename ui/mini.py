"""Mini Jarvis: a small window in the corner of the screen while you work in another app. It
shows what Jarvis heard, its answer, and its yes/no questions.

It must never take the keyboard from the app in front. So pywebview makes it with focus=False
(Windows then doesn't activate it), and it is shown with Windows' own "show without activating"
call: pywebview's show() would activate it.
"""
import ctypes
import json
import queue
import sys
import threading
from ctypes import wintypes

import webview
from loguru import logger

WIDTH, HEIGHT = 304, 112
MARGIN = 16
STAYS_SECS = 6
SHOWN_FOR = {"listening", "thinking", "speaking"}
FOR_THE_PAGE = {"status", "user", "assistant", "assistant_end", "confirm", "work", "overheard", "stranger", "ignored", "privacy"}
PLACE = "mini_place"  # setting: where the user dragged it, as [left, top]

SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
TOPMOST, NO_SIZE_NO_ACTIVATE = -1, 0x0001 | 0x0010
NEAREST_MONITOR = 2
EXTENDED_STYLE, TOOL_WINDOW, APP_WINDOW = -20, 0x80, 0x40000
ROUND_CORNERS = (33, 2)
# A full-screen game, video or presentation is in front (SHQueryUserNotificationState).
FULL_SCREEN = {2, 3, 4}


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def windows():
    """Windows' window functions, with 64-bit window handles. Our own copy of them: ctypes.windll is shared,
    and pywebview's own move (dragging this window) fails once SetWindowPos has these types."""
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    return user32


def handle(window) -> int:
    return window.native.Handle.ToInt64() if window and window.native else 0


def full_screen_in_front() -> bool:
    state = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value in FULL_SCREEN


def other_app_full_screen(own_window) -> bool:
    """The same, but Jarvis's own big screen doesn't count."""
    return full_screen_in_front() and windows().GetForegroundWindow() != handle(own_window)


class MiniApi:
    """What the buttons of the small window may do."""

    def __init__(self, send_text, answer_approval, open_jarvis, dismiss):
        self._dismiss = dismiss
        self._send_text, self._answer_approval, self._open_jarvis = send_text, answer_approval, open_jarvis

    def answer(self, approval_id: str, yes: bool):
        """approval_id: the question that was on the small window when the button was pressed."""
        self._answer_approval(approval_id, yes)

    def dismiss(self):
        self._dismiss()

    def stop(self):
        self._send_text("stop")

    def open(self):
        self._open_jarvis()


class MiniJarvis:
    """Decides when the small window is there, and tells its page what happens. on_event() only
    puts the event in a queue: the work is done on an own thread."""

    def __init__(self, page: str, main_window, send_text, answer_approval, open_jarvis, timers=list):
        """timers(): the running ones, shown at the bottom."""
        self.page, self.main_window, self.timers = page, main_window, timers
        self.api = MiniApi(send_text, answer_approval, open_jarvis, self.dismiss)
        self.dismissed = False
        self.settings = None
        self.seconds = STAYS_SECS
        self.corner = ""
        self.approvals_only = False
        self.window = None
        self.enabled = False
        self.shown = False
        self.put_at: tuple[int, int] | None = None
        self.asking = False
        self.hide_timer: threading.Timer | None = None
        self.events = queue.Queue()
        threading.Thread(target=self.handle_events, daemon=True).start()

    def configure(self, settings):
        self.settings = settings
        self.seconds = settings.get("mini_seconds")
        if self.corner != settings.get("mini_corner"):  # a newly chosen corner beats the old place
            if self.corner:
                settings.set(PLACE, None)
            self.corner = settings.get("mini_corner")
        self.approvals_only = settings.get("mini_mode") == "approvals"
        if self.shown:
            self.hide()
            if self.asking:
                self.show()

    def dismiss(self):
        self.dismissed = True
        self.hide()

    def set_enabled(self, on: bool):
        if sys.platform != "win32":
            return
        self.enabled = on
        if on and not self.window:
            self.window = webview.create_window(
                "Mini Jarvis", self.page, js_api=self.api, width=WIDTH, height=HEIGHT,
                min_size=(WIDTH, HEIGHT), frameless=True, easy_drag=False, on_top=True, focus=False,
                hidden=True, resizable=False, background_color="#0e1812")
            self.window.events.loaded += self.style
        if not on:
            self.asking = self.dismissed = False
            self.hide()
            if self.window:
                self.events.put({"type": "reset"})

    def style(self):
        """Round corners, and no button on the taskbar."""
        user32, hwnd = windows(), handle(self.window)
        style = user32.GetWindowLongW(hwnd, EXTENDED_STYLE)
        user32.SetWindowLongW(hwnd, EXTENDED_STYLE, (style | TOOL_WINDOW) & ~APP_WINDOW)
        attribute, value = ROUND_CORNERS
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), attribute, ctypes.byref(ctypes.c_int(value)), 4)

    def on_event(self, event: dict):
        if self.enabled and event["type"] in FOR_THE_PAGE:
            self.events.put(event)

    def handle_events(self):
        while True:
            event = self.events.get()
            try:
                self.window.evaluate_js(f"mini.onEvent({json.dumps(event)})")
                self.show_or_hide(event)
            except Exception:  # noqa: BLE001
                logger.exception("Mini Jarvis couldn't show an event")

    def show_or_hide(self, event: dict):
        if event["type"] == "user" or (event["type"] == "status" and event["value"] == "listening"):
            self.dismissed = False
        if event["type"] == "confirm":
            self.asking = event["prompt"] is not None
            if self.asking:
                self.dismissed = False
                self.show()
            elif self.approvals_only:
                self.hide()
            else:
                self.hide_soon()
        elif event["type"] == "status" and event["value"] in SHOWN_FOR:
            self.show()
        elif event["type"] == "status":
            self.hide_soon()

    def show(self):
        """In the corner of the screen you work on. Not over Jarvis's own window or a full-screen app."""
        if self.dismissed or (self.approvals_only and not self.asking):
            return
        if self.hide_timer:
            self.hide_timer.cancel()
        user32 = windows()
        front = user32.GetForegroundWindow()
        if not self.enabled or full_screen_in_front():
            return
        if front == handle(self.main_window):
            self.hide()
            return
        if self.shown:
            return
        hwnd = handle(self.window)
        monitor = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
        user32.GetMonitorInfoW(user32.MonitorFromWindow(front, NEAREST_MONITOR), ctypes.byref(monitor))
        size = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(size))
        area = monitor.rcWork
        x = area.left + MARGIN if self.corner.endswith("left") else area.right - (size.right - size.left) - MARGIN
        y = area.top + MARGIN if self.corner.startswith("top") else area.bottom - (size.bottom - size.top) - MARGIN
        x, y = self.dragged_place(area, size) or (x, y)
        self.put_at = (x, y)
        user32.SetWindowPos(hwnd, TOPMOST, x, y, 0, 0, NO_SIZE_NO_ACTIVATE)
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        self.shown = True
        if self.settings is not None:
            self.events.put({"type": "facts", "timers": [
                {"label": timer["label"], "due": timer["due"]} for timer in self.timers()][:2]})
            look = (self.settings.get("signal_appearance") or {}).get("current", {})
            still = self.settings.get("graphics") == "minimal" or look.get("motion") == "still"
            layout = self.settings.get("layout") or {}
            self.events.put({"type": "arrive", "still": still, "theme": layout.get("theme") or "dark",
                             "accent": layout.get("accent") or "mint"})

    def dragged_place(self, area, size) -> tuple[int, int] | None:
        """Where the user left it, if that is still wholly on the screen they work on."""
        place = self.settings.get(PLACE) if self.settings else None
        if not place:
            return None
        x, y = place
        fits = (area.left <= x <= area.right - (size.right - size.left)
                and area.top <= y <= area.bottom - (size.bottom - size.top))
        return (x, y) if fits else None

    def remember_place(self):
        """The user moved it by its top bar: next time it opens there."""
        size = wintypes.RECT()
        windows().GetWindowRect(handle(self.window), ctypes.byref(size))
        if self.settings and self.put_at and (size.left, size.top) != self.put_at:
            self.settings.set(PLACE, [size.left, size.top])

    def hide_soon(self):
        """Leave time to read the answer. A question stays until it is answered."""
        if self.hide_timer:
            self.hide_timer.cancel()
        if self.shown and not self.asking:
            self.hide_timer = threading.Timer(self.seconds, self.hide)
            self.hide_timer.daemon = True
            self.hide_timer.start()

    def hide(self):
        if self.shown and self.window:
            self.remember_place()
            windows().ShowWindow(handle(self.window), SW_HIDE)
            self.shown = False

    def close(self):
        self.enabled = False
        if self.hide_timer:
            self.hide_timer.cancel()
        if self.window:
            self.window.destroy()
