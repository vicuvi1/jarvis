"""Phone calls Jarvis makes for the user ("call the dentist and bring me the options").

Claude drafts a plan with calls__plan (safe): our code checks the number (full international
form, never emergency or premium-rate numbers), fills in safe limits and keeps it. Only
calls__place (confirm, the whole plan on the yes card, through the action journal so a retry
never dials twice) dials. One call at a time (resource "phone_line"), at most N a day and a
monthly cost cap. The call itself runs in voice/call_pipeline.py (bus topic "call_start");
this plugin keeps the card in the window, the table `calls`, the transcript (`call_turns`,
kept 30 days, never audio) and the summary, whose times our code checks against the options
recorded during the call. The other direction, the user calling Jarvis from their own
mobile, is inbound.py.

A call goes by phone, or free through WhatsApp or Viber on this PC (`via` in the plan). Real phone
calls need Telnyx (setting `provider`); calls in an app need the app and VB-CABLE, and apps.py
presses the buttons. Both keep the same rules: the plan, the yes, the guard, the limits.
"""
import asyncio
import ctypes
import json
import sys
import time

from brain.calls import CallSession, PlanError, make_plan, plan_preview, status_of, summarize
from core import llm
from core.alerts import Alert
from core.approvals import new_id
from core.loops import spawn
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.receipts import receipt
from core.resources import busy, hold
from core.work import Work
from plugins.calls import apps, telnyx
from plugins.calls.inbound import Inbound
from voice.app_audio import put_back_leftover

NO_PROVIDER = ("Real phone calls need a phone provider. Jarvis uses Telnyx: about one dollar a "
               "month for a number plus about a cent a minute. Make an account, buy a number, "
               "and enter the API key, connection id and number in the calls settings. The "
               "audio comes in through Tailscale Funnel. Calls on WhatsApp and Viber are free and "
               "work without all this.")
WHICH_WAY = ("Phone calls aren't set up, but WhatsApp and Viber work (free). Ask the user which of the "
             "two, then call this again with via.")
NO_NUMBER = ("I don't know {name}'s number yet. Ask the user for it. I'll remember it "
             "for the next call.")
MIC_NOT_USED = ("{app} didn't take my voice, so they couldn't hear me and I hung up. In {app}'s settings, "
                "under audio, choose the default microphone (or \"CABLE Output\") and ask me again.")
STILL_ON = "I couldn't end the call in {app}. Please hang up there yourself."
NOT_TO_MOBILE = "A {app} call can't be passed to your phone. Say \"hang up\" to end it."
NO_FUNNEL = ("Calls need this PC's public Tailscale Funnel name in the calls settings, and "
             "`tailscale funnel --bg --https=8443 http://127.0.0.1:{port}` run once.")
TOO_LATE = "The call didn't start in time."
BUSY = "I'm already on a call. Say \"hang up\" or wait until it ends."
DAY_CAP = "That's the {count} calls allowed today. Ask me again tomorrow, or raise the limit in the calls settings."
MONTH_CAP = "This month's calls have cost about ${spent:.2f}, the limit is ${cap:.0f}. No call made."
NOT_CALLING = "I'm not on a call."
STEPS_SHOWN = 14
DIAL_WAIT_SECS = 30
APP_DIAL_WAIT_SECS = 120  # starting the app, opening the chat, making sure it is the right one
WATCH_EVERY_SECS = 1.0
MISSED_LOOKS = 3
VOICE_WAIT_SECS = 6
NO_VOICE = "the app didn't use my voice"
KEEP_DAYS_DEFAULT = 30


def home_region() -> str:
    """The country Windows is set to ("MD"), or "" on other systems."""
    if sys.platform != "win32":
        return ""
    name = ctypes.create_unicode_buffer(16)
    return name.value if ctypes.windll.kernel32.GetUserDefaultGeoName(name, len(name)) else ""


def plan_row(row) -> dict | None:
    return json.loads(row[0]) if row else None


