"""What live mode and guide mode draw over the screen: the bar, Jarvis's own pointer, the yes/no
card and guide mode's step. Only pictures, so they can be looked at and tested on any system.

The idea of a small bar that grows into the question, and of a pointer of its own, comes from
Opensky (github.com/saadkamal/opensky, MIT). The shapes, the colours and the code are Jarvis's.
Everything is drawn twice as large and made smaller, so the edges are smooth."""
import math
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# The same values as in ui/web/tokens.css (tests/test_live_overlay.py compares them).
TOP, BOTTOM, BUTTON = "#1f2d25", "#0e1812", "#15211a"
TEXT, MUTED, INK = "#f3f8f4", "#bac7be", "#07170d"
ACCENT, LISTENING, THINKING = "#7de2a9", "#5fd9bf", "#c0b0fa"
WARNING, SUCCESS, DANGER = "#f0c674", "#a9dc9b", "#f2a08a"
EDGE = (226, 244, 232, 70)  # over whatever is behind the bar
LINE = "#45544b"  # on the bar itself

MARGIN = 16  # room for the shadow
BAR_WIDTH, BAR_HEIGHT, CARD_WIDTH = 300, 44, 440
STEP_WIDTH, STEP_LINES = 600, 4
QUESTION_LINES = 4
BUTTON_HEIGHT = 40
POINTER_SIZE = 128
POINTER = ((0, 0), (31, 12), (17, 17), (12, 31))  # the first corner is the exact place
VOICE_BARS = 15


@lru_cache(maxsize=24)
def font(size, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:
        return ImageFont.load_default(size)


def rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[place:place + 2], 16) for place in (1, 3, 5))


def all_lines(text: str, width: int, letters) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if letters.getlength(longer) <= width or not lines[-1]:
            lines[-1] = longer
        else:
            lines.append(word)
    return lines


def in_lines(text: str, width: int, letters, most: int = STEP_LINES) -> list[str]:
    """The text in at most this many lines of this width."""
    lines = all_lines(text, width, letters)
    if len(lines) > most:
        lines = lines[:most]
        lines[-1] += "…"
    return lines


@lru_cache(maxsize=16)
def surface(width: int, height: int, corner: int, edge=EDGE) -> Image.Image:
    """The empty bar or card, twice as large, with its shadow around it."""
    size = ((width + 2 * MARGIN) * 2, (height + 2 * MARGIN) * 2)
    box = (2 * MARGIN, 2 * MARGIN, size[0] - 2 * MARGIN - 1, size[1] - 2 * MARGIN - 1)
    shape = Image.new("L", size)
    ImageDraw.Draw(shape).rounded_rectangle(box, corner * 2, 255)
    shadow = Image.new("L", size)
    ImageDraw.Draw(shadow).rounded_rectangle((box[0], box[1] + 6, box[2], box[3] + 6), corner * 2, 120)
    image = Image.new("RGBA", size, (4, 5, 9, 0))
    image.putalpha(shadow.filter(ImageFilter.GaussianBlur(10)))
    fade = Image.linear_gradient("L").resize(size)
    image.paste(Image.composite(Image.new("RGBA", size, BOTTOM), Image.new("RGBA", size, TOP), fade),
                mask=shape)
    line = Image.new("RGBA", size)
    ImageDraw.Draw(line).rounded_rectangle(box, corner * 2, outline=edge, width=2)
    return Image.alpha_composite(image, line)


def smaller(image: Image.Image, scale: float) -> Image.Image:
    return image.resize((round(image.width / 2 * scale), round(image.height / 2 * scale)),
                        Image.Resampling.LANCZOS)


def mark(draw, x: int, y: int, colour: str):
    """The eclipse, Jarvis's sign: a ring of light round a dark disc."""
    draw.ellipse((x - 12, y - 12, x + 12, y + 12), colour)
    draw.ellipse((x - 8, y - 8, x + 8, y + 8), INK)


def esc_key(draw, right: int, y: int):
    draw.text((right, y), "stops", MUTED, font(25), anchor="rm")
    left = right - round(font(25).getlength("stops")) - 70
    draw.rounded_rectangle((left, y - 20, left + 58, y + 20), 10, BUTTON, LINE, 2)
    draw.text((left + 29, y), "Esc", TEXT, font(22, True), anchor="mm")


