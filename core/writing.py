"""What Claude is writing right now. A document or an email is one long tool call that takes Claude many
seconds to write; watched from the stream, the window can show it growing instead of an empty wait.
Only the window gets it: nothing here is spoken, logged or kept."""
import time
from collections.abc import Callable

from jiter import from_json
from loguru import logger

from core.work import step_title

SHOWN_EVERY = 0.25  # seconds between two looks at it
TAIL_CHARS = 1200  # the window gets the end of it, where the writing is
SHORT = 60  # a call with less text is over before anybody could read it
NAMES = ("name", "title", "subject", "file", "goal")
NEVER_SHOWN = ("computer__", "hidden_browser__type")  # what is typed into other apps and pages


def lines_of(value) -> str:
    """Text, and lists of it (the rows of a table, the slides) line by line."""
    if isinstance(value, dict):
        return "\n".join(filter(None, map(lines_of, value.values())))
    if isinstance(value, list):
        return ("\n" if any(isinstance(one, dict | list) for one in value) else "  ").join(filter(None, map(lines_of, value)))
    return "" if value is None else str(value)


def what_is_written(args: dict) -> tuple[str, str]:
    """(its name, its text): the longest of the arguments is the text."""
    text = max(map(lines_of, args.values()), key=len, default="")
    name = next((args[key] for key in NAMES if isinstance(args.get(key), str) and args[key] != text), "")
    return name[:90], text


class Writing:
    """Follows the events of one answer. show gets {"tool", "title", "name", "text", "chars", "words"} while something
    long is being written, and None when that is over."""

    def __init__(self, show: Callable[[dict | None], None], answers: bool = False):
        """answers: plain text counts too (a background job's report), not only tool calls."""
        self.show = show
        self.answers = answers
        self.tool = None
        self.written = ""
        self.shown_at = 0.0
        self.showing = False

    def on_event(self, event):
        """Never lets an answer fail because it couldn't be shown."""
        try:
            self.follow(event)
        except Exception as error:  # noqa: BLE001
            logger.debug(f"Showing what Claude writes failed: {error!r}")

    def follow(self, event):
        if event.type == "content_block_start":
            kind = event.content_block.type
            self.tool = event.content_block.name if kind == "tool_use" else "" if kind == "text" and self.answers else None
            self.written = ""
        elif event.type == "content_block_delta" and self.tool is not None and not self.tool.startswith(NEVER_SHOWN):
            self.written += getattr(event.delta, "partial_json", None) or getattr(event.delta, "text", None) or ""
            self.look()
        elif event.type == "content_block_stop":
            self.over()

    def look(self):
        if len(self.written) < SHORT or time.monotonic() - self.shown_at < SHOWN_EVERY:
            return
        self.shown_at = time.monotonic()
        name, text = "", self.written
        if self.tool:
            args = from_json(self.written.encode(), partial_mode="trailing-strings")
            name, text = what_is_written(args) if isinstance(args, dict) else ("", "")
        if len(text) < SHORT:
            return
        self.showing = True
        self.show({"tool": self.tool, "title": step_title(self.tool) if self.tool else "Write the answer", "name": name,
                   "text": text[-TAIL_CHARS:], "chars": len(text), "words": len(text.split())})

    def over(self):
        self.tool = None
        if self.showing:
            self.showing = False
            self.show(None)
