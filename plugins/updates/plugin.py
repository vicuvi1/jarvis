"""Update check: tells the user when a newer Jarvis is on GitHub. It only tells.

A minute after Jarvis starts, and then at most once a day, the plugin asks GitHub for the
newest release of the Jarvis repository and compares its version with the one running
(the version in pyproject.toml, read from the installed package). A newer version is
announced once. Nothing is downloaded or installed. The request carries no data about the
user: only the address and a fixed User-Agent.
"""
import asyncio
import re
import time
from importlib import metadata

import aiohttp

from core.plugin import BasePlugin, Intent, IntentMatch

REPOSITORY = "vicuvi1/jarvis"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOAD_PAGE = f"github.com/{REPOSITORY}/releases"
HEADERS = {"User-Agent": "Jarvis-update-check", "Accept": "application/vnd.github+json"}
TIMEOUT = aiohttp.ClientTimeout(total=8)
WAIT_AFTER_START_SECS = 60
LOOK_EVERY_SECS = 3600
CHECK_EVERY_SECS = 24 * 3600
NOT_REACHED = "I couldn't reach GitHub to check."


def version_numbers(version: str) -> tuple[int, ...]:
    """ "v1.2.0" -> (1, 2, 0), so versions compare as numbers ("1.10" is newer than "1.9")."""
    return tuple(int(number) for number in re.findall(r"\d+", version))


def as_text(numbers: tuple[int, ...]) -> str:
    return ".".join(str(number) for number in numbers)


def own_version() -> tuple[int, ...]:
    """The running Jarvis' version, () if it isn't installed as a package."""
    try:
        return version_numbers(metadata.version("jarvis"))
    except metadata.PackageNotFoundError:
        return ()


async def latest_version() -> tuple[int, ...]:
    """The newest release on GitHub, () if there is none. Only the numbers of its tag are
    used, so no text from the internet is ever spoken."""
    async with (
        aiohttp.ClientSession(timeout=TIMEOUT, headers=HEADERS) as session,
        session.get(LATEST_RELEASE_URL) as response,
    ):
        if response.status == 404:
            return ()
        if response.status != 200:
            raise aiohttp.ClientError(f"GitHub answered {response.status}")
        release = await response.json()
        return version_numbers(str(release.get("tag_name", "")))


class UpdatesPlugin(BasePlugin):
    """Checks for a newer Jarvis once a day and announces it once."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        self.checking = asyncio.create_task(self.check_daily())

    async def teardown(self):
        self.checking.cancel()

    def intents(self) -> list[Intent]:
        return [Intent(patterns=[r"(?:check for|are there(?: any)?|any) (?:new )?updates?",
                                 r"is there an? (?:new )?(?:update|version)(?: of jarvis)?"],
                       handler=self.check_intent,
                       examples=["Check for updates", "Is there a new version?"])]

    def saved(self, key: str) -> str:
        row = self.ctx.store.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def save(self, key: str, value: str):
        self.ctx.store.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, value))

    async def check_daily(self):
        await asyncio.sleep(WAIT_AFTER_START_SECS)
        while True:
            if time.time() - float(self.saved("checked") or 0) >= CHECK_EVERY_SECS:
                await self.check()
            await asyncio.sleep(LOOK_EVERY_SECS)

    async def check(self):
        """One request to GitHub. Announces a newer version unless it was announced before."""
        own = own_version()
        if not own:
            return
        self.save("checked", str(time.time()))
        try:
            latest = await latest_version()
        except (aiohttp.ClientError, TimeoutError) as error:
            self.ctx.log.info(f"Update check: GitHub not reached: {error!r}")
            return
        if latest > own and as_text(latest) != self.saved("announced"):
            self.save("announced", as_text(latest))
            await self.ctx.bus.publish(
                "announce", f"Jarvis {as_text(latest)} is out. You have {as_text(own)}. "
                            f"You can get it at {DOWNLOAD_PAGE}.")

    async def check_intent(self, match: IntentMatch) -> str:
        own = own_version()
        try:
            latest = await latest_version()
        except (aiohttp.ClientError, TimeoutError):
            return NOT_REACHED
        if latest > own:
            return (f"Yes, Jarvis {as_text(latest)} is out. You have {as_text(own)}. "
                    f"You can get it at {DOWNLOAD_PAGE}.")
        return f"No, you have the newest version, {as_text(own)}."
