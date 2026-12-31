"""Updates: tells the user when a newer Jarvis is on GitHub, and installs it when they say so.

A minute after Jarvis starts, and then every four hours, the plugin asks GitHub for the
releases of the Jarvis repository and compares them with the version running (the one in
pyproject.toml, read from the installed package). The menu shows a newer version at once; it is
said out loud at most once a day. The request carries no data about the user: only the address,
a fixed User-Agent and, for a private repository, the GitHub token the user saved.

Nothing is installed by itself. "Update Jarvis" (asks for a yes) or the window's "Update now"
goes through the stages in `stage`: it downloads the installer and checks it (release.py), unpacks
the new version beside this one and tries it (install.py), all while Jarvis goes on working. Then
it saves a copy of the user's data, waits until nothing would be interrupted, and closes: the new
version only has to be put in place. "Reinstall Jarvis" / "Install again" does the same with the
newest release even when it isn't newer, "Go back" with the version before this one.

With the setting get_ready (off by default) a newer version is downloaded, unpacked and tried as
soon as it is found, so that "Update now" takes seconds. Installing it still needs the user.

Table `history` has every update, also the ones that failed. What changed in each version comes
from three places: our own notes (notes.py), the commits packed into the app (changes.py), and
for versions newer than this one the text of their GitHub release."""
import asyncio
import json
import time
from dataclasses import asdict
from importlib import metadata
from pathlib import Path

import aiohttp

from core import change_lock
from core.backup import backup_before_update
from core.build import build_id
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.updates.changes import all_changes, read_markdown
from plugins.updates.install import (
    UNPACKS_SINCE,
    WHY_IT_FAILED,
    clean_up,
    installer_result,
    log_tail,
    space_problem,
    start_installer,
    tell_windows,
    unpack,
    unpacked_version,
    why_not,
)
from plugins.updates.notes import NOTES, as_text, notes_of, version_numbers
from plugins.updates.release import Limited, Release, UpdateError, all_releases, download

WAIT_AFTER_START_SECS = 60
LOOK_EVERY_SECS = 900
CHECK_EVERY_SECS = 4 * 3600
CHECK_AFTER_START_SECS = 3600
TELL_EVERY_SECS = 24 * 3600
QUIET_SECS = 2
SPEED_OVER_SECS = 5
MB = 1024 ** 2
OLDEST_TO_GO_BACK_TO = (0, 6, 0)  # up to 0.5.1 Jarvis could not update itself, so nobody gets stuck there
NOT_REACHED = "I couldn't reach GitHub to check."
NO_RELEASE = ("I found no Jarvis release on GitHub. If the repository is private, save a GitHub "
              "token in Settings, Plugins, updates.")
HOW_TO_UPDATE = 'Say "update Jarvis", or click Update in the menu.'
SPOKEN_ITEMS = 3


def own_version() -> tuple[int, ...]:
    """The running Jarvis' version, () if it isn't installed as a package."""
    try:
        return version_numbers(metadata.version("jarvis"))
    except metadata.PackageNotFoundError:
        return ()


