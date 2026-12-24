"""A small bubble under the mouse pointer with the words Jarvis hears while the user dictates. It is
drawn with the same click-through window as live mode (ui/live_overlay.py): it never takes the
keyboard or a click, and it goes away when the words are typed."""
import queue
import sys
import threading

from loguru import logger
from PIL import Image, ImageDraw

from ui.live_overlay import Surface, font, in_lines

GONE_AFTER_SECS = 12
WIDTH = 760


def picture(text: str, scale: float = 1.0) -> Image.Image:
    """Drawn twice as large and made smaller, so the letters are smooth. The last words matter most."""
    letters = font(30)
    lines = in_lines(text[-240:], WIDTH - 72, letters)
    height = 44 + 42 * len(lines)
    image = Image.new("RGBA", (WIDTH, height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1, 1, WIDTH - 2, height - 2), 26, "#161a23", "#4a5470", 2)
    for number, line in enumerate(lines):
        draw.text((36, 42 + 42 * number), line, "#f1f3f9", letters, anchor="lm")
    return image.resize((round(WIDTH / 2 * scale), round(height / 2 * scale)), Image.Resampling.LANCZOS)


class Bubble:
    """show(text) and hide() may be called from any thread."""

    def __init__(self):
        self.wanted: queue.SimpleQueue = queue.SimpleQueue()
        self.thread: threading.Thread | None = None

    def show(self, text: str):
        if sys.platform != "win32" or not text.strip():
            return
        if not self.thread or not self.thread.is_alive():
            self.thread = threading.Thread(target=self.run, daemon=True, name="Dictation bubble")
            self.thread.start()
        self.wanted.put(text)

    def hide(self):
        if self.thread and self.thread.is_alive():
            self.wanted.put(None)

    def run(self):
        import win32api
        import win32gui

        surface = None
        try:
            surface = Surface()
            while True:
                try:
                    text = self.wanted.get(timeout=GONE_AFTER_SECS)
                except queue.Empty:
                    text = None
                if text is None:
                    return
                win32gui.PumpWaitingMessages()
                image = picture(text)
                x, y = win32gui.GetCursorPos()
                right, bottom = win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
                surface.show(image, max(8, min(x + 14, right - image.width - 8)), max(8, min(y + 26, bottom - image.height - 8)))
        except Exception:  # noqa: BLE001 - a picture must never stop dictation
            logger.exception("The dictation bubble isn't available")
        finally:
            if surface:
                surface.close()
