"""Protocols: a name runs the user's own list of steps, also clicks, typing and keys.

Every step is done in order, and the first one that fails stops the protocol: the next click
would land in the wrong place. A protocol that uses the mouse, the keyboard or n8n asks for one yes when it
starts by voice (a click on Run in the window is that yes). It stops when the user moves the mouse,
presses Esc or says stop. A step that sends, deletes or pays asks again, however it was started.
"""
import asyncio
import json
import re
import time

from brain.confirm import is_stop
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.resources import hold
from plugins.protocols import hands, n8n
from plugins.protocols.hands import CantDo, NotYet
from plugins.windows.plugin import find_window, open_windows, window_in_front

MAX_STEPS = 40
MAX_TYPED = 2000
MAX_WAIT_SECS = 120
BETWEEN_STEPS_SECS = 0.3
FIND_WITHIN_SECS = 5
LOOK_AGAIN_SECS = 0.3
LOOK_EVERY_SECS = 0.04
MOUSE_MOVED_PIXELS = 25
MOUSE_STILL_SECS = 0.4
MOUSE_STILL_WAIT_SECS = 4
TYPE_AT_ONCE = 15
KEY_UP_SECS = 0.05
NEVER_MATCHES = r"(?!)"
VERB = r"(?:run|start|activate|begin|launch|do)"
# The steps that use the user's mouse and keyboard.
HANDS = {"click", "type", "keys"}
# Steps that are another plugin's tool. The step's field has the same name as the tool's argument.
TOOL_STEPS = {
    "open_app": ("system__open_app", "name"),
    "open_site": ("system__open_website", "url"),
    "switch": ("windows__switch_to", "name"),
    "arrange": ("windows__arrange", "how"),
    "volume": ("system__set_volume", "level"),
    "music": ("media__control", "action"),
    "song": ("media__play_song", "query"),
}
CHOICES = {"how": ("left", "right", "maximize", "minimize", "restore"),
           "action": ("play", "pause", "next", "previous"),
           "button": ("left", "right", "double")}
# A button with such a name, or such a key, does something that can't be taken back.
RISKY_NAME = re.compile(
    r"\b(?:send|delete|remove|erase|pay|buy|purchase|order|check ?out|submit|post|publish|share|"
    r"transfer|uninstall|format|empty|trimite|[sșş]terge|pl[aă]te[sșş]te|cump[aă]r[aă]|"
    r"comand[aă]|public[aă])\b", re.IGNORECASE)
RISKY_KEYS = {"ctrl+enter", "delete", "shift+delete", "ctrl+shift+delete", "alt+f4"}
CHAT_WINDOWS = re.compile(
    r"whatsapp|telegram|discord|slack|teams|messenger|signal|outlook|thunderbird|mail|chat|"
    r"instagram", re.IGNORECASE)


class Stopped(Exception):
    """The user took over."""


def clean_name(name: str) -> str:
    """ "Work protocol." -> "work" """
    words = re.sub(r"[^\w\s'-]", " ", name.lower()).split()
    return " ".join(word for word in words if word != "protocol")


def text_of(step: dict, field: str, what: str, longest: int = 200) -> str:
    text = str(step.get(field) or "").strip()
    if not text:
        raise CantDo(f"{what} is missing.")
    if len(text) > longest:
        raise CantDo(f"{what} is too long.")
    return text


def number_of(step: dict, field: str, what: str, highest: int) -> float:
    try:
        number = float(step.get(field))
    except (TypeError, ValueError):
        raise CantDo(f"{what} needs a number.") from None
    if not 0 <= number <= highest:
        raise CantDo(f"{what} goes from 0 to {highest}.")
    return number


def clean_spot(spot) -> dict:
    try:
        clean = {**{field: int(spot[field]) for field in ("x", "y", "width", "height")},
                 "program": str(spot["program"]), "title": str(spot["title"])[:100],
                 "maximized": bool(spot["maximized"])}
        if spot.get("name"):
            across, down = spot["inside"]
            clean |= {"name": str(spot["name"])[:hands.LONGEST_NAME], "kind": int(spot["kind"]),
                      "inside": [min(max(float(across), 0), 1), min(max(float(down), 0), 1)]}
        return clean
    except (TypeError, KeyError, ValueError):
        raise CantDo("Choose the spot to click.") from None


