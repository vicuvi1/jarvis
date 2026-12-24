"""The newest Jarvis release on GitHub: what it is, and downloading its installer.

Everything that comes from the internet is checked here. The version is read as numbers only.
The installer must be the file "JarvisSetup-<that version>.exe" attached to a release of the
Jarvis repository, and after the download its size and SHA-256 must be the ones GitHub lists
for it; a file that differs is deleted. The release's own text is only ever shown in the
window, never spoken and never given to Claude."""
import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from plugins.updates.notes import as_text, version_numbers

REPOSITORY = "vicuvi1/jarvis"
API = f"https://api.github.com/repos/{REPOSITORY}"
LATEST_RELEASE_URL = f"{API}/releases/latest"
ASSET_URL_START = f"{API}/releases/assets/"
HEADERS = {"User-Agent": "Jarvis-update-check", "Accept": "application/vnd.github+json"}
TIMEOUT = aiohttp.ClientTimeout(total=8)
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=60)
BIGGEST_INSTALLER = 2 * 1024 ** 3
LONGEST_NOTES = 4000
CHUNK = 256 * 1024


class UpdateError(Exception):
    """Why an update could not go on, in words for the user."""


@dataclass
class Release:
    version: tuple[int, ...]
    notes: str = ""
    installer_url: str = ""
    size: int = 0
    sha256: str = ""

    @property
    def name(self) -> str:
        return f"JarvisSetup-{as_text(self.version)}.exe"


def with_token(headers: dict, token: str) -> dict:
    """A private repository answers only with the user's own GitHub token."""
    return headers | {"Authorization": f"Bearer {token}"} if token else headers


def read_release(data: dict) -> Release | None:
    """GitHub's answer as a Release, None when its tag is not a version. The installer fields
    stay empty unless the release has exactly the file we expect, with a size and a SHA-256."""
    version = version_numbers(str(data.get("tag_name", "")))
    if not version:
        return None
    release = Release(version, notes=str(data.get("body") or "").strip()[:LONGEST_NOTES])
    for asset in data.get("assets") or []:
        digest = str(asset.get("digest") or "")
        size = asset.get("size")
        if (asset.get("name") == release.name
                and str(asset.get("url", "")).startswith(ASSET_URL_START)
                and digest.startswith("sha256:") and len(digest) == 71
                and isinstance(size, int) and 0 < size <= BIGGEST_INSTALLER):
            release.installer_url, release.size, release.sha256 = asset["url"], size, digest[7:]
    return release


async def latest_release(token: str = "") -> Release | None:
    """One request to GitHub. None if there is no release (or the repository is private and
    no token is saved: GitHub then answers "not found")."""
    async with (
        aiohttp.ClientSession(timeout=TIMEOUT, headers=with_token(HEADERS, token)) as session,
        session.get(LATEST_RELEASE_URL) as response,
    ):
        if response.status == 404:
            return None
        if response.status != 200:
            raise aiohttp.ClientError(f"GitHub answered {response.status}")
        return read_release(await response.json())


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


async def download(release: Release, folder: Path, token: str = "",
                   on_progress: Callable[[int], None] = lambda percent: None) -> Path:
    """Downloads the release's installer into `folder` and returns it, checked. An installer
    already there from an earlier try is used again when it still passes the check."""
    if not release.installer_url:
        raise UpdateError(f"Jarvis {as_text(release.version)} has no installer on GitHub yet.")
    folder.mkdir(parents=True, exist_ok=True)
    installer = folder / release.name
    for old in folder.glob("JarvisSetup-*"):
        if old != installer:
            old.unlink(missing_ok=True)
    if installer.is_file() and await asyncio.to_thread(sha256_of, installer) == release.sha256:
        return installer
    part = folder / (release.name + ".part")
    digest, done = hashlib.sha256(), 0
    headers = with_token(HEADERS | {"Accept": "application/octet-stream"}, token)
    try:
        async with (
            aiohttp.ClientSession(timeout=DOWNLOAD_TIMEOUT, headers=headers) as session,
            session.get(release.installer_url) as response,
        ):
            if response.status != 200:
                raise UpdateError(f"The download failed: GitHub answered {response.status}.")
            with part.open("wb") as file:
                async for chunk in response.content.iter_chunked(CHUNK):
                    done += len(chunk)
                    if done > release.size:
                        raise UpdateError("The download is bigger than GitHub said. I deleted it.")
                    file.write(chunk)
                    digest.update(chunk)
                    on_progress(done * 100 // release.size)
        if done != release.size or digest.hexdigest() != release.sha256:
            raise UpdateError("The downloaded installer isn't the one GitHub lists. I deleted it.")
    except (aiohttp.ClientError, TimeoutError, OSError) as error:
        part.unlink(missing_ok=True)
        raise UpdateError("The download broke off. Try again in a moment.") from error
    except UpdateError:
        part.unlink(missing_ok=True)
        raise
    part.replace(installer)
    return installer
