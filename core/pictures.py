"""Pictures for Claude to look at, as small JPEGs."""
import io

from PIL import Image

MAX_SIDE = 1568
JPEG_QUALITY = 80


def to_jpeg(picture: Image.Image) -> bytes:
    """Shrink to the largest size Claude reads at full detail and encode as JPEG."""
    picture = picture.convert("RGB")
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()
