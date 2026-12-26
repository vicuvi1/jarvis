"""Phone calls Jarvis makes for the user ("call the dentist and bring me the options").

Claude drafts a plan with calls__plan (safe): our code checks the number (full international
form, never emergency or premium-rate numbers), fills in safe limits and keeps it. Only
calls__place (confirm, the whole plan on the yes card, through the action journal so a retry
never dials twice) dials. One call at a time (resource "phone_line"), at most N a day and a
monthly cost cap. The call itself runs in voice/call_pipeline.py (bus topic "call_start");
this plugin keeps the card in the window, the table `calls`, the transcript (`call_turns`,
kept 30 days, never audio) and the summary, whose times our code checks against the options
recorded during the call.

A call goes by phone, or free through WhatsApp or Viber on this PC (`via` in the plan). Real phone
calls need Telnyx (setting `provider`); calls in an app need the app and VB-CABLE, and apps.py
presses the buttons. Both keep the same rules: the plan, the yes, the guard, the limits.
"""
import asyncio
import hmac
import json
import re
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
from voice.app_audio import put_back_leftover

NO_PROVIDER = ("Real phone calls need a phone provider. Jarvis uses Telnyx: about one dollar a "
               "month for a number plus about a cent a minute. Make an account, buy a number, "
               "and enter the API key, connection id and number in the calls settings. The "
               "audio comes in through Tailscale Funnel. Calls on WhatsApp and Viber are free and "
               "work without all this.")
WHICH_WAY = ("Phone calls aren't set up, but WhatsApp and Viber work (free). Ask the user which of the "
             "two, then call this again with via.")
NO_NUMBER = ("I don't know {name}'s number yet. Ask the user for it, with the country code. I'll remember "
             "it for the next call.")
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


def plan_row(row) -> dict | None:
    return json.loads(row[0]) if row else None


