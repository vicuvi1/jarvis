"""Lights, plugs and scenes through Home Assistant's own API on the home network.

Lights are "safe": switching one loses nothing. Everything else that Home Assistant can switch asks first,
and locks, alarms, garage doors and gates are left out completely.
"""
import ipaddress
import re
from urllib.parse import urlparse

import httpx

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

TIMEOUT_SECS = 8
NOT_SET_UP = "Your home isn't connected yet: fill in the address and token of Home Assistant in the lights plugin's settings."
ASKS_FIRST = ("switch", "fan", "climate", "cover", "scene", "media_player", "input_boolean")
NEVER = ("garage", "gate", "door", "lock", "alarm")
HARMLESS = re.compile(r"(?:out|in)doors?(?![a-z])")  # an outdoor lamp is not a door
ALL = r"(?:all (?:the |my )?lights|the lights|lights|everything)"


def good_address(address: str) -> bool:
    """https anywhere, or http only to an address inside the home network."""
    parts = urlparse(address.strip())
    if not parts.hostname or parts.username:
        return False
    if parts.scheme == "https":
        return True
    try:
        inside = ipaddress.ip_address(parts.hostname).is_private
    except ValueError:
        inside = parts.hostname.endswith((".local", ".lan", ".home", ".internal")) or "." not in parts.hostname
    return parts.scheme == "http" and inside


def words(text: str) -> set[str]:
    return {word.rstrip("s") for word in re.findall(r"\w+", text.lower())} - {"the", "my", "light", "lamp", "in", "a"}


def named(things: list[dict], name: str) -> list[dict]:
    """The things whose name has every word the user said."""
    wanted = words(name)
    return [thing for thing in things if wanted and wanted <= words(thing["name"])]


