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

WIDTH, HEIGHT = 396, 176
MARGIN = 16
STAYS_SECS = 6
SHOWN_FOR = {"listening", "thinking", "speaking"}
FOR_THE_PAGE = {"status", "user", "assistant", "assistant_end", "confirm", "work", "overheard"}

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
    """Windows' window functions, with 64-bit window handles."""
    user32 = ctypes.windll.user32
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


class MiniApi:
    """What the buttons of the small window may do."""

    def __init__(self, send_text, open_jarvis, dismiss):
        self._dismiss = dismiss
        self._send_text, self._open_jarvis = send_text, open_jarvis

    def answer(self, yes: bool):
        self._send_text("yes" if yes else "no")

    def dismiss(self):
        self._dismiss()

    def stop(self):
        self._send_text("stop")

    def open(self):
        self._open_jarvis()


class MiniJarvis:
    """Decides when the small window is there, and tells its page what happens. on_event() only
    puts the event in a queue: the work is done on an own thread."""

    def __init__(self, page: str, main_window, send_text, open_jarvis):
        self.page, self.main_window = page, main_window
        self.api = MiniApi(send_text, open_jarvis, self.dismiss)
        self.dismissed = False
        self.settings = None
        self.seconds = STAYS_SECS
        self.corner = "bottom-right"
        self.approvals_only = False
        self.window = None
        self.enabled = False
        self.shown = False
        self.asking = False
        self.hide_timer: threading.Timer | None = None
        self.events = queue.Queue()
        threading.Thread(target=self.handle_events, daemon=True).start()

    def configure(self, settings):
        self.settings = settings
        self.seconds = settings.get("mini_seconds")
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
                hidden=True, resizable=False, background_color="#14161b")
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
        user32.SetWindowPos(hwnd, TOPMOST, x, y, 0, 0, NO_SIZE_NO_ACTIVATE)
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
        self.shown = True
        if self.settings is not None:
            look = (self.settings.get("signal_appearance") or {}).get("current", {})
            still = self.settings.get("graphics") == "minimal" or look.get("motion") == "still"
            self.events.put({"type": "arrive", "still": still})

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
            windows().ShowWindow(handle(self.window), SW_HIDE)
            self.shown = False

    def close(self):
        self.enabled = False
        if self.hide_timer:
            self.hide_timer.cancel()
        if self.window:
            self.window.destroy()
