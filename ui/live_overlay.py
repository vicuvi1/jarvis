"""Jarvis on the screen in live mode and guide mode: a small bar and Jarvis's own pointer.

LiveView decides what is to be seen at a moment; it knows nothing about Windows. LiveOverlay
shows it in two windows that never take the keyboard and let clicks through. Only while a
question waits does the bar grow into a card with a Yes and a No that can be clicked. Those
buttons answer that one question by its id, like the ones in Jarvis's window; the hands rest
meanwhile, and Computer never clicks a window of Jarvis itself.
The pointer only shows where something happens. The real mouse does the work."""
import ctypes
import queue
import sys
import threading
import time

from loguru import logger

from ui import live_pictures as pictures
from ui.live_pictures import (  # noqa: F401  (the dictation bubble uses them)
    ACCENT,
    DANGER,
    LISTENING,
    SUCCESS,
    THINKING,
    WARNING,
    card,
    font,
    in_lines,
)

CARD_LINES = pictures.STEP_LINES
LOOKS = {  # kind: what the bar says, its colour, what moves in it
    "look": ("Looking", THINKING, "busy"), "think": ("Thinking", THINKING, "busy"),
    "work": ("Working", ACCENT, "busy"), "type": ("Typing", ACCENT, "busy"),
    "key": ("Pressing keys", ACCENT, "busy"), "scroll": ("Scrolling", ACCENT, "busy"),
    "open_app": ("Opening an app", ACCENT, "busy"), "click": ("Clicking", ACCENT, "busy"),
    "move": ("Working", ACCENT, "busy"), "approve": ("Waiting for you", WARNING, ""),
    "covered": ("Window covered", ACCENT, ""), "paused": ("After you", ACCENT, ""),
    "listen": ("", LISTENING, "voice"), "change": ("Changing course", ACCENT, "busy"),
    "done": ("Finished", SUCCESS, "tick"), "problem": ("Not finished", DANGER, "problem"),
}
GLIDE_SECS, GUIDE_GLIDE_SECS = 0.22, 0.45
TAP_SECS = 0.4
STAYS_SECS = 1.4  # "Finished" after the job is over
TURNS_PER_SEC = 15  # pictures of the bar while something moves in it
STEADY_SECS = 0.7  # a click right after the card appeared was meant for something else
QUIETEST, LOUDEST = -60, -25  # dB, as in the window's own voice shape
NEAR_EDGE, GUIDE_NEAR_EDGE = 150, 230


def eased(part: float) -> float:
    return 1 - (1 - max(0.0, min(1.0, part))) ** 3


