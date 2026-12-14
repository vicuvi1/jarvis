"""Protocols: a name runs the user's own list of steps, also clicks, typing and keys, tools,
"if" branches, AI steps and questions (steps.py says what a step is, runner.py runs them).

By default the first step that fails stops the protocol: the next click would land in the wrong
place. A protocol that uses the mouse, the keyboard or n8n asks for one yes when it starts by
voice (a click on Run in the window is that yes). It stops when the user moves the mouse,
presses Esc or says stop. A step that sends, deletes or pays asks again, however it was started.
Every save is a new version and every run is recorded with its steps.
"""
import asyncio
import json
import re
import time
import uuid

from brain.confirm import is_stop
from core import llm
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.resources import hold
from plugins.protocols import hands, n8n, runner
from plugins.protocols.hands import CantDo, NotYet
from plugins.protocols.steps import (
    HANDS,
    MAX_STEPS,
    TOOL_STEPS,
    Guard,
    Stopped,
    asks_first,
    check_names,
    clean_step,
    clean_steps,
    count,
    describe,
    flat,
    must_ask,
)
from plugins.windows.plugin import find_window, open_windows, window_in_front

FIND_WITHIN_SECS = 5
LOOK_AGAIN_SECS = 0.3
TYPE_AT_ONCE = 15
KEY_UP_SECS = 0.05
KEEP_RUNS = 50
NEVER_MATCHES = r"(?!)"
VERB = r"(?:run|start|activate|begin|launch|do)"


def clean_name(name: str) -> str:
    """ "Work protocol." -> "work" """
    words = re.sub(r"[^\w\s'-]", " ", name.lower()).split()
    return " ".join(word for word in words if word != "protocol")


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


