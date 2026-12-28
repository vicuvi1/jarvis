"""What a paired phone sees and does on this PC beyond talking: music, speakers, lights, modes,
protocols, locking, sleeping, the screen and the clipboard.

The companion plugin (plugins/companion) has already checked who asks: a paired phone, its PIN for what
needs one, and no private chat. A tap there is the yes that voice asks for, like a click in the window.
It arrives on bus topic "phone_control" as {"action", "args"}; answer() fills in "ok", "said" and "data".
Every action is a method named in ACTIONS, so the phone can't reach anything else.
"""
import asyncio
import io

from loguru import logger

from core import modes
from core.clipboard import set_clipboard_text
from core.db import log_tool_call

ACTIONS = {"home", "look", "player", "volume", "mute", "play", "mode", "lock", "sleep", "light", "switch",
           "protocol", "screen", "clipboard", "open", "growth_pause"}
ONLY_LOOKS = {"home", "look"}
PLAYER_ACTIONS = ("play", "pause", "next", "previous")
SLEEP_IN_SECS = 10
SCREEN_WIDTH = 1600
LONGEST_CLIPBOARD = 20_000


class CantDo(Exception):
    """Why it didn't happen, in words for the phone."""


class PhoneControl:
    def __init__(self, app):
        self.app = app

    async def answer(self, event: dict):
        """One request from the phone. Never raises: the phone gets a sentence."""
        action = event["action"]
        if action not in ACTIONS:
            return
        try:
            result = await getattr(self, action)(**event["args"])
            event["ok"] = True
            event["data" if not isinstance(result, str) else "said"] = result
        except CantDo as problem:
            event["said"] = str(problem)
        except (TypeError, ValueError, KeyError):
            event["said"] = "The phone asked for something Jarvis doesn't understand."
        except Exception as error:  # noqa: BLE001 - whatever Windows or a plugin raises
            logger.warning(f"Phone control {action} failed: {type(error).__name__}")
            event["said"] = "That didn't work. Look at the PC."
        if action not in ONLY_LOOKS:
            # Without what was sent: it may be private text for the clipboard
            log_tool_call(self.app.manager.db, "companion", action, {}, "ok" if event["ok"] else "error")

    def plugin(self, name: str):
        plugin = self.app.plugin(name)
        if not plugin:
            raise CantDo(f"The {name} plugin is off.")
        return plugin

    # Looking

    async def home(self) -> dict:
        """The day: weather, today's events and what is running. Slow services are remembered by the app."""
        weather, google = await asyncio.gather(asyncio.to_thread(self.app.weather),
                                               asyncio.to_thread(self.app.google))
        return {"weather": weather, "events": (google or {}).get("events", []),
                "calendar": google is not None and not google.get("error"), "timers": self.app.timers()}

    async def look(self) -> dict:
        """Everything the Control page shows."""
        system, protocols = self.app.plugin("system"), self.app.plugin("protocols")
        level, muted = await system.speakers_now() if system else (None, False)
        return {"playing": await self.playing(), "volume": level, "muted": muted,
                "mode": self.app.settings.get("mode") or modes.NORMAL, "modes": [*modes.FIRST, modes.NORMAL],
                "protocols": [one["name"] for one in protocols.overview()] if protocols else [],
                "house": await self.house(), "can_sleep": bool(self.app.plugin("morning"))}

    async def playing(self) -> dict | None:
        media = self.app.plugin("media")
        try:
            return await media.playing() if media else None
        except Exception:  # noqa: BLE001 - Windows' media service is stuck: the rest still shows
            return None

    async def house(self) -> dict:
        """The lights and other things in Home Assistant: {ready, problem, things}."""
        lights = self.app.plugin("lights")
        if not lights or lights.not_ready():
            return {"ready": False, "problem": "", "things": []}
        things, problem = await lights.overview()
        return {"ready": True, "problem": problem, "things": things}

    # Doing

    async def player(self, do: str) -> str:
        if do not in PLAYER_ACTIONS:
            raise CantDo("There is no such button.")
        return await self.plugin("media").control(do)

    async def volume(self, level: int) -> str:
        now = await self.plugin("system").volume(max(0, min(100, int(level))))
        return f"Volume {now} percent."

    async def mute(self, on: bool) -> str:
        _, _, problem = await self.plugin("system").change_speakers(None, bool(on))
        if problem:
            raise CantDo(problem)
        return "Muted." if on else "The sound is on."

    async def play(self, song: str) -> str:
        return await self.tool("media__play_song", {"query": str(song)[:200]})

    async def mode(self, name: str) -> str:
        if name not in (*modes.FIRST, modes.NORMAL):
            raise CantDo("There is no such mode.")
        await self.app.on_mode({"name": name})
        return "Back to normal." if name == modes.NORMAL else f"{name.capitalize()} mode is on."

    async def lock(self) -> str:
        return await self.plugin("system").lock(None)

    async def sleep(self) -> str:
        self.plugin("morning").sleep_pc_in(SLEEP_IN_SECS)
        return f"The PC goes to sleep in {SLEEP_IN_SECS} seconds. Your phone can't reach it until it wakes up."

    async def light(self, id: str, on: bool, brightness: int | None = None) -> str:
        return self.said(await self.plugin("lights").set_light(str(id), bool(on), brightness))

    async def switch(self, id: str, on: bool) -> str:
        return self.said(await self.plugin("lights").switch_tool({"id": str(id), "on": bool(on)}))

    async def protocol(self, name: str) -> str:
        said = await self.plugin("protocols").run_and_tell(str(name), "phone")
        if said is None:
            raise CantDo("That protocol is gone.")
        return said

    async def screen(self) -> bytes:
        """What is on the screens now, as a JPEG. Password managers are black."""
        return await asyncio.to_thread(self.take_screen)

    @staticmethod
    def take_screen() -> bytes:
        from plugins.screen.private_windows import grab

        picture = grab(all_screens=True).convert("RGB")
        picture.thumbnail((SCREEN_WIDTH, SCREEN_WIDTH))
        file = io.BytesIO()
        picture.save(file, "JPEG", quality=75)
        return file.getvalue()

    async def clipboard(self, text: str) -> str:
        if not str(text).strip() or len(text) > LONGEST_CLIPBOARD:
            raise CantDo("There is no text to copy, or it is too long.")
        if not await asyncio.to_thread(set_clipboard_text, str(text)):
            raise CantDo("Another app is using the clipboard. Try again.")
        return "Copied. Press Ctrl+V at the PC."

    async def open(self, url: str) -> str:
        return await self.tool("system__open_website", {"url": str(url)})

    async def growth_pause(self) -> str:
        """Growth starts nothing new until tomorrow, like the same button in its room. It can't be undone from the phone."""
        watcher = self.plugin("growth").watcher
        if not watcher.enabled():
            raise CantDo("Growth is off.")
        if (await asyncio.to_thread(watcher.page, "pause_until_tomorrow")).get("private"):
            raise CantDo("Private chat is on at the PC.")
        return "Growth is paused until tomorrow."

    async def tool(self, name: str, args: dict) -> str:
        """Another plugin's "safe" tool."""
        return self.said(await self.app.manager.run_safe_tool(name, args))

    @staticmethod
    def said(result) -> str:
        if result.is_error:
            raise CantDo(result.content)
        return result.content
