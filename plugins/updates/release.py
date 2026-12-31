"""The Jarvis releases on GitHub: what each one is, and downloading an installer.

Everything that comes from the internet is checked here. Versions are read as numbers only.
An installer must be the file "JarvisSetup-<that version>.exe" attached to a release of the
Jarvis repository, and after the download its size and SHA-256 must be the ones GitHub lists
for it; a file that differs is deleted. A release's own text is only ever shown in the window,
never spoken and never given to Claude.

A download that breaks off goes on where it stopped: by itself a few times, and otherwise at
the next try, because the part that is already here (".part") is kept."""
import asyncio
import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from plugins.updates.notes import as_text, version_numbers

REPOSITORY = "vicuvi1/jarvis"
API = f"https://api.github.com/repos/{REPOSITORY}"
RELEASES_URL = f"{API}/releases?per_page=40"
ASSET_URL_START = f"{API}/releases/assets/"
DOWNLOAD_PAGE = f"https://github.com/{REPOSITORY}/releases/download"
HEADERS = {"User-Agent": "Jarvis-update-check", "Accept": "application/vnd.github+json"}
TIMEOUT = aiohttp.ClientTimeout(total=8)
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=30)
RETRY_WAITS = (2, 5, 15, 30)
BIGGEST_INSTALLER = 2 * 1024 ** 3
LONGEST_NOTES = 20_000
CHUNK = 256 * 1024


class UpdateError(Exception):
    """Why an update could not go on, in words for the user."""


class Limited(aiohttp.ClientError):
    """GitHub answers only so many requests an hour from one network without a login."""

    def __init__(self, until: float):
        super().__init__("GitHub's hourly limit is used up")
        self.until = until

    def __str__(self) -> str:
        when = time.strftime("%H:%M", time.localtime(self.until))
        return f"GitHub got too many requests from this network, not only from Jarvis. It answers again at {when}."


@dataclass
class Release:
    version: tuple[int, ...]
    tag: str = ""
    notes: str = ""
    published: str = ""
    installer_url: str = ""
    size: int = 0
    sha256: str = ""

    @property
    def name(self) -> str:
        return f"JarvisSetup-{as_text(self.version)}.exe"


def with_token(headers: dict, token: str) -> dict:
    """A private repository answers only with the user's own GitHub token."""
    return headers | {"Authorization": f"Bearer {token}"} if token else headers


# Superseded releases without the corrected build/test gate, or missing merged fixes.
WITHHELD = {(0, 12, 3), (0, 13, 0), (0, 13, 1)}
WITHDRAWN_MARKERS = ("<!-- withdrawn -->", "[withdrawn]")


def is_withdrawn(data: dict) -> bool:
    """True when GitHub release metadata marks a release as withdrawn without needing a code change."""
    hay = f"{data.get('name') or ''}\n{data.get('body') or ''}".lower()
    return any(marker in hay for marker in WITHDRAWN_MARKERS)


def read_release(data: dict) -> Release | None:
    """GitHub's answer as a Release, None when its tag is not a version or it isn't for everyone
    yet. The installer fields stay empty unless the release has exactly the file we expect, with
    a size and a SHA-256."""
    tag = str(data.get("tag_name", "")).strip()
    version = version_numbers(tag)
    if not version or version in WITHHELD or data.get("draft") or data.get("prerelease") or is_withdrawn(data):
        return None
    release = Release(version, tag, notes=str(data.get("body") or "").strip()[:LONGEST_NOTES],
                      published=str(data.get("published_at") or "")[:10])
    for asset in data.get("assets") or []:
        digest = str(asset.get("digest") or "")
        size = asset.get("size")
        if (asset.get("name") == release.name
                and str(asset.get("url", "")).startswith(ASSET_URL_START)
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                and type(size) is int and 0 < size <= BIGGEST_INSTALLER):
            release.installer_url, release.size, release.sha256 = asset["url"], size, digest[7:]
    return release


def limit_reached(response) -> Limited | None:
    if response.status not in (403, 429) or response.headers.get("x-ratelimit-remaining") != "0":
        return None
    reset = str(response.headers.get("x-ratelimit-reset", ""))
    return Limited(float(reset) if reset.isdigit() else time.time() + 3600)


