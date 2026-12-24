"""What was dictated: typed into the app in front, with "delete that" and "undo" for the last piece.
The last pieces are kept in memory only, until Jarvis closes, to copy or type them again."""
import time
from collections import deque
from collections.abc import Callable

from pynput import keyboard

from ui.hotkey import type_text

KEPT = 20
CHANGE_WITHIN_SECS = 180
LONGEST_DELETE = 3000


class Dictated:
    def __init__(self, front_window: Callable[[], int | None]):
        """front_window(): the window the user works in; a piece is only deleted where it was typed."""
        self.front_window = front_window
        self.pieces: deque[dict] = deque(maxlen=KEPT)
        self.last: dict | None = None

    def type(self, text: str, ctrl_held: Callable[[], bool]) -> bool:
        if not type_text(text, ctrl_held):
            return False
        piece = {"text": text, "ts": time.time()}
        self.pieces.appendleft(piece)
        # type_text puts a space after the text unless it ends with a line break
        length = len(text) + (not text.endswith("\n"))
        self.last = {"length": length, "window": self.front_window(), "at": time.monotonic()}
        return True

    def can_change(self) -> bool:
        return bool(self.last and time.monotonic() - self.last["at"] < CHANGE_WITHIN_SECS
                    and self.last["window"] == self.front_window() and self.last["length"] <= LONGEST_DELETE)

    def delete_last(self, ctrl_held: Callable[[], bool]) -> str:
        """Backspace over the last piece, once. Returns what is wrong, or ""."""
        if not self.can_change():
            return "There is nothing I just typed here."
        deadline = time.monotonic() + 3
        while ctrl_held():
            if time.monotonic() > deadline:
                return "Let go of Ctrl first."
            time.sleep(0.02)
        keys = keyboard.Controller()
        for _ in range(self.last["length"]):
            keys.tap(keyboard.Key.backspace)
        self.last = None
        return ""

    def recent(self) -> list[dict]:
        return list(self.pieces)