def clean_step(step: dict) -> dict:
    """Only the fields this kind of step has, checked. CantDo says what is wrong."""
    kind = step.get("do")
    clean = {"do": kind}
    if step.get("ask"):
        clean["ask"] = True
    if kind in ("open_app", "switch", "wait_window"):
        clean["name"] = text_of(step, "name", "The app's name")
    elif kind == "open_site":
        url = text_of(step, "url", "The address", 1000)
        clean["url"] = url if "://" in url else f"https://{url}"
        if not clean["url"].startswith("https://"):
            raise CantDo("Only https addresses can be opened.")
    elif kind in ("arrange", "music"):
        field = "how" if kind == "arrange" else "action"
        if step.get(field) not in CHOICES[field]:
            raise CantDo("Choose what to do.")
        clean[field] = step[field]
    elif kind == "volume":
        clean["level"] = round(number_of(step, "level", "The volume", 100))
    elif kind == "song":
        clean["query"] = text_of(step, "query", "What to play")
    elif kind == "click":
        button = step.get("button")
        clean |= {"spot": clean_spot(step.get("spot")),
                  "label": text_of(step, "label", "What you click on", 60),
                  "button": button if button in CHOICES["button"] else "left"}
    elif kind == "type":
        clean["text"] = text_of(step, "text", "The text to type", MAX_TYPED)
    elif kind == "keys":
        keys = text_of(step, "keys", "Which keys to press", 40)
        hands.parse_keys(keys)
        clean["keys"] = "+".join(hands.key_names(keys))
    elif kind == "n8n":
        clean |= {"name": text_of(step, "name", "The workflow's name", 60),
                  "url": n8n.check_address(text_of(step, "url", "The workflow's address", 1000))}
        if str(step.get("text") or "").strip():
            clean["text"] = text_of(step, "text", "The text to send", MAX_TYPED)
    elif kind == "wait":
        clean["seconds"] = number_of(step, "seconds", "The waiting time", MAX_WAIT_SECS)
    else:
        raise CantDo("I don't know this kind of step.")
    return clean


def describe(step: dict) -> str:
    """The step in plain words, for the yes card and for what went wrong."""
    kind = step["do"]
    if kind == "click":
        how = {"left": "Click", "right": "Right-click", "double": "Double-click"}[step["button"]]
        return f"{how} “{step['label']}” in {step['spot']['title']}"
    if kind == "type":
        text = " ".join(step["text"].split())
        return f"Type “{text[:60]}{'…' if len(text) > 60 else ''}”"
    if kind == "arrange":
        return {"left": "Put the window on the left half",
                "right": "Put the window on the right half",
                "restore": "Give the window its normal size"}.get(
                    step["how"], f"{step['how'].capitalize()} the window")
    if kind == "music":
        return {"play": "Play the music", "pause": "Pause the music", "next": "Next song",
                "previous": "Previous song"}[step["action"]]
    return {"open_app": "Open {name}", "open_site": "Open {url}", "switch": "Switch to {name}",
            "volume": "Volume {level}", "song": "Play {query}", "keys": "Press {keys}",
            "wait": "Wait {seconds:g} s", "wait_window": "Wait until {name} is open",
            "n8n": "Run {name} in n8n",
            }[kind].format(**step)


def uses_hands(steps: list[dict]) -> bool:
    return any(step["do"] in HANDS for step in steps)


def asks_first(steps: list[dict]) -> bool:
    """Whether starting it by voice needs a yes: an n8n workflow can do anything too."""
    return uses_hands(steps) or any(step["do"] == "n8n" for step in steps)


def must_ask(step: dict, name_there: str = "", window_title: str = "") -> bool:
    """Whether this step needs its own yes: the user wants it, or it could send, delete or pay.
    name_there: what is really under the mouse now, which can differ from the saved name."""
    if step.get("ask"):
        return True
    if step["do"] == "click":
        return bool(RISKY_NAME.search(step["label"]) or RISKY_NAME.search(name_there))
    if step["do"] == "n8n":
        return bool(RISKY_NAME.search(step["name"]))
    if step["do"] == "keys":
        return step["keys"] in RISKY_KEYS or (
            step["keys"] == "enter" and bool(CHAT_WINDOWS.search(window_title)))
    return False


