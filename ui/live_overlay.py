"""Jarvis Live. Two small click-through Windows surfaces, never a second input driver.

Live mode shows a small bar and a short pulse where it clicked. Guide mode shows the step to do as a
card and a ring that stays on the place until the user did it."""
import ctypes
import queue
import sys
import threading
import time
from functools import lru_cache

from loguru import logger
from PIL import Image, ImageDraw, ImageFont

LABELS = {
    "look": "Reading screen", "think": "Planning", "type": "Typing", "key": "Using keys",
    "scroll": "Scrolling", "open_app": "Opening app", "approve": "Awaiting approval",
    "guide": "Your turn", "click": "Clicked", "move": "Pointer moved", "work": "Working", "wait": "Waiting",
    "listen": "Listening", "change": "Changing course",
}
CARD_LINES = 4
PULSE_SECS, GLIDE_SECS = .52, .14
GUIDE_GLIDE_SECS, RING = .45, .25


@lru_cache(maxsize=12)
def font(size, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default()


def panel(kind, scale=1):
    s = 2
    image = Image.new("RGBA", (360*s, 48*s))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((1, 1, 718, 94), 47, "#101721", "#405461", 2)
    accent = "#ffcb77" if kind == "approve" else "#77f2de"
    d.ellipse((33, 33, 63, 63), "#213e43", accent, 2)
    d.ellipse((42, 42, 54, 54), accent)
    d.text((78, 47), "JARVIS", accent, font(23, True), anchor="lm")
    d.line((187, 30, 187, 66), "#3d4954", 2)
    d.text((216, 46), LABELS.get(kind, "Working"), "white", font(28), anchor="lm")
    d.rounded_rectangle((508, 22, 584, 74), 12, "#202c39", "#46515c", 2)
    d.text((546, 47), "Esc", "#f1f6ff", font(24, True), anchor="mm")
    d.text((601, 46), "to stop", "#c4d1df", font(25), anchor="lm")
    return image.resize((round(360*scale), round(48*scale)), Image.Resampling.LANCZOS)


def in_lines(text, width, letters):
    """The text in at most CARD_LINES lines of this width."""
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if letters.getlength(longer) <= width or not lines[-1]:
            lines[-1] = longer
        else:
            lines.append(word)
    if len(lines) > CARD_LINES:
        lines = lines[:CARD_LINES]
        lines[-1] += "…"
    return lines


def card(text, scale=1):
    """Guide mode's step, large enough to read from where the user sits."""
    letters, small = font(38), font(22)
    lines = in_lines(text, 1080, letters)
    width, height = 1200, 92 + 52*len(lines)
    image = Image.new("RGBA", (width, height))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((1, 1, width-2, height-2), 36, "#101721", "#77f2de", 3)
    d.text((56, 38), "JARVIS", "#77f2de", font(22, True), anchor="lm")
    d.text((width-56, 38), "Esc to stop", "#c4d1df", small, anchor="rm")
    for number, line in enumerate(lines):
        d.text((56, 92 + 52*number), line, "white", letters, anchor="lm")
    return image.resize((round(width/2*scale), round(height/2*scale)), Image.Resampling.LANCZOS)


def pulse(progress, click, scale=1):
    image = Image.new("RGBA", (192, 192))
    d = ImageDraw.Draw(image)
    alpha = round(255 * min(1, (1-progress)*3))
    for radius in range(70, 8, -4):
        d.ellipse((96-radius, 96-radius, 96+radius, 96+radius),
                  (23, 218, 213, int(alpha * (1-radius/72)**2 * .52)))
    r = 24 + round(55*progress) if click else 28
    d.ellipse((96-r, 96-r, 96+r, 96+r), outline=(115, 255, 237, alpha), width=5)
    d.ellipse((89, 89, 103, 103), (255, 255, 255, alpha))
    return image.resize((round(96*scale),)*2, Image.Resampling.LANCZOS)


class Surface:
    def __init__(self):
        import win32con as c
        import win32gui as w
        self.w = w
        flags = (c.WS_EX_LAYERED | c.WS_EX_TRANSPARENT | c.WS_EX_TOOLWINDOW |
                 c.WS_EX_TOPMOST | 0x08000000)  # WS_EX_NOACTIVATE
        self.handle = w.CreateWindowEx(flags, "STATIC", "", c.WS_POPUP, 0, 0, 1, 1,
                                       0, 0, 0, None)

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

    def close(self):
        self.w.DestroyWindow(self.handle)


class LiveOverlay:
    def __init__(self):
        self.events = queue.SimpleQueue()
        self.thread = None

    async def update(self, event):
        if sys.platform != "win32":
            return
        if not self.thread or not self.thread.is_alive():
            if event["kind"] == "end":
                return
            self.thread = threading.Thread(target=self.run, daemon=True, name="Jarvis Live")
            self.thread.start()
        self.events.put(event)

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
            surfaces.append(Surface())
            surfaces.append(Surface())
            bar, dot = surfaces
            scale = ctypes.windll.user32.GetDpiForWindow(bar.handle) / 96 or 1
            width, height = GetSystemMetrics(0), GetSystemMetrics(1)
            motion = ctypes.c_int(1)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(motion), 0)
            current = target = None
            job = None
            last = None
            bottom = stays = False
            while True:
                w.PumpWaitingMessages()
                try:
                    event = self.events.get(timeout=.016 if target else .15)
                except queue.Empty:
                    event = None
                if event:
                    kind = event["kind"]
                    if kind == "start":
                        job, kind = event["job"], "look"
                    if event["job"] != job:
                        continue
                    if kind == "end":
                        bar.w.ShowWindow(bar.handle, 0)
                        dot.w.ShowWindow(dot.handle, 0)
                        job = current = target = last = None
                        stays = False
                        continue
                    guiding = kind == "guide"
                    if stays or (guiding and not event.get("point")):
                        dot.w.ShowWindow(dot.handle, 0)
                        target, stays = None, False
                    if event.get("point"):
                        target = event["point"]
                        start = current or (w.GetCursorPos() if guiding else target)
                        glide = GUIDE_GLIDE_SECS if guiding else GLIDE_SECS
                        stays = guiding
                        began = time.monotonic()
                        click = kind == "click"
                        room = (220 if guiding else 100)*scale
                        if target[1] < room:
                            bottom = True
                        elif target[1] > height-room:
                            bottom = False
                    if (kind, bottom, event.get("text")) != last:
                        image = card(event["text"], scale) if guiding else panel(kind, scale)
                        y = height-image.height-round(64*scale) if bottom else round(16*scale)
                        bar.show(image, (width-image.width)//2, y)
                        last = kind, bottom, event.get("text")
                if target:
                    elapsed = time.monotonic()-began
                    if elapsed >= PULSE_SECS and not stays:
                        dot.w.ShowWindow(dot.handle, 0)
                        target = None
                        continue
                    t = 1-(1-min(1, elapsed/glide))**3 if motion.value else 1
                    current = tuple(round(a+(b-a)*t) for a, b in zip(start, target))
                    moving = motion.value and not stays
                    frame = pulse(elapsed/PULSE_SECS if moving else RING, click, scale)
                    dot.show(frame, current[0]-frame.width//2, current[1]-frame.height//2)
                    if stays and t == 1:
                        target = None  # the ring rests there, drawn once
        finally:
            for surface in surfaces:
                surface.close()