class CallsPlugin(BasePlugin):
    """Plans, approves and keeps calls; the call's audio runs in voice/call_pipeline.py."""

    async def setup(self):
        db = self.ctx.store
        db.execute("CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, plan TEXT, request_id TEXT, "
                   "created REAL, started REAL, ended REAL, status TEXT, provider_call_id TEXT, "
                   "cost REAL, summary TEXT, options TEXT, how_ended TEXT)")
        if "inbound" not in [column[1] for column in db.execute("PRAGMA table_info(calls)")]:
            db.execute("ALTER TABLE calls ADD COLUMN inbound INTEGER DEFAULT 0")  # 1: the user called Jarvis
        db.execute("CREATE TABLE IF NOT EXISTS call_turns (call_id TEXT, at REAL, who TEXT, text TEXT)")
        db.execute("UPDATE calls SET status='uncertain', how_ended='Jarvis closed during the call' "
                   "WHERE status IN ('dialling','talking')")
        self.forget_old()
        self.client = llm.claude_client(timeout=30)
        self.session: CallSession | None = None
        self.call_id = ""
        self.provider_id = ""
        self.work: Work | None = None
        self.waiting: asyncio.Future | None = None
        self.handed_over = False
        self.talking = False
        self.line: apps.AppLine | None = None
        self.stop_may_close = self.ctx.bus.subscribe("may_close", self.may_close)
        self.inbound = Inbound(self)
        await self.inbound.apply()
        spawn(asyncio.to_thread(put_back_leftover), "microphone of a call that broke off")

    async def teardown(self):
        self.stop_may_close()
        await self.inbound.teardown()

    async def on_settings_changed(self, key: str, value):
        await self.inbound.apply()

    def problem(self) -> str | None:
        """What is still missing before the user can call Jarvis, when that is switched on."""
        return self.inbound.trouble or None

    async def may_close(self, question: dict):
        """Bus topic "may_close": an update waits until a call is over."""
        if self.session or self.inbound.call or busy("phone_line"):
            question["busy"].append("a phone call")

    def forget_old(self):
        days = self.ctx.settings.get("keep_transcripts_days")
        days = KEEP_DAYS_DEFAULT if days is None else int(days)
        self.ctx.store.execute("DELETE FROM call_turns WHERE at < ?", (time.time() - days * 86400,))

    def user(self) -> str:
        return str(self.ctx.settings.get("your_name") or "").strip() or "my user"

    def key(self) -> str:
        return str(self.ctx.settings.get("telnyx_api_key") or "").strip()

    def not_ready(self) -> str | None:
        """Calls work with a phone provider or, for free, with WhatsApp or Viber on this PC."""
        if (self.ctx.settings.get("provider") or "off") != "off" or any(map(apps.installed, apps.APPS)):
            return None
        return NO_PROVIDER

    async def test_connection(self) -> str | None:
        """Everything a call needs, without ringing anybody."""
        if problem := self.not_ready() or self.problem():
            return problem
        if self.phone_works():
            return None
        problems = [await asyncio.to_thread(apps.not_possible, app) for app in apps.APPS if apps.installed(app)]
        return None if "" in problems else problems[0]

    # What Claude can call

    def tools(self) -> list[Tool]:
        plan_schema = {"type": "object", "properties": {
            "to": {"type": "object", "properties": {
                "name": {"type": "string"},
                "number": {"type": "string", "description": (
                    "As the user said it; a number from their own country needs no country code. "
                    "Leave it out if you don't know it: numbers called before are "
                    "found by name. Never guess one.")}}},
            "via": {"type": "string", "enum": ["phone", "whatsapp", "viber"], "description": (
                "What the user said: \"on WhatsApp\", \"on Viber\" (both free), else phone")},
            "objective": {"type": "string", "description": "In the language of the call: it is read out"},
            "may_commit": {"type": "boolean", "description": "true only if the user said to book/agree on this call"},
            "limits": {"type": "object", "properties": {
                "from": {"type": "string", "description": "YYYY-MM-DD"}, "to": {"type": "string"},
                "after": {"type": "string", "description": "HH:MM"}, "before": {"type": "string"},
                "not": {"type": "array", "items": {"type": "string"}, "description": "weekdays"},
                "max_price": {"type": "number"}}},
            "facts_allowed": {"type": "array", "items": {"type": "string"}},
            "facts_forbidden": {"type": "array", "items": {"type": "string"}},
            "language": {"type": "string", "description": "en or ro"},
            "source": {"type": "string", "description": "Where the number came from"}},
            "required": ["to", "objective"]}
        return [
            Tool(name="plan", description=(
                "Step 1 of a call for the user, by phone, on WhatsApp or on Viber: Jarvis speaks to the "
                "person itself. Draft the call (who, number, objective, limits, what may be said). "
                "Returns a plan id and the plan; then call calls__place with it, which asks the user. "
                "Never for emergency numbers."),
                input_schema=plan_schema, handler=self.plan_tool),
            Tool(name="place", description="Step 2: dial a planned call (asks the user first).",
                 input_schema={"type": "object", "properties": {"plan_id": {"type": "string"}},
                               "required": ["plan_id"]},
                 handler=self.place_tool, risk="confirm",
                 check_first=self.cannot_place, confirm_prompt=self.question, preview=self.preview,
                 check=self.check_placed),
            Tool(name="hang_up", description="End the call Jarvis is on now.",
                 input_schema={"type": "object", "properties": {}}, handler=self.hang_up_tool),
            Tool(name="tell", description=("Pass the user's words to the call in progress: an answer "
                                           "to its question or a new instruction."),
                 input_schema={"type": "object", "properties": {"text": {"type": "string"}},
                               "required": ["text"]}, handler=self.tell_tool),
            Tool(name="transfer", description="Hand the call in progress to the user's own mobile.",
                 input_schema={"type": "object", "properties": {}}, handler=self.transfer_tool),
            Tool(name="recent", description="The last calls Jarvis made, with their summaries.",
                 input_schema={"type": "object", "properties": {}}, handler=self.recent_tool),
        ]

    def intents(self) -> list[Intent]:
        return [Intent([r"(hang up|end the call|stop the call)( now)?( please)?"], self.hang_up_intent,
                       examples=["hang up"])]

    async def hang_up_intent(self, match: IntentMatch) -> str | None:
        if not self.session:
            return None
        return (await self.hang_up_tool({})).content

    # Planning

    def phone_works(self) -> bool:
        return self.ctx.settings.get("provider") == "telnyx" and bool(self.key())

    def earlier_plans(self) -> list[dict]:
        """The plans the user said yes to, the last one first. One that didn't get through ("failed")
        counts too, after those that did: the number was right."""
        rows = self.ctx.store.execute("SELECT plan FROM calls WHERE started IS NOT NULL OR status = 'failed' "
                                      "ORDER BY started IS NULL, started DESC, created DESC")
        return [json.loads(plan) for (plan,) in rows]

    def plans_for(self, name: str) -> list[dict]:
        return [plan for plan in self.earlier_plans()
                if name and str((plan.get("to") or {}).get("name", "")).casefold() == name.casefold()]

    def known_number(self, name: str) -> str:
        """The number of the last call to somebody with this name, or ""."""
        return next((plan["to"].get("number", "") for plan in self.plans_for(name)), "")

    def free_app(self, name: str) -> str:
        """Without a phone provider a call goes through WhatsApp or Viber: the one used last for this
        person, else the one used last at all, else the only one on this PC. "" when the user has to
        say which. The question names it, so a no is enough to change it."""
        here = [app for app in apps.APPS if apps.installed(app)]
        used = [plan.get("via") for plan in [*self.plans_for(name), *self.earlier_plans()] if plan.get("via") in here]
        return used[0] if used else here[0] if len(here) == 1 else ""

    async def plan_tool(self, args: dict) -> ToolResult:
        if str(args.get("via") or "phone") == "phone" and not self.phone_works():
            app = self.free_app(str((args.get("to") or {}).get("name") or "").strip())
            if not app:
                return ToolResult(WHICH_WAY, is_error=True, reason="not_set_up")
            args = args | {"via": app}
        to = dict(args.get("to") or {})
        if not to.get("number"):
            name = str(to.get("name") or "").strip()
            to["number"] = self.known_number(name)
            if not to["number"]:
                return ToolResult(NO_NUMBER.format(name=name or "that person"), is_error=True)
            args = args | {"to": to, "source": "your last call to them"}
        try:
            plan = make_plan(args, user=self.user(),
                             max_minutes=int(self.ctx.settings.get("max_minutes")),
                             may_commit_allowed=True, region=home_region())
        except PlanError as problem:
            return ToolResult(str(problem), is_error=True)
        plan_id = new_id()
        request = self.ctx.current_request() if self.ctx.current_request else {}
        self.ctx.store.execute("INSERT INTO calls (id, plan, request_id, created, status) VALUES (?, ?, ?, ?, 'planned')",
                               (plan_id, json.dumps(plan, ensure_ascii=False),
                                (request or {}).get("request_id", ""), time.time()))
        return ToolResult(
            f"Plan {plan_id} ready. Call calls__place with plan_id {plan_id} right now — "
            "calls__place handles user confirmation automatically; do NOT ask the user to confirm "
            f"in chat first.\nThe user sees:\n{plan_preview(plan)}"
        )

    def plan(self, plan_id: str) -> dict | None:
        return plan_row(self.ctx.store.execute("SELECT plan FROM calls WHERE id=?", (plan_id,)).fetchone())

    def question(self, args: dict) -> str:
        """ "Call Ana on Viber?": who and which way; the card shows the whole plan."""
        plan = self.plan(str(args.get("plan_id") or ""))
        if not plan:
            return "Shall I make this call?"
        app = apps.APPS.get(plan.get("via", ""))
        return f"Call {plan['to']['name']}{f' on {app}' if app else ''}?"

    def preview(self, args: dict) -> str:
        plan = self.plan(str(args.get("plan_id") or ""))
        return plan_preview(plan) if plan else "Unknown call plan."

    async def check_placed(self, args: dict) -> dict | None:
        row = self.ctx.store.execute("SELECT provider_call_id, plan FROM calls WHERE id=?",
                                     (str(args.get("plan_id") or ""),)).fetchone()
        if row and row[0]:
            return receipt("call_placed", row[0], f"Call to {json.loads(row[1])['to']['name']}", True)
        return None

    # Limits

    def calls_since(self, since: float) -> tuple[int, float]:
        """How many calls Jarvis made since then, and what all calls cost (those to Jarvis too)."""
        row = self.ctx.store.execute("SELECT COALESCE(SUM(inbound = 0), 0), COALESCE(SUM(cost), 0) FROM calls "
                                     "WHERE started >= ?", (since,)).fetchone()
        return int(row[0]), float(row[1])

    def over_limit(self, free: bool, inbound: bool = False) -> str | None:
        """Why no call can start now. "Calls per day" is for the calls Jarvis makes; a call the user
        makes to Jarvis (inbound) is held only by the month's cost."""
        now = time.localtime()
        day_start = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
        month_start = time.mktime((now.tm_year, now.tm_mon, 1, 0, 0, 0, 0, 0, -1))
        per_day = int(self.ctx.settings.get("calls_per_day"))
        if not inbound and self.calls_since(day_start)[0] >= per_day:
            return DAY_CAP.format(count=per_day)
        if free:
            return None
        cap = float(self.ctx.settings.get("monthly_dollars"))
        spent = self.calls_since(month_start)[1]
        if spent >= cap:
            return MONTH_CAP.format(spent=spent, cap=cap)
        return None

    # Dialling

    async def cannot_place(self, args: dict) -> str | None:
        """Everything that can be known before the phone rings, so the user is only asked about a
        call that can happen: the plan, the line, the limits, and the app with the cable for my voice."""
        plan_id = str(args.get("plan_id") or "")
        plan = self.plan(plan_id)
        if not plan:
            return "There's no such call plan. Make one with calls__plan."
        status = self.ctx.store.execute("SELECT status FROM calls WHERE id=?", (plan_id,)).fetchone()[0]
        if status == "dialling":
            return "That call is already connecting — wait a moment for it to finish."
        if status != "planned":
            return f"That call was already made ({status})."
        if self.session or busy("phone_line"):
            return BUSY
        app = plan.get("via", "phone")
        if app in apps.LINES:
            return self.over_limit(free=True) or await asyncio.to_thread(apps.not_possible, app)
        if not self.phone_works():
            return NO_PROVIDER
        if not str(self.ctx.settings.get("funnel_host") or "").strip():
            return NO_FUNNEL.format(port=int(self.ctx.settings.get("port")))
        return self.over_limit(free=False)

    async def place_tool(self, args: dict) -> ToolResult:
        if problem := await self.cannot_place(args):
            return ToolResult(problem, is_error=True)
        plan_id = str(args["plan_id"])
        plan = self.plan(plan_id)
        app = plan.get("via", "phone")
        in_app = app in apps.LINES
        call = {"stt": self.ctx.settings.get("stt"), "tts": "piper", "language": plan["language"]}
        if in_app:
            call |= {"app": app, "answered": asyncio.Event(), "gone": asyncio.Event()}
        else:
            host = str(self.ctx.settings.get("funnel_host") or "").strip()
            port = int(self.ctx.settings.get("port"))
            call |= {"host": "127.0.0.1", "port": port, "public_url": f"wss://{host}:8443/", "check_id": True}
        dialled: asyncio.Future = asyncio.get_running_loop().create_future()
        spawn(self.run(plan_id, plan, call, dialled), "phone call")
        try:
            provider_id = await asyncio.wait_for(asyncio.shield(dialled),
                                                 APP_DIAL_WAIT_SECS if in_app else DIAL_WAIT_SECS)
        except TimeoutError:
            dialled.cancel()  # the call looks at this right before it dials or presses the button
            return ToolResult(TOO_LATE, is_error=True)
        except (telnyx.ProviderError, apps.CallProblem) as problem:
            unsure = getattr(problem, "started", False)
            return ToolResult(str(problem), is_error=True, transient=unsure,
                              reason="unknown_outcome" if unsure else "")
        where = f" on {apps.APPS[app]}" if in_app else ""
        return ToolResult(f"Calling {plan['to']['name']}{where} now. I'll tell you what they said.",
                          receipt=receipt("call_placed", provider_id, f"Call to {plan['to']['name']}", True))

    async def dial(self, plan: dict, call: dict) -> str:
        """The provider's REST call; tests replace it."""
        return await telnyx.place(self.key(), str(self.ctx.settings.get("telnyx_connection_id") or ""),
                                  str(self.ctx.settings.get("from_number") or ""), plan["to"]["number"],
                                  call["public_url"])

    async def run(self, plan_id: str, plan: dict, call: dict, dialled: asyncio.Future):
        """The whole call, holding the phone line: start the pipeline, dial, wait for the end."""
        async with hold("phone_line", f"call to {plan['to']['name']}"):
            self.call_id = plan_id
            self.handed_over = False
            self.talking = False
            in_app = bool(call.get("app"))
            self.session = CallSession(plan=plan, user=self.user(), ask_user=self.ask_user,
                                       press=None if in_app else self.press, client=self.client,
                                       log_usage=self.ctx.log_usage)
            self.work = Work("background", f"Call {plan['to']['name']}: {plan['objective']}")
            self.step("Dialling", plan["to"]["number"])
            if in_app:
                await self.run_in_app(plan_id, plan, call, dialled)
            else:
                await self.run_by_phone(plan_id, plan, call, dialled)

    async def open_line(self, call: dict) -> asyncio.Future:
        """Ask the engine for the call's own voice pipeline. The future gives the session at the end."""
        ready = asyncio.Event()
        finished: asyncio.Future = asyncio.get_running_loop().create_future()
        event = {"call": call, "session": self.session, "events": self.on_event,
                 "ready": ready, "done": finished, "accepted": False}
        await self.ctx.bus.publish("call_start", event)
        if not event["accepted"]:
            raise apps.CallProblem("The voice engine isn't running, so I can't call.")
        await ready.wait()
        if finished.done():
            raise apps.CallProblem(event.get("problem") or "I couldn't start my voice for the call, so I didn't call.")
        return finished

    def note_dialled(self, plan_id: str, call_id: str):
        """Kept so that a retry never dials twice (check_placed)."""
        self.ctx.store.execute("UPDATE calls SET status='dialling', started=?, provider_call_id=? WHERE id=?",
                               (time.time(), call_id, plan_id))

    async def run_by_phone(self, plan_id: str, plan: dict, call: dict, dialled: asyncio.Future):
        try:
            finished = await self.open_line(call)
        except apps.CallProblem as problem:
            if not dialled.done():
                dialled.set_exception(problem)
            return await self.close("failed", str(problem))
        try:
            if dialled.cancelled():
                raise telnyx.ProviderError(TOO_LATE)
            self.provider_id = await self.dial(plan, call)
        except telnyx.ProviderError as problem:
            if not dialled.done():
                dialled.set_exception(problem)
            self.session.ended = "dial failed"
            await finished
            return await self.close("failed", str(problem))
        call["call_control_id"] = self.provider_id
        self.note_dialled(plan_id, self.provider_id)
        if not dialled.done():
            dialled.set_result(self.provider_id)
        await self.publish_work()
        await self.ended(await finished)

    async def run_in_app(self, plan_id: str, plan: dict, call: dict, dialled: asyncio.Future):
        """A call through WhatsApp or Viber: the app rings and carries the sound, we press its
        buttons and watch its window."""
        line = self.line = apps.LINES[call["app"]]()
        finished = None
        noted = False
        try:
            await line.do(line.prepare)
            call["process_id"] = line.process_id
            finished = await self.open_line(call)
            async with hold("hands", f"call to {plan['to']['name']}"):
                if dialled.cancelled():
                    raise apps.CallProblem(TOO_LATE)
                if finished.done():
                    raise apps.CallProblem("You hung up before it rang.")
                self.note_dialled(plan_id, f"{call['app']}:{plan_id}")
                noted = True
                await line.do(line.call, plan["to"]["number"])
            if not dialled.done():
                dialled.set_result(f"{call['app']}:{plan_id}")
            await self.publish_work()
            watcher = spawn(self.watch_app(line, call), "call in an app")
            session = await finished
            watcher.cancel()
        except Exception as error:
            if not isinstance(error, apps.CallProblem):
                self.ctx.log.exception("The call in an app broke off")
                error = apps.CallProblem(f"Something went wrong in {line.app}. Please look there.", started=noted)
            if noted and not error.started:  # nothing was pressed, so the plan may be tried again
                self.ctx.store.execute("UPDATE calls SET started=NULL, provider_call_id=NULL WHERE id=?",
                                       (plan_id,))
            if not dialled.done():
                dialled.set_exception(error)
            self.session.ended = self.session.ended or "dial failed"
            call["gone"].set()
            if finished:
                await finished
            await self.leave(line)
            return await self.close("uncertain" if error.started else "failed", str(error))
        await self.leave(line)
        await self.ended(session)

    async def leave(self, line: apps.AppLine):
        """The call is over in the app too, and the app has its own microphone back."""
        try:
            over = await line.do(line.hang_up)
        except Exception:
            self.ctx.log.exception("Couldn't hang up")
            over = False
        await line.do(line.close)
        self.line = None
        if not over:
            await self.ctx.bus.publish("announce", Alert(STILL_ON.format(app=line.app), "error"))

    async def watch_app(self, line: apps.AppLine, call: dict):
        """Tell the pipeline when they pick up and when the call is gone, and make sure that the app
        really takes Jarvis's voice: without it the other side would hear nothing."""
        misses = 0
        silent_since = None
        heard = False
        while misses < MISSED_LOOKS:
            await asyncio.sleep(WATCH_EVERY_SECS)
            try:
                state = await line.do(line.state)
                if state != "ended" and not heard:
                    await line.do(line.give_voice)
            except Exception:
                self.ctx.log.exception(f"Couldn't look at the call in {line.app}")
                state = "ended"
            misses = misses + 1 if state == "ended" else 0
            if state == "talking":
                call["answered"].set()
            if misses or heard or not self.talking:
                continue
            silent_since = silent_since or time.monotonic()
            heard = await line.do(line.hears_jarvis)
            if not heard and time.monotonic() - silent_since > VOICE_WAIT_SECS:
                self.session.ended = NO_VOICE
                break
        call["gone"].set()

    async def press(self, keys: str):
        if self.provider_id and self.key():
            try:
                await telnyx.send_dtmf(self.key(), self.provider_id, keys)
            except telnyx.ProviderError as problem:
                self.ctx.log.warning(f"Keys not sent: {problem}")

    async def ask_user(self, question: str) -> str:
        """The call needs something only the user knows: ask, wait up to a minute for "tell"."""
        self.waiting = asyncio.get_running_loop().create_future()
        self.step("Asks you", question, "asking")
        await self.publish_work()
        await self.ctx.bus.publish("announce", Alert(
            f"The call asks: {question} Answer with \"tell the call\" and your answer.", "approval"))
        try:
            return await asyncio.wait_for(self.waiting, 60)
        except TimeoutError:
            return ""
        finally:
            self.waiting = None

    # During the call

    def step(self, title: str, detail: str, status: str = "ok"):
        if not self.work:
            return
        self.work.steps.append({"id": f"s{len(self.work.steps)}", "title": title, "detail": detail[:200],
                                "status": status, "started": time.time(), "secs": 0})
        self.work.steps = self.work.steps[-STEPS_SHOWN:]
        if status == "asking":
            self.work.status = "needs_you"

    async def on_event(self, kind: str, data: dict):
        """From the call pipeline: a turn said, the line connected."""
        if kind == "turn":
            who = {"them": "Them", "jarvis": "Jarvis"}.get(data["who"], data["who"])
            self.step(who, data["text"])
            self.ctx.store.execute("INSERT INTO call_turns VALUES (?, ?, ?, ?)",
                                   (self.call_id, time.time(), data["who"], data["text"]))
            if self.session:
                self.work.plan = [{"text": f"{o['day']} {o['time']} {o['price']}".strip()
                                   + ("" if o["fits"] else " (doesn't fit)"), "done": o["fits"]}
                                  for o in self.session.options]
        elif kind == "status" and data.get("status") == "talking":
            self.talking = True
            self.ctx.store.execute("UPDATE calls SET status='talking' WHERE id=?", (self.call_id,))
            self.step("Answered", "")
        elif kind == "handover":
            await self.hand_over()
        await self.publish_work()

    async def publish_work(self):
        if self.work:
            await self.ctx.bus.publish("work", self.work.snapshot())

    async def hang_up_tool(self, args: dict) -> ToolResult:
        if not self.session:
            return ToolResult(NOT_CALLING)
        self.session.ended = "hung up by you"
        return ToolResult("Hanging up.")

    async def tell_tool(self, args: dict) -> ToolResult:
        text = str(args.get("text") or "").strip()[:300]
        if not self.session:
            return ToolResult(NOT_CALLING)
        if self.waiting and not self.waiting.done():
            self.waiting.set_result(text)
            if self.work:
                self.work.status = "working"
            return ToolResult("Passed on.")
        self.session.messages.append({"role": "user", "content": f"[Instruction from {self.user()}: {text}]"})
        return ToolResult("I'll use that on the call.")

    async def transfer_tool(self, args: dict) -> ToolResult:
        mobile = str(self.ctx.settings.get("your_mobile") or "").strip()
        if not self.session:
            return ToolResult(NOT_CALLING)
        if self.line:
            return ToolResult(NOT_TO_MOBILE.format(app=self.line.app), is_error=True)
        if not mobile:
            return ToolResult("Enter your mobile number in the calls settings first.", is_error=True)
        self.session.handover = True
        return ToolResult("Passing the call to your phone.")

    async def hand_over(self):
        mobile = str(self.ctx.settings.get("your_mobile") or "").strip()
        try:
            await telnyx.transfer(self.key(), self.provider_id, mobile)
            self.handed_over = True
        except telnyx.ProviderError as problem:
            await self.ctx.bus.publish("announce", Alert(f"I couldn't pass the call: {problem}", "error"))

    # After the call

    async def ended(self, session: CallSession):
        if self.provider_id and self.key() and not self.handed_over:
            try:
                await telnyx.hangup(self.key(), self.provider_id)
            except telnyx.ProviderError:
                pass
        answered = any(turn["who"] == "them" for turn in session.turns)
        status = "done" if self.handed_over else status_of(session, answered)
        if self.handed_over:
            summary = "I passed the call to your phone."
        elif session.ended == NO_VOICE:
            summary = MIC_NOT_USED.format(app=apps.APPS[session.plan["via"]])
        elif session.ended == "no answer":
            summary = "Nobody answered."
        else:
            summary = await summarize(session, client=self.client, log_usage=self.ctx.log_usage)
        summary += await self.clashes(session)
        await self.close(status, session.ended, summary, session)

    async def clashes(self, session: CallSession) -> str:
        """Options that fit but clash with the user's calendar, as one sentence ("" if none)."""
        dated = [o for o in session.options if o["fits"] and o["time"] and o["day"][:4].isdigit()]
        if not dated or not self.ctx.run_tool:
            return ""
        try:
            result = await self.ctx.run_tool("google__calendar_events", {"days": 31, "background": True})
        except Exception:  # noqa: BLE001 - a broken call must not stop Jarvis
            return ""
        if result.is_error:
            return ""
        busy_at = [f"{o['day']} {o['time']}" for o in dated
                   if f"{o['day']}" in result.content and o["time"] in result.content]
        return f" Check your calendar for {', '.join(busy_at)}: something may be on then." if busy_at else ""

    async def close(self, status: str, how: str, summary: str = "", session: CallSession | None = None):
        minutes = session.minutes() if session else 0
        cost = round(minutes * float(self.ctx.settings.get("dollars_per_minute")), 3) if self.provider_id else 0
        options = json.dumps(session.options if session else [], ensure_ascii=False)
        self.ctx.store.execute("UPDATE calls SET status=?, ended=?, how_ended=?, summary=?, options=?, cost=? "
                               "WHERE id=?", (status, time.time(), how, summary, options, cost, self.call_id))
        if self.work:
            self.work.finish(status, summary or how)
            await self.publish_work()
        if summary:
            await self.ctx.bus.publish("announce", Alert(summary, "job_done"))
        self.session = None
        self.provider_id = ""
        self.work = None

    async def recent_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT plan, status, summary, created FROM calls WHERE status != 'planned' "
                                      "ORDER BY created DESC LIMIT 5").fetchall()
        if not rows:
            return ToolResult("No calls yet.")
        lines = [f"{time.strftime('%d %b %H:%M', time.localtime(row[3]))} {json.loads(row[0])['to']['name']} "
                 f"[{row[1]}]: {row[2] or ''}" for row in rows]
        return ToolResult("\n".join(lines), untrusted=True)
