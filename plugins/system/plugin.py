"""Windows speaker volume (pycaw) and opening apps from the Start menu."""
import asyncio
import json
import os
import re
import subprocess

from pycaw.pycaw import AudioUtilities

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

LIST_APPS = ["powershell.exe", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"]
SKIP_WORDS = ("uninstall", "readme", "documentation", "website")


def speakers():
    return AudioUtilities.GetSpeakers().EndpointVolume


def get_volume() -> int:
    return round(speakers().GetMasterVolumeLevelScalar() * 100)


def set_volume(level: int) -> int:
    level = max(0, min(100, level))
    volume = speakers()
    volume.SetMute(0, None)
    volume.SetMasterVolumeLevelScalar(level / 100, None)
    return level


def set_mute(muted: bool):
    speakers().SetMute(1 if muted else 0, None)


def start_menu_apps() -> dict[str, tuple[str, str]]:
    """Every Start menu app (Store apps too): lowercase name -> (name, AppID)."""
    output = subprocess.run(
        LIST_APPS, capture_output=True, text=True, encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    ).stdout
    found = json.loads(output) if output.strip() else []
    if isinstance(found, dict):
        found = [found]
    return {app["Name"].lower(): (app["Name"], app["AppID"]) for app in found
            if not any(word in app["Name"].lower() for word in SKIP_WORDS)}


def find_app(name: str, apps: dict) -> tuple[str, str] | None:
    """Exact name first, then names containing it as a whole word, then anywhere in the
    name. The shortest name wins, so "chrome" finds "Google Chrome" before
    "Chrome Remote Desktop"."""
    wanted = name.strip().lower().removesuffix(" app")
    whole_word = re.compile(rf"\b{re.escape(wanted)}\b")
    for test in (lambda app: app == wanted, whole_word.search, lambda app: wanted in app):
        matches = sorted((app for app in apps if test(app)), key=len)
        if matches:
            return apps[matches[0]]
    return None


class SystemPlugin(BasePlugin):
    """Volume up/down/mute/set and "open <app>"."""

    async def setup(self):
        self.apps = await asyncio.to_thread(start_menu_apps)

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[r"(?:turn (?:the )?volume|volume) up|turn it up|louder"],
                handler=self.volume_up,
                risk="confirm",
                confirm_prompt="Turn the volume up?",
                examples=["Volume up"],
            ),
            Intent(
                patterns=[r"(?:turn (?:the )?volume|volume) down|turn it down|quieter"],
                handler=self.volume_down,
                risk="confirm",
                confirm_prompt="Turn the volume down?",
                examples=["Volume down"],
            ),
            Intent(
                patterns=[r"(?:set (?:the )?)?volume (?:to )?(?P<level>\d{1,3})(?: ?%| percent)?"],
                handler=self.volume_to,
                risk="confirm",
                confirm_prompt="Set the volume to {level} percent?",
                examples=["Set the volume to 40"],
            ),
            Intent(
                patterns=[r"mute(?: the)?(?: sound| volume| audio| speakers)?"],
                handler=self.mute,
                risk="confirm",
                confirm_prompt="Mute the sound?",
                examples=["Mute the sound"],
            ),
            Intent(
                patterns=[r"unmute(?: the)?(?: sound| volume| audio| speakers)?"],
                handler=self.unmute,
                risk="confirm",
                confirm_prompt="Unmute the sound?",
                examples=["Unmute"],
            ),
            Intent(
                patterns=[r"what(?:'s| is) the volume", r"how loud is it"],
                handler=self.say_volume,
                examples=["What's the volume?"],
            ),
            Intent(
                patterns=[r"(?:open|launch) (?P<app>.+)"],
                handler=self.open_intent,
                examples=["Open Spotify", "Launch Notepad"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="get_volume",
                description="Read the speaker volume (0-100).",
                input_schema={"type": "object", "properties": {}},
                handler=self.get_volume_tool,
            ),
            Tool(
                name="set_volume",
                description="Set the speaker volume (0-100). Also unmutes.",
                input_schema={
                    "type": "object",
                    "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
                    "required": ["level"],
                },
                handler=self.set_volume_tool,
                risk="confirm",
                confirm_prompt="Set the volume to {level} percent?",
            ),
            Tool(
                name="set_mute",
                description="Mute or unmute the speakers.",
                input_schema={
                    "type": "object",
                    "properties": {"muted": {"type": "boolean"}},
                    "required": ["muted"],
                },
                handler=self.set_mute_tool,
                risk="confirm",
                confirm_prompt="Change the mute setting?",
            ),
            Tool(
                name="open_app",
                description="Open an installed app by name, using its Start menu shortcut.",
                input_schema={
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                },
                handler=self.open_app_tool,
            ),
        ]

    async def volume_up(self, match: IntentMatch) -> str:
        return f"Volume {set_volume(get_volume() + self.ctx.settings.get('volume_step'))}."

    async def volume_down(self, match: IntentMatch) -> str:
        return f"Volume {set_volume(get_volume() - self.ctx.settings.get('volume_step'))}."

    async def volume_to(self, match: IntentMatch) -> str:
        return f"Volume {set_volume(int(match.groups['level']))}."

    async def mute(self, match: IntentMatch) -> str:
        set_mute(True)
        return "Muted."

    async def unmute(self, match: IntentMatch) -> str:
        set_mute(False)
        return "Sound is back on."

    async def say_volume(self, match: IntentMatch) -> str:
        return f"The volume is {get_volume()} percent."

    async def open_app(self, name: str) -> str | None:
        """Open the app; reread the Start menu once if it's not found (maybe newly installed)."""
        app = find_app(name, self.apps)
        if not app:
            self.apps = await asyncio.to_thread(start_menu_apps)
            app = find_app(name, self.apps)
        if not app:
            return None
        app_name, app_id = app
        os.startfile(f"shell:AppsFolder\\{app_id}")
        return app_name

    async def open_intent(self, match: IntentMatch) -> str:
        opened = await self.open_app(match.groups["app"])
        return f"Opening {opened}." if opened else f"I couldn't find an app called {match.groups['app']}."

    async def get_volume_tool(self, args: dict) -> ToolResult:
        return ToolResult(f"{get_volume()}")

    async def set_volume_tool(self, args: dict) -> ToolResult:
        return ToolResult(f"Volume is now {set_volume(int(args['level']))}.")

    async def set_mute_tool(self, args: dict) -> ToolResult:
        set_mute(bool(args["muted"]))
        return ToolResult("Muted." if args["muted"] else "Unmuted.")

    async def open_app_tool(self, args: dict) -> ToolResult:
        opened = await self.open_app(args["name"])
        if opened:
            return ToolResult(f"Opened {opened}.")
        return ToolResult(f"No Start menu app matches {args['name']!r}.", is_error=True)