class CallsPlugin(BasePlugin):
    """Plans, approves and keeps calls; the call's audio runs in voice/call_pipeline.py."""

    async def setup(self):
        db = self.ctx.store
        db.execute("CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, plan TEXT, request_id TEXT, "
                   "created REAL, started REAL, ended REAL, status TEXT, provider_call_id TEXT, "
                   "cost REAL, summary TEXT, options TEXT, how_ended TEXT)")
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
        spawn(asyncio.to_thread(put_back_leftover), "microphone of a call that broke off")

    async def teardown(self):
        self.stop_may_close()

    async def may_close(self, question: dict):
        """Bus topic "may_close": an update waits until a call is over."""
        if self.session or busy("phone_line"):
            question["busy"].append("a phone call")

    def forget_old(self):
        days = int(self.ctx.settings.get("keep_transcripts_days") or KEEP_DAYS_DEFAULT)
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

    # What Claude can call

    def tools(self) -> list[Tool]:
        plan_schema = {"type": "object", "properties": {
            "to": {"type": "object", "properties": {
                "name": {"type": "string"},
                "number": {"type": "string", "description": (
                    "With country code. Leave it out if you don't know it: numbers called before are "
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
                 confirm_prompt="Shall I make this call?", preview=self.preview,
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

    def known_number(self, name: str) -> str:
        """The number of the last call that really went to somebody with this name, or ""."""
        rows = self.ctx.store.execute("SELECT plan FROM calls WHERE started IS NOT NULL ORDER BY started DESC")
        for (plan,) in rows:
            to = json.loads(plan).get("to") or {}
            if name and str(to.get("name", "")).casefold() == name.casefold():
                return to.get("number", "")
        return ""

    async def plan_tool(self, args: dict) -> ToolResult:
        if str(args.get("via") or "phone") == "phone" and not self.phone_works():
            return ToolResult(WHICH_WAY, is_error=True, reason="not_set_up")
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
                             may_commit_allowed=True)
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
        row = self.ctx.store.execute("SELECT COUNT(*), COALESCE(SUM(cost), 0) FROM calls WHERE started >= ?",
                                     (since,)).fetchone()
        return int(row[0]), float(row[1])

    def over_limit(self, free: bool) -> str | None:
        now = time.localtime()
        day_start = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, 0, 0, 0, 0, 0, -1))
        month_start = time.mktime((now.tm_year, now.tm_mon, 1, 0, 0, 0, 0, 0, -1))
        per_day = int(self.ctx.settings.get("calls_per_day"))
        if self.calls_since(day_start)[0] >= per_day:
            return DAY_CAP.format(count=per_day)
        if free:
            return None
        cap = float(self.ctx.settings.get("monthly_dollars"))
        spent = self.calls_since(month_start)[1]
        if spent >= cap:
            return MONTH_CAP.format(spent=spent, cap=cap)
        return None

    # Dialling

    async def place_tool(self, args: dict) -> ToolResult:
        plan_id = str(args.get("plan_id") or "")
        plan = self.plan(plan_id)
        if not plan:
            return ToolResult("There's no such call plan. Make one with calls__plan.", is_error=True)
        status = self.ctx.store.execute("SELECT status FROM calls WHERE id=?", (plan_id,)).fetchone()[0]
        if status == "dialling":
            return ToolResult("That call is already connecting — wait a moment for it to finish.",
                              is_error=True)
        if status != "planned":
            return ToolResult(f"That call was already made ({status}).", is_error=True)
        if self.session or busy("phone_line"):
            return ToolResult(BUSY, is_error=True)
        app = plan.get("via", "phone")
        in_app = app in apps.LINES
        problem = self.over_limit(free=in_app)
        if problem:
            return ToolResult(problem, is_error=True)
        call = {"stt": self.ctx.settings.get("stt"), "tts": "piper", "language": plan["language"]}
        if in_app:
            call |= {"app": app, "answered": asyncio.Event(), "gone": asyncio.Event()}
        else:
            if not self.phone_works():
                return ToolResult(NO_PROVIDER, is_error=True)
            host = str(self.ctx.settings.get("funnel_host") or "").strip()
            port = int(self.ctx.settings.get("port"))
            if not host:
                return ToolResult(NO_FUNNEL.format(port=port), is_error=True)
            call |= {"host": "127.0.0.1", "port": port, "public_url": f"wss://{host}:8443/", "check_id": True}
        dialled: asyncio.Future = asyncio.get_running_loop().create_future()
        spawn(self.run(plan_id, plan, call, dialled), "phone call")
        try:
            provider_id = await asyncio.wait_for(asyncio.shield(dialled),
                                                 APP_DIAL_WAIT_SECS if in_app else DIAL_WAIT_SECS)
        except TimeoutError:
            if in_app:
                dialled.cancel()  # run_in_app looks at this right before it presses the button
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
            dialled.set_exception(problem)
            return await self.close("failed", str(problem))
        try:
            self.provider_id = await self.dial(plan, call)
        except telnyx.ProviderError as problem:
            dialled.set_exception(problem)
            self.session.ended = "dial failed"
            await finished
            return await self.close("failed", str(problem))
        call["call_control_id"] = self.provider_id
        self.note_dialled(plan_id, self.provider_id)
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

    # Inbound calls locked strictly to the user's own mobile number

    def is_owner_caller(self, caller: str) -> bool:
        """True ONLY when inbound calling is enabled, not private, and caller matches your_mobile."""
        if not self.ctx.settings.get("allow_inbound_from_owner") or self.ctx.is_private():
            return False
        owner = normalize_phone(str(self.ctx.settings.get("your_mobile") or ""))
        incoming = normalize_phone(caller)
        if len(owner) < 8 or len(incoming) < 8:
            return False
        return hmac.compare_digest(incoming, owner)

    async def handle_inbound_webhook(self, payload: dict, token: str = "") -> tuple[int, dict]:
        """Handle a Telnyx Call Control webhook for inbound calls. Strictly rejects any caller
        other than the user's configured mobile number."""
        secret = str(self.ctx.settings.get("inbound_webhook_secret") or "").strip()
        if secret and not hmac.compare_digest((token or "").strip().encode(), secret.encode()):
            return 403, {"error": "Invalid webhook token."}
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return 400, {"error": "Missing webhook data."}
        event_type = str(data.get("event_type") or "")
        info = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        call_control_id = str(info.get("call_control_id") or "").strip()
        if not call_control_id:
            return 400, {"error": "Missing call_control_id."}

        if event_type == "call.hangup":
            self.ctx.store.execute(
                "UPDATE calls SET status='done', ended=?, how_ended='Caller hung up' "
                "WHERE provider_call_id=? AND status='talking'",
                (time.time(), call_control_id),
            )
            if self.provider_id == call_control_id:
                self.provider_id = ""
                self.call_id = ""
            return 200, {"action": "ended"}

        if event_type != "call.initiated":
            return 200, {"action": "ignored", "event": event_type}

        if not self.phone_works():
            return 503, {"error": "Telnyx isn't configured."}

        caller = str(info.get("from") or "")
        if not self.is_owner_caller(caller):
            self.ctx.log.warning("Rejected inbound call from unauthorized or disabled caller.")
            try:
                await telnyx.reject(self.key(), call_control_id)
            except telnyx.ProviderError as error:
                self.ctx.log.warning(f"Inbound reject failed: {error}")
            return 200, {"action": "rejected"}

        if self.session or busy("phone_line"):
            try:
                await telnyx.reject(self.key(), call_control_id, cause="USER_BUSY")
            except telnyx.ProviderError as error:
                self.ctx.log.warning(f"Inbound busy reject failed: {error}")
            return 200, {"action": "busy"}

        funnel = str(self.ctx.settings.get("funnel_host") or "").strip()
        call_id = new_id()
        stream_url = f"wss://{funnel}:8443/telnyx/{call_id}" if funnel else ""
        try:
            await telnyx.answer(self.key(), call_control_id, stream_url=stream_url)
        except telnyx.ProviderError as error:
            return 502, {"error": str(error)}

        self.call_id = call_id
        self.provider_id = call_control_id
        plan = {"to": {"name": self.user(), "number": normalize_phone(caller)},
                "via": "phone", "objective": "Inbound call from owner"}
        now = time.time()
        self.ctx.store.execute(
            "INSERT INTO calls (id, plan, request_id, created, started, status, provider_call_id) "
            "VALUES (?, ?, '', ?, ?, 'talking', ?)",
            (call_id, json.dumps(plan, ensure_ascii=False), now, now, call_control_id),
        )
        greeting = f"Hey {self.user()}, Jarvis here. What's up?" if self.user() != "my user" else "Hey, Jarvis here. What's up?"
        lang = "ro-RO" if self.ctx.settings.app_settings.get("language") == "ro" else "en-US"
        try:
            await telnyx.speak(self.key(), call_control_id, greeting, language=lang)
        except telnyx.ProviderError as error:
            self.ctx.log.warning(f"Inbound greeting failed: {error}")
        await self.ctx.bus.publish("announce", Alert("Answered an inbound call from your mobile.", "other"))
        return 200, {"action": "answered", "call_id": call_id}


def normalize_phone(number: str) -> str:
    """Normalize a phone number to E.164-like digits with leading '+' for exact matching."""
    cleaned = re.sub(r"[\s().-]+", "", (number or "").strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if cleaned and not cleaned.startswith("+") and cleaned.isdigit():
        cleaned = "+" + cleaned
    return cleaned if re.fullmatch(r"\+\d{8,15}", cleaned) else ""


def make_inbound_app(plugin: CallsPlugin):
    """Lightweight aiohttp app for receiving Telnyx inbound Call Control webhooks over Funnel."""
    from aiohttp import web

    async def inbound(request: web.Request):
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            return web.json_response({"error": "Invalid JSON"}, status=400)
        token = str(request.rel_url.query.get("token") or "")
        status, body = await plugin.handle_inbound_webhook(payload, token=token)
        return web.json_response(body, status=status)

    app = web.Application()
    app.router.add_post("/telnyx/inbound", inbound)
    return app