def voice(draw, left: int, y: int, level: float, seconds: float):
    """The user's voice: bars that rise with the microphone."""
    for number in range(VOICE_BARS):
        middle = 1 - abs(number - VOICE_BARS // 2) / (VOICE_BARS / 2)
        wave = 0.55 + 0.45 * math.sin(seconds * 9 + number * 1.7)
        height = 4 + 28 * min(1, level) * wave * (0.35 + 0.65 * middle)
        x = left + number * 12
        draw.rounded_rectangle((x, y - height, x + 6, y + height), 3, LISTENING)


def bar(label: str, colour: str, scale=1.0, look="", level=0.0, seconds=0.0) -> Image.Image:
    """The small bar. look: "voice", "busy" (an arc that turns), "tick", "problem" or ""."""
    image = surface(BAR_WIDTH, BAR_HEIGHT, BAR_HEIGHT // 2).copy()
    draw = ImageDraw.Draw(image)
    left, right = 2 * MARGIN, image.width - 2 * MARGIN
    y = image.height // 2
    mark(draw, left + 44, y, colour)
    if look == "voice":
        voice(draw, left + 84, y, level, seconds)
    else:
        draw.text((left + 80, y), label, TEXT, font(28, True), anchor="lm")
    if look in ("tick", "problem"):
        x = right - 44
        draw.ellipse((x - 20, y - 20, x + 20, y + 20), colour)
        if look == "tick":
            draw.line((x - 9, y + 1, x - 2, y + 8, x + 10, y - 7), INK, 5, joint="curve")
        else:
            draw.text((x, y), "!", INK, font(28, True), anchor="mm")
        return smaller(image, scale)
    esc_key(draw, right - 28, y)
    if look == "busy":
        turn = seconds * 400 % 360
        x = left + 44
        draw.arc((x - 21, y - 21, x + 21, y + 21), turn, turn + 100, colour, 4)
    return smaller(image, scale)


def question_lines(question: str) -> list[str]:
    return all_lines(question, (CARD_WIDTH - 56) * 2, font(34, True))


def fits(question: str) -> bool:
    """A yes is only asked for here when the whole question can be read."""
    letters = font(34, True)
    lines = question_lines(question)
    return (bool(lines[0]) and len(lines) <= QUESTION_LINES
            and all(letters.getlength(line) <= (CARD_WIDTH - 56) * 2 for line in lines))


def question_height(question: str) -> int:
    return 146 + 24 * len(question_lines(question))


def buttons(question: str) -> dict[str, tuple[int, int, int, int]]:
    """Where "no" and "yes" are on the card, in points from the picture's corner."""
    bottom = MARGIN + question_height(question) - 44
    middle = MARGIN + CARD_WIDTH // 2
    return {"no": (MARGIN + 24, bottom - BUTTON_HEIGHT, middle - 6, bottom),
            "yes": (middle + 6, bottom - BUTTON_HEIGHT, MARGIN + CARD_WIDTH - 24, bottom)}


@lru_cache(maxsize=8)
def ask(question: str, scale=1.0, pressed="") -> Image.Image:
    """The bar, grown into the question. One filled button, amber because it waits for the user."""
    image = surface(CARD_WIDTH, question_height(question), 20, rgb(WARNING) + (110,)).copy()
    draw = ImageDraw.Draw(image)
    left, top = 2 * MARGIN, 2 * MARGIN
    mark(draw, left + 60, top + 44, WARNING)
    draw.text((left + 92, top + 44), "Waiting for you", WARNING, font(25, True), anchor="lm")
    for number, line in enumerate(question_lines(question)):
        draw.text((left + 48, top + 108 + 48 * number), line, TEXT, font(34, True), anchor="lm")
    for name, box in buttons(question).items():
        box = [2 * value for value in box]
        yes = name == "yes"
        fill = ("#d4ac60" if pressed == name else WARNING) if yes else \
               ("#2b3b32" if pressed == name else BUTTON)
        draw.rounded_rectangle(box, 20, fill, None if yes else LINE, 2)
        draw.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), "Yes" if yes else "No",
                  INK if yes else TEXT, font(28, True), anchor="mm")
    draw.text((image.width // 2, image.height - 2 * MARGIN - 42), "Or say “yes” or “no”. No answer means no.",
              MUTED, font(24), anchor="mm")
    return smaller(image, scale)


def card(text: str, scale=1.0) -> Image.Image:
    """Guide mode's step, large enough to read from where the user sits."""
    letters = font(38)
    lines = in_lines(text, (STEP_WIDTH - 60) * 2, letters)
    image = surface(STEP_WIDTH, 46 + 26 * len(lines), 20).copy()
    draw = ImageDraw.Draw(image)
    left, top = 2 * MARGIN, 2 * MARGIN
    mark(draw, left + 62, top + 40, ACCENT)
    draw.text((left + 92, top + 40), "Your turn", ACCENT, font(24, True), anchor="lm")
    esc_key(draw, image.width - left - 50, top + 40)
    for number, line in enumerate(lines):
        draw.text((left + 48, top + 88 + 52 * number), line, TEXT, letters, anchor="lm")
    return smaller(image, scale)


@lru_cache(maxsize=32)
def pointer(colour: str, scale=1.0, press=0.0, ripple=0.0, ring=False) -> Image.Image:
    """Jarvis's pointer. Its tip is the middle of the picture. press: 0 to 1, how far it dips.
    ripple: 0 to 1, how far the ring of a click has grown. ring: guide mode's ring that stays."""
    size, middle = POINTER_SIZE * 2, POINTER_SIZE
    shrink = 2 * (1 - 0.2 * press)
    corners = [(middle + x * shrink, middle + y * shrink) for x, y in POINTER]
    image = Image.new("RGBA", (size, size), rgb(colour) + (0,))
    glow = Image.new("L", (size, size))
    ImageDraw.Draw(glow).polygon(corners, 210)
    image.putalpha(glow.filter(ImageFilter.GaussianBlur(14)))
    draw = ImageDraw.Draw(image)
    if 0 < ripple < 1 or ring:
        radius = 52 if ring else 16 + 76 * ripple
        fade = 235 if ring else round(230 * (1 - ripple))
        circle = (middle - radius, middle - radius, middle + radius, middle + radius)
        inside = [value + 7 * sign for value, sign in zip(circle, (1, 1, -1, -1))]
        draw.ellipse(inside, outline=rgb(INK) + (fade // 2,), width=4)
        draw.ellipse(circle, outline=rgb(colour) + (fade,), width=7)
    outline = [*corners, corners[0], corners[1]]
    draw.line(outline, INK, 13, joint="curve")
    draw.line(outline, "#ffffff", 8, joint="curve")
    draw.polygon(corners, colour)
    return smaller(image, scale)
