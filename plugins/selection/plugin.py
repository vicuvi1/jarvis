"""The text the user selected in the app in front: read it, and paste a rewrite over it.

Reading presses Ctrl+C in that app and takes the text from the clipboard; replacing puts the
new text on the clipboard and presses Ctrl+V. Both put the user's own copied text back after.

Replacing is "safe" (no spoken yes) because it only pastes into the window the user is
working in, they see it at once and Ctrl+Z undoes it. Two rules keep it to what they asked
for: it works once per read, and only in the same window shortly after that read.
"""
import asyncio
import ctypes
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

from pynput import keyboard

from core.clipboard import clipboard_changes, clipboard_text, copied_privately, set_clipboard_text
from core.plugin import BasePlugin, Intent, Tool, ToolResult

MAX_CHARS = 8000
REPLACE_WITHIN_SECS = 120
KEYS_UP_WAIT_SECS = 2
COPY_WAIT_SECS = 1
PASTE_WAIT_SECS = 0.3
HELD_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TERMINALS = ("windowsterminal", "cmd", "powershell", "pwsh", "conhost", "wezterm-gui",
             "alacritty", "mintty")
IN_A_TERMINAL = ("The app in front is a terminal, where Ctrl+C can stop the program that runs. "
                 "Nothing was copied: the user can copy the text themselves and ask about "
                 "what they copied.")
NOT_IN_AN_APP = ("No other app is in front. The user must select text in an app, stay in "
                 "it and ask by voice.")


def front_window() -> int | None:
    """The window the user is working in, or None when it is Jarvis's own (or there is none)."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    window = user32.GetForegroundWindow()
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
    return window if window and owner.value != os.getpid() else None


def in_terminal(window: int) -> bool:
    """True when the window belongs to a terminal: Ctrl+C without a selection stops the
    running program there, so we never press it."""
    if sys.platform != "win32":
        return False
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, owner.value)
    if not process:
        return False
    path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    found = kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
    kernel32.CloseHandle(process)
    return bool(found) and Path(path.value).stem.lower() in TERMINALS


def put_back(before: str, private: bool):
    """The user's own copied text returns, still marked private if a password manager copied it."""
    if before and private:
        set_clipboard_text(before, private=True)
    elif before:
        set_clipboard_text(before)


def keys_released() -> bool:
    """Wait until Ctrl, Shift, Alt and Win are up (the talk key is Ctrl+1). False if one
    is still held: our Ctrl+C would then become another shortcut."""
    held = ctypes.windll.user32.GetAsyncKeyState
    deadline = time.monotonic() + KEYS_UP_WAIT_SECS
    while any(held(key) & 0x8000 for key in HELD_KEYS):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def press_ctrl(letter: str):
    keys = keyboard.Controller()
    with keys.pressed(keyboard.Key.ctrl):
        keys.tap(letter)


def copy_selection() -> str | None:
    """Ctrl+C in the app in front. The selected text, "" when nothing is selected, or None
    when the keys couldn't be pressed. The user's own clipboard text is put back."""
    if not keys_released():
        return None
    before, private = clipboard_text(), copied_privately()
    changes = clipboard_changes()
    press_ctrl("c")
    deadline = time.monotonic() + COPY_WAIT_SECS
    while clipboard_changes() == changes:
        if time.monotonic() > deadline:
            return ""
        time.sleep(0.02)
    selected = clipboard_text()
    put_back(before, private)
    return selected


def paste(text: str) -> bool:
    """Ctrl+V with the new text in the app in front, then the user's clipboard text is put
    back."""
    if not keys_released():
        return False
    before, private = clipboard_text(), copied_privately()
    if not set_clipboard_text(text):
        return False
    press_ctrl("v")
    time.sleep(PASTE_WAIT_SECS)
    put_back(before, private)
    return True


def undo_paste() -> bool:
    """Ctrl+Z in the app in front."""
    if not keys_released():
        return False
    press_ctrl("z")
    return True