def name_patterns(names: list[str]) -> list[str]:
    """ "work protocol", "start work", "run the work protocol". A name of several words may be said
    alone; one like "work" may not, because it can be an answer to something else."""
    if not names:
        return [NEVER_MATCHES]
    any_name = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    long_name = "|".join(re.escape(name) for name in names if " " in name) or NEVER_MATCHES
    return [rf"(?:{VERB} )?(?:(?:the|my) )?(?P<name>{any_name}) protocol(?: please)?",
            rf"(?:{VERB} )?(?:(?:the|my) )?protocol (?P<name>{any_name})(?: please)?",
            rf"{VERB} (?:(?:the|my) )?(?P<name>{any_name})(?: please)?",
            rf"(?P<name>{long_name})"]


class Guard:
    """Notices that the user wants the mouse back, pressed Esc or said stop."""

    def __init__(self, on: bool):
        self.on = on
        self.mouse = hands.mouse_position() if on else (0, 0)
        self.said_stop = False
        self.waited_for: dict | None = None

    async def wait_until_still(self):
        """The hand that just clicked Run or Yes may still be moving."""
        began = still_since = time.monotonic()
        while self.on and time.monotonic() - began < MOUSE_STILL_WAIT_SECS:
            if hands.mouse_position() != self.mouse:
                self.mouse, still_since = hands.mouse_position(), time.monotonic()
            if time.monotonic() - still_since > MOUSE_STILL_SECS:
                return
            await asyncio.sleep(LOOK_EVERY_SECS)

    def check(self):
        if self.said_stop:
            raise Stopped("You said stop.")
        if not self.on:
            return
        if hands.is_down(hands.VK_ESCAPE):
            raise Stopped("You pressed Esc.")
        x, y = hands.mouse_position()
        if abs(x - self.mouse[0]) + abs(y - self.mouse[1]) > MOUSE_MOVED_PIXELS:
            raise Stopped("You moved the mouse.")

    async def sleep(self, seconds: float):
        until = time.monotonic() + seconds
        while True:
            self.check()
            left = until - time.monotonic()
            if left <= 0:
                return
            await asyncio.sleep(min(left, LOOK_EVERY_SECS))

    async def during(self, job):
        """Wait for a job (opening an app) and give up on it when the user takes over."""
        task = asyncio.ensure_future(job)
        try:
            while not task.done():
                await asyncio.wait([task], timeout=LOOK_EVERY_SECS)
                self.check()
            return task.result()
        finally:
            task.cancel()


