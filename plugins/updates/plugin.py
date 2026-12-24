"""Updates: tells the user when a newer Jarvis is on GitHub, and installs it when they say so.

A minute after Jarvis starts, and then at most once a day, the plugin asks GitHub for the
newest release of the Jarvis repository and compares its version with the one running
(the version in pyproject.toml, read from the installed package). A newer version is
announced once. The request carries no data about the user: only the address, a fixed
User-Agent and, for a private repository, the GitHub token the user saved.

Nothing is downloaded or installed by itself. "Update Jarvis" (asks for a yes) or the
window's "Update now" downloads the installer, checks it (release.py), starts it and closes
Jarvis (install.py). "Reinstall Jarvis" / "Install again" does the same with the newest
release even when it isn't newer. Every installed update is written into table `history`,
and after one the window shows what changed (notes.py), once.
"""
import asyncio
import json
import time
from importlib import metadata
from pathlib import Path

import aiohttp

from core.build import build_id
from core.plugin import BasePlugin, Intent, IntentMatch
from plugins.updates.install import installer_result, start_installer, why_not
from plugins.updates.notes import NOTES, as_text, notes_between, notes_of, version_numbers
from plugins.updates.release import Release, UpdateError, download, latest_release

WAIT_AFTER_START_SECS = 60
LOOK_EVERY_SECS = 3600
CHECK_EVERY_SECS = 24 * 3600
NOT_REACHED = "I couldn't reach GitHub to check."
NO_RELEASE = ("I found no Jarvis release on GitHub. If the repository is private, save a GitHub "
              "token in Settings, Plugins, updates.")
HOW_TO_UPDATE = 'Say "update Jarvis", or open Settings, General.'
SPOKEN_ITEMS = 3


def own_version() -> tuple[int, ...]:
    """The running Jarvis' version, () if it isn't installed as a package."""
    try:
        return version_numbers(metadata.version("jarvis"))
    except metadata.PackageNotFoundError:
        return ()


