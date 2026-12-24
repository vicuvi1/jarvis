"""The text on the Windows clipboard, for "summarize / translate / explain what I copied",
and (only when the user turns it on) a short history of copied texts.

The history: a light loop looks once a second whether the clipboard changed and keeps new
copied text in the plugin's own SQLite file. Everything stays on this PC. Items go after a
day, very long texts and texts a password manager marks as private are never kept, and
Claude only sees them when the user asks about what they copied (as untrusted data).
"""
import asyncio
import ctypes
import sys
import time

from core.clipboard import clipboard_changes, clipboard_text, set_clipboard_text
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

MAX_CHARS = 8000
CHECK_EVERY_SECS = 1
CLEAN_EVERY_CHECKS = 60
KEEP_SECS = 24 * 3600
MAX_ITEM_CHARS = 2000
SHOWN_ITEMS = 15
SHOWN_CHARS = 300
PRIVATE_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing",
                   "CanIncludeInClipboardHistory", "Clipboard Viewer Ignore")
HISTORY_OFF = ("Clipboard history is off. The user can turn it on in the clipboard plugin's "
               "settings; only texts copied after that are kept.")


def copied_privately() -> bool:
    """Password managers mark what they copy with one of these formats so clipboard
    history tools (Windows' own included) skip it."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint
    for name in PRIVATE_FORMATS:
        if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(name)):
            return True
    return False


def copied_text() -> str:
    """The clipboard text, or "" when there is none or it was copied privately."""
    return "" if copied_privately() else clipboard_text()


def ago(seconds: float) -> str:
    """3700 -> "1 hour ago"."""
    for name, size in (("hour", 3600), ("minute", 60)):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {name}{'s' if count != 1 else ''} ago"
    return "just now"


class ClipboardPlugin(BasePlugin):
    """Reads the clipboard; keeps an opt-in history of copied text."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS copied (id INTEGER PRIMARY KEY, ts REAL, text TEXT)")
        if "pinned" not in [row[1] for row in self.ctx.store.execute("PRAGMA table_info(copied)")]:
            self.ctx.store.execute("ALTER TABLE copied ADD COLUMN pinned INTEGER DEFAULT 0")
        self.last_change: int | None = None
        self.checks = 0
        self.forget_old()
        self.task = asyncio.create_task(self.watch())

    async def teardown(self):
        self.task.cancel()

    async def on_settings_changed(self, key: str, value):
        if key == "history" and not value:
            self.clear()

    async def watch(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            try:
                await self.check()
            except Exception:
                self.ctx.log.exception("Clipboard history check failed")

    async def check(self):
        """One look: keep the clipboard text if it changed since the last look."""
        if not self.ctx.settings.get("history"):
            self.last_change = None
            return
        self.checks += 1
        if self.checks % CLEAN_EVERY_CHECKS == 0:
            self.forget_old()
        changes = clipboard_changes()
        if self.last_change is None or changes == self.last_change:
            self.last_change = changes
            return
        self.last_change = changes
        self.remember(await asyncio.to_thread(copied_text))

    def remember(self, text: str):
        """Keep text as the newest item (moved up if it was kept before), then trim."""
        if not text.strip() or len(text) > MAX_ITEM_CHARS:
            return
        store = self.ctx.store
        if store.execute("SELECT 1 FROM copied WHERE text = ? AND pinned", (text,)).fetchone():
            return
        store.execute("DELETE FROM copied WHERE text = ?", (text,))
        store.execute("INSERT INTO copied (ts, text) VALUES (?, ?)", (time.time(), text))
        store.execute("DELETE FROM copied WHERE NOT pinned AND id NOT IN "
                      "(SELECT id FROM copied WHERE NOT pinned ORDER BY id DESC LIMIT ?)",
                      (self.ctx.settings.get("history_size"),))

    def forget_old(self):
        self.ctx.store.execute("DELETE FROM copied WHERE NOT pinned AND ts < ?", (time.time() - KEEP_SECS,))

    def clear(self) -> int:
        return self.ctx.store.execute("DELETE FROM copied").rowcount

    def items(self) -> list[tuple[int, float, str]]:
        """(id, time copied, text), newest first."""
        self.forget_old()
        return self.ctx.store.execute(
            "SELECT id, ts, text FROM copied ORDER BY id DESC").fetchall()

    def overview(self) -> list[dict]:
        """For the window: pinned texts first, then the newest."""
        self.forget_old()
        rows = self.ctx.store.execute("SELECT id, ts, text, pinned FROM copied ORDER BY pinned DESC, id DESC").fetchall()
        return [{"id": number, "ts": ts, "text": text, "pinned": bool(pinned)} for number, ts, text, pinned in rows]

    def text_of(self, number: int) -> str | None:
        row = self.ctx.store.execute("SELECT text FROM copied WHERE id = ?", (number,)).fetchone()
        return row[0] if row else None

    def pin(self, number: int, on: bool):
        """A pinned text stays until it is unpinned, deleted or the whole history is cleared."""
        self.ctx.store.execute("UPDATE copied SET pinned = ? WHERE id = ?", (int(on), number))

    def delete(self, number: int):
        self.ctx.store.execute("DELETE FROM copied WHERE id = ?", (number,))

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[r"(?:clear|delete|erase|wipe) (?:my |the )?clipboard history",
                          r"forget (?:everything |what )i(?: have|'ve)? copied"],
                handler=self.clear_intent,
                risk="confirm",
                confirm_prompt="Delete your clipboard history?",
                examples=["Clear my clipboard history"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="read",
                 description="The text the user copied (their clipboard). Use it when they say "
                             "\"what I copied\" or \"my clipboard\", e.g. to summarize, translate "
                             "or explain it. For text they have selected but not copied, "
                             "use selection__read.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
            Tool(name="history",
                 description="Texts the user copied earlier today, newest first, with ids and "
                             "how long ago. Use it for \"what did I copy before this\" or \"the "
                             "link I copied an hour ago\". search: optional word the text must "
                             "contain.",
                 input_schema={"type": "object",
                               "properties": {"search": {"type": "string"}}},
                 handler=self.history),
            Tool(name="put_back",
                 description="Put an earlier copied text (id from clipboard__history) back on "
                             "the clipboard, so the user can paste it with Ctrl+V. Tell them so.",
                 input_schema={"type": "object", "properties": {"id": {"type": "integer"}},
                               "required": ["id"]},
                 handler=self.put_back),
        ]

    async def read(self, args: dict) -> ToolResult:
        text = clipboard_text().strip()
        if not text:
            return ToolResult("The clipboard has no text in it.")
        cut = "\n[... cut off]" if len(text) > MAX_CHARS else ""
        return ToolResult(text[:MAX_CHARS] + cut, untrusted=True)

    async def history(self, args: dict) -> ToolResult:
        if not self.ctx.settings.get("history"):
            return ToolResult(HISTORY_OFF, is_error=True)
        search = args.get("search", "").strip().lower()
        found = [item for item in self.items() if search in item[2].lower()]
        if not found:
            return ToolResult("Nothing copied matches." if search else "Nothing copied yet.")
        now = time.time()
        lines = []
        for item_id, ts, text in found[:SHOWN_ITEMS]:
            cut = " [... cut off]" if len(text) > SHOWN_CHARS else ""
            lines.append(f"id {item_id}, {ago(now - ts)}: {text[:SHOWN_CHARS]}{cut}")
        return ToolResult("\n".join(lines), untrusted=True)

    async def put_back(self, args: dict) -> ToolResult:
        if not self.ctx.settings.get("history"):
            return ToolResult(HISTORY_OFF, is_error=True)
        row = self.ctx.store.execute("SELECT text FROM copied WHERE id = ?",
                                     (args["id"],)).fetchone()
        if not row:
            return ToolResult("No copied text has that id.", is_error=True)
        if not await asyncio.to_thread(set_clipboard_text, row[0]):
            return ToolResult("I couldn't put it on the clipboard.", is_error=True)
        return ToolResult("It's on the clipboard. The user can paste it with Ctrl+V.")

    async def clear_intent(self, match: IntentMatch) -> str:
        return "Done, your clipboard history is deleted." if self.clear() else (
            "Your clipboard history is already empty.")