class ProtocolsPlugin(BasePlugin):
    """Keeps the protocols and runs one at a time."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS protocols (id INTEGER PRIMARY KEY, name TEXT UNIQUE, "
            "steps TEXT, last_run REAL, last_result TEXT)")
        self.running: asyncio.Task | None = None
        self.guard: Guard | None = None
        self.with_yes = Intent(
            patterns=[NEVER_MATCHES], handler=self.start_intent, risk="confirm",
            confirm_prompt="Start the {name} protocol?",
            preview=lambda match: self.steps_text(match.groups["name"]))
        self.without_yes = Intent(patterns=[NEVER_MATCHES], handler=self.start_intent)
        self.unsubscribe = self.ctx.bus.subscribe("heard", self.on_heard)

    async def teardown(self):
        self.unsubscribe()
        if self.running:
            self.running.cancel()

    async def on_heard(self, text: str):
        if self.guard and is_stop(text):
            self.guard.said_stop = True

    def all(self) -> list[dict]:
        rows = self.ctx.store.execute(
            "SELECT id, name, steps, last_run, last_result FROM protocols ORDER BY name").fetchall()
        return [{"id": number, "name": name, "steps": json.loads(steps), "last_run": last_run,
                 "last_result": result, "words": [describe(step) for step in json.loads(steps)]}
                for number, name, steps, last_run, result in rows]

    def find(self, name: str) -> dict | None:
        return next((one for one in self.all() if one["name"] == clean_name(name)), None)

    def save(self, name: str, steps: list[dict], number: int | None = None):
        """Save a new protocol, or the changed one with this id. CantDo says what is wrong."""
        name = clean_name(name)
        if not name or len(name) > 40:
            raise CantDo("Give it a short name, like work.")
        same = self.find(name)
        if same and same["id"] != number:
            raise CantDo(f"There is already a protocol called {name}.")
        if not steps:
            raise CantDo("Add at least one step.")
        if len(steps) > MAX_STEPS:
            raise CantDo(f"A protocol has at most {MAX_STEPS} steps.")
        clean = []
        for position, step in enumerate(steps, 1):
            try:
                clean.append(clean_step(step))
            except CantDo as problem:
                raise CantDo(f"Step {position}: {problem}") from None
        if number is None:
            self.ctx.store.execute("INSERT INTO protocols (name, steps) VALUES (?, ?)",
                                   (name, json.dumps(clean)))
        else:
            self.ctx.store.execute("UPDATE protocols SET name = ?, steps = ? WHERE id = ?",
                                   (name, json.dumps(clean), number))
        self.refresh_names()

    def delete(self, number: int):
        self.ctx.store.execute("DELETE FROM protocols WHERE id = ?", (number,))
        self.refresh_names()

    def refresh_names(self):
        """The router matches compiled patterns, which hold the saved names."""
        protocols = self.all()
        for intent, asking in ((self.with_yes, True), (self.without_yes, False)):
            intent.patterns = name_patterns(
                [one["name"] for one in protocols if asks_first(one["steps"]) is asking])
            intent.compiled = [re.compile(pattern, re.IGNORECASE) for pattern in intent.patterns]

    def intents(self) -> list[Intent]:
        self.refresh_names()
        return [self.with_yes, self.without_yes]

    def tools(self) -> list[Tool]:
        return [Tool(
            name="run",
            description="Start one of the user's saved protocols by name. Use it when they ask "
                        "for one in other words than its exact name.",
            input_schema={"type": "object", "properties": {"name": {"type": "string"}},
                          "required": ["name"]},
            handler=self.run_tool,
            risk="confirm",
            confirm_prompt="Start the {name} protocol?",
            preview=lambda args: self.steps_text(args.get("name", "")))]

    def prompt_context(self) -> str:
        names = [one["name"] for one in self.all()]
        if not names:
            return ("The user has no saved protocols yet. They make them on the Protocols page "
                    "(Menu, Protocols), or by showing Jarvis once with the recorder there.")
        return ("Protocols the user saved (their own lists of steps on this PC): "
                f"{', '.join(names)}. They make and change them on the Protocols page.")

    def steps_text(self, name: str) -> str:
        protocol = self.find(name)
        if not protocol:
            return ""
        return "\n".join(f"{number}. {words}" for number, words in enumerate(protocol["words"], 1))

    async def start_intent(self, match: IntentMatch) -> str:
        return self.start(match.groups["name"])

    async def run_tool(self, args: dict) -> ToolResult:
        if not self.find(args["name"]):
            names = ", ".join(one["name"] for one in self.all()) or "none"
            return ToolResult(f"There is no such protocol. Saved: {names}.", is_error=True)
        return ToolResult(f"{self.start(args['name'])} The app says it when it is done.")

    def start(self, name: str) -> str:
        """Begin in the background, so Jarvis can still be talked to. Returns what to say."""
        protocol = self.find(name)
        if not protocol:
            return "That protocol is gone."
        if self.is_running():
            return "A protocol is already running."
        self.running = asyncio.create_task(self.run(protocol))
        return f"Starting {protocol['name']}."

    def is_running(self) -> bool:
        return bool(self.running and not self.running.done())

    async def run(self, protocol: dict, first: int = 0, agreed: bool = False, window: int = 0):
        """The steps from number first on (from 0). agreed: the user said yes to that first one.
        window: the window to go back to, because the yes may have been a click in Jarvis."""
        name, steps = protocol["name"].capitalize(), protocol["steps"]
        guard = self.guard = Guard(uses_hands(steps))
        position = first
        try:
            await guard.wait_until_still()
            if window:
                hands.bring_to_front(window)
            for position in range(first, len(steps)):
                if not (agreed and position == first) and await self.needs_yes(
                        steps[position], guard):
                    self.remember(protocol, f"waited for your yes at step {position + 1}")
                    await self.ask_yes(protocol, position)
                    return
                await self.do(steps[position], guard)
                await guard.sleep(BETWEEN_STEPS_SECS)
            self.remember(protocol, "done")
            await self.say(f"{name}: done.")
        except Stopped as reason:
            self.remember(protocol, f"stopped at step {position + 1}. {reason}")
            if not guard.said_stop:
                await self.say(f"Stopped. {reason}")
        except CantDo as problem:
            self.remember(protocol, f"step {position + 1} didn't work. {problem}")
            await self.say(f"{name} stopped at step {position + 1}, "
                           f"{describe(steps[position])}. {problem}")
        except Exception:
            self.ctx.log.exception("A protocol failed")
            self.remember(protocol, f"step {position + 1} didn't work")
            await self.say(f"{name} stopped at step {position + 1}. Something went wrong.")
        finally:
            self.guard = None

    def remember(self, protocol: dict, result: str):
        """How it went, for the page. What was typed is not logged."""
        self.ctx.log.info(f"Protocol {protocol['name']}: {result}")
        self.ctx.store.execute("UPDATE protocols SET last_run = ?, last_result = ? WHERE id = ?",
                               (time.time(), result, protocol["id"]))

    async def say(self, text: str):
        await self.ctx.bus.publish("announce", text)

    async def find_spot(self, spot: dict, guard: Guard) -> tuple[int, int]:
        """The app or the page may still be loading, so look for a few seconds, once per spot."""
        until = time.monotonic() + (0 if guard.waited_for is spot else FIND_WITHIN_SECS)
        while time.monotonic() < until:
            try:
                return await asyncio.to_thread(hands.go_to, spot, False)
            except NotYet:
                await guard.sleep(LOOK_AGAIN_SECS)
        guard.waited_for = spot
        return await asyncio.to_thread(hands.go_to, spot)

    async def needs_yes(self, step: dict, guard: Guard) -> bool:
        name_there = title = ""
        if step["do"] == "click" and not must_ask(step):
            place = await self.find_spot(step["spot"], guard)
            name_there = await asyncio.to_thread(hands.name_at, *place)
        elif step["do"] == "keys":
            title = (window_in_front() or (0, ""))[1]
        return must_ask(step, name_there, title)

    async def ask_yes(self, protocol: dict, position: int):
        window = (window_in_front() or (0, ""))[0]

        async def go_on() -> str:
            self.running = asyncio.create_task(
                self.run(protocol, position, agreed=True, window=window))
            return "Okay."

        def declined():
            self.remember(protocol, f"no yes for step {position + 1}, so it stopped there")

        await self.ctx.bus.publish("ask_yes", {
            "prompt": f"{protocol['name'].capitalize()}, step {position + 1}: "
                      f"{describe(protocol['steps'][position])}?",
            "run": go_on, "declined": declined, "source": "protocol"})

    async def do(self, step: dict, guard: Guard):
        kind = step["do"]
        if kind in TOOL_STEPS:
            tool, field = TOOL_STEPS[kind]
            result = await guard.during(self.ctx.run_tool(tool, {field: step[field]}))
            if result.is_error:
                raise CantDo(result.content)
        elif kind == "n8n":
            await guard.during(n8n.run_workflow(
                step["name"], step["url"], {"text": step.get("text", "")},
                self.ctx.settings.get("n8n_key") or ""))
        elif kind == "wait":
            await guard.sleep(step["seconds"])
        elif kind == "wait_window":
            await self.wait_for_window(step["name"], guard)
        elif kind == "click":
            spot = await self.find_spot(step["spot"], guard)
            guard.check()
            async with hold("hands", "a protocol"):
                await asyncio.to_thread(hands.click, *spot, step["button"])
            guard.mouse = spot
        else:
            await self.use_keyboard(step, guard)

    async def wait_for_window(self, name: str, guard: Guard):
        until = time.monotonic() + MAX_WAIT_SECS
        while not find_window(name, open_windows()):
            if time.monotonic() > until:
                raise CantDo(f"{name} didn't open.")
            await guard.sleep(0.3)

    async def use_keyboard(self, step: dict, guard: Guard):
        front = window_in_front()
        if not front:
            raise CantDo("No app is in front. Open an app or click in one first.")
        if step["do"] == "keys":
            async with hold("hands", "a protocol"):
                await asyncio.to_thread(hands.press, step["keys"])
            await asyncio.sleep(KEY_UP_SECS)  # an Esc of our own is not the user stopping us
            return
        if await asyncio.to_thread(hands.in_password_field):
            raise CantDo("I don't type into password fields.")
        for start in range(0, len(step["text"]), TYPE_AT_ONCE):
            guard.check()
            if (window_in_front() or (0, ""))[0] != front[0]:
                raise CantDo("Another window came to the front while I was typing.")
            async with hold("hands", "a protocol"):
                await asyncio.to_thread(hands.type_piece, step["text"][start:start + TYPE_AT_ONCE])

    async def try_step(self, step: dict) -> str | None:
        """Do one step from the editor. The click on Try is the yes. Returns what went wrong."""
        if self.is_running() or self.guard:
            return "A protocol is running."
        guard = self.guard = Guard(step.get("do") in HANDS)
        try:
            step = clean_step(step)
            await guard.wait_until_still()
            await self.do(step, guard)
        except (CantDo, Stopped) as problem:
            return str(problem)
        finally:
            self.guard = None
        return None
