"""Projects: notes, files, answers and tasks that belong together.

One project can be open. Then Claude sees what is in it with every question, the files you drop
on the window go into it, and "save that" lands there. It closes when the conversation is over.

The window has to know which project is open, so every change is published on the bus topic
"project", as {"name", "files"} or None. ui/app.py shows it and lets the files plugin read the
project's files.
"""
import re
import time

from core.continuity import pinned, prepare_pins, worker_scope
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

KINDS = ("note", "answer", "task", "file")
MAX_NAME = 60
MAX_CONTEXT = 4000
MAX_ITEM_IN_CONTEXT = 600
NOTHING_OPEN = "No project is open. Open one first, with projects__open."


def clean_name(text: str) -> str:
    """ "the Rome project." is called "Rome"."""
    name = re.sub(r"^(?:the|my|our|a) |\s+project$", "", text.strip(" .!?"), flags=re.IGNORECASE)
    return " ".join(name.split())[:MAX_NAME]


class ProjectsPlugin(BasePlugin):
    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS projects "
                               "(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE)")
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, project INTEGER, ts REAL, "
            "kind TEXT, title TEXT, text TEXT, done INTEGER DEFAULT 0)")
        self.current: int | None = None
        db = self.ctx.store
        if "token" not in {row[1] for row in db.execute("PRAGMA table_info(projects)")}:
            db.execute("ALTER TABLE projects ADD COLUMN token TEXT")
        db.execute("UPDATE projects SET token=hex(randomblob(16)) WHERE token IS NULL")
        prepare_pins(db, "items")

    def overview(self) -> list[dict]:
        """Every project with what is in it, the newest project first."""
        rows = self.ctx.store.execute("SELECT id, name FROM projects ORDER BY id DESC").fetchall()
        pins = pinned(self.ctx.store)
        overview = []
        for project, name in rows:
            items = self.items(project)
            overview.append({"id": project, "name": name, "open": project == self.current,
                             "pins": [item["id"] for item in items if item["id"] in pins],
                             "items": items})
        return overview

    def items(self, project: int) -> list[dict]:
        rows = self.ctx.store.execute(
            "SELECT id, kind, title, text, done FROM items WHERE project = ? ORDER BY id",
            (project,)).fetchall()
        return [dict(zip(("id", "kind", "title", "text", "done"), row, strict=True))
                for row in rows]

    def find(self, name: str) -> tuple[int, str] | None:
        return self.ctx.store.execute(
            "SELECT id, name FROM projects WHERE name = ?", (clean_name(name),)).fetchone()

    def name_of(self, project: int | None) -> str | None:
        row = self.ctx.store.execute("SELECT name FROM projects WHERE id = ?", (project,)).fetchone()
        return row[0] if row else None

    async def open(self, name: str) -> str:
        """Open the project, and make it first if there is none with that name."""
        name = clean_name(name)
        if not name:
            return "The project needs a name."
        found = self.find(name)
        if not found:
            self.ctx.store.execute("INSERT INTO projects (name,token) VALUES (?,hex(randomblob(16)))", (name,))
            found = self.find(name)
            said = f"I started the project {name}."
        else:
            said = f"Okay, this is for {found[1]}."
        self.current = found[0]
        await self.tell_window()
        return said

    async def close(self):
        self.current = None
        await self.tell_window()

    async def tell_window(self):
        name = self.name_of(self.current)
        files = [item["text"] for item in self.items(self.current) if item["kind"] == "file"] \
            if name else []
        await self.ctx.bus.publish("project", {"name": name, "files": files} if name else None)

    def add(self, project: int, kind: str, title: str, text: str) -> int:
        """Put something in a project. The same file is kept only once."""
        if kind == "file":
            self.ctx.store.execute("DELETE FROM items WHERE project = ? AND kind = 'file' "
                                   "AND text = ?", (project, text))
        return self.ctx.store.execute(
            "INSERT INTO items (project, ts, kind, title, text) VALUES (?, ?, ?, ?, ?)",
            (project, time.time(), kind, title.strip(), text.strip())).lastrowid

    def set_done(self, item: int, done: bool = True) -> bool:
        return self.ctx.store.execute("UPDATE items SET done = ? WHERE id = ? AND kind = 'task'",
                                      (int(done), item)).rowcount > 0

    def delete_item(self, item: int) -> bool:
        return self.ctx.store.execute("DELETE FROM items WHERE id = ?", (item,)).rowcount > 0

    async def delete(self, project: int) -> bool:
        """The project and what is in it. The files themselves stay where they are."""
        self.ctx.store.execute("DELETE FROM items WHERE project = ?", (project,))
        count = self.ctx.store.execute("DELETE FROM projects WHERE id = ?", (project,)).rowcount
        if project == self.current:
            await self.close()
        return count > 0

    def prompt_context(self) -> str:
        names = [name for (name,) in
                 self.ctx.store.execute("SELECT name FROM projects ORDER BY id DESC LIMIT 30")]
        if not names:
            return ""
        lines = [f"The user's projects: {', '.join(names)}."]
        if self.current:
            lines += [f"Open now: {self.name_of(self.current)}. What is in it, newest first:",
                      self.describe(self.current) or "Nothing yet."]
        return "\n".join(lines)

    def describe(self, project: int) -> str:
        """The items as lines, newest first, as many as fit."""
        lines, length = [], 0
        for item in reversed(self.items(project)):
            text = item["text"][:MAX_ITEM_IN_CONTEXT]
            title = f"{item['title']}: " if item["title"] and item["kind"] != "file" else ""
            done = " (done)" if item["done"] else ""
            line = f"[{item['id']}] {item['kind']}{done}: {title}{text}"
            length += len(line)
            if length > MAX_CONTEXT:
                return "\n".join([*lines, "(Older things are left out.)"])
            lines.append(line)
        return "\n".join(lines)

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:this|that|it)(?:'s| is) for (?P<name>.+)",
                             r"(?:let's )?(?:open|work on|go on with|switch to) (?P<name>.+ project)"],
                   handler=self.open_intent,
                   examples=["This is for the Rome project", "Open the kitchen project"]),
            Intent(patterns=[r"(?:start|make|create) (?:a |the )?(?:new )?project "
                             # "Make a project plan for school" is a job for Claude
                             r"(?!(?:plan|proposal|report|presentation|timeline|budget|summary|"
                             r"description|outline|schedule|brief|document|update)s?\b)"
                             r"(?:called |named |for )?(?P<name>.+)"],
                   handler=self.start_intent, examples=["Start a project called Rome"]),
            Intent(patterns=[r"(?:close|leave) (?:the|this|my) project",
                             r"(?:i'm |we're )?done with (?:the|this) project"],
                   handler=self.close_intent, examples=["Close the project"]),
        ]

    async def open_intent(self, match: IntentMatch) -> str | None:
        """ "This is for my sister" is no project: None lets Claude answer."""
        name = match.groups["name"]
        says_project = re.search(r"\w project[.!?]?$", name, re.IGNORECASE)
        if clean_name(name).lower() == "project" or not (says_project or self.find(name)):
            return None
        return await self.open(name)

    async def start_intent(self, match: IntentMatch) -> str:
        return await self.open(match.groups["name"])

    async def close_intent(self, match: IntentMatch) -> str:
        if not self.current:
            return "No project is open."
        name = self.name_of(self.current)
        await self.close()
        return f"I closed {name}."

    def tools(self) -> list[Tool]:
        item_id = {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}
        return [
            Tool(name="open",
                 description="Open a project of the user, or start a new one: notes, files, answers "
                             "and tasks that belong together. Use it when they say something is for "
                             "a project, or want to work on one. From then on you see what is in it.",
                 input_schema={"type": "object", "properties": {
                     "name": {"type": "string", "description": "Short, like \"Rome trip\""}},
                     "required": ["name"]},
                 handler=self.open_tool),
            Tool(name="save",
                 description="Save something in the open project: a note, a task to do, or an answer "
                             "of yours the user wants to keep (the whole answer). Only when the user "
                             "asks for it or clearly means it for the project.",
                 input_schema={"type": "object", "properties": {
                     "kind": {"type": "string", "enum": ["note", "task", "answer"]},
                     "title": {"type": "string", "description": "A few words; only for an answer"},
                     "text": {"type": "string"}}, "required": ["kind", "text"]},
                 handler=self.save_tool),
            Tool(name="show",
                 description="Everything in one project, with the ids of its things.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}},
                               "required": ["name"]},
                 handler=self.show_tool),
            Tool(name="finish_task", description="Mark a task of a project as done.",
                 input_schema=item_id, handler=self.finish_tool),
            Tool(name="delete_item", description="Take one thing out of a project for good.",
                 input_schema=item_id, handler=self.delete_item_tool, risk="confirm",
                 check_first=lambda args: None if self.text_of(args) else "Nothing has that id.",
                 confirm_prompt="Take that out of the project?", preview=self.text_of),
            Tool(name="delete", description="Delete a whole project with its notes, answers and tasks.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}},
                               "required": ["name"]},
                 handler=self.delete_tool, risk="confirm",
                 check_first=lambda args: None if self.find(args["name"]) else "No project has that name.",
                 confirm_prompt="Delete the project {name} and everything in it?"),
        ]

    async def open_tool(self, args: dict) -> ToolResult:
        said = await self.open(args["name"])
        inside = self.describe(self.current) if self.current else ""
        return ToolResult(f"{said}\n{inside}".strip(), untrusted=bool(inside))

    async def save_tool(self, args: dict) -> ToolResult:
        project = self.current
        scope = worker_scope.get()
        if scope is not None:
            row = self.ctx.store.execute("SELECT id FROM projects WHERE token=?",
                                         (scope.get("project"),)).fetchone()
            if not row:
                return ToolResult("Original project unavailable. Nothing saved.", is_error=True)
            project = row[0]
        if not self.name_of(project):
            return ToolResult(NOTHING_OPEN, is_error=True)
        if args["kind"] not in KINDS[:3] or not args["text"].strip():
            return ToolResult("Nothing to save.", is_error=True)
        item = self.add(project, args["kind"], args.get("title", ""), args["text"])
        await self.ctx.bus.publish("undoable", {
            "what": "it's out of the project again", "tool": "projects__delete_item",
            "args": {"id": item}})
        return ToolResult(f"Saved in {self.name_of(project)}.")

    async def show_tool(self, args: dict) -> ToolResult:
        found = self.find(args["name"])
        if not found:
            return ToolResult("No project has that name.", is_error=True)
        return ToolResult(self.describe(found[0]) or "Nothing in it yet.", untrusted=True)

    async def finish_tool(self, args: dict) -> ToolResult:
        done = self.set_done(args["id"])
        return ToolResult("Done." if done else "No task has that id.", is_error=not done)

    def text_of(self, args: dict) -> str:
        row = self.ctx.store.execute("SELECT text FROM items WHERE id = ?", (args["id"],)).fetchone()
        return row[0] if row else ""

    async def delete_item_tool(self, args: dict) -> ToolResult:
        deleted = self.delete_item(args["id"])
        return ToolResult("Gone." if deleted else "Nothing has that id.", is_error=not deleted)

    async def delete_tool(self, args: dict) -> ToolResult:
        found = self.find(args["name"])
        if not found:
            return ToolResult("No project has that name.", is_error=True)
        await self.delete(found[0])
        return ToolResult("Deleted.")