class LiveView:
    """What stands on the screen. Every method takes the time, so tests can choose it.
    mouse() is where the real pointer is: Jarvis's own one starts there."""

    def __init__(self, width: int, height: int, scale=1.0, mouse=lambda: (0, 0), motion=True):
        self.width, self.height, self.scale = width, height, scale
        self.mouse, self.motion = mouse, motion
        self.level = 0.0
        self.clear()

    def clear(self):
        self.job = None
        self.kind = self.text = ""
        self.question = None  # {"id", "question"}
        self.asked_at = 0.0
        self.pressed = ""
        self.start = self.target = None
        self.began = self.tapped = float("-inf")
        self.bottom = False
        self.gone_at = float("inf")

    def take(self, event: dict, now: float):
        kind = event["kind"]
        if kind == "start":
            self.clear()
            self.job, kind = event["job"], "look"
        if self.job is None or event["job"] != self.job:
            return
        if kind == "end":
            if self.kind in ("done", "problem"):
                self.gone_at = now + STAYS_SECS
            else:
                self.clear()
            return
        if kind == "ask":
            if not self.question or self.question["id"] != event["id"]:
                self.asked_at, self.pressed = now, ""
            self.question = event
            return
        if kind == "answered":
            self.answered()
            return
        if kind not in LOOKS and kind != "guide":
            kind = "work"
        if kind in ("done", "problem"):
            self.question = None
        self.kind, self.text = kind, event.get("text", "")
        if kind == "guide" and not event.get("point"):
            self.target = None
        if point := event.get("point"):
            self.point_at(point, kind, now)

    def answered(self):
        self.question = None
        if self.kind == "approve":
            self.kind = "work"

    def point_at(self, point, kind: str, now: float):
        if point != self.target:
            self.start = self.place(now) or self.mouse()
            self.target, self.began = point, now
        if kind == "click":
            self.tapped = max(now, self.began + self.glide)
        room = (GUIDE_NEAR_EDGE if kind == "guide" else NEAR_EDGE) * self.scale
        if point[1] < room:
            self.bottom = True
        elif point[1] > self.height - room:
            self.bottom = False

    @property
    def glide(self) -> float:
        if not self.motion:
            return 0.0
        return GUIDE_GLIDE_SECS if self.kind == "guide" else GLIDE_SECS

    def place(self, now: float) -> tuple[int, int] | None:
        """Where the tip of the pointer is."""
        if not self.target:
            return None
        part = eased((now - self.began) / self.glide) if self.glide else 1.0
        return tuple(round(a + (b - a) * part) for a, b in zip(self.start, self.target))

    def pointer(self, now: float):
        """(picture, left, top) of the pointer, or None."""
        place = self.place(now)
        if not place or now >= self.gone_at:
            return None
        guiding = self.kind == "guide"
        there = now - self.began >= self.glide
        tap = (now - self.tapped) / TAP_SECS if self.motion else 1.0
        tap = round(tap, 1) if 0 <= tap < 1 else 0.0
        colour = WARNING if self.question else ACCENT if guiding else LOOKS[self.kind][1]
        picture = pictures.pointer(colour, self.scale, 1 - abs(2 * tap - 1) if tap else 0.0, tap,
                                   there and (guiding or bool(self.question)))
        return picture, place[0] - picture.width // 2, place[1] - picture.height // 2

    def bar_key(self, now: float):
        """Changes when the bar needs a new picture."""
        if not self.job or now >= self.gone_at:
            return None
        moving = (self.motion and not self.question and self.kind != "guide"
                  and LOOKS[self.kind][2] in ("busy", "voice"))
        return (self.kind, self.text, self.question and self.question["id"], self.pressed, self.bottom,
                int(now * TURNS_PER_SEC) if moving else 0)

    def bar(self, now: float):
        """(picture, left, top) of the bar or card, or None."""
        if not self.job or now >= self.gone_at:
            return None
        if self.question:
            picture = pictures.ask(self.question["question"], self.scale, self.pressed)
        elif self.kind == "guide":
            picture = pictures.card(self.text, self.scale)
        else:
            label, colour, look = LOOKS[self.kind]
            picture = pictures.bar(label, colour, self.scale, look, self.level, now if self.motion else 0)
        top = self.height - picture.height - round(48 * self.scale) if self.bottom else 0
        return picture, (self.width - picture.width) // 2, top

    def button_at(self, x: int, y: int) -> str:
        """ "yes", "no" or "" for a place on the card, in the picture's pixels."""
        if not self.question:
            return ""
        x, y = x / self.scale, y / self.scale
        return next((name for name, (left, top, right, bottom)
                     in pictures.buttons(self.question["question"]).items()
                     if left <= x < right and top <= y < bottom), "")

    def press(self, x: int, y: int, now: float):
        """The mouse button went down on the card."""
        self.pressed = self.button_at(x, y) if now - self.asked_at >= STEADY_SECS else ""

    def release(self, x: int, y: int) -> tuple[str, bool] | None:
        """It went up again: (the question's id, yes or no) when that was a click on a button."""
        pressed, self.pressed = self.pressed, ""
        if not pressed or self.button_at(x, y) != pressed:
            return None
        question = self.question["id"]
        self.answered()
        return question, pressed == "yes"

    def pause(self, now: float) -> float:
        """How long nothing has to be drawn, when no event comes."""
        if not self.job:
            return 0.15
        if self.target and (now - self.began < self.glide or now - self.tapped < TAP_SECS):
            return 0.016
        return 0.05


class Surface:
    """A window that is only a picture. Card is the one that can be clicked."""
    MORE_FLAGS = 0x20  # WS_EX_TRANSPARENT: clicks go to what is behind it

    def __init__(self):
        import win32con as c
        import win32gui as w
        self.w = w
        flags = (c.WS_EX_LAYERED | self.MORE_FLAGS | c.WS_EX_TOOLWINDOW |
                 c.WS_EX_TOPMOST | 0x08000000)  # WS_EX_NOACTIVATE
        self.handle = w.CreateWindowEx(flags, self.window_class(), "", c.WS_POPUP, 0, 0, 1, 1,
                                       0, 0, 0, None)

    def window_class(self) -> str:
        return "STATIC"

    def show(self, image, x, y):
        w = self.w
        # UpdateLayeredWindow takes premultiplied BGRA pixels.
        raw = image.convert("RGBa").tobytes("raw", "BGRa")
        create = ctypes.windll.gdi32.CreateBitmap
        create.restype = ctypes.c_void_p
        bitmap = create(image.width, image.height, 1, 32, raw)
        if not bitmap:
            raise ctypes.WinError()
        dc = w.CreateCompatibleDC(0)
        try:
            old = w.SelectObject(dc, bitmap)
            try:
                w.UpdateLayeredWindow(self.handle, 0, (x, y), image.size, dc,
                                      (0, 0), 0, (0, 0, 255, 1), 2)
            finally:
                w.SelectObject(dc, old)
        finally:
            w.DeleteDC(dc)
            w.DeleteObject(bitmap)
        w.ShowWindow(self.handle, 8)  # SW_SHOWNA

    def hide(self):
        self.w.ShowWindow(self.handle, 0)

    def close(self):
        self.w.DestroyWindow(self.handle)


