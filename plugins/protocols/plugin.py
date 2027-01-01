"""Protocols: a name runs the user's own list of steps, also clicks, typing and keys, tools,
"if" branches, AI steps and questions (steps.py says what a step is, runner.py runs them).

By default the first step that fails stops the protocol: the next click would land in the wrong
place. A protocol that uses the mouse, the keyboard or n8n asks for one yes when it starts by
voice (a click on Run in the window is that yes). It stops when the user moves the mouse,
presses Esc or says stop. A step that sends, deletes or pays asks again, however it was started.
Every save is a new version and every run is recorded with its steps.

Events start them too (bus topic "event": a new email, a meeting soon, an app opened, being
away or back, a job ended, rain). Each trigger starts its protocol at most once in 10 minutes
and once per thing (the same email or meeting never twice). One that could act outward (mouse,
keyboard, n8n, a tool that asks, a job) asks for a yes first. The event's fields are variables
(event_subject), never steps. While another protocol runs, the event waits (a few, 30 minutes).
"""
import asyncio
import json
import re
import sys
import time
import uuid
from datetime import datetime

from brain.confirm import is_stop
from core import llm
from core.idle import seconds_since_input
from core.loops import keep_running
from core.phone_pin import START_PROTOCOL, pin_missing
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.resources import hold
from plugins.protocols import drafts, hands, n8n, runner, templates, triggers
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
SCHEDULE_CHECK_SECS = 30
QUICK_WAIT_SECS = 15
QUICK_KINDS = {*TOOL_STEPS, "tool", "say"}
EVENT_CHECK_SECS = 10
UNDO_WITHIN_SECS = 10 * 60
AWAY_SECS = 10 * 60
EVENT_RUNS_KEPT_SECS = 8 * 24 * 3600  # longer than a finished job waits to be marked done
MAX_WAITING = 5
WAITING_SECS = 30 * 60
OUTWARD_KINDS = {"n8n", "start_job", "run_protocol"}
JOB_ENDS = {"done", "partial", "failed", "cancelled", "uncertain"}
DAYS_SCHEMA = {"type": "array", "items": {"type": "string", "enum": triggers.DAYS}}
STEPS_SCHEMA = {
    "type": "array", "minItems": 1, "maxItems": 10,
    "items": {"type": "object", "properties": {
        "tool": {"type": "string", "description": "Full tool name, e.g. system__open_app"},
        "args": {"type": "object", "description": "That tool's arguments"}},
        "required": ["tool"]}}
NAME_SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
NEVER_MATCHES = r"(?!)"
NO_DRAFT = "There is no draft: make one with protocols__draft first."
NO_PROTOCOLS = "You have no protocols yet. Say what one should do and I'll make it."
LIST_PATTERNS = [r"(?:what|which) protocols (?:do i have|have i (?:got|saved)|are there|are saved|can (?:i|you) run)",
                 r"(?:list|tell me|what are|what're) (?:all )?(?:my|the|your) protocols"]
VERB = r"(?:run|start|activate|begin|launch|do|execute|trigger|play)"


def clean_name(name: str) -> str:
    """ "Work protocol." -> "work" """
    words = re.sub(r"[^\w\s'-]", " ", name.lower()).split()
    return " ".join(word for word in words if word != "protocol")


def name_patterns(names: list[str], phrases: list[str] = ()) -> list[str]:
    """ "work protocol", "start work", "run the work protocol". A name of several words may be said
    alone; one like "work" may not, because it can be an answer to something else. phrases: the
    other sentences that start one ("start my day"), said alone."""
    if not names:
        return [NEVER_MATCHES]
    any_name = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    long_name = "|".join(re.escape(name) for name in names if " " in name) or NEVER_MATCHES
    return [rf"(?:{VERB} )?(?:(?:the|my) )?(?P<name>{any_name}) (?:protocol|routine)(?: please)?",
            rf"(?:{VERB} )?(?:(?:the|my) )?protocol (?P<name>{any_name})(?: please)?",
            rf"{VERB} (?:(?:the|my) )?(?P<name>{any_name})(?: please)?",
            rf"(?P<name>{long_name})",
            rf"(?P<name>{'|'.join(re.escape(phrase) for phrase in phrases) or NEVER_MATCHES})"]
