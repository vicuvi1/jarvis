"""What the chat can do besides talking: find a sentence, look after old conversations, take a
pasted picture, save a conversation as a file, say an answer again.

The page calls one method, chat(action, ...); the actions are the methods named in ACTIONS.
"""
import base64
import io
import re
import time
from datetime import datetime
from pathlib import Path

from loguru import logger

from core import talk_log
from core.db import find_messages
from core.paths import DATA_DIR
from core.replies import without_next_steps
from ui.made_files import made_folders

ACTIONS = {"open_found", "cards", "find", "rename", "pin", "delete", "route", "picture", "export", "speak", "protocols"}
PASTED = "pasted"
LARGEST_PICTURE_BYTES = 20_000_000
KEEP_PASTED_SECS = 86400
NAMES = {"user": "You", "assistant": "Jarvis"}


class ChatTools:
    def __init__(self, app):
        self.app = app
        self.pasted = DATA_DIR / PASTED

    def do(self, action: str, *args):
        if action not in ACTIONS:
            raise ValueError(f"The chat has no action {action!r}")
        return getattr(self, action)(*args)

    def find(self, query: str) -> list[dict]:
        found = find_messages(self.app.db, query)
        titles = self.app.talk.titles({item["conversation"] for item in found} - {None})
        return [item | {"title": titles.get(item["conversation"], "")} for item in found]

    # Conversations in the list on the left

    def rename(self, conversation: int, title: str) -> list[dict]:
        title = " ".join(title.split())[:80]
        if title:
            self.app.conversations.set_title(int(conversation), title)
        return self.app.conversations.newest()

    def pin(self, conversation: int, on: bool) -> list[dict]:
        self.app.conversations.pin(int(conversation), bool(on))
        return self.app.conversations.newest()

    def delete(self, conversation: int) -> list[dict]:
        """The messages, and what the talk log kept of the same turns."""
        conversation = int(conversation)
        turns = [turn_id for (turn_id,) in self.app.db.execute(
            "SELECT id FROM turns WHERE conversation = ?", (conversation,))]
        self.app.conversations.delete(conversation)
        talk_log.delete_turns(self.app.db, self.app.recordings, turns)
        self.app.talk.steps.forget()
        if self.app.claude_knows == conversation:
            self.app.leave_conversation()
            self.app.claude_knows = None
        return self.app.conversations.newest()

    def export(self, conversation: int, kind: str) -> dict:
        """As a PDF or text file in Documents\\Jarvis."""
        messages = self.app.conversations.messages(int(conversation))
        if not messages:
            return {"error": "There is nothing to save."}
        title = self.app.talk.titles({int(conversation)})[int(conversation)]
        folder = made_folders(self.app.plugin("documents"))[-1]
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title)[:60].strip(" .") or "Conversation"
        path = folder / f"{name} {datetime.now():%Y-%m-%d %H%M%S}.{'pdf' if kind == 'pdf' else 'txt'}"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if kind == "pdf":
                from plugins.documents.makers import write_pdf

                write_pdf(path, title, "\n\n".join(
                    f"## {NAMES[one['role']]}, {datetime.fromtimestamp(one['ts']):%d %b %Y %H:%M}\n\n"
                    f"{without_next_steps(one['text'])}" for one in messages))
            else:
                path.write_text("\n\n".join(
                    f"{NAMES[one['role']]} ({datetime.fromtimestamp(one['ts']):%Y-%m-%d %H:%M}):\n"
                    f"{without_next_steps(one['text'])}" for one in messages), encoding="utf-8")
        except Exception as error:  # noqa: BLE001 - a full disk, a font, an open file
            logger.warning(f"A conversation wasn't saved: {type(error).__name__}")
            path.unlink(missing_ok=True)
            return {"error": f"It couldn't be saved in {folder}."}
        return {"name": path.name, "folder": str(folder)}

    # The typing box

    def route(self, text: str) -> str:
        """Where a typed sentence would go: "instant", "asks" (instant, after a yes) or "ai"."""
        router = getattr(getattr(self.app.engine, "brain", None), "router", None)
        if not router or self.app.manager.private or not text.strip():
            return ""
        return router.router.route(text)

    def protocols(self) -> list[str]:
        plugin = self.app.plugin("protocols")
        return [one["name"] for one in plugin.overview()] if plugin else []

    def picture(self, data_url: str) -> str:
        """A picture pasted into the box."""
        if self.app.manager.private:
            return "Private chat can't look at pictures. Leave it first."
        found = re.fullmatch(r"data:image/[\w.+-]+;base64,([A-Za-z0-9+/=]+)", data_url or "")
        if not found or len(found[1]) * 3 / 4 > LARGEST_PICTURE_BYTES:
            return "That picture is too big, or of a kind Jarvis can't read."
        return self.keep_picture(base64.b64decode(found[1]))

    def keep_picture(self, data: bytes) -> str:
        """A picture as a file's bytes, from the clipboard or the phone."""
        from PIL import Image

        if len(data) > LARGEST_PICTURE_BYTES:
            return "That picture is too big."
        try:
            with Image.open(io.BytesIO(data)) as picture:
                return self.keep_image(picture)
        except Exception:  # noqa: BLE001 - Pillow raises many kinds for a broken picture
            return "That picture is broken."

    def keep_image(self, picture) -> str:
        """Kept for a day, and given to Jarvis like a dropped file. Returns what is wrong, or ""."""
        if self.app.manager.private:
            return "Private chat can't look at pictures. Leave it first."
        self.pasted.mkdir(parents=True, exist_ok=True)
        for old in self.pasted.glob("*.png"):
            if time.time() - old.stat().st_mtime > KEEP_PASTED_SECS:
                old.unlink(missing_ok=True)
        path = self.pasted / f"Pasted picture {datetime.now():%H%M%S%f}.png"
        try:
            picture.save(path, "PNG")
        except Exception:  # noqa: BLE001 - Pillow raises many kinds for a broken picture
            path.unlink(missing_ok=True)
            return "That picture is broken."
        self.app.give_files([str(path)])
        return ""

    def open_found(self, path: str) -> str:
        return self.app.open_found(path)

    def cards(self, path: str):
        """Flashcards from a file the user gave: asked like the user would."""
        self.app.send_text(f"Make flashcards from the file {Path(path).name} and tell me what you made. Don't start a quiz yet.")

    def speak(self, text: str):
        """Say an answer again: only its words are spoken, nothing is asked or run."""
        if self.app.engine:
            self.app.engine.say_aloud(text)