class Card(Surface):
    """The question. It can be clicked, but still never takes the keyboard from the app in front."""
    MORE_FLAGS = 0

    def __init__(self, on_press, on_release):
        self.on_press, self.on_release = on_press, on_release
        super().__init__()

    def window_class(self) -> str:
        import win32con as c

        w = self.w
        name = f"JarvisQuestion{id(self)}"
        window = w.WNDCLASS()
        window.lpszClassName = name
        window.hInstance = w.GetModuleHandle(None)
        window.hCursor = w.LoadCursor(0, c.IDC_HAND)
        window.lpfnWndProc = {c.WM_LBUTTONDOWN: self.clicked, c.WM_LBUTTONUP: self.clicked,
                              c.WM_MOUSEACTIVATE: lambda *_: 3}  # MA_NOACTIVATE
        w.RegisterClass(window)
        self.name = name
        return name

    def clicked(self, _, message, __, place):
        x, y = place & 0xFFFF, place >> 16 & 0xFFFF
        (self.on_press if message == 0x0201 else self.on_release)(x, y)  # WM_LBUTTONDOWN
        return 0

    def close(self):
        super().close()
        self.w.UnregisterClass(self.name, self.w.GetModuleHandle(None))


class LiveOverlay:
    """answer(approval_id, yes) hands a click on the card's Yes or No over. Events come from the
    voice engine's loop; the windows live in a thread of their own."""

    def __init__(self, answer=None):
        self.answer = answer
        self.events = queue.SimpleQueue()
        self.thread = None
        self.job = None
        self.volume = 0.0
        self.asking = ""

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    async def update(self, event: dict):
        if sys.platform != "win32":
            return
        if event["kind"] == "start":
            self.job = event["job"]
        elif event["kind"] == "end" and event["job"] == self.job:
            self.job, self.asking = None, ""
        if not self.running:
            if event["kind"] == "end":
                return
            self.thread = threading.Thread(target=self.run, daemon=True, name="Jarvis Live")
            self.thread.start()
        self.events.put(event)

    def show_question(self, approvals: list[dict]) -> str:
        """Show what live mode asks as a card on the screen; gives the approval's id, or "" when
        there is none or it has to be asked elsewhere (too long, or more to look at)."""
        mine = next((one for one in approvals if self.job is not None and self.running
                     and one.get("job_id") == f"task-{self.job}" and not one.get("preview")
                     and pictures.fits(one["summary"])), None)
        if mine:
            self.events.put({"kind": "ask", "job": self.job, "id": mine["id"],
                             "question": mine["summary"]})
        elif self.asking and self.running:
            self.events.put({"kind": "answered", "job": self.job})
        self.asking = mine["id"] if mine else ""
        return self.asking

    def set_level(self, dbfs: float | None):
        """How loud the user is, for the voice shape."""
        quiet = dbfs is None
        self.volume = 0.0 if quiet else max(0.0, min(1.0, (dbfs - QUIETEST) / (LOUDEST - QUIETEST)))

    def run(self):
        from plugins.protocols.hands import real_pixels

        try:
            with real_pixels():
                self.render()
        except Exception:  # noqa: BLE001 - visual feedback must not interrupt the job
            logger.exception("Live indicator unavailable")

    def render(self):
        import win32gui as w
        from win32api import GetSystemMetrics

        surfaces = []
        try:
            surfaces.append(bar := Surface())
            surfaces.append(dot := Surface())
            scale = ctypes.windll.user32.GetDpiForWindow(bar.handle) / 96 or 1
            motion = ctypes.c_int(1)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(motion), 0)
            view = LiveView(GetSystemMetrics(0), GetSystemMetrics(1), scale, w.GetCursorPos,
                            bool(motion.value))

            def pressed(x, y):
                view.press(x, y, time.monotonic())

            def released(x, y):
                if (answer := view.release(x, y)) and self.answer:
                    self.answer(*answer)

            surfaces.append(question := Card(pressed, released))
            drawn = {}
            while True:
                w.PumpWaitingMessages()
                try:
                    view.take(self.events.get(timeout=view.pause(time.monotonic())), time.monotonic())
                    while not self.events.empty():
                        view.take(self.events.get(), time.monotonic())
                except queue.Empty:
                    pass
                now = time.monotonic()
                if now >= view.gone_at:
                    view.clear()
                view.level += (self.volume - view.level) * 0.5
                key = view.bar_key(now)
                if key != drawn.get("bar"):
                    drawn["bar"] = key
                    shown, other = (question, bar) if view.question else (bar, question)
                    other.hide()
                    if seen := view.bar(now):
                        shown.show(*seen)
                    else:
                        shown.hide()
                self.move(dot, view.pointer(now), drawn)
        finally:
            for surface in surfaces:
                surface.close()

    @staticmethod
    def move(dot: Surface, seen, drawn: dict):
        """Draw the pointer only when it looks different or stands somewhere else."""
        key = seen and (id(seen[0]), seen[1], seen[2])
        if key == drawn.get("pointer"):
            return
        drawn["pointer"], drawn["picture"] = key, seen  # kept, so its id can't be used again
        if seen:
            dot.show(*seen)
        else:
            dot.hide()