class UpdatesPlugin(BasePlugin):
    """Checks for a newer Jarvis once a day, installs it on request and keeps the record."""

    async def setup(self):
        store = self.ctx.store
        store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        store.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, version TEXT, "
                      "came_from TEXT, at REAL, how TEXT)")
        self.folder = Path(store.execute("PRAGMA database_list").fetchone()[2]).parent / "update"
        self.latest: Release | None = None
        self.stage = "idle"
        self.percent = 0
        self.message = ""
        self.working: asyncio.Task | None = None
        self.tell_later = self.settle()
        self.checking = asyncio.create_task(self.check_daily())

    async def teardown(self):
        self.checking.cancel()
        if self.working:
            self.working.cancel()

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:check for|are there(?: any)?|any) (?:new )?updates?",
                             r"is there an? (?:new )?(?:update|version)(?: of jarvis)?"],
                   handler=self.check_intent,
                   examples=["Check for updates", "Is there a new version?"]),
            Intent(patterns=[r"update (?:jarvis|yourself)(?: now)?",
                             r"install the (?:new |latest |newest )?(?:update|version)(?: now)?"],
                   handler=self.update_intent, risk="confirm",
                   confirm_prompt="Download and install the newest Jarvis? I will close and "
                                  "start again.",
                   examples=["Update Jarvis", "Install the update"]),
            Intent(patterns=[r"(?:reinstall|re-install) (?:jarvis|yourself)",
                             r"force (?:the |an? )?update",
                             r"update (?:jarvis|yourself) anyway"],
                   handler=self.reinstall_intent, risk="confirm",
                   confirm_prompt="Install the newest Jarvis release over this one, even if it "
                                  "isn't newer? I will close and start again.",
                   examples=["Reinstall Jarvis", "Force the update"]),
            Intent(patterns=[r"what(?:'s| is) new in (?:jarvis|this version|the (?:new )?update)",
                             r"what (?:changed|did you change) in (?:jarvis|this version|"
                             r"the (?:last |new )?update)",
                             r"(?:read|show)(?: me)? the (?:update|release) notes"],
                   handler=self.whats_new_intent,
                   examples=["What's new in this version?"]),
        ]

    def saved(self, key: str) -> str:
        row = self.ctx.store.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def save(self, key: str, value: str):
        self.ctx.store.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (key, value))

    def record(self, version: str, came_from: str, how: str):
        self.ctx.store.execute("INSERT INTO history (version, came_from, at, how) VALUES (?, ?, ?, ?)",
                               (version, came_from, time.time(), how))

    def settle(self) -> str:
        """At start: writes down an update that happened since the last run. Returns what to
        tell the user when an update we started did not finish, else ""."""
        own = as_text(own_version())
        if not own:
            return ""
        before = self.saved("running")
        pending = json.loads(self.saved("pending") or "null")
        self.save("pending", "")
        self.save("running", own)
        problem = ""
        if pending:
            result = installer_result(self.folder)
            if result == "0" and own == pending["version"]:
                reinstalled = pending["from"] == own
                self.record(own, pending["from"], "reinstalled" if reinstalled else "updated")
                if not reinstalled:
                    self.save("unseen_from", pending["from"])
            else:
                why = "the installer never ran"
                if result == "0":
                    why = "the installer finished, but this is not that version"
                elif result:
                    why = f"the installer stopped with code {result}"
                problem = (f"The update to Jarvis {pending['version']} didn't finish: {why}. "
                           f"You still have {own}.")
                self.stage, self.message = "failed", problem
        elif not before:
            self.record(own, "", "first")
        elif before != own:
            self.record(own, before, "installed by hand")
            if version_numbers(before) < own_version():
                self.save("unseen_from", before)
        if pending and not problem:
            for installer in self.folder.glob("JarvisSetup-*"):
                installer.unlink(missing_ok=True)
        return problem

    async def check_daily(self):
        await asyncio.sleep(WAIT_AFTER_START_SECS)
        if self.tell_later:
            await self.ctx.bus.publish("announce", self.tell_later)
        while True:
            if time.time() - float(self.saved("checked") or 0) >= CHECK_EVERY_SECS:
                await self.check()
            await asyncio.sleep(LOOK_EVERY_SECS)

    async def look(self) -> Release | None:
        """One request to GitHub for the newest release, remembered for the window."""
        self.save("checked", str(time.time()))
        self.latest = await latest_release(self.ctx.settings.get("github_token") or "")
        return self.latest

    async def check(self):
        """One request to GitHub. Announces a newer version unless it was announced before."""
        own = own_version()
        if not own:
            return
        try:
            release = await self.look()
        except (aiohttp.ClientError, TimeoutError) as error:
            self.ctx.log.info(f"Update check: GitHub not reached: {error!r}")
            return
        if release and release.version > own and as_text(release.version) != self.saved("announced"):
            self.save("announced", as_text(release.version))
            await self.ctx.bus.publish(
                "announce", f"Jarvis {as_text(release.version)} is out. You have {as_text(own)}. "
                            f"{HOW_TO_UPDATE}")

    async def check_intent(self, match: IntentMatch) -> str:
        own = own_version()
        try:
            release = await self.look()
        except (aiohttp.ClientError, TimeoutError):
            return NOT_REACHED
        if release and release.version > own:
            return (f"Yes, Jarvis {as_text(release.version)} is out. You have {as_text(own)}. "
                    f"{HOW_TO_UPDATE}")
        return f"No, you have the newest version, {as_text(own)}."

    async def check_now(self) -> str:
        """The window's "Check now": "" when GitHub answered, else why not. Clears an old failure."""
        if self.stage == "failed":
            self.stage, self.message = "idle", ""
        try:
            await self.look()
        except (aiohttp.ClientError, TimeoutError):
            return NOT_REACHED
        return ""

    async def update_intent(self, match: IntentMatch) -> str:
        return await self.update(force=False)

    async def reinstall_intent(self, match: IntentMatch) -> str:
        return await self.update(force=True)

    async def whats_new_intent(self, match: IntentMatch) -> str:
        own = as_text(own_version())
        note = notes_of(own)
        if not note:
            return f"I have no notes for version {own}."
        items = [item.replace(" > ", ", ").replace('"', "") for item in note["items"]]
        rest = " The rest is in Settings, General." if len(items) > SPOKEN_ITEMS else ""
        return f"New in Jarvis {own}: " + " ".join(items[:SPOKEN_ITEMS]) + rest

    def busy(self) -> bool:
        return self.working is not None and not self.working.done()

    async def update(self, force: bool = False) -> str:
        """Starts downloading and installing the newest release. With force it is installed
        even when it isn't newer than the running Jarvis. Returns what to tell the user."""
        reason = why_not()
        if reason:
            return reason
        if self.busy():
            return "I'm already updating."
        own = own_version()
        try:
            release = await self.look()
        except (aiohttp.ClientError, TimeoutError):
            return NOT_REACHED
        if release is None:
            return NO_RELEASE
        if release.version <= own and not force:
            return (f"You have the newest version, {as_text(own)}. "
                    'To install it again anyway, say "reinstall Jarvis".')
        self.stage, self.percent, self.message = "downloading", 0, ""
        self.working = asyncio.create_task(self.download_and_install(release, as_text(own)))
        return (f"Downloading Jarvis {as_text(release.version)}. "
                "I will close and start again when it's ready.")

    def downloaded(self, percent: int):
        self.percent = percent

    async def download_and_install(self, release: Release, own: str):
        version = as_text(release.version)
        try:
            token = self.ctx.settings.get("github_token") or ""
            installer = await download(release, self.folder, token, self.downloaded)
            self.stage = "installing"
            self.save("pending", json.dumps({"version": version, "from": own}))
            await asyncio.to_thread(start_installer, installer)
        except (UpdateError, OSError) as error:
            self.save("pending", "")
            self.stage = "failed"
            self.message = str(error) if isinstance(error, UpdateError) else (
                "I couldn't start the installer, so I didn't close. Try again in a moment.")
            self.ctx.log.info(f"Update to {version} failed: {error!r}")
            await self.ctx.bus.publish("announce", self.message)
            return
        await self.ctx.bus.publish("announce", f"Installing Jarvis {version}. I'll be right back.")
        await self.ctx.bus.publish("quit")

    def unseen_notes(self) -> list[dict]:
        """What changed in the update the user hasn't been shown yet."""
        came_from = self.saved("unseen_from")
        return notes_between(came_from, as_text(own_version())) if came_from else []

    def notes_seen(self):
        self.save("unseen_from", "")

    def state(self) -> dict:
        """Everything the window's Updates card shows."""
        own = own_version()
        latest = self.latest
        history = self.ctx.store.execute(
            "SELECT version, came_from, at, how FROM history ORDER BY id DESC LIMIT 30").fetchall()
        return {
            "version": as_text(own), "build": build_id(), "why_not": why_not(),
            "checked": float(self.saved("checked") or 0),
            "latest": as_text(latest.version) if latest else "",
            "newer": bool(latest and latest.version > own),
            "has_installer": bool(latest and latest.installer_url),
            "size_mb": round(latest.size / 1024 ** 2) if latest else 0,
            "latest_notes": latest.notes if latest else "",
            "stage": self.stage, "percent": self.percent, "message": self.message,
            "notes": NOTES, "unseen": self.unseen_notes(),
            "history": [{"version": version, "from": came_from, "at": at, "how": how}
                        for version, came_from, at, how in history],
        }
