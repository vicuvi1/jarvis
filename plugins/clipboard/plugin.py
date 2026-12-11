"""The text on the Windows clipboard, for "summarize / translate / explain what I copied"."""
import ctypes
import sys

from core.plugin import BasePlugin, Tool, ToolResult

CF_UNICODETEXT = 13
MAX_CHARS = 8000


def clipboard_text() -> str:
    """The copied text, or "" when the clipboard holds no text (or isn't Windows)."""
    if sys.platform != "win32":
        return ""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer) if pointer else ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


class ClipboardPlugin(BasePlugin):
    """One read-only tool: what the user copied."""

    def tools(self) -> list[Tool]:
        return [
            Tool(name="read",
                 description="The text the user copied (their clipboard). Use it when they say "
                             "\"what I copied\", \"my clipboard\" or \"this\" about something "
                             "they selected, e.g. to summarize, translate or explain it.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
        ]

    async def read(self, args: dict) -> ToolResult:
        text = clipboard_text().strip()
        if not text:
            return ToolResult("The clipboard has no text in it.")
        cut = "\n[... cut off]" if len(text) > MAX_CHARS else ""
        return ToolResult(text[:MAX_CHARS] + cut, untrusted=True)
