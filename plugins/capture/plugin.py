"""Quick capture: "capture this" saves the text selected in the app in front, with the
window's title and an optional spoken comment, as a note.

The selection is read through the selection plugin's selection__read tool (it has the
keystroke guards and puts the user's clipboard back); the note is saved through
notes__add_note. The captured text is only stored, never acted on: it can come from an
email or a web page. Instant intents only, no Claude needed.
"""
import ctypes
import os
import sys
from ctypes import wintypes

from core.plugin import BasePlugin, Intent, IntentMatch

MAX_CHARS = 2000
WHAT = r"(?:this|that|it|the selection|the selected text|what i selected)"
AS = r"(?: as (?P<comment>.+))?"
NO_SELECTION = ("I couldn't read a selection. Select some text in the app, stay in it and "
                "say capture this again.")


def front_window_title() -> str:
    """The title of the window the user works in ("" for Jarvis's own window or none)."""
    if sys.platform != "win32":
        return ""
    user32 = ctypes.windll.user32
    window = user32.GetForegroundWindow()
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
    if not window or owner.value == os.getpid():
        return ""
    title = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(window, title, 512)
    return title.value


def note_text(selected: str, title: str, comment: str) -> str:
    """ "Idea for the report (from "Q3 plan - Word"): <selected text>"."""
    selected = selected.strip()
    if len(selected) > MAX_CHARS:
        selected = selected[:MAX_CHARS] + " [... cut off]"
    head = comment.strip() or "Captured"
    head = head[0].upper() + head[1:]
    source = f' (from "{title.strip()}")' if title.strip() else ""
    return f"{head}{source}: {selected}"


class CapturePlugin(BasePlugin):
    """Saves the selected text as a note, by voice."""

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[rf"capture {WHAT}{AS}",
                          rf"save {WHAT} (?:to|in|into) (?:my )?notes{AS}"],
                handler=self.capture_intent,
                examples=["Capture this", "Capture this as idea for the report",
                          "Save this to my notes"],
            ),
        ]

    async def capture_intent(self, match: IntentMatch) -> str:
        title = front_window_title()
        selected = await self.ctx.run_tool("selection__read", {})
        if selected.is_error or not selected.content.strip():
            return NO_SELECTION
        comment = match.groups.get("comment", "")
        saved = await self.ctx.run_tool(
            "notes__add_note", {"text": note_text(selected.content, title, comment)})
        if saved.is_error:
            return "I couldn't save the note. Is the notes plugin on?"
        return f"Saved to your notes as {comment}." if comment else "Saved to your notes."