class ProtocolsPlugin(BasePlugin):
    """Keeps the protocols, their versions and runs, and runs one at a time."""

    def starts(self) -> list[tuple]:
        """(time, "protocol", name) of the runs the user started, for the start page (core/usual.py)."""
        return self.ctx.store.execute(
            "SELECT r.started, 'protocol', p.name FROM protocol_runs r JOIN protocols p ON p.id = r.protocol_id "
            "WHERE NOT r.test AND r.trigger IN ('voice', 'window', 'manual') AND r.started > ?",
            (time.time() - 30 * 86400,)).fetchall()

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
        db.execute("CREATE TABLE IF NOT EXISTS protocol_schedule_runs (key TEXT PRIMARY KEY, "
                   "last_run TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS protocol_event_runs (key TEXT PRIMARY KEY, at REAL)")
        self.upgrade_old()
        db.execute("UPDATE protocol_runs SET status='failed', finished=?, report='Jarvis closed "
                   "during the run.' WHERE finished IS NULL", (time.time(),))
        self.running: asyncio.Task | None = None
        self.run_now: runner.Run | None = None
        self.guard: Guard | None = None
        self.client = None
        self.with_yes = Intent(
            patterns=[NEVER_MATCHES], handler=self.start_intent, risk="confirm",
            confirm_prompt="Start the {name} protocol?",
            preview=lambda match: self.steps_text(match.groups["name"]))
        self.without_yes = Intent(patterns=[NEVER_MATCHES], handler=self.start_intent)
        self.phrases: dict[str, str] = {}
        self.draft: dict | None = None
        self.old_protocol: tuple[dict | None, float] = (None, 0.0)  # for "undo that"
        db.execute("DELETE FROM protocol_event_runs WHERE at < ?",
                   (time.time() - EVENT_RUNS_KEPT_SECS,))
        self.waiting: list[tuple[float, str, dict]] = []
        self.programs: set[str] | None = None
        self.away: bool | None = None
        self.away_since = 0.0
        self.unsubscribe = [self.ctx.bus.subscribe("heard", self.on_heard),
                            self.ctx.bus.subscribe("import_routine", self.import_routine),
                            self.ctx.bus.subscribe("event", self.on_event),
                            self.ctx.bus.subscribe("work", self.on_work),
                            self.ctx.bus.subscribe("may_close", self.may_close)]
        self.clock = asyncio.create_task(keep_running(
            "protocol schedules", lambda: self.run_due(datetime.now()), SCHEDULE_CHECK_SECS))
        self.watcher = asyncio.create_task(keep_running(
            "protocol events", self.watch_pc, EVENT_CHECK_SECS))

    async def teardown(self):
        for unsubscribe in self.unsubscribe:
            unsubscribe()
        self.clock.cancel()
        self.watcher.cancel()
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
        # A schedule that is gone forgets when it last ran: added again, it starts fresh.
        keys = [triggers.schedule_key(number, trigger) for trigger in body["triggers"]
                if trigger["kind"] == "schedule"]
        for (key,) in db.execute("SELECT key FROM protocol_schedule_runs WHERE key LIKE ?",
                                 (f"{number}|%",)).fetchall():
            if key not in keys:
                db.execute("DELETE FROM protocol_schedule_runs WHERE key=?", (key,))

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
        if before and "triggers" not in (extra or {}):
            body["triggers"] = [trigger if trigger["kind"] != "voice" else trigger | {
                "phrases": [one for one in trigger["phrases"] if one != before["name"]]}
                                for trigger in body["triggers"]]
        body["triggers"] = triggers.clean_triggers(body["triggers"], name)
        check_names(clean, set(body["inputs"]) | triggers.EVENT_NAMES | {"now"})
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
            clean["triggers"] = extra["triggers"] or []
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
        for table in ("protocol_schedule_runs", "protocol_event_runs"):  # ids are used again
            db.execute(f"DELETE FROM {table} WHERE key LIKE ?", (f"{number}|%",))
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
        self.phrases = {phrase: one["name"] for one in protocols for trigger in one["triggers"]
                        if trigger["kind"] == "voice" for phrase in trigger["phrases"]
                        if phrase != one["name"]}
        for intent, asking in ((self.with_yes, True), (self.without_yes, False)):
            chosen = [one for one in protocols if asks_first(one["steps"]) is asking]
            intent.patterns = name_patterns(
                [one["name"] for one in chosen],
                [phrase for phrase, name in self.phrases.items()
                 if any(one["name"] == name for one in chosen)])
            intent.compiled = [re.compile(pattern, re.IGNORECASE) for pattern in intent.patterns]

    def intents(self) -> list[Intent]:
        self.refresh_names()
        return [self.with_yes, self.without_yes, Intent(patterns=LIST_PATTERNS, handler=self.list_intent)]

    async def list_intent(self, match: IntentMatch) -> str:
        names = [one["name"] for one in self.all()]
        if not names:
            return NO_PROTOCOLS
        if len(names) == 1:
            return f"You have one protocol: {names[0]}."
        return f"You have {len(names)} protocols: {', '.join(names[:-1])} and {names[-1]}."

    def tools(self) -> list[Tool]:
        return [
            Tool(name="run",
                 description="Start one of the user's saved protocols by name. Use it when they "
                             "ask for one in other words than its exact name.",
                 input_schema=NAME_SCHEMA, handler=self.run_tool, risk="confirm", check_first=self.not_saved,
                 confirm_prompt="Start the {name} protocol?", no_question=self.runs_without_a_yes,
                 preview=lambda args: self.steps_text(args.get("name", ""))),
            Tool(name="save",
                 description="Save a protocol of your tools: a short name the user will say "
                             "(\"work mode\") and the steps to run in order. Each step is one of "
                             "your other tools by its full name with its arguments, e.g. "
                             "{\"tool\": \"system__open_app\", \"args\": {\"name\": \"Spotify\"}}. "
                             "Only tools that run without asking the user can be steps; every "
                             "step runs even if one fails. Saving under the name of one you saved "
                             "before replaces it.",
                 input_schema={"type": "object", "properties": {
                     "name": {"type": "string"}, "steps": STEPS_SCHEMA},
                     "required": ["name", "steps"]},
                 handler=self.save_tool, risk="confirm", check_first=self.cannot_save,
                 confirm_prompt="Save the protocol {name}?"),
            Tool(name="delete", description="Delete a saved protocol by name.",
                 input_schema=NAME_SCHEMA, handler=self.delete_tool, risk="confirm", check_first=self.not_saved,
                 confirm_prompt="Delete the protocol {name}?"),
            Tool(name="list", description="All saved protocols with their steps and schedules.",
                 input_schema={"type": "object", "properties": {}}, handler=self.list_tool),
            Tool(name="schedule",
                 description="Make a saved protocol run by itself at a time of day (\"every "
                             "weekday at 9, run work mode\"). time is 24-hour HH:MM. days: leave "
                             "it out for every day. Set time_sensitive for meeting prep or expiring reminders.",
                 input_schema={"type": "object", "properties": {
                     "name": {"type": "string"}, "time": {"type": "string"}, "days": DAYS_SCHEMA,
                     "time_sensitive": {"type": "boolean"}},
                     "required": ["name", "time"]},
                 handler=self.schedule_tool, risk="confirm", check_first=self.not_saved,
                 confirm_prompt="Schedule the {name} protocol for {time}?"),
            Tool(name="draft",
                 description="Make a protocol from the user's own sentence (\"make a protocol: "
                             "every weekday at 8, tell me the weather and open Outlook\"). "
                             "request: what the user asked, in their words. Our code checks the "
                             "draft; nothing is saved. Then tell the user in one sentence what "
                             "it does and call protocols__save_draft, which shows it and asks. "
                             "change: the name of a saved protocol, to change that one (\"also open "
                             "Spotify in my morning protocol\", \"run work at 8 instead\").",
                 input_schema={"type": "object", "properties": {
                     "request": {"type": "string"}, "change": {"type": "string"}}, "required": ["request"]},
                 handler=self.draft_tool),
            Tool(name="save_draft",
                 description="Save the protocol protocols__draft made or changed, after the user saw it. "
                             "name: leave it out to keep the draft's name.",
                 input_schema={"type": "object", "properties": {"name": {"type": "string"}}},
                 handler=self.save_draft_tool, risk="confirm",
                 check_first=lambda args: None if self.draft else NO_DRAFT,
                 confirm_prompt=lambda args: (f"Change the {self.draft['name']} protocol like this?"
                                              if self.draft and self.draft["change"] else "Save this protocol?"),
                 preview=self.draft_preview),
            Tool(name="undo_change",
                 description="Put a saved protocol back as it was before its last change.",
                 input_schema=NAME_SCHEMA, handler=self.undo_change_tool, risk="confirm",
                 check_first=self.nothing_to_undo,
                 confirm_prompt="Put the {name} protocol back as it was before the last change?",
                 preview=self.earlier_steps),
            Tool(name="templates",
                 description="The ready-made protocols the user can add: Morning, End of day, "
                             "Meeting prep, Important university email, with what each does.",
                 input_schema={"type": "object", "properties": {}}, handler=self.templates_tool),
            Tool(name="add_template",
                 description="Add a ready-made protocol as the user's own (they can change it "
                             "later on the Protocols page). template: its name from "
                             "protocols__templates. name: only to save it under another name. "
                             "from_domain: for the university email one, the university's email "
                             "domain, like student.unibuc.ro.",
                 input_schema={"type": "object", "properties": {
                     "template": {"type": "string"}, "name": {"type": "string"},
                     "from_domain": {"type": "string"}},
                     "required": ["template"]},
                 handler=self.add_template_tool, risk="confirm", check_first=self.no_such_template,
                 confirm_prompt="Add the {template} protocol?",
                 preview=self.template_preview),
            Tool(name="react",
                 description="Make a saved protocol start by itself when something happens. "
                             "source: email (a new email found by the watchers' search; match "
                             "from, from_domain, subject, important), calendar (a meeting soon; "
                             "minutes_before: at most that many minutes before it, title), idle "
                             "(state: away after 10 quiet minutes, or back), app (name like "
                             "chrome or code, state: opened or closed), job (a background job "
                             "ended; status, goal), weather (kind: rain). Text matches when it "
                             "is contained (any case). It runs at most once in 10 minutes; one "
                             "that uses the mouse, keyboard or a tool that asks starts only "
                             "after the user's yes. The event's fields are variables like "
                             "{event_subject} for its steps.",
                 input_schema={"type": "object", "properties": {
                     "name": {"type": "string"},
                     "source": {"type": "string", "enum": list(triggers.SOURCES)},
                     "match": {"type": "object"}},
                     "required": ["name", "source"]},
                 handler=self.react_tool, risk="confirm", check_first=self.not_saved,
                 confirm_prompt=lambda args: f"Start the {clean_name(args['name'])} protocol by itself " + triggers.event_text(
                     {"source": args.get("source"), "match": args.get("match") or {}}) + "?"),
            Tool(name="unschedule",
                 description="Stop a protocol from running by itself. time: only that schedule; "
                             "leave it out for all of them. events: true removes what starts it "
                             "on events instead.",
                 input_schema={"type": "object", "properties": {
                     "name": {"type": "string"}, "time": {"type": "string"},
                     "events": {"type": "boolean"}},
                     "required": ["name"]},
                 handler=self.unschedule_tool, risk="confirm", check_first=self.not_saved,
                 confirm_prompt="Stop the {name} protocol's schedule?"),
        ]

    def prompt_context(self) -> str:
        protocols = self.all()
        if not protocols:
            return ("The user has no saved protocols yet. They make them on the Protocols page "
                    "(Menu, Protocols), by showing Jarvis once with the recorder there, or you "
                    "save one of your tools with protocols__save, or add a ready-made one "
                    "(protocols__templates).")
        lines = []
        for one in protocols:
            when = [triggers.schedule_text(t) if t["kind"] == "schedule" else triggers.event_text(t)
                    for t in one["triggers"] if t["kind"] != "voice"]
            lines.append(one["name"] + (f" (runs by itself {', '.join(when)})" if when else ""))
        return ("Protocols the user saved (their own lists of steps on this PC): "
                f"{'; '.join(lines)}. Saying a name runs it without you; a short one answers "
                "\"<Name>: done.\" in your place, so that reply means the steps really ran.")

    @staticmethod
    def tool_steps(protocol: dict) -> list[dict] | None:
        """The steps as [{tool, args}] when it is only tools (one Claude can change), else None."""
        if all(step["do"] == "tool" for step in protocol["steps"]):
            return [{"tool": step["tool"], "args": step["args"]} for step in protocol["steps"]]
        return None

    def problem_with(self, steps: list) -> str | None:
        allowed = self.ctx.safe_tools() if self.ctx.safe_tools else {}
        for step in steps:
            tool = step.get("tool", "") if isinstance(step, dict) else ""
            if tool.startswith(("protocols__", "routines__")):
                return "A protocol can't run or change protocols this way."
            if tool not in allowed:
                return (f"{tool!r} can't be a step: it doesn't exist or it needs the user's "
                        "confirmation each time.")
        return None

    def not_saved(self, args: dict) -> str | None:
        """Before the question: is there a protocol with this name?"""
        if self.find(args["name"]):
            return None
        names = ", ".join(one["name"] for one in self.all()) or "none"
        return f"No protocol is called {clean_name(args['name'])!r}. Saved: {names}."

    def no_such_template(self, args: dict) -> str | None:
        if templates.find(args["template"]):
            return None
        names = ", ".join(one["title"] for one in templates.all_templates().values())
        return f"There is no such template. There are: {names}."

    def cannot_save(self, args: dict) -> str | None:
        name = clean_name(args["name"])
        if problem := self.problem_with(args.get("steps") or []):
            return problem
        before = self.find(name)
        if before and self.tool_steps(before) is None:
            return (f"The {name} protocol does more than tools. Change it with protocols__draft "
                    "(change: its name), or choose another name.")
        return None

    async def save_tool(self, args: dict) -> ToolResult:
        name, steps = clean_name(args["name"]), args.get("steps") or []
        if problem := self.cannot_save(args):
            return ToolResult(problem, is_error=True)
        before = self.find(name)
        whole = [{"do": "tool", "tool": step["tool"], "args": step.get("args") or {}}
                 for step in steps]
        extra = {"on_error": "skip"}
        old, offered_at = self.old_protocol
        if (old and time.monotonic() - offered_at < UNDO_WITHIN_SECS and old["name"] == name
                and self.tool_steps(old) == self.tool_steps({"steps": whole})):
            whole = old["steps"]
            extra = {key: old[key] for key in ("triggers", "inputs", "on_error")}
        try:
            self.save(name, whole, before and before["id"], extra, note="saved by Jarvis")
        except CantDo as problem:
            return ToolResult(str(problem), is_error=True)
        if before:
            await self.offer_old(before)
        else:
            await self.ctx.bus.publish("undoable", {
                "what": f"the protocol {name} is deleted", "tool": "protocols__delete",
                "args": {"name": name}})
        return ToolResult(f"Saved. It runs when the user says \"{name}\".")

    async def offer_old(self, old: dict):
        """ "Undo that" saves it again as it was (after a yes, like every save), with the
        schedules, phrases and step options that save_tool itself can't be told."""
        name, steps = old["name"], self.tool_steps(old)
        if steps:
            self.old_protocol = (old, time.monotonic())
            await self.ctx.bus.publish("undoable", {
                "what": f"the protocol {name} is as it was", "tool": "protocols__save",
                "args": {"name": name, "steps": steps}})

    async def delete_tool(self, args: dict) -> ToolResult:
        protocol = self.find(args["name"])
        if not protocol:
            return ToolResult("No protocol has that name.", is_error=True)
        self.delete(protocol["id"])
        await self.offer_old(protocol)
        return ToolResult("Deleted.")

    def delete_named(self, name: str):
        protocol = self.find(name)
        if protocol:
            self.delete(protocol["id"])

    async def list_tool(self, args: dict) -> ToolResult:
        lines = []
        for one in self.all():
            when = [triggers.schedule_text(t) if t["kind"] == "schedule" else triggers.event_text(t)
                    for t in one["triggers"] if t["kind"] != "voice"]
            lines.append(f"{one['name']}: " + "; ".join(describe(step, typed=False) for step in one["steps"])
                         + (f" (runs {', '.join(when)})" if when else ""))
        return ToolResult("\n".join(lines) or "No protocols saved.", untrusted=True)

    async def schedule_tool(self, args: dict) -> ToolResult:
        protocol = self.find(args["name"])
        if not protocol:
            return ToolResult(self.not_saved(args), is_error=True)
        trigger = {"kind": "schedule", "at": args["time"].strip(), "days": args.get("days")}
        if args.get("time_sensitive"):
            trigger["catch_up"] = "skip_and_tell"
        return self.add_trigger(protocol, trigger, "schedule added") or ToolResult(
            f"Scheduled {protocol['name']} for "
            f"{triggers.schedule_text(self.find(protocol['name'])['triggers'][-1])}. "
            "It only runs while Jarvis is open.")

    async def draft_tool(self, args: dict) -> ToolResult:
        """One Claude call writes it; our code checks it; a second call may fix what was wrong. With
        "change" it is a saved protocol, changed."""
        request = " ".join(str(args.get("request") or "").split())[:1000]
        if not request:
            return ToolResult("Say what the protocol should do.", is_error=True)
        old, own, now = None, [], None
        if args.get("change"):
            if problem := self.not_saved({"name": args["change"]}):
                return ToolResult(problem, is_error=True)
            old = self.find(args["change"])
            now = {"name": old["name"], "on_error": old["on_error"], "triggers": old["triggers"],
                   "steps": drafts.for_claude(old["steps"], own)}
        reason = self.ctx.pause_reason()
        if reason:
            return ToolResult(reason, is_error=True)
        tools = drafts.step_tools(self.ctx.agent_tools() if self.ctx.agent_tools else {})
        messages = [{"role": "user", "content": drafts.prompt_for(
            request, tools, [one["name"] for one in self.all()], now)}]
        problem = None
        for _ in range(2):
            try:
                reply = await llm.complete(
                    messages, system=drafts.SYSTEM, model=drafts.MODEL,
                    max_tokens=drafts.MAX_TOKENS, thinking={"type": "disabled"}, effort="low",
                    client=self.claude(), log_usage=self.ctx.log_usage)
            except llm.LLMError as error:
                return ToolResult(f"Claude didn't answer ({error.kind}).", is_error=True)
            try:
                self.draft = drafts.check(drafts.parse(reply.text), set(tools), own) | {"change": old and old["id"]}
                break
            except CantDo as wrong:
                problem = str(wrong)
                messages += [{"role": "assistant", "content": reply.text or "(nothing)"},
                             {"role": "user", "content": f"That draft can't be saved: {problem} "
                                                         "Send the whole JSON again, fixed."}]
        else:
            self.draft = None
            return ToolResult(f"I couldn't make a protocol that works: {problem}", is_error=True)
        words = "; ".join(f"{number}. {describe(step, typed=False)}"
                          for number, step in enumerate(self.draft["steps"], 1))
        starts = [triggers.schedule_text(t) if t["kind"] == "schedule" else triggers.event_text(t)
                  for t in self.draft["triggers"] if t["kind"] != "voice"]
        taken = " A protocol with this name exists: give another name when saving." \
            if not old and self.find(self.draft["name"]) else ""
        return ToolResult(f"{'Changed' if old else 'Draft'} {self.draft['name']!r}: {words}."
                          + (f" Runs by itself {', '.join(starts)}." if starts else "")
                          + (f" Note: {self.draft['note']}" if self.draft["note"] else "")
                          + taken + " Not saved yet.")

    def draft_preview(self, args: dict) -> str:
        if not self.draft:
            return ""
        lines = [f"{number}. {describe(step)}" for number, step in enumerate(self.draft["steps"], 1)]
        starts = [triggers.schedule_text(t) if t["kind"] == "schedule" else triggers.event_text(t)
                  for t in self.draft["triggers"] if t["kind"] != "voice"]
        return "\n".join([f"{args.get('name') or self.draft['name']}"
                          + (f" (runs {', '.join(starts)})" if starts else ""), *lines])

    async def save_draft_tool(self, args: dict) -> ToolResult:
        draft = self.draft
        if not draft:
            return ToolResult(NO_DRAFT, is_error=True)
        name = args.get("name") or draft["name"]
        try:
            self.save(name, draft["steps"], draft["change"], {"triggers": [
                trigger if trigger["kind"] != "voice" else trigger | {"phrases": trigger["phrases"][1:]}
                for trigger in draft["triggers"]], "on_error": draft["on_error"]},
                note="changed as you said" if draft["change"] else "made from your words")
        except CantDo as problem:
            return ToolResult(str(problem), is_error=True)
        self.draft = None
        name = clean_name(name)
        await self.ctx.bus.publish("undoable", {
            "what": f"the protocol {name} is as it was" if draft["change"] else f"the protocol {name} is deleted",
            "tool": "protocols__undo_change" if draft["change"] else "protocols__delete", "args": {"name": name}})
        if draft["change"]:
            return ToolResult(f"Changed {name}.")
        return ToolResult(f"Saved {name}. To change it, just say what should be different.")

    def version_before(self, name: str) -> dict | None:
        protocol = self.find(name)
        return next((one for one in self.versions(protocol["id"]) if one["version"] < protocol["version"]),
                    None) if protocol else None

    def nothing_to_undo(self, args: dict) -> str | None:
        return self.not_saved(args) or (None if self.version_before(args["name"])
                                        else "That protocol was never changed.")

    def earlier_steps(self, args: dict) -> str:
        before = self.version_before(args.get("name", ""))
        return "\n".join(f"{number}. {words}" for number, words in enumerate(before["words"], 1)) if before else ""

    async def undo_change_tool(self, args: dict) -> ToolResult:
        if problem := self.nothing_to_undo(args):
            return ToolResult(problem, is_error=True)
        protocol, before = self.find(args["name"]), self.version_before(args["name"])
        try:
            self.restore(protocol["id"], before["version"])
        except CantDo as problem:
            return ToolResult(str(problem), is_error=True)
        name = next(one["name"] for one in self.all() if one["id"] == protocol["id"])
        return ToolResult(f"{name} is as it was before.")

    async def templates_tool(self, args: dict) -> ToolResult:
        return ToolResult("\n".join(f"{one['title']}: {one['description']}"
                                    for one in templates.all_templates().values()))

    def template_preview(self, args: dict) -> str:
        found = templates.find(args.get("template", ""))
        if not found:
            return ""
        return found[1]["description"] + "\n" + "\n".join(
            f"{number}. {describe(step)}" for number, step in enumerate(found[1]["steps"], 1))

    async def add_template_tool(self, args: dict) -> ToolResult:
        """Saved as the user's own protocol; steps whose plugin is off are left out and said."""
        if problem := self.no_such_template(args):
            return ToolResult(problem, is_error=True)
        _, template = templates.find(args["template"])
        left_out: list[str] = []
        tools = set(self.ctx.agent_tools() if self.ctx.agent_tools else {})
        steps = templates.fit(template["steps"], tools, left_out)
        chosen = [trigger for trigger in template["triggers"] if trigger["kind"] != "voice"]
        if args.get("from_domain"):
            chosen = templates.with_domain(chosen, args["from_domain"])
        phrases = [phrase for trigger in template["triggers"] if trigger["kind"] == "voice"
                   for phrase in trigger["phrases"]]
        name = args.get("name") or template["name"]
        try:
            self.save(name, steps, extra={
                "triggers": ([{"kind": "voice", "phrases": phrases}] if phrases else []) + chosen,
                "on_error": template["on_error"]}, note=f"from the {template['title']} template")
        except CantDo as problem:
            return ToolResult(str(problem), is_error=True)
        saved = self.find(name)
        starts = [triggers.event_text(t) for t in saved["triggers"] if t["kind"] == "event"]
        said = (f"Added {saved['name']}"
                + (f"; it starts by itself {', '.join(starts)}" if starts else "")
                + (f"; also said as {', '.join(phrases)}" if phrases else "") + ".")
        if left_out:
            said += (" Left out because their plugin is off: "
                     + ", ".join(dict.fromkeys(left_out)) + ".")
        return ToolResult(said)

    async def react_tool(self, args: dict) -> ToolResult:
        protocol = self.find(args["name"])
        if not protocol:
            return ToolResult("No protocol has that name.", is_error=True)
        trigger = {"kind": "event", "source": args["source"], "match": args.get("match") or {}}
        return self.add_trigger(protocol, trigger, "event trigger added") or ToolResult(
            f"{protocol['name']} now starts {triggers.event_text(trigger)}. "
            "It only runs while Jarvis is open.")

    def add_trigger(self, protocol: dict, trigger: dict, note: str) -> ToolResult | None:
        """Saved as a new version; a ToolResult only when it can't be."""
        try:
            self.save(protocol["name"], protocol["steps"], protocol["id"],
                      {"triggers": [*protocol["triggers"], trigger]}, note=note)
        except CantDo as problem:
            return ToolResult(str(problem), is_error=True)
        return None

    async def unschedule_tool(self, args: dict) -> ToolResult:
        protocol = self.find(args["name"])
        if not protocol:
            return ToolResult("No protocol has that name.", is_error=True)
        wanted = triggers.CLOCK.fullmatch(str(args.get("time") or "").strip())
        if args.get("time") and not wanted:
            return ToolResult("time must look like 07:30.", is_error=True)
        clock = f"{int(wanted[1]):02d}:{wanted[2]}" if wanted else None
        kind = "event" if args.get("events") else "schedule"
        kept = [t for t in protocol["triggers"] if t["kind"] != kind
                or (kind == "schedule" and clock and t["at"] != clock)]
        if len(kept) == len(protocol["triggers"]):
            return ToolResult(f"It has no such {kind}.", is_error=True)
        self.save(protocol["name"], protocol["steps"], protocol["id"], {"triggers": kept},
                  note=f"{kind} removed")
        return ToolResult("Removed.")

    def overview(self) -> list[dict]:
        """Every protocol with its steps in plain words, for the My things page."""
        return [{"name": one["name"], "steps": one["words"]} for one in self.all()]

    async def import_routine(self, routine: dict):
        """A routine from the routines plugin becomes a protocol of tool steps (once, at start).
        Its schedules become schedule triggers. Sets routine["taken"] when it is saved."""
        name = clean_name(routine["name"])
        if self.find(name):
            name = f"{name} routine"
        schedules = [{"kind": "schedule", "at": f"{minutes // 60:02d}:{minutes % 60:02d}",
                      "days": days} for minutes, days in routine.get("schedules", [])]
        try:
            self.save(name, [{"do": "tool", "tool": step["tool"], "args": step.get("args") or {}}
                             for step in routine["steps"]], None,
                      {"on_error": "skip", "triggers": schedules}, note="was a routine")
        except CantDo as problem:
            self.ctx.log.warning(f"Routine {name} couldn't become a protocol: {problem}")
            return
        routine["taken"] = True

    def steps_text(self, name: str) -> str:
        protocol = self.find(name)
        if not protocol:
            return ""
        return "\n".join(f"{number}. {words}" for number, words in enumerate(protocol["words"], 1))

    async def start_intent(self, match: IntentMatch) -> str:
        if await pin_missing(self.ctx.bus, self.ctx.current_request()):
            return START_PROTOCOL
        said = triggers.phrase_of(match.groups["name"])
        return await self.run_and_tell(self.phrases.get(said, said), "voice")

    def runs_without_a_yes(self, args: dict) -> bool:
        """Said at the PC in other words than its name, one that only reads, speaks and opens things
        needs no question either: what sends or deletes in it asks by itself."""
        protocol = self.find(args.get("name", ""))
        return bool(protocol) and not self.acts_outward(protocol)

    def quick(self, protocol: dict) -> bool:
        """Only tools that need no yes and words: it runs at once and its report is the answer."""
        safe = self.ctx.safe_tools() if self.ctx.safe_tools else {}
        return all(step["do"] in QUICK_KINDS and not step.get("ask")
                   and (step["do"] not in TOOL_STEPS or TOOL_STEPS[step["do"]][0] in safe)
                   and (step["do"] != "tool" or step["tool"] in safe)
                   for step in protocol["steps"])

    async def run_and_tell(self, name: str, trigger: str = "window") -> str | None:
        """Start it; a quick one is waited for (a little) and its report is returned, so the
        answer says what really happened. None when there is no such protocol."""
        protocol = self.find(name)
        if not protocol:
            return None
        if not self.quick(protocol):
            return self.start(name, trigger)
        if self.is_running():
            return self.still_running()
        run = self.run_now = runner.Run(self, protocol, trigger, announce=False)
        self.running = asyncio.create_task(run.go())
        done, _ = await asyncio.wait({self.running}, timeout=QUICK_WAIT_SECS)
        if not done:
            run.announce = True
            return f"Still working on {protocol['name']}."
        return run.answer()

    async def run_tool(self, args: dict) -> ToolResult:
        if not self.find(args["name"]):
            names = ", ".join(one["name"] for one in self.all()) or "none"
            return ToolResult(f"There is no such protocol. Saved: {names}.", is_error=True)
        if self.quick(self.find(args["name"])):
            return ToolResult(await self.run_and_tell(args["name"], "voice"), untrusted=True)
        return ToolResult(f"{self.start(args['name'])} The app says it when it is done.")

    def start(self, name: str, trigger: str = "voice", test: bool = False,
              values: dict | None = None, ask_first: bool = False, why: str = "") -> str:
        """Begin in the background, so Jarvis can still be talked to. Returns what to say.
        test: only write down what the outward steps would do."""
        protocol = self.find(name)
        if not protocol:
            return "That protocol is gone."
        if self.is_running():
            return self.still_running()
        self.run_now = runner.Run(self, protocol, trigger, test, values, ask_first=ask_first, why=why)
        self.running = asyncio.create_task(self.run_now.go())
        return f"{'Testing' if test else 'Starting'} {protocol['name']}."

    def is_running(self) -> bool:
        return bool(self.running and not self.running.done())

    def still_running(self) -> str:
        """Only one runs at a time: which one it is, and how to end it."""
        name = self.run_now.protocol["name"]
        if self.run_now.work.status == "needs_you":
            return f"The {name} protocol is still waiting for your yes or no. Say “stop the protocol” to end it."
        return f"The {name} protocol is still running. Say “stop the protocol” to end it."

    async def may_close(self, question: dict):
        """Bus topic "may_close": an update waits, because a protocol doesn't go on after a restart."""
        if self.is_running():
            question["busy"].append("a protocol that is running")

    async def run(self, protocol: dict, trigger: str = "voice", test: bool = False,
                  values: dict | None = None, ask_first: bool = False) -> str:
        """Run it now; returns done, partial, failed or cancelled."""
        return await runner.Run(self, protocol, trigger, test, values, ask_first=ask_first).go()

    async def run_due(self, now: datetime):
        """Start what a schedule says is due, late ones as their catch-up rule allows, and tell
        once what was skipped. A protocol that is already running makes the schedule wait."""
        db = self.ctx.store
        skipped = []
        for protocol in self.all():
            for trigger in protocol["triggers"]:
                if trigger["kind"] != "schedule":
                    continue
                key = triggers.schedule_key(protocol["id"], trigger)
                row = db.execute("SELECT last_run FROM protocol_schedule_runs WHERE key=?",
                                 (key,)).fetchone()
                what, moment, older = triggers.due(trigger, row[0] if row else None, now)
                if what == "wait" or (what != "skip" and self.is_running()):
                    continue
                # Claim the slot before any asynchronous announcement can re-enter run_due.
                slot = moment.isoformat(timespec="minutes")
                if not db.execute("INSERT INTO protocol_schedule_runs VALUES (?, ?) ON CONFLICT(key) "
                                  "DO UPDATE SET last_run=excluded.last_run WHERE last_run < excluded.last_run",
                                  (key, slot)).rowcount:
                    continue
                if what == "late":
                    # Avoid replaying meeting prep after its live trigger or its meeting.
                    recent = db.execute("SELECT 1 FROM protocol_event_runs WHERE key LIKE ? AND at >= ? AND at <= ?",
                                        (f"{protocol['id']}|%", now.timestamp() - triggers.RATE_LIMIT_SECS,
                                         now.timestamp())).fetchone()
                    if recent or any(t.get("source") == "calendar" for t in protocol["triggers"]):
                        what = "skip"
                missed = older + ([moment] if what == "skip" else [])
                if triggers.tells(trigger):
                    skipped += [f"{protocol['name']} at {when:%a %H:%M}" for when in missed]
                if what != "skip":
                    self.start(protocol["name"], "schedule", ask_first=asks_first(protocol["steps"]))
                if what == "late":
                    await self.ctx.bus.publish("announce", "Late (Jarvis was asleep or closed): "
                                                           f"starting {protocol['name']}.")
        if skipped:
            await self.ctx.bus.publish("announce", "While Jarvis was asleep or closed I skipped: "
                                                   + ", ".join(skipped[-5:]) + ".")

    def acts_outward(self, protocol: dict) -> bool:
        """Whether an event may only start it after a yes: the mouse or keyboard, n8n, a job,
        another protocol, or a tool that isn't "safe"."""
        safe = self.ctx.safe_tools() if self.ctx.safe_tools else {}
        return asks_first(protocol["steps"]) or any(
            step["do"] in OUTWARD_KINDS or (step["do"] == "tool" and step["tool"] not in safe)
            for step in flat(protocol["steps"]))

    async def on_event(self, event: dict):
        """Something happened: start every protocol whose event trigger fits it."""
        source = event.get("source") if isinstance(event, dict) else None
        data = event.get("data") if isinstance(event, dict) else None
        if source not in triggers.SOURCES or not isinstance(data, dict):
            return
        for protocol in self.all():
            for trigger in protocol["triggers"]:
                if (trigger["kind"] == "event" and trigger["source"] == source
                        and triggers.matches(trigger["match"], data)):
                    self.fire(protocol, trigger, data)

    def fire(self, protocol: dict, trigger: dict, data: dict, now: float | None = None) -> bool:
        """Start it unless the rate limit or an earlier run for the same thing says no. While
        another protocol runs, the event waits. True when it started."""
        now = time.time() if now is None else now
        db = self.ctx.store
        key = f"{protocol['id']}|{triggers.thing_key(trigger)}"
        thing = f"{key}|{data['key']}" if data.get("key") else None
        if thing and db.execute("SELECT 1 FROM protocol_event_runs WHERE key=?",
                                (thing,)).fetchone():
            return False
        last = db.execute("SELECT at FROM protocol_event_runs WHERE key=?", (key,)).fetchone()
        if last and now - last[0] < triggers.RATE_LIMIT_SECS:
            self.ctx.log.info(f"Protocol {protocol['name']}: event skipped (it ran less than "
                              "10 minutes ago).")
            if thing and trigger["source"] == "job":  # a job ends once; marking it done later is no new end
                db.execute("INSERT OR REPLACE INTO protocol_event_runs VALUES (?, ?)", (thing, now))
            return False
        if self.is_running():
            if len(self.waiting) < MAX_WAITING and all(one[1] != key for one in self.waiting):
                self.waiting.append((now, key, {"id": protocol["id"], "trigger": trigger,
                                                "data": data}))
            return False
        self.start(protocol["name"], "event", values=triggers.event_values(data),
                   ask_first=self.acts_outward(protocol),
                   why=triggers.WHY[trigger["source"]].format(name=protocol["name"]))
        for done in (key, thing):
            if done:
                db.execute("INSERT OR REPLACE INTO protocol_event_runs VALUES (?, ?)", (done, now))
        return True

    async def on_work(self, job: dict):
        """A background job ended: an event for protocols that wait for one."""
        if (isinstance(job, dict) and str(job.get("id", "")).startswith("task-")
                and job.get("status") in JOB_ENDS):
            await self.on_event({"source": "job", "data": {
                "status": job["status"], "goal": str(job.get("goal") or ""), "key": job["id"]}})

    @staticmethod
    def programs_now() -> set[str] | None:
        """The programs that have a window open ("chrome", "code"); None off Windows."""
        if sys.platform != "win32":
            return None
        return {program for _, _, program in open_windows()}

    async def watch_pc(self):
        """Every 10 s: apps opened or closed, the user away or back (only while a protocol
        waits for that), and events that waited for another protocol to end."""
        sources = {trigger["source"] for protocol in self.all()
                   for trigger in protocol["triggers"] if trigger["kind"] == "event"}
        if "app" in sources:
            await self.watch_apps(self.programs_now())
        else:
            self.programs = None
        if "idle" in sources:
            await self.watch_idle(seconds_since_input())
        else:
            self.away = None
        await self.start_waiting()

    async def watch_apps(self, programs: set[str] | None):
        """The first look only remembers what is open."""
        if programs is None:
            return
        before, self.programs = self.programs, programs
        if before is None:
            return
        for name in sorted(programs - before):
            await self.on_event({"source": "app", "data": {"name": name, "state": "opened"}})
        for name in sorted(before - programs):
            await self.on_event({"source": "app", "data": {"name": name, "state": "closed"}})

    async def watch_idle(self, idle_secs: float, now: float | None = None):
        """ "away" after 10 minutes without a key press or mouse move, "back" at the next one.
        The first look only remembers which it is."""
        now = time.time() if now is None else now
        away = idle_secs >= AWAY_SECS
        before, self.away = self.away, away
        if away and before is not True:
            self.away_since = now - idle_secs
        if before is None or before == away:
            return
        if away:
            await self.on_event({"source": "idle", "data": {"state": "away"}})
        else:
            minutes = max(1, round((now - self.away_since) / 60))
            await self.on_event({"source": "idle", "data": {"state": "back", "minutes": minutes}})

    async def start_waiting(self, now: float | None = None):
        """The oldest waiting event whose protocol and trigger still exist, once nothing runs."""
        now = time.time() if now is None else now
        self.waiting = [one for one in self.waiting if now - one[0] < WAITING_SECS]
        while self.waiting and not self.is_running():
            _, _, wait = self.waiting.pop(0)
            protocol = next((one for one in self.all() if one["id"] == wait["id"]), None)
            if protocol and wait["trigger"] in protocol["triggers"]:
                self.fire(protocol, wait["trigger"], wait["data"], now)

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