class LightsPlugin(BasePlugin):
    def not_ready(self) -> str | None:
        ready = good_address(self.ctx.settings.get("address")) and self.ctx.settings.get("token")
        return None if ready else NOT_SET_UP

    async def call(self, method: str, path: str, body: dict | None = None):
        async with httpx.AsyncClient(timeout=TIMEOUT_SECS, follow_redirects=False) as client:
            reply = await client.request(method, self.ctx.settings.get("address").strip().rstrip("/") + "/api" + path,
                                         json=body, headers={"Authorization": f"Bearer {self.ctx.settings.get('token')}"})
        reply.raise_for_status()
        return reply.json()

    async def things(self, domains: tuple[str, ...]) -> list[dict]:
        """{id, name, state} of every thing of these kinds, without what is never touched."""
        found = []
        for state in await self.call("GET", "/states"):
            thing = {"id": state["entity_id"], "name": state["attributes"].get("friendly_name") or state["entity_id"],
                     "state": state["state"]}
            level = state["attributes"].get("brightness")
            if thing["id"].startswith("light.") and level is not None:
                thing["brightness"] = max(1, round(level / 255 * 100))
            told = HARMLESS.sub("", f"{thing['id']} {thing['name']}".lower())
            if thing["id"].split(".")[0] in domains and not any(word in told for word in NEVER):
                found.append(thing)
        return found

    async def overview(self) -> tuple[list[dict], str]:
        """(everything Jarvis may switch, what is wrong or "") for the phone's Control page."""
        try:
            return await self.things(("light", *ASKS_FIRST)), ""
        except httpx.HTTPError as error:
            return [], self.why(error)

    async def test_connection(self) -> str:
        """What is wrong, or ""."""
        if self.not_ready():
            return NOT_SET_UP
        try:
            await self.things(("light",))
        except httpx.HTTPError as error:
            return self.why(error)
        return ""

    @staticmethod
    def why(error: httpx.HTTPError) -> str:
        if getattr(getattr(error, "response", None), "status_code", 0) == 401:
            return "Home Assistant rejected the token. Paste a new one in the lights plugin's settings."
        return "I can't reach Home Assistant. Is it on, and is this PC at home?"

    async def set_lights(self, name: str, on: bool, brightness: int | None = None) -> ToolResult:
        """name "" means all of them."""
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            lights = await self.things(("light",))
            if not words(name):  # "the light", "the lights": no name was said
                name = ""
            chosen = named(lights, name) if name else lights
            if not chosen:
                return ToolResult(f"I found no light called {name}. There are: {', '.join(one['name'] for one in lights[:12])}.",
                                  is_error=True)
            await self.turn(chosen, on, brightness)
        except httpx.HTTPError as error:
            return ToolResult(self.why(error), is_error=True, reason="offline")
        what = "All lights are" if not name else f"{chosen[0]['name']} is" if len(chosen) == 1 else f"{len(chosen)} lights are"
        return ToolResult(f"{what} {'at ' + str(brightness) + ' percent' if on and brightness is not None else 'on' if on else 'off'}.")

    async def turn(self, lights: list[dict], on: bool, brightness: int | None):
        body = {"entity_id": [light["id"] for light in lights]}
        if on and brightness is not None:
            body["brightness_pct"] = min(max(int(brightness), 1), 100)
        await self.call("POST", f"/services/light/turn_{'on' if on else 'off'}", body)

    async def set_light(self, light_id: str, on: bool, brightness: int | None = None) -> ToolResult:
        """One light by its id (the phone's Control page)."""
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            light = next((one for one in await self.things(("light",)) if one["id"] == light_id), None)
            if not light:
                return ToolResult("That light is gone.", is_error=True)
            await self.turn([light], on, brightness)
        except httpx.HTTPError as error:
            return ToolResult(self.why(error), is_error=True, reason="offline")
        return ToolResult(f"{light['name']} is {'on' if on else 'off'}.")

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[rf"(?:turn|switch) (?P<how>on|off) {ALL}", rf"(?:turn|switch) {ALL} (?P<how>on|off)",
                             r"(?:turn|switch) (?P<how>on|off) (?:the |my )?(?P<name>[\w' ]+?) (?:lights?|lamps?)",
                             r"(?:turn|switch) (?:the |my )?(?P<name>[\w' ]+?) (?:lights?|lamps?) (?P<how>on|off)"],
                   handler=self.switch_intent, examples=["Turn on the kitchen light", "Turn off all the lights"]),
            Intent(patterns=[r"dim (?:the |my )?(?!screen|display|monitor)(?P<name>[\w' ]+?)(?: lights?| lamps?)? to (?P<level>\d{1,3}) ?(?:%|percent)",
                             r"(?:set|turn) (?:the |my )?(?P<name>[\w' ]+?) (?:lights?|lamps?) to (?P<level>\d{1,3}) ?(?:%|percent)"],
                   handler=self.dim_intent, examples=["Dim the bedroom to 30 percent"]),
            Intent(patterns=[r"(?:which|what) lights are (?:still )?on", r"are (?:any|the) lights (?:still )?on"],
                   handler=self.on_intent, examples=["Which lights are on?"]),
        ]

    async def switch_intent(self, match: IntentMatch) -> str | None:
        if self.not_ready():
            return None
        return (await self.set_lights(match.groups.get("name") or "", match.groups["how"].lower() == "on")).content

    async def dim_intent(self, match: IntentMatch) -> str | None:
        if self.not_ready():
            return None
        result = await self.set_lights(match.groups["name"], True, int(match.groups["level"]))
        return result.content

    async def on_intent(self, match: IntentMatch) -> str | None:
        if self.not_ready():
            return None
        try:
            lit = [light["name"] for light in await self.things(("light",)) if light["state"] == "on"]
        except httpx.HTTPError as error:
            return self.why(error)
        return f"On: {', '.join(lit)}." if lit else "All lights are off."

    def tools(self) -> list[Tool]:
        return [
            Tool(name="set", description="Switch lights in the user's home on or off, or dim them. name: which (empty: all).",
                 input_schema={"type": "object", "required": ["on"], "properties": {
                     "name": {"type": "string", "default": ""}, "on": {"type": "boolean"},
                     "brightness": {"type": "integer", "minimum": 1, "maximum": 100}}},
                 handler=lambda args: self.set_lights(args.get("name") or "", args["on"], args.get("brightness"))),
            Tool(name="list", description="The lights, plugs, fans, heating, blinds and scenes in the user's home, with their state and id.",
                 input_schema={"type": "object", "properties": {}}, handler=self.list_tool),
            Tool(name="switch", risk="confirm", confirm_prompt=lambda args: f"Turn {'on' if args['on'] else 'off'} {args['id'].split('.')[-1].replace('_', ' ')}?",
                 description="Switch something that isn't a light on or off, or start a scene, by its id from lights__list.",
                 input_schema={"type": "object", "required": ["id", "on"], "properties": {
                     "id": {"type": "string"}, "on": {"type": "boolean"}}}, handler=self.switch_tool),
        ]

    async def list_tool(self, args: dict) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            found = await self.things(("light", *ASKS_FIRST))
        except httpx.HTTPError as error:
            return ToolResult(self.why(error), is_error=True, reason="offline")
        return ToolResult("\n".join(f"{thing['id']} | {thing['name']} | {thing['state']}" for thing in found[:150]), untrusted=True)

    async def switch_tool(self, args: dict) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            thing = next((one for one in await self.things(ASKS_FIRST) if one["id"] == args["id"]), None)
            if not thing:
                return ToolResult("Nothing Jarvis may switch has that id.", is_error=True)
            await self.call("POST", f"/services/homeassistant/turn_{'on' if args['on'] else 'off'}", {"entity_id": thing["id"]})
        except httpx.HTTPError as error:
            return ToolResult(self.why(error), is_error=True, reason="offline")
        return ToolResult(f"{thing['name']} is {'on' if args['on'] else 'off'}.")