async def all_releases(token: str = "") -> list[Release]:
    """One request to GitHub: the releases, newest version first. [] if there are none (or the
    repository is private and no token is saved: GitHub then answers "not found")."""
    async with (
        aiohttp.ClientSession(timeout=TIMEOUT, headers=with_token(HEADERS, token)) as session,
        session.get(RELEASES_URL) as response,
    ):
        if response.status == 404:
            return []
        if limited := limit_reached(response):
            raise limited
        if response.status != 200:
            raise aiohttp.ClientError(f"GitHub answered {response.status}")
        found = [release for one in await response.json() if (release := read_release(one))]
    return sorted(found, key=lambda release: release.version, reverse=True)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


async def fetch(release: Release, part: Path, token: str, on_progress: Callable[[int], None]):
    """One try at downloading: adds what is still missing to `part`. Raises ClientError or
    TimeoutError when the connection breaks, which leaves `part` as far as it got."""
    done = part.stat().st_size if part.is_file() else 0
    if done > release.size:
        part.unlink()
        done = 0
    if done == release.size:
        on_progress(done)
        return
    headers = with_token(HEADERS | {"Accept": "application/octet-stream"}, token)
    if done:
        headers["Range"] = f"bytes={done}-"
    # Without a token the public address: it isn't counted in GitHub's hourly limit.
    url = release.installer_url if token else f"{DOWNLOAD_PAGE}/{release.tag}/{release.name}"
    async with (
        aiohttp.ClientSession(timeout=DOWNLOAD_TIMEOUT, headers=headers) as session,
        session.get(url) as response,
    ):
        goes_on = response.status == 206 and response.headers.get("Content-Range", "").startswith(f"bytes {done}-")
        if response.status in (206, 416) and not goes_on:  # not the piece we asked for: start again
            part.unlink(missing_ok=True)
            raise aiohttp.ClientError(f"GitHub answered {response.status}")
        if response.status >= 500:
            raise aiohttp.ClientError(f"GitHub answered {response.status}")
        if response.status not in (200, 206):
            raise UpdateError(str(limit_reached(response) or f"The download failed: GitHub answered {response.status}."))
        done = done if goes_on else 0
        with part.open("ab" if goes_on else "wb") as file:
            async for chunk in response.content.iter_chunked(CHUNK):
                done += len(chunk)
                if done > release.size:
                    break
                file.write(chunk)
                on_progress(done)
    if done > release.size:
        part.unlink(missing_ok=True)
        raise UpdateError("The download is bigger than GitHub said. I deleted it.")
    if done < release.size:
        raise aiohttp.ClientError("the download stopped early")


async def download(release: Release, folder: Path, token: str = "",
                   on_progress: Callable[[int], None] = lambda done: None,
                   on_checking: Callable[[], None] = lambda: None) -> Path:
    """Downloads the release's installer into `folder` and returns it, checked. on_progress gets
    the bytes that are here. An installer from an earlier try is used again when it passes the
    check, and a part of one is completed."""
    if release.version in WITHHELD:
        raise UpdateError("This build has been withdrawn from automatic installation. Choose a newer version.")
    if not release.installer_url:
        raise UpdateError(f"Jarvis {as_text(release.version)} has no installer on GitHub yet.")
    folder.mkdir(parents=True, exist_ok=True)
    installer, part = folder / release.name, folder / (release.name + ".part")
    for old in folder.glob("JarvisSetup-*"):
        if old not in (installer, part):
            old.unlink(missing_ok=True)
    if installer.is_file():
        on_checking()
        if await asyncio.to_thread(sha256_of, installer) == release.sha256:
            return installer
    try:
        # A previous run may have left a damaged prefix. Only that case gets
        # one clean retry. A failed digest on a fresh download always stops.
        resumed = part.is_file() and 0 < part.stat().st_size <= release.size
        for wait in (*RETRY_WAITS, None):
            try:
                await fetch(release, part, token, on_progress)
            except (aiohttp.ClientError, TimeoutError) as error:
                if wait is None:
                    raise UpdateError("The download broke off. I kept what is here: try again and it "
                                      "goes on from there.") from error
                await asyncio.sleep(wait)
                continue
            on_checking()
            if await asyncio.to_thread(sha256_of, part) == release.sha256:
                break
            part.unlink(missing_ok=True)
            if not resumed or wait is None:
                raise UpdateError("The downloaded installer isn't the one GitHub lists. I deleted it.")
            resumed = False
            on_progress(0)
        part.replace(installer)
    except OSError as error:
        raise UpdateError("I couldn't save the download. Is the disk full?") from error
    return installer
