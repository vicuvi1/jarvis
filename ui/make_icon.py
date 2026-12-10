"""Draws ui/jarvis.ico (a glowing ring with a "J"). Run once: python -m ui.make_icon"""
from PIL import Image, ImageDraw, ImageFont

from core.settings import PROJECT_DIR

SIZE = 256
BACKGROUND = (15, 18, 22, 255)
RING = (76, 194, 255, 255)


def draw_icon() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, SIZE - 8, SIZE - 8), fill=BACKGROUND)
    draw.ellipse((28, 28, SIZE - 28, SIZE - 28), outline=RING, width=14)
    try:
        font = ImageFont.truetype("segoeuib.ttf", 130)
    except OSError:
        font = ImageFont.load_default(130)
    draw.text((SIZE / 2, SIZE / 2 + 4), "J", fill=(230, 233, 238, 255), font=font, anchor="mm")
    return image


if __name__ == "__main__":
    path = PROJECT_DIR / "ui" / "jarvis.ico"
    draw_icon().save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])
    print(f"Saved {path}")