class SelectionPlugin(BasePlugin):
    """Tools: read the selected text, replace it once with new text, and take that back."""

    async def setup(self):
        self.read_in: int | None = None
        self.read_at = 0.0
        self.replaced_in: int | None = None
        self.replaced_at = 0.0

    def intents(self) -> list[Intent]:
        return [Intent(
            patterns=[r"^read (?:this|that|it|the selected text|the selection|what i selected)(?: (?:to me|aloud|out loud|out))+$",
                      r"^read (?:the selected text|the selection|what i selected)$"],
            handler=self.read_aloud, examples=["read this to me", "read the selected text"])]

    async def read_aloud(self, match) -> str:
        """The text itself never becomes Jarvis's reply, so it isn't in Claude's conversation."""
        window = front_window()
        if window and in_terminal(window):
            return "I don't copy from a terminal: Ctrl+C could stop what runs there."
        text = await asyncio.to_thread(copy_selection) if window else None
        if not text:
            return "Select some text in an app first, then say it again."
        await self.ctx.bus.publish("read_aloud", {"text": text})
        return "Here it is."

    def tools(self) -> list[Tool]:
        return [
            Tool(name="read",
                 description="The text the user has selected (highlighted) in the app they "
                             "are working in. Use it when they ask to rewrite, shorten, "
                             "translate, fix or explain \"this\" or \"the selected text\".",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
            Tool(name="replace",
                 description="Put new text in place of the user's selected text. Only right "
                             "after selection__read, and only when the user asked you to "
                             "change the text (rewrite, translate, fix), not to explain it. "
                             "Pass the complete new text and nothing else: no quotes, no "
                             "comments. Then say in a few words that it's done.",
                 input_schema={"type": "object", "properties": {"text": {"type": "string"}},
                               "required": ["text"]},
                 handler=self.replace),
            Tool(name="undo_replace",
                 description="Take back the last selection__replace: the old text returns "
                             "(Ctrl+Z in that app). Only once, in the same window, shortly "
                             "after the replace. Use it when the user doesn't want the new "
                             "text after all.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.undo_replace),
        ]

    async def read(self, args: dict) -> ToolResult:
        self.read_in = None
        window = front_window()
        if not window:
            return ToolResult(NOT_IN_AN_APP, is_error=True)
        if in_terminal(window):
            return ToolResult(IN_A_TERMINAL, is_error=True)
        selected = await asyncio.to_thread(copy_selection)
        if selected is None:
            return ToolResult("A key is still held down, so I couldn't copy.", is_error=True)
        if not selected.strip():
            return ToolResult("No text is selected in the app in front.", is_error=True)
        if len(selected) > MAX_CHARS:
            return ToolResult(selected[:MAX_CHARS] + "\n[... cut off; too long to replace]",
                              untrusted=True)
        self.read_in, self.read_at = window, time.monotonic()
        return ToolResult(selected, untrusted=True)

    async def replace(self, args: dict) -> ToolResult:
        if not self.read_in or time.monotonic() - self.read_at > REPLACE_WITHIN_SECS:
            return ToolResult("Read the selection first with selection__read.", is_error=True)
        if front_window() != self.read_in:
            return ToolResult("The user switched to another window, so nothing was changed.",
                              is_error=True)
        window, self.read_in = self.read_in, None
        if not await asyncio.to_thread(paste, args["text"]):
            return ToolResult("I couldn't paste the new text.", is_error=True)
        self.replaced_in, self.replaced_at = window, time.monotonic()
        await self.ctx.bus.publish("undoable", {
            "what": "the old text is back",
            "tool": "selection__undo_replace", "args": {}})
        return ToolResult("Replaced. The user can undo it with Ctrl+Z or by saying undo that.")

    async def undo_replace(self, args: dict) -> ToolResult:
        """The same two rules as replace: once per replace, and only in the same window
        shortly after it. Anything the user typed there since is what Ctrl+Z would undo
        instead, which is why the time is short."""
        if not self.replaced_in or time.monotonic() - self.replaced_at > REPLACE_WITHIN_SECS:
            return ToolResult("There is no fresh replace to take back.", is_error=True)
        if front_window() != self.replaced_in:
            return ToolResult("The user switched to another window, so nothing was changed.",
                              is_error=True)
        self.replaced_in = None
        if not await asyncio.to_thread(undo_paste):
            return ToolResult("A key is still held down, so I couldn't undo.", is_error=True)
        return ToolResult("Undone: the old text is back.")
