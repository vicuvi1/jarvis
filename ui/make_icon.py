"""Draws ui/jarvis.ico: the eclipse, a black moon with six colours of light behind it and a
white spark. Run once: python -m ui.make_icon"""
import math

from PIL import Image, ImageDraw, ImageFilter

from core.paths import PROJECT_DIR

SIZE = 256
BIG = SIZE * 4
MOON = (11, 12, 17, 255)
COLOURS = ["#5cc8ff", "#ff86b4", "#b99bff", "#f2d06b", "#ff8d5c", "#6fe0a8"]
SPARK_ANGLE = -45


def light(radius: int) -> Image.Image:
    """A disc of the six colours, starting on the right and going clockwise like the cards."""
    image = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    box = (BIG / 2 - radius, BIG / 2 - radius, BIG / 2 + radius, BIG / 2 + radius)
    for degree in range(360):
        first = Image.new("RGB", (1, 1), COLOURS[degree // 60]).getpixel((0, 0))
        second = Image.new("RGB", (1, 1), COLOURS[(degree // 60 + 1) % 6]).getpixel((0, 0))
        mix = degree % 60 / 60
        colour = tuple(round(a + (b - a) * mix) for a, b in zip(first, second))
        draw.pieslice(box, degree - 1, degree + 1, fill=colour + (255,))
    return image


def draw_icon() -> Image.Image:
    image = light(int(BIG * 0.43)).filter(ImageFilter.GaussianBlur(BIG * 0.025))
    image.alpha_composite(light(int(BIG * 0.41)))
    draw = ImageDraw.Draw(image)
    moon = BIG * 0.375
    draw.ellipse((BIG / 2 - moon, BIG / 2 - moon, BIG / 2 + moon, BIG / 2 + moon), fill=MOON)
    x = BIG / 2 + BIG * 0.39 * math.cos(math.radians(SPARK_ANGLE))
    y = BIG / 2 + BIG * 0.39 * math.sin(math.radians(SPARK_ANGLE))
    spark = Image.new("RGBA", (BIG, BIG), (0, 0, 0, 0))
    ImageDraw.Draw(spark).ellipse((x - BIG * 0.07, y - BIG * 0.07, x + BIG * 0.07, y + BIG * 0.07),
                                  fill=(255, 255, 255, 255))
    image.alpha_composite(spark.filter(ImageFilter.GaussianBlur(BIG * 0.02)))
    return image.resize((SIZE, SIZE), Image.LANCZOS)


if __name__ == "__main__":
    path = PROJECT_DIR / "ui" / "jarvis.ico"
    draw_icon().save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])
    print(f"Saved {path}")