class UpdatesPlugin(BasePlugin):
    """Finds newer versions, installs one on request, goes back, and keeps the record."""

    async def setup(self):
        store = self.ctx.store
        store.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
        store.execute("CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, version TEXT, "
                      "came_from TEXT, at REAL, how TEXT)")
        self.folder = Path(store.execute("PRAGMA database_list").fetchone()[2]).parent / "update"
        self.releases = [Release(**one | {"version": tuple(one["version"])})
                         for one in json.loads(self.saved("releases") or "[]")]
        self.stage = "idle"
        self.message = ""
        self.target: Release | None = None  # the version being installed
        self.done = 0
        self.arrived: list[tuple[float, int]] = []  # (when, bytes here) of the last seconds
        self.hurry = False
        self.and_install = True  # False while a version is only made ready for later
        self.in_the_way = ""
        self.voice = "idle"
        self.voice_since = 0.0
        self.limited_until = 0.0
        self.working: asyncio.Task | None = None
        self.tell_later = self.settle()
        self.unsubscribe = self.ctx.bus.subscribe("engine", self.on_engine)
        self.checking = asyncio.create_task(self.keep_checking())

    async def teardown(self):
        self.unsubscribe()
        self.checking.cancel()
        if self.working:
            self.working.cancel()

    def tools(self) -> list[Tool]:
        return [Tool(
            name="install",
            description="Update Jarvis (yourself, this app) to the newest version: download it, install "
                        "it and start again. For \"update yourself\", also misspelled.",
            input_schema={"type": "object", "properties": {}},
            handler=self.install_tool, risk="confirm", check_first=lambda args: why_not(),
            confirm_prompt="Download and install the newest Jarvis? I will close and start again.")]

    async def install_tool(self, args: dict) -> ToolResult:
        return ToolResult(await self.update())

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:check for|are there(?: any)?|any) (?:new )?updates?",
                             r"is there an? (?:new )?(?:update|version)(?: of jarvis)?"],
                   handler=self.check_intent,
                   examples=["Check for updates", "Is there a new version?"]),
            Intent(patterns=[r"update (?:jarvis|yourself)(?: now)?",
                             r"install the (?:new |latest |newest )?(?:update|version)(?: now)?"],
                   handler=self.update_intent, risk="confirm", prepare=lambda match: why_not(),
                   confirm_prompt="Download and install the newest Jarvis? I will close and "
                                  "start again.",
                   examples=["Update Jarvis", "Update yourself", "Install the update"]),
            Intent(patterns=[r"(?:reinstall|re-install) (?:jarvis|yourself)",
                             r"force (?:the |an? )?update",
                             r"update (?:jarvis|yourself) anyway"],
                   handler=self.reinstall_intent, risk="confirm", prepare=lambda match: why_not(),
                   confirm_prompt="Install the newest Jarvis release over this one, even if it "
                                  "isn't newer? I will close and start again.",
                   examples=["Reinstall Jarvis", "Force the update"]),
            Intent(patterns=[r"go back to the (?:previous|last|old|earlier) version(?: of jarvis)?",
                             r"(?:undo|roll back|take back) the (?:last )?(?:jarvis )?update"],
                   handler=self.go_back_intent, risk="confirm", prepare=lambda match: why_not(),
                   confirm_prompt="Put the version of Jarvis you had before this one back? I will close "
                                  "and start again. Your data stays.",
                   examples=["Go back to the previous version"]),
            Intent(patterns=[r"what(?:'s| is) new in (?:jarvis|this version|the (?:new )?update)",
                             r"what (?:changed|did you change) in (?:jarvis|this version|"
                             r"the (?:last |new )?update)",
                             r"(?:read|show)(?: me)? (?:the (?:update|release) notes|what changed in jarvis)"],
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

    # After a start: how did the update go?

    def settle(self) -> str:
        """At start: writes down an update that happened since the last run. Returns what to
        tell the user when an update we started did not finish, else ""."""
        change_lock.give_back(change_lock.UPDATE)  # whatever the installer did, it is over now
        own = as_text(own_version())
        if not own:
            return ""
        before = self.saved("running")
        pending = json.loads(self.saved("pending") or "null")
        self.save("pending", "")
        self.save("running", own)
        if pending:
            result = installer_result(self.folder)
            if own == pending["version"] and (result == "0" or own != pending["from"]):
                self.settle_success(own, pending["from"])
                return ""
            return self.settle_failure(own, pending["version"], result)
        if not before:
            self.record(own, "", "first")
        elif before != own:
            self.record(own, before, "installed by hand")
            if version_numbers(before) < own_version():
                self.save("unseen_from", before)
        return ""

    def settle_success(self, own: str, came_from: str):
        if came_from == own:
            self.record(own, came_from, "reinstalled")
        elif version_numbers(came_from) > own_version():
            self.record(own, came_from, "went back")
            self.save("announced", came_from)  # they just left it: don't offer it out loud again
        else:
            self.record(own, came_from, "updated")
            self.save("unseen_from", came_from)
        for installer in self.folder.glob("JarvisSetup-*"):
            installer.unlink(missing_ok=True)
        tell_windows(own)

    def settle_failure(self, own: str, version: str, result: str) -> str:
        self.record(version, own, "put back" if result == "not_started" else "failed")
        why = WHY_IT_FAILED.get(result, "the installer stopped")
        if result.isdigit():
            why = ("the installer finished, but this is not that version" if result == "0"
                   else f"{why} (code {result})")
        self.stage = "failed"
        self.message = f"The update to Jarvis {version} didn't finish: {why}. You still have {own}."
        return self.message

    # Is there a newer version?

    @property
    def latest(self) -> Release | None:
        """The newest release that can be installed; without any, the newest one."""
        ready = [release for release in self.releases if release.installer_url]
        return next(iter(ready or self.releases), None)

    def newer(self) -> bool:
        return bool(self.latest and own_version() and self.latest.version > own_version())

    async def keep_checking(self):
        await asyncio.sleep(WAIT_AFTER_START_SECS)
        if not self.busy():
            await asyncio.to_thread(clean_up, as_text(self.latest.version) if self.newer() else "")
        if self.tell_later:
            await self.ctx.bus.publish("announce", self.tell_later)
        wait = CHECK_AFTER_START_SECS
        while True:
            try:
                now = time.time()
                if now - float(self.saved("checked") or 0) >= wait and now >= self.limited_until and not self.busy():
                    await self.check()
                    wait = CHECK_EVERY_SECS
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - keep update watcher alive
                self.ctx.log.warning(f"Update check loop failed: {type(error).__name__}")
            await asyncio.sleep(LOOK_EVERY_SECS)

    async def look(self) -> str:
        """One request to GitHub for the releases, remembered for the window, also after a
        restart. Returns "" or why it didn't work."""
        try:
            self.releases = await all_releases(self.ctx.settings.get("github_token") or "")
        except Limited as limited:
            self.limited_until = limited.until
            return str(limited)
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            self.ctx.log.info(f"Update check: GitHub not reached: {error!r}")
            return NOT_REACHED
        self.save("checked", str(time.time()))
        self.save("releases", json.dumps([asdict(release) for release in self.releases]))
        await self.tell_window()
        return ""

    async def tell_window(self, **more):
        """The window draws the update button in the menu again (bus topic "update_state")."""
        await self.ctx.bus.publish("update_state", more)

    async def check(self):
        """One request to GitHub. Says a newer version once, and at most one a day. Makes it
        ready when the user wants that."""
        if not own_version() or await self.look() or not self.newer():
            return
        await self.say_it_is_out(as_text(self.latest.version))
        if (self.ctx.settings.get("get_ready") and not why_not() and self.latest.installer_url
                and self.latest.version >= UNPACKS_SINCE and not self.ready()):
            await self.begin(self.latest, install=False)

    async def say_it_is_out(self, version: str):
        if version == self.saved("announced") or time.time() - float(self.saved("told") or 0) < TELL_EVERY_SECS:
            return
        self.save("announced", version)
        self.save("told", str(time.time()))
        await self.ctx.bus.publish(
            "announce", f"Jarvis {version} is out. You have {as_text(own_version())}. {HOW_TO_UPDATE}")

    async def check_intent(self, match: IntentMatch) -> str:
        if problem := await self.look():
            return problem
        own = as_text(own_version())
        if self.newer():
            return f"Yes, Jarvis {as_text(self.latest.version)} is out. You have {own}. {HOW_TO_UPDATE}"
        return f"No, you have the newest version, {own}."

    async def check_now(self) -> str:
        """The window's "Check now": "" when GitHub answered, else why not. Clears an old failure."""
        if self.stage == "failed":
            self.stage, self.message = "idle", ""
        return await self.look()

    async def whats_new_intent(self, match: IntentMatch) -> str:
        """The notes of the running version, and everything on the screen. What a newer version
        says about itself comes from the internet, so it is only shown."""
        own = as_text(own_version())
        await self.tell_window(open=True)
        note = notes_of(own)
        if not note:
            return f"I have no notes for version {own}."
        items = [item.replace(" > ", ", ").replace('"', "") for item in note["items"]]
        rest = " The rest is on the screen." if len(items) > SPOKEN_ITEMS else ""
        newer = f" Jarvis {as_text(self.latest.version)} is out too; what it brings is on the screen." if self.newer() else ""
        return f"New in Jarvis {own}: " + " ".join(items[:SPOKEN_ITEMS]) + rest + newer

    # Installing

    async def update_intent(self, match: IntentMatch) -> str:
        return await self.update(force=False)

    async def reinstall_intent(self, match: IntentMatch) -> str:
        return await self.update(force=True)

    async def go_back_intent(self, match: IntentMatch) -> str:
        return await self.go_back()

    def busy(self) -> bool:
        return self.working is not None and not self.working.done()

    def updating(self) -> bool:
        """At work because the user asked, not just making a version ready for later."""
        return self.busy() and self.and_install

    def ready(self) -> bool:
        """The newest version is unpacked and tried: installing it takes seconds."""
        return self.newer() and unpacked_version() == as_text(self.latest.version)

    async def update(self, force: bool = False) -> str:
        """Starts downloading and installing the newest release. With force it is installed
        even when it isn't newer than the running Jarvis. Returns what to tell the user."""
        if reason := why_not():
            return reason
        if self.updating():
            return "I'm already updating."
        problem = "" if self.ready() else await self.look()
        if problem and not (self.newer() and self.latest.installer_url):  # what we know from before is enough
            return problem
        if self.latest is None:
            return NO_RELEASE
        if not self.newer() and not force:
            return (f"You have the newest version, {as_text(own_version())}. "
                    'To install it again anyway, say "reinstall Jarvis".')
        return await self.begin(self.latest)

    def previous(self) -> Release | None:
        """The version this one replaced, when GitHub still has its installer."""
        row = self.ctx.store.execute(
            "SELECT came_from FROM history WHERE version = ? AND how IN ('updated', 'installed by hand') "
            "ORDER BY id DESC LIMIT 1", (as_text(own_version()),)).fetchone()
        before = version_numbers(row[0]) if row else ()
        if not OLDEST_TO_GO_BACK_TO <= before < own_version():
            return None
        return next((one for one in self.releases if one.version == before and one.installer_url), None)

    async def go_back(self) -> str:
        """Installs the version this one replaced. Returns what to tell the user."""
        if reason := why_not():
            return reason
        if self.updating():
            return "I'm already updating."
        if not self.releases:
            await self.look()
        release = self.previous()
        return await self.begin(release) if release else "I have no earlier version to go back to."

    async def begin(self, release: Release, install: bool = True) -> str:
        """install=False: only make it ready. A version that is being made ready when the user
        asks for it is installed as soon as it is."""
        if self.updating():  # another request began while this one asked GitHub
            return "I'm already updating."
        version = as_text(release.version)
        if self.busy() and (self.target != release or self.stage == "idle"):
            self.working.cancel()
            await asyncio.wait([self.working])
        if not self.busy():
            self.target, self.stage, self.message = release, "downloading", ""
            self.done, self.arrived, self.hurry, self.in_the_way = 0, [], False, ""
            self.working = asyncio.create_task(self.download_and_install(release, as_text(own_version())))
        self.and_install = install
        await self.tell_window()
        if unpacked_version() == version:
            return f"Jarvis {version} is ready. I will close and start again."
        return f"Downloading Jarvis {version}. I will close and start again when it's ready."

    def downloaded(self, done: int):
        now = time.monotonic()
        if done < self.done:  # server restarted the transfer instead of resuming
            self.arrived = []
        self.stage, self.done = "downloading", done
        # Keep byte counts exact, but sample the speed only five times a second.
        if self.arrived and now - self.arrived[-1][0] < 0.2:
            return
        self.arrived = [one for one in self.arrived if now - one[0] < SPEED_OVER_SECS] + [(now, done)]

    def check_begins(self):
        self.stage = "checking"

    def trying_begins(self):
        self.stage = "trying"

    async def make_ready(self, release: Release) -> Path:
        """Everything that can happen while Jarvis goes on working. Returns the installer; its
        files are unpacked by then, except for a version that is too old for that."""
        version = as_text(release.version)
        if unpacked_version() == version:
            return self.folder / release.name
        if problem := space_problem(release.size, self.folder):
            raise UpdateError(problem)
        token = self.ctx.settings.get("github_token") or ""
        installer = await download(release, self.folder, token, self.downloaded, self.check_begins)
        if release.version >= UNPACKS_SINCE:
            self.stage = "unpacking"
            await unpack(installer, version, self.trying_begins)
        return installer

    async def download_and_install(self, release: Release, own: str):
        version = as_text(release.version)
        try:
            installer = await self.make_ready(release)
            if not self.and_install:
                self.stage = "idle"
                await self.tell_window()
                return
            self.stage = "saving"
            await self.save_data()
            self.stage = "waiting"
            await self.wait_until_free()
            if not change_lock.take(change_lock.UPDATE, time.time()):
                raise UpdateError("Growth is switching a change on right now. Try the update again in a moment.")
            self.stage = "installing"
            self.save("pending", json.dumps({"version": version, "from": own}))
            await asyncio.to_thread(start_installer, installer, release.version >= own_version(),
                                    unpacked_version() == version)
        except (UpdateError, OSError) as error:
            change_lock.give_back(change_lock.UPDATE)
            self.save("pending", "")
            if not self.and_install:  # nobody asked for it: the next look tries again
                self.ctx.log.info(f"Jarvis {version} couldn't be made ready: {error!r}")
                self.stage = "idle"
                await self.tell_window()
                return
            self.stage = "failed"
            self.message = str(error) if isinstance(error, UpdateError) else (
                "I couldn't start the installer, so I didn't close. Try again in a moment.")
            self.ctx.log.info(f"Update to {version} failed: {error!r}")
            await self.tell_window()
            await self.ctx.bus.publish("announce", self.message)
            return
        await self.ctx.bus.publish("announce", f"Installing Jarvis {version}. I'll be right back.")
        await self.ctx.bus.publish("quit")

    async def save_data(self):
        """A copy of what Jarvis knows, before a new version touches it. The daily backup is
        there too, so an update goes on when this one fails."""
        try:
            await asyncio.to_thread(backup_before_update, self.folder.parent.parent)
        except Exception as error:  # noqa: BLE001  (sqlite3, zipfile and disk errors)
            self.ctx.log.warning(f"No copy of the data before the update: {error!r}")

    async def on_engine(self, event: dict):
        if event.get("type") == "status":
            self.voice, self.voice_since = event["value"], time.monotonic()

    async def wait_until_free(self):
        """Doesn't close Jarvis in the middle of a call, a protocol or a sentence. "Install now"
        in the window skips the wait."""
        while not self.hurry:
            self.in_the_way = await self.what_is_in_the_way()
            if not self.in_the_way:
                return
            await asyncio.sleep(1)

    async def what_is_in_the_way(self) -> str:
        """Other plugins name what closing would interrupt on bus topic "may_close"."""
        question = {"busy": []}
        await self.ctx.bus.publish("may_close", question)
        if question["busy"]:
            return question["busy"][0]
        if change_lock.holder(time.time()) == change_lock.GROWTH:
            return "a change Growth is switching on"
        talking = self.voice in ("listening", "thinking", "speaking")
        just_talked = self.voice_since and time.monotonic() - self.voice_since < QUIET_SECS
        return "our conversation" if talking or just_talked else ""

    async def install_now(self) -> str:
        self.hurry = True
        return ""

    async def cancel(self) -> str:
        """The window's "Stop". Once the installer starts it can't be stopped any more."""
        if not self.busy() or self.stage == "installing":
            return "There is nothing to stop any more."
        self.working.cancel()
        await asyncio.wait([self.working])
        self.stage = "idle"
        await self.tell_window()
        return "Stopped. What was downloaded is kept for the next time."

    # What the window shows

    def unseen(self) -> list[str]:
        """The versions that came with the last update, until the user has seen what they brought."""
        came_from = version_numbers(self.saved("unseen_from"))
        if not came_from:
            return []
        return [one["version"] for one in self.versions()
                if came_from < version_numbers(one["version"]) <= own_version()]

    def notes_seen(self):
        self.save("unseen_from", "")

    def versions(self) -> list[dict]:
        """Every version we know of, newest first: what's new, every change, and whether it is
        newer than this Jarvis, this one, or older."""
        known = {version_numbers(note["version"]): dict(note, changes=[]) for note in NOTES}
        for release in self.releases:
            items, changes = read_markdown(release.notes)
            entry = known.setdefault(release.version, {
                "version": as_text(release.version), "date": release.published, "items": items})
            entry["changes"] = changes
        installed = dict(self.ctx.store.execute(
            "SELECT version, MAX(at) FROM history WHERE how NOT IN ('failed', 'put back') GROUP BY version"))
        own, packed = own_version(), all_changes()
        for numbers, entry in known.items():
            entry["changes"] = packed.get(entry["version"]) or entry["changes"]
            entry["state"] = "newer" if numbers > own else "current" if numbers == own else "older"
            entry["installed"] = installed.get(entry["version"], 0)
        return [known[numbers] for numbers in sorted(known, reverse=True)]

    def progress(self) -> dict:
        release = self.target if self.busy() else self.latest
        size = release.size if release else 0
        samples = self.arrived
        speed = 0
        if len(samples) > 1 and time.monotonic() - samples[-1][0] < SPEED_OVER_SECS:
            (first, before), (last, now) = samples[0], samples[-1]
            speed = (now - before) / (last - first)
        return {"done_mb": round(self.done / MB), "size_mb": round(size / MB),
                "percent": min(100, self.done * 100 // size) if size else 0,
                "speed_mb": round(speed / MB, 1), "left_secs": round(max(0, size - self.done) / speed) if speed else 0}

    def state(self, everything: bool = False) -> dict:
        """What the window shows about updates. everything: also all versions with their changes."""
        own, latest, back = own_version(), self.latest, self.previous()
        state = {
            "version": as_text(own), "build": build_id(), "why_not": why_not(),
            "checked": float(self.saved("checked") or 0),
            "latest": as_text(latest.version) if latest else "", "newer": self.newer(),
            "has_installer": bool(latest and latest.installer_url),
            "stage": self.stage, "busy": self.updating(), "getting_ready": self.busy() and not self.and_install,
            "ready": self.ready(), "quick": bool(self.target and self.target.version >= UNPACKS_SINCE), "message": self.message, **self.progress(),
            "target": as_text(self.target.version) if self.target else "",
            "in_the_way": self.in_the_way if self.stage == "waiting" else "",
            "log": log_tail(self.folder) if self.stage == "failed" else "",
            "back": as_text(back.version) if back else "", "unseen": self.unseen(),
        }
        if everything:
            rows = self.ctx.store.execute(
                "SELECT version, came_from, at, how FROM history ORDER BY id DESC LIMIT 30").fetchall()
            state["versions"] = self.versions()
            state["history"] = [{"version": version, "from": came_from, "at": at, "how": how}
                                for version, came_from, at, how in rows]
        return state