class ProtocolsPlugin(BasePlugin):
    """Keeps the protocols, their versions and runs, and runs one at a time."""

    async def setup(self):
        db = self.ctx.store
        db.execute("CREATE TABLE IF NOT EXISTS protocols (id INTEGER PRIMARY KEY, name TEXT UNIQUE, "
                   "steps TEXT, last_run REAL, last_result TEXT)")
        if "body" not in {row[1] for row in db.execute("PRAGMA table_info(protocols)")}:
            db.execute("ALTER TABLE protocols ADD COLUMN body TEXT")
            db.execute("ALTER TABLE protocols ADD COLUMN current_version INTEGER")
        db.execute("CREATE TABLE IF NOT EXISTS protocol_versions (id INTEGER PRIMARY KEY, "
                   "protocol_id INTEGER, version INTEGER, body TEXT, saved REAL, note TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS protocol_runs (id INTEGER PRIMARY KEY, "
                   "protocol_id INTEGER, version INTEGER, trigger TEXT, started REAL, "
                   "finished REAL, status TEXT, test INTEGER, report TEXT, would_do TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS protocol_run_steps (run_id INTEGER, step_id TEXT, "
                   "started REAL, finished REAL, status TEXT, result_short TEXT, error TEXT)")
        self.upgrade_old()
        db.execute("UPDATE protocol_runs SET status='failed', finished=?, report='Jarvis closed "
                   "during the run.' WHERE finished IS NULL", (time.time(),))
        self.running: asyncio.Task | None = None
        self.guard: Guard | None = None
        self.client = None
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
        if self.client:
            await self.client.close()

    def upgrade_old(self):
        """Protocols saved before versions existed become version 1 of the new format."""
        for number, name, steps in self.ctx.store.execute(
                "SELECT id, name, steps FROM protocols WHERE body IS NULL").fetchall():
            self.store_version(number, self.v2(name, json.loads(steps)), "from the old format")

    def claude(self):
        """One Claude client for the AI steps, opened the first time one runs."""
        if self.client is None:
            self.client = llm.claude_client(timeout=30)
        return self.client

    async def on_heard(self, text: str):
        if self.guard and is_stop(text):
            self.guard.said_stop = True

    @staticmethod
    def v2(name: str, steps: list[dict]) -> dict:
        """A version 1 protocol (only steps) as version 2: its name is its voice trigger."""
        return {"name": name, "triggers": [{"kind": "voice", "phrases": [name]}], "inputs": {},
                "steps": steps, "on_error": "stop"}

    def store_version(self, number: int, body: dict, note: str = ""):
        db = self.ctx.store
        version = 1 + (db.execute("SELECT MAX(version) FROM protocol_versions WHERE protocol_id=?",
                                  (number,)).fetchone()[0] or 0)
        db.execute("INSERT INTO protocol_versions (protocol_id, version, body, saved, note) "
                   "VALUES (?, ?, ?, ?, ?)", (number, version, json.dumps(body), time.time(), note))
        db.execute("UPDATE protocols SET name=?, steps=?, body=?, current_version=? WHERE id=?",
                   (body["name"], json.dumps(body["steps"]), json.dumps(body), version, number))

    def all(self) -> list[dict]:
        rows = self.ctx.store.execute(
            "SELECT id, body, current_version, last_run, last_result FROM protocols "
            "ORDER BY name").fetchall()
        found = []
        for number, body, version, last_run, result in rows:
            body = json.loads(body)
            found.append(body | {"id": number, "version": version, "last_run": last_run,
                                 "last_result": result,
                                 "words": [describe(step) for step in body["steps"]]})
        return found

    def find(self, name: str) -> dict | None:
        return next((one for one in self.all() if one["name"] == clean_name(name)), None)

    def save(self, name: str, steps: list[dict], number: int | None = None,
             extra: dict | None = None, note: str = "") -> int:
        """Save a new protocol, or a new version of the one with this id. extra: its triggers,
        inputs and on_error (a change that leaves them out keeps the old ones). Returns its id.
        CantDo says what is wrong."""
        name = clean_name(name)
        if not name or len(name) > 40:
            raise CantDo("Give it a short name, like work.")
        same = self.find(name)
        if same and same["id"] != number:
            raise CantDo(f"There is already a protocol called {name}.")
        if not steps:
            raise CantDo("Add at least one step.")
        clean = clean_steps(steps)
        if count(clean) > MAX_STEPS:
            raise CantDo(f"A protocol has at most {MAX_STEPS} steps.")
        before = next((one for one in self.all() if one["id"] == number), None)
        body = self.v2(name, clean) | {key: before[key] for key in ("triggers", "inputs",
                                                                       "on_error") if before}
        body |= self.clean_extra(extra or {})
        if before and before["name"] != name:
            body["triggers"] = [trigger if trigger.get("kind") != "voice" else
                                trigger | {"phrases": [name if phrase == before["name"] else phrase
                                                       for phrase in trigger["phrases"]]}
                                for trigger in body["triggers"]]
        check_names(clean, set(body["inputs"]) | {"event"})
        self.hide_private_text(clean)
        if number is None:
            number = self.ctx.store.execute(
                "INSERT INTO protocols (name, steps) VALUES (?, ?)",
                (name, json.dumps(clean))).lastrowid
        self.store_version(number, body, note)
        self.refresh_names()
        return number

    def hide_private_text(self, steps: list[dict]):
        """Text the user marked private goes to the keyring; the step keeps only a key to it."""
        for step in flat(steps):
            if step["do"] == "type" and step.get("private") and "text" in step:
                if self.ctx.secrets is None:
                    raise CantDo("Private text needs the keyring.")
                step["secret"] = uuid.uuid4().hex
                self.ctx.secrets.set(f"protocol.{step['secret']}", step.pop("text"))

    def typed_text(self, step: dict) -> str:
        if "text" in step:
            return step["text"]
        text = self.ctx.secrets.get(f"protocol.{step['secret']}") if self.ctx.secrets else None
        if not text:
            raise CantDo("The private text is gone from this PC's keyring. Type it again.")
        return text

    @staticmethod
    def clean_extra(extra: dict) -> dict:
        clean = {}
        if "on_error" in extra:
            if extra["on_error"] not in ("stop", "skip", "skip_and_report", "ask"):
                raise CantDo("What to do on an error isn't valid.")
            clean["on_error"] = extra["on_error"]
        if "inputs" in extra:
            inputs = extra["inputs"] or {}
            if not isinstance(inputs, dict) or not all(
                    isinstance(value, str | int | float) and len(str(value)) <= 200
                    for value in inputs.values()):
                raise CantDo("The protocol's values aren't valid.")
            clean["inputs"] = {str(key): value for key, value in inputs.items()}
        if "triggers" in extra:
            clean["triggers"] = list(extra["triggers"] or [])
        return clean

    def delete(self, number: int):
        """The protocol, its versions (and their private text) and its runs."""
        db = self.ctx.store
        for (body,) in db.execute("SELECT body FROM protocol_versions WHERE protocol_id=?",
                                  (number,)).fetchall():
            for step in flat(json.loads(body)["steps"]):
                if step.get("secret") and self.ctx.secrets:
                    self.ctx.secrets.delete(f"protocol.{step['secret']}")
        db.execute("DELETE FROM protocol_run_steps WHERE run_id IN "
                   "(SELECT id FROM protocol_runs WHERE protocol_id=?)", (number,))
        for table in ("protocol_runs", "protocol_versions"):
            db.execute(f"DELETE FROM {table} WHERE protocol_id=?", (number,))
        db.execute("DELETE FROM protocols WHERE id = ?", (number,))
        self.refresh_names()

    def versions(self, number: int) -> list[dict]:
        """Every saved version, newest first, for the page's Versions tab."""
        rows = self.ctx.store.execute(
            "SELECT version, body, saved, note FROM protocol_versions WHERE protocol_id=? "
            "ORDER BY version DESC", (number,)).fetchall()
        return [{"version": version, "saved": saved, "note": note,
                 "words": [describe(step) for step in json.loads(body)["steps"]]}
                for version, body, saved, note in rows]

    def restore(self, number: int, version: int):
        """Make an old version the current one again (saved as a new version)."""
        row = self.ctx.store.execute(
            "SELECT body FROM protocol_versions WHERE protocol_id=? AND version=?",
            (number, version)).fetchone()
        if not row:
            raise CantDo("That version is gone.")
        body = json.loads(row[0])
        self.save(body["name"], body["steps"], number,
                  {key: body[key] for key in ("triggers", "inputs", "on_error")},
                  note=f"restored version {version}")

    def runs(self, number: int, limit: int = 20) -> list[dict]:
        """The last runs with their steps, newest first, for the page's History tab."""
        db = self.ctx.store
        rows = db.execute("SELECT id, version, trigger, started, finished, status, test, report, "
                          "would_do FROM protocol_runs WHERE protocol_id=? ORDER BY id DESC "
                          "LIMIT ?", (number, limit)).fetchall()
        found = []
        for run_id, version, trigger, started, finished, status, test, report, would in rows:
            steps = db.execute("SELECT step_id, status, result_short, error FROM "
                               "protocol_run_steps WHERE run_id=? ORDER BY rowid",
                               (run_id,)).fetchall()
            found.append({"id": run_id, "version": version, "trigger": trigger,
                          "started": started, "finished": finished, "status": status,
                          "test": bool(test), "report": report,
                          "would_do": json.loads(would or "[]"),
                          "steps": [{"step": step, "status": state, "result": result,
                                     "error": error} for step, state, result, error in steps]})
        return found

    def record_start(self, protocol: dict, trigger: str, test: bool) -> int:
        return self.ctx.store.execute(
            "INSERT INTO protocol_runs (protocol_id, version, trigger, started, status, test) "
            "VALUES (?, ?, ?, ?, 'working', ?)",
            (protocol["id"], protocol.get("version"), trigger, time.time(), int(test))).lastrowid

    def record_step(self, run_id: int, step_id: str, status: str, result: str = "",
                    error: str = "", started: float | None = None):
        """One step of a run. What was typed is never kept."""
        self.ctx.store.execute(
            "INSERT INTO protocol_run_steps VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run_id, step_id, started or time.time(), time.time(), status, result, error))

    def record_end(self, protocol: dict, run_id: int, status: str, report: str,
                   would_do: list[str]):
        db = self.ctx.store
        db.execute("UPDATE protocol_runs SET finished=?, status=?, report=?, would_do=? "
                   "WHERE id=?", (time.time(), status, report, json.dumps(would_do), run_id))
        old = db.execute("SELECT id FROM protocol_runs WHERE protocol_id=? ORDER BY id DESC "
                         "LIMIT -1 OFFSET ?", (protocol["id"], KEEP_RUNS)).fetchall()
        for (old_id,) in old:
            db.execute("DELETE FROM protocol_run_steps WHERE run_id=?", (old_id,))
            db.execute("DELETE FROM protocol_runs WHERE id=?", (old_id,))
        self.remember(protocol, report if status != "done" else "done")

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

    def start(self, name: str, trigger: str = "voice", test: bool = False,
              values: dict | None = None) -> str:
        """Begin in the background, so Jarvis can still be talked to. Returns what to say.
        test: only write down what the outward steps would do."""
        protocol = self.find(name)
        if not protocol:
            return "That protocol is gone."
        if self.is_running():
            return "A protocol is already running."
        self.running = asyncio.create_task(self.run(protocol, trigger, test, values))
        return f"{'Testing' if test else 'Starting'} {protocol['name']}."

    def is_running(self) -> bool:
        return bool(self.running and not self.running.done())

    async def run(self, protocol: dict, trigger: str = "voice", test: bool = False,
                  values: dict | None = None) -> str:
        """Run it now; returns done, partial, failed or cancelled."""
        return await runner.Run(self, protocol, trigger, test, values).go()

    def remember(self, protocol: dict, result: str):
        """How it went, for the page. What was typed is not logged."""
        self.ctx.log.info(f"Protocol {protocol['name']}: {result}")
        self.ctx.store.execute("UPDATE protocols SET last_run = ?, last_result = ? WHERE id = ?",
                               (time.time(), result, protocol["id"]))

    @staticmethod
    def front_window():
        return window_in_front()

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

    async def do(self, step: dict, guard: Guard):
        """A step that uses another plugin's tool, the mouse, the keyboard, n8n or waits."""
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
        elif kind in ("type", "keys"):
            await self.use_keyboard(step, guard)
        else:
            raise CantDo("This step can only run inside a protocol.")

    async def wait_for_window(self, name: str, guard: Guard):
        until = time.monotonic() + 120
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
        text = self.typed_text(step)
        for start in range(0, len(text), TYPE_AT_ONCE):
            guard.check()
            if (window_in_front() or (0, ""))[0] != front[0]:
                raise CantDo("Another window came to the front while I was typing.")
            async with hold("hands", "a protocol"):
                await asyncio.to_thread(hands.type_piece, text[start:start + TYPE_AT_ONCE])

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
