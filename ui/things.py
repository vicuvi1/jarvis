"""The "My things" page: everything the user keeps in Jarvis, in one place to change or delete.

A click in the window is the yes that voice would ask for (deleting takes two clicks).
"""
import os
import time
from pathlib import Path

from loguru import logger

from core.continuity import pin
from ui import made_files

MAX_TEXT = 20_000
RUN_TIMEOUT_SECS = 120
TODO_TIMEOUT_SECS = 15


class Things:
    def __init__(self, app):
        self.app = app

    def all(self) -> dict:
        notes, protocols, todo, projects = (
            self.app.plugin(name) for name in ("notes", "protocols", "todo", "projects"))
        return {
            "notes": notes.everything() if notes else [],
            "timers": self.app.timers(),
            "routines": protocols.overview() if protocols else [],
            "pins": self.pins(),
            "projects": projects.overview() if projects else [],
            "files": [{"id": made_files.file_id(path), "name": path.name, "made": path.stat().st_mtime}
                      for path in self.files()],
            "has_todos": bool(todo and not todo.not_ready()),
        }

    def change(self, kind: str, action: str, item, text: str = "") -> dict:
        """One click on the page. Returns everything again, with what went wrong or how it went."""
        changes = {
            "note": self.change_note, "timer": self.change_timer, "routine": self.change_routine,
            "todo": self.change_todo, "pin": self.change_pin, "project": self.change_project,
            "project_item": self.change_project_item,
        }
        try:
            message = changes[kind](action, item, text.strip()[:MAX_TEXT])
        except Exception as error:  # noqa: BLE001
            logger.warning(f"My things: {action} {kind} failed: {type(error).__name__}")
            message = str(error) or "That didn't work. Try again."
        return self.all() | {"message": message or ""}

    def files(self) -> list[Path]:
        """The newest files Jarvis made. A folder that can't be read never costs the whole page."""
        try:
            return made_files.newest(made_files.made_folders(self.app.plugin("documents")))
        except Exception as error:  # noqa: BLE001
            logger.warning(f"The files Jarvis made weren't listed: {type(error).__name__}")
            return []

    def file(self, wanted: str) -> Path | None:
        return next((path for path in self.files() if made_files.file_id(path) == wanted), None)

    def file_preview(self, wanted: str) -> dict:
        path = self.file(wanted)
        try:
            return made_files.preview(path) if path else {}
        except Exception as error:  # noqa: BLE001
            logger.warning(f"No preview of a file: {type(error).__name__}")
            return {}

    def open_file(self, wanted: str) -> str:
        """Open it in its own app. Returns what went wrong, or ""."""
        path = self.file(wanted)
        if not path:
            return "That file isn't there any more."
        try:
            os.startfile(path)
        except OSError:
            return f"Windows couldn't open {path.name}."
        return ""

    def pins(self) -> list[dict]:
        """Answers the user pinned to the start page, newest first."""
        rows = self.app.db.execute("SELECT id, title, text FROM pins ORDER BY id DESC").fetchall()
        return [{"id": pin_id, "title": title, "text": text} for pin_id, title, text in rows]

    def change_pin(self, action: str, item: int | str | None, text: str):
        """item is what the user asked for when adding a pin, and the pin's id when removing it."""
        if action == "add" and text:
            self.app.db.execute("INSERT OR IGNORE INTO pins (ts, title, text) VALUES (?, ?, ?)",
                                (time.time(), item or "An answer", text))
        elif action == "delete":
            self.app.db.execute("DELETE FROM pins WHERE id = ?", (item,))

    def change_project(self, action: str, project: int | None, text: str):
        """text is the project's name when opening one (a new one is made)."""
        projects = self.app.plugin("projects")
        if action == "open" and text:
            self.app.engine.run(projects.open(text))
        elif action == "close":
            self.app.engine.run(projects.close())
        elif action == "delete":
            self.app.engine.run(projects.delete(project))

    def change_project_item(self, action: str, item, text: str):
        """Adding: item is the project's id. Keeping an answer in the open project: item is what
        the user had asked. Otherwise it is the id of the thing itself."""
        projects = self.app.plugin("projects")
        if self.app.manager.private:
            return
        if action in ("note", "task") and text:
            projects.add(item, action, "", text)
        elif action == "keep" and text and projects.current:
            projects.add(projects.current, "answer", item or "", text)
        elif action in ("done", "not_done"):
            projects.set_done(item, action == "done")
        elif action in ("pin", "unpin"):
            db = projects.ctx.store
            if db.execute("SELECT 1 FROM items WHERE id=? AND kind='note'", (item,)).fetchone():
                pin(db, item, action == "pin")
        elif action == "delete":
            projects.delete_item(item)

    def change_note(self, action: str, note_id: int | None, text: str):
        notes = self.app.plugin("notes")
        if action == "add" and text:
            notes.add(text)
        elif action == "edit" and text:
            notes.update(note_id, text)
        elif action == "delete":
            notes.delete(note_id)

    def change_timer(self, action: str, timer_id: int, text: str):
        if action == "delete":
            self.app.cancel_timer(timer_id)

    def change_routine(self, action: str, name: str, text: str) -> str | None:
        protocols = self.app.plugin("protocols")
        if not protocols:
            return "The protocols plugin is off."
        if action == "run":
            return self.app.engine.run(protocols.run_and_tell(name), timeout=RUN_TIMEOUT_SECS) \
                or "That protocol is gone."
        if action == "delete":
            protocols.delete_named(name)
        return None

    def todos(self) -> dict:
        """Asked for on its own, because Todoist can take a while."""
        try:
            tasks = self.app.engine.run(self.app.plugin("todo").tasks(), timeout=TODO_TIMEOUT_SECS)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"To-dos not loaded: {type(error).__name__}")
            return {"tasks": [], "error": str(error) or "Todoist didn't answer."}
        return {"error": None, "tasks": [
            {"id": task["id"], "text": task["content"], "due": (task.get("due") or {}).get("date")}
            for task in tasks]}

    def change_todo(self, action: str, task_id: str | None, text: str):
        todo = self.app.plugin("todo")
        if action == "add" and text:
            self.app.engine.run(todo.add(text), timeout=TODO_TIMEOUT_SECS)
        elif action == "finish":
            self.app.engine.run(todo.finish(task_id, text), timeout=TODO_TIMEOUT_SECS)
        self.app.todo_cache = (0.0, None)
