"""Pictures for the report board: the preview picture of a web page the worker read, or the
thumbnail of a YouTube video. They are fetched here, made small and kept in the board as a
data: URL, so the window never loads anything from the web itself.

Only https pages on public addresses: a page could point its picture at this PC or the home
network, so every address (also after a redirect) is checked before anything is fetched.
"""
import asyncio
import base64
import io
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx
from PIL import Image

PAGE_BYTES = 400_000
PICTURE_BYTES = 4_000_000
PICTURE_SIDE = 720
REDIRECTS = 3
TIMEOUT_SECS = 10
YOUTUBE_ID = re.compile(
    r"^https://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/)|youtu\.be/)"
    r"([\w-]{11})(?:[?&#/].*)?$")
META_TAG = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
PREVIEW_NAMES = ("og:image", "og:image:url", "og:image:secure_url", "twitter:image")


def youtube_id(url: str) -> str | None:
    found = YOUTUBE_ID.match(url.strip())
    return found.group(1) if found else None


async def is_public(url: str) -> bool:
    """https, and every address the host name stands for is on the public internet."""
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    try:
        found = await asyncio.get_running_loop().getaddrinfo(parts.hostname, 443,
                                                             type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(info[4][0]).is_global for info in found)


async def fetch(url: str, limit: int) -> tuple[bytes, str] | None:
    """The first `limit` bytes at url and its content type, or None when it can't be had."""
    try:
        return await fetch_checked(url, limit)
    except httpx.HTTPError:
        return None


async def fetch_checked(url: str, limit: int) -> tuple[bytes, str] | None:
    async with httpx.AsyncClient(timeout=TIMEOUT_SECS, follow_redirects=False,
                                 headers={"User-Agent": "Mozilla/5.0 (Jarvis report board)"}) as client:
        for _ in range(REDIRECTS + 1):
            if not await is_public(url):
                return None
            async with client.stream("GET", url) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code != 200:
                    return None
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) >= limit:
                        break
                return body[:limit], response.headers.get("content-type", "")
    return None


def preview_address(page: str, html: str) -> str | None:
    """The page's own preview picture (og:image or twitter:image), as a full address."""
    for tag in META_TAG.findall(html):
        name = re.search(r'(?:property|name)\s*=\s*["\']([^"\']+)', tag, re.IGNORECASE)
        content = re.search(r'content\s*=\s*["\']([^"\']+)', tag, re.IGNORECASE)
        if name and content and name.group(1).lower() in PREVIEW_NAMES:
            return urljoin(page, content.group(1).replace("&amp;", "&").strip())
    return None


def small_jpeg(data: bytes) -> str | None:
    """A picture as a small JPEG data: URL, or None when it isn't a picture."""
    try:
        with Image.open(io.BytesIO(data)) as picture:
            picture = picture.convert("RGB")
            picture.thumbnail((PICTURE_SIDE, PICTURE_SIDE))
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=80)
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


async def picture_at(url: str) -> str | None:
    fetched = await fetch(url, PICTURE_BYTES)
    if not fetched or not fetched[1].startswith("image/"):
        return None
    return small_jpeg(fetched[0])


async def page_picture(page: str) -> str | None:
    """The preview picture of a web page, small, as a data: URL."""
    fetched = await fetch(page, PAGE_BYTES)
    if not fetched or "html" not in fetched[1]:
        return None
    address = preview_address(page, fetched[0].decode("utf-8", "replace"))
    return await picture_at(address) if address else None


async def video_thumbnail(video_id: str) -> str | None:
    return await picture_at(f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg")
