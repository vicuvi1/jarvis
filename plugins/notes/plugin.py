"""Voice notes, kept in the plugin's own SQLite file."""
import re
import time
from datetime import datetime

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.receipts import receipt


class NotesPlugin(BasePlugin):
    """Adds, reads and deletes short notes."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, ts REAL, text TEXT)"
        )

    def add(self, text: str) -> int:
        cursor = self.ctx.store.execute(
            "INSERT INTO notes (ts, text) VALUES (?, ?)", (time.time(), text))
        return cursor.lastrowid

    async def add_undoable(self, text: str) -> int:
        """Save the note; "undo that" deletes it again (after a yes, like every delete)."""
        note_id = self.add(text)
        await self.ctx.bus.publish("undoable", {
            "what": "the note is deleted",
            "tool": "notes__delete_note", "args": {"id": note_id}})
        return note_id

    def newest(self, count: int) -> list[tuple]:
        rows = self.ctx.store.execute(
            "SELECT id, ts, text FROM notes ORDER BY id DESC LIMIT ?", (count,)
        ).fetchall()
        return rows[::-1]

    def everything(self) -> list[dict]:
        """For the window, newest first."""
        rows = self.ctx.store.execute("SELECT id, ts, text FROM notes ORDER BY id DESC").fetchall()
        return [{"id": note_id, "ts": ts, "text": text} for note_id, ts, text in rows]

    def update(self, note_id: int, text: str):
        self.ctx.store.execute("UPDATE notes SET text = ? WHERE id = ?", (text, note_id))

    def delete(self, note_id: int) -> bool:
        return self.ctx.store.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0

    def count(self) -> int:
        return self.ctx.store.execute("SELECT COUNT(*) FROM notes").fetchone()[0]

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[
                    r"(?:take a |make a |add a )?note(?: that)?[,:]? (?P<text>.+)",
                    r"add (?P<text>.+) to my notes",
                ],
                handler=self.add_intent,
                examples=["Note: buy milk", "Add call the bank to my notes"],
            ),
            Intent(
                patterns=[
                    r"(?:what are|read|list|show)(?: me)? my notes",
                    r"what(?:'s| is) in my notes",
                    r"do i have (?:any )?notes",
                ],
                handler=self.read_intent,
                examples=["What are my notes?"],
            ),
            Intent(
                patterns=[r"(?:delete|remove) (?:the |my )?last note"],
                handler=self.delete_last_intent, preview=self.last_preview, prepare=self.no_notes,
                risk="confirm",
                confirm_prompt="Delete your last note?",
                examples=["Delete the last note"],
            ),
            Intent(
                patterns=[
                    r"(?:delete|clear|remove) (?:all )?(?:of )?my notes",
                    r"(?:delete|clear|remove) all notes",
                ],
                handler=self.delete_all_intent, preview=self.all_preview, prepare=self.no_notes,
                risk="confirm",
                confirm_prompt="Delete all your notes?",
                examples=["Delete all my notes"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="add_note",
                description="Save a short note for the user.",
                input_schema={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                handler=self.add_tool,
            ),
            Tool(
                name="list_notes",
                description="List all the user's notes, oldest first, with ids and dates.",
                input_schema={"type": "object", "properties": {}},
                handler=self.list_tool,
            ),
            Tool(
                name="delete_note",
                description="Delete one note by its id (from list_notes).",
                input_schema={
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                    "required": ["id"],
                },
                handler=self.delete_tool,
                risk="confirm",
                confirm_prompt="Delete {verified_target}?", target=self.note_target,
                preview=lambda args: self.note_text(args["id"]),
            ),
        ]

    def no_notes(self, match: IntentMatch) -> str | None:
        return None if self.count() else "You have no notes."

    async def add_intent(self, match: IntentMatch) -> str | None:
        """ "Add that to my notes": None, because only Claude knows what "that" is."""
        if re.fullmatch(r"(?:of )?(?:all (?:of )?)?(?:it|that|this|them|these|those)", match.groups["text"],
                        re.IGNORECASE):
            return None
        await self.add_undoable(match.groups["text"])
        return "Noted."

    async def read_intent(self, match: IntentMatch) -> str:
        total = self.count()
        if not total:
            return "You have no notes."
        notes = [text for _, _, text in self.newest(self.ctx.settings.get("read_last"))]
        intro = f"You have {total} note{'s' if total != 1 else ''}"
        if total > len(notes):
            intro += f". The newest {len(notes)}"
        return f"{intro}: " + "; ".join(notes) + "."

    def note_text(self, number: int) -> str:
        row = self.ctx.store.execute("SELECT text FROM notes WHERE id = ?", (number,)).fetchone()
        return row[0] if row else ""

    async def note_target(self, args: dict) -> str:
        row = self.ctx.store.execute("SELECT ts, text FROM notes WHERE id = ?", (args["id"],)).fetchone()
        return f"note from {datetime.fromtimestamp(row[0]).isoformat()} — {row[1]}" if row else ""

    def last_preview(self, match: IntentMatch) -> str:
        match.targets = tuple(self.newest(1))
        return match.targets[0][2] if match.targets else "No notes."

    def all_preview(self, match: IntentMatch) -> str:
        match.targets = tuple(self.newest(self.count()))
        return f"{len(match.targets)} notes"

    async def delete_last_intent(self, match: IntentMatch) -> str:
        last = match.targets
        if not last:
            return "You have no notes."
        deleted = self.ctx.store.execute(
            "DELETE FROM notes WHERE id = ? AND ts = ? AND text = ?", last[0])
        if not deleted.rowcount:
            return "That note changed. Nothing was deleted."
        return f"Deleted: {last[0][2]}."

    async def delete_all_intent(self, match: IntentMatch) -> str:
        if tuple(self.newest(self.count())) != match.targets:
            return "The notes changed. Nothing was deleted."
        count = self.ctx.store.execute("DELETE FROM notes").rowcount
        return f"Deleted {count} notes." if count else "You have no notes."

    async def add_tool(self, args: dict) -> ToolResult:
        note_id = await self.add_undoable(args["text"])
        row = self.ctx.store.execute("SELECT text FROM notes WHERE id = ?", (note_id,)).fetchone()
        ok = bool(row) and row[0] == args["text"]
        return ToolResult("Saved.", receipt=receipt("note_saved", str(note_id), args["text"][:80], ok))

    async def list_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT id, ts, text FROM notes ORDER BY id").fetchall()
        lines = [f"id {note_id} ({datetime.fromtimestamp(ts):%Y-%m-%d}): {text}"
                 for note_id, ts, text in rows]
        return ToolResult("\n".join(lines) or "No notes.", untrusted=True)

    async def delete_tool(self, args: dict) -> ToolResult:
        deleted = self.delete(args["id"])
        return ToolResult("Deleted." if deleted else "No note has that id.", is_error=not deleted)
