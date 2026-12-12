"""Lets Claude see the screen: a picture of the window the user is working in, or all screens."""
import asyncio
import ctypes
import io
import os
import sys
from ctypes import wintypes

from PIL import Image, ImageGrab

from core.plugin import BasePlugin, Tool, ToolResult

MAX_SIDE = 1568
JPEG_QUALITY = 80
MIN_WINDOW_SIDE = 50
PER_MONITOR_DPI = -4
DWM_FRAME_BOUNDS = 9
VIRTUAL_SCREEN_LEFT, VIRTUAL_SCREEN_TOP = 76, 77


def active_window_box() -> tuple[int, int, int, int] | None:
    """Where the window in front sits inside a picture of all screens (left, top, right,
    bottom), or None when there is none or it is Jarvis's own window."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    window = user32.GetForegroundWindow()
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
    if not window or owner.value == os.getpid():
        return None
    before = user32.SetThreadDpiAwarenessContext(PER_MONITOR_DPI)
    try:
        rect = wintypes.RECT()
        failed = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            window, DWM_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
        left = user32.GetSystemMetrics(VIRTUAL_SCREEN_LEFT)
        top = user32.GetSystemMetrics(VIRTUAL_SCREEN_TOP)
    finally:
        user32.SetThreadDpiAwarenessContext(before)
    if failed:
        return None
    return rect.left - left, rect.top - top, rect.right - left, rect.bottom - top


def to_jpeg(picture: Image.Image) -> bytes:
    """Shrink to the largest size Claude reads at full detail and encode as JPEG."""
    picture = picture.convert("RGB")
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


def capture(area: str) -> tuple[bytes, str]:
    """A JPEG of the active window or of all screens, and which of the two it shows."""
    picture = ImageGrab.grab(all_screens=True)
    box = active_window_box() if area == "window" else None
    if box:
        window = picture.crop(box)
        if min(window.size) >= MIN_WINDOW_SIDE:
            return to_jpeg(window), "the window the user is working in"
    return to_jpeg(picture), "all screens"


class ScreenPlugin(BasePlugin):
    """One read-only tool: a picture of the screen for Claude to look at."""

    def tools(self) -> list[Tool]:
        return [
            Tool(name="look",
                 description="See the user's screen. Use it when they ask about something "
                             "on it: \"what's this error?\", \"summarize this page\", \"what "
                             "am I looking at?\", \"help me with this\". You get a picture of "
                             "the window they are working in; pass area \"screen\" for all "
                             "screens (e.g. when they ask about another window).",
                 input_schema={
                     "type": "object",
                     "properties": {"area": {"type": "string", "enum": ["window", "screen"],
                                             "default": "window"}},
                 },
                 handler=self.look),
        ]

    async def look(self, args: dict) -> ToolResult:
        jpeg, shown = await asyncio.to_thread(capture, args.get("area", "window"))
        return ToolResult(f"A picture of {shown} follows.", image=jpeg)
