"""The companion: a small web app for the phone, served by this PC over Tailscale.

From the phone the user can chat or send a voice note, control the PC, the music and the lights,
see background jobs and cancel them, open the files Jarvis made or send one, get notifications,
and answer approvals that the rules allow. The server binds only to this PC's Tailscale address
(100.64.0.0/10), speaks only HTTPS (connect.py gets the certificate) and refuses to start
otherwise. A phone pairs once ("pair my phone": a QR code or a code shown on the PC, valid 5
minutes) and keeps a device token in the browser's storage; only its hash is kept here. That is
acceptable inside the private Tailscale network: whoever holds the unlocked phone can chat and do
what is in TAPS, but NEEDS_PIN and approvals also need the PIN. The chat is no way around it
(core/phone_pin.py).

Control (2026-12-25, the user asked for "really good control"): a tap on the phone is the yes, like a
click in the window. ui/phone_control.py does it, reached over bus topic "phone_control". One right
PIN opens NEEDS_PIN for five minutes; an approval always asks for it.

Phone approvals (the user's decision, 2026-12-14): only for background jobs, protocols and
schedules, never for payments, deleting or calls, each with the PIN. Everything else waits
for the PC. Questions from the phone go through the same router and confirm rules as typed
text, with channel "phone", and are not spoken at the PC.
"""
import asyncio
import hashlib
import re
import secrets
import ssl
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import httpx
from aiohttp import web

from core.alerts import Alert, for_phone
from core.approvals import PHONE_SOURCES, new_id, phone_may_answer
from core.idle import seconds_since_input
from core.loops import keep_running, spawn
from core.nodes import NodeHub
from core.paths import DATA_DIR
from core.phone_state import PhoneBridge, format_phone_notifications, format_phone_status
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.replies import spoken_part
from plugins.companion import call_check, connect, push
from plugins.companion.connect import bindable
from plugins.companion.devices import Devices
from plugins.companion.feedback import TAGS, Refs
from plugins.companion.phone_app import phone_app
from plugins.companion.qr import svg_path
from plugins.companion.ring import NO_PHONE, TOO_OFTEN, Ringer
from plugins.companion.server import make_app
from plugins.documents.plugin import documents_folder
from plugins.timers.plugin import LENGTH, say_duration, spoken_length
from voice.phone_tts import speak_mp3, spoken_language
from voice.voice_note import words

# What a tap on a paired phone does at once, and what needs the PIN first. Nothing else gets through.
TAPS = {"home", "look", "player", "volume", "mute", "play", "mode", "lock", "light", "clipboard", "open"}
NEEDS_PIN = {"sleep", "switch", "protocol", "screen", "growth_pause"}
UNLOCKED_SECS = 5 * 60
TAILSCALE_APP = "https://tailscale.com/download"  # sends each phone to its own app store
CHAT_KEPT = 50
LONGEST_SENTENCE = 1000
FILES_SHOWN = 40
# What a phone may put in Documents\Jarvis: nothing that Windows would run.
SENT_KINDS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".pdf", ".txt", ".md", ".csv", ".docx", ".xlsx",
              ".pptx", ".odt", ".epub", ".mp3", ".m4a", ".wav", ".ogg", ".mp4", ".mov", ".webm"}
LOOK_EVERY_SECS = 60
PLANNED_CALLS_EVERY_SECS = 5
SOONEST_CALL_SECS, LATEST_CALL_SECS = 20, 7 * 24 * 3600
ANSWER_SECS = 5
CALL_ANSWER_SECS = 60.0  # a call turn waits this long; a later answer comes on the event stream
RENEW_EVERY_SECS = 24 * 3600
TRY_CERTIFICATE_EVERY_SECS = 600
AWAY_AFTER_SECS = 120
SERVER_SETTINGS = ("cert_file", "key_file", "host_name", "port")
# Where the setup stands, and what the user does about it (the panel "Your phone" shows the same steps)
STEPS = {
    "install": "Your phone reaches this PC through Tailscale, a free private network. Install it on this PC first: "
               "tailscale.com/download. Then open Your phone in Jarvis's Settings.",
    "sign_in": "Tailscale is on this PC, but it is off or not signed in. Click its icon next to the clock and sign in.",
    "https": "Tailscale didn't give this PC a certificate yet. Open the DNS page of your Tailscale account and turn "
             "on MagicDNS and HTTPS Certificates, then check again under Your phone.",
    "files": "The certificate files in the companion's settings aren't there. Empty both fields and Jarvis gets its own.",
    "port": "Another program uses the companion's port. Choose another one in its settings.",
    "ready": "",
}
PAIR_TEXT = ("On your phone (with Tailscale on) open {url} and enter the code {code}. It works "
             "once, for 5 minutes. There is a QR code in Jarvis's Settings, Your phone.")
HAVE_PHOTO = "I have your photo. What would you like to know about it?"
WRONG_PIN = "Wrong PIN."
EVENTS_WAITING = 100  # for one open page
NOTES_KEPT = 20  # per phone, in memory, for an app that was out of reach
PIN_FIRST = "Enter your PIN first."
PRIVATE = "Private chat is on at the PC, so the phone can't control it now."
NOT_FROM_PHONE = "This one can only be answered at the PC."
JOB_LINE = re.compile(r"^(?P<id>task-\d+) \[(?P<status>[a-z_]+)\] (?P<goal>.*)$")


def file_id(path: Path) -> str:
    return hashlib.sha256(path.name.encode()).hexdigest()[:16]


class CompanionPlugin(BasePlugin):
    """Runs the companion server while set up, pairs phones and routes their answers."""

    async def setup(self):
        self.devices = Devices(self.ctx.store)
        self.node_hub = NodeHub(self.ctx.store)
        self.phone_bridge = PhoneBridge(self.ctx.store)
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS chat (device INTEGER, ts REAL, "
                               "role TEXT, text TEXT)")
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS pushes (endpoint TEXT PRIMARY KEY, "
                               "device INTEGER, p256dh TEXT, auth TEXT)")
        self.owners: dict[str, int] = {}
        self.refs = Refs()  # which completed answer a phone may give feedback on
        self.ringer = Ringer(self)
        self.addresses: dict[int, str] = {}  # each phone's Tailscale address, since Jarvis started
        self.last_way = ""  # how the last call went: "direct", "relay" or "turns" (call_check.py)
        self.spoke: dict[int, str] = {}  # device → the language of its last spoken answer
        self.call_tickets: dict[str, tuple[int, float]] = {}
        self.call_waiters: dict[str, asyncio.Future] = {}
        self.listeners: dict[asyncio.Queue, int] = {}
        self.app_lines: dict[asyncio.Queue, int] = {}  # Android apps waiting for calls and notes, also while closed
        self.app_notes: dict[int, deque[dict]] = {}  # per phone its newest notes, for an app that was out of reach
        self.last_note = 0
        self.active_sockets: dict[object, int] = {}
        self.unlocked: dict[int, float] = {}
        self.seen_approvals: set[str] = set()
        self.told_jobs: dict[str, tuple] = {}
        self.hosts: set[str] = set()
        self.url = self.name = self.address = ""
        self.step = "install"
        self.context: ssl.SSLContext | None = None
        self.renewed = 0.0
        self.certificate_tried = 0.0
        self.starting = asyncio.Lock()
        self.runner: web.AppRunner | None = None
        self.unsubscribe = [
            self.ctx.bus.subscribe("announce", self.on_announce, background=True),
            self.ctx.bus.subscribe("reply", self.on_reply),
            self.ctx.bus.subscribe("reply_part", self.on_reply_part),
            self.ctx.bus.subscribe("approvals", self.on_approvals),
            self.ctx.bus.subscribe("work", self.on_work),
            self.ctx.bus.subscribe("phone_pin", self.on_phone_pin),
            self.ctx.bus.subscribe("nodes_request", self.on_nodes_request),
            self.ctx.bus.subscribe("phone_state_request", self.on_phone_state_request),
            self.ctx.bus.subscribe("call_link_request", self.on_call_link_request),
        ]
        self.watching = asyncio.create_task(keep_running("phone app", self.look_after, LOOK_EVERY_SECS))
        self.calling = asyncio.create_task(keep_running("calls to the phone", self.ringer.run_due, PLANNED_CALLS_EVERY_SECS))
        spawn(self.start(), "phone app start")

    async def teardown(self):
        self.watching.cancel()
        self.calling.cancel()
        for unsubscribe in self.unsubscribe:
            unsubscribe()
        await self.ctx.bus.publish("live_call_end", {})
        await self.stop()

    async def on_settings_changed(self, key: str, value):
        if key in SERVER_SETTINGS:
            await self.stop()
            await self.start(asked=True)

    @property
    def trouble(self) -> str:
        return STEPS[self.step]

    def not_ready(self) -> str | None:
        return self.trouble or None

    def problem(self) -> str | None:
        """Only for a user who already has a phone paired, or entered own certificate files."""
        using = self.ctx.settings.get("cert_file") or self.phones()
        return self.trouble if self.trouble and using else None

    # Serving

    async def look_after(self):
        """Every minute: start once Tailscale is there (it may start later than Jarvis), start again when
        nothing answers any more, and once a day take over a renewed certificate."""
        if self.runner and not await self.answers():
            self.ctx.log.warning("The companion stopped answering; starting it again")
            await self.stop()
        if not self.runner:
            await self.start()
        elif time.time() - self.renewed > RENEW_EVERY_SECS:
            self.renewed = time.time()
            if files := await self.certificate(self.name):
                self.context.load_cert_chain(*files)

    async def answers(self) -> bool:
        """Whether the server still takes connections. On Windows one phone that hangs up at the wrong
        moment ends asyncio's listening, without a word; so does Tailscale taking the address away."""
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(self.address, int(self.ctx.settings.get("port"))), ANSWER_SECS)
        except (OSError, TimeoutError):
            return False
        writer.close()
        return True

    async def test_connection(self) -> str | None:
        """Knocks on the phone app's own door on this PC."""
        problem = self.not_ready() or self.problem()
        return problem or (None if self.address and await self.answers() else "The phone app's page doesn't answer.")

    async def certificate(self, name: str) -> tuple[Path, Path] | None:
        """The user's own files from the settings, or the ones Tailscale makes for Jarvis."""
        own = [str(self.ctx.settings.get(key) or "").strip() for key in ("cert_file", "key_file")]
        if any(own):
            files = Path(own[0]), Path(own[1])
            return files if all(own) and all(file.is_file() for file in files) else None
        return await asyncio.to_thread(connect.fetch_certificate, name, DATA_DIR / "companion") if name else None

    async def start(self, asked: bool = False):
        """Serve on the Tailscale address with the Tailscale certificate, or note in `step` what is missing.
        asked: the user pressed Check again, so a certificate refused a moment ago is asked for again."""
        async with self.starting:
            if self.runner:
                return
            if not await asyncio.to_thread(connect.find_tailscale):
                self.step = "install"
                return
            address = await asyncio.to_thread(connect.tailscale_address)
            if not address or not bindable(address):
                self.step = "sign_in"
                return
            if not asked and time.time() - self.certificate_tried < TRY_CERTIFICATE_EVERY_SECS:
                return
            name = (str(self.ctx.settings.get("host_name") or "").strip()
                    or await asyncio.to_thread(connect.tailscale_name))
            files = await self.certificate(name)
            if not files:
                self.certificate_tried = time.time()
                self.step = "files" if self.ctx.settings.get("cert_file") or self.ctx.settings.get("key_file") else "https"
                return
            try:
                await self.serve(address, name, files)
            except OSError as error:
                self.ctx.log.warning(f"The companion couldn't start: {type(error).__name__}")
                self.step = "files" if isinstance(error, ssl.SSLError) else "port"

    async def serve(self, address: str, name: str, files: tuple[Path, Path]):
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(*files)
        port = int(self.ctx.settings.get("port"))
        self.hosts = {f"{h}:{port}".lower() for h in (name, address) if h}
        self.url, self.name, self.context = f"https://{name or address}:{port}", name, context
        runner = web.AppRunner(make_app(self), access_log=None, shutdown_timeout=3)
        await runner.setup()
        try:
            await web.TCPSite(runner, address, port, ssl_context=context).start()
        except OSError:
            await runner.cleanup()
            raise
        self.runner, self.step, self.renewed, self.address = runner, "ready", time.time(), address
        self.certificate_tried = 0.0
        self.ctx.log.info(f"Companion serving on {address}:{port}")

    async def stop(self):
        self.end_streams("closing")
        self.close_sockets()
        if self.runner:
            await self.runner.cleanup()
        self.runner = None

    def register_socket(self, device_id: int, ws):
        self.active_sockets[ws] = device_id

    def unregister_socket(self, ws):
        self.active_sockets.pop(ws, None)

    def close_sockets(self, device_id: int | None = None):
        """Immediately close active WebSocket connections for one revoked device (or all)."""
        for ws, owner in list(self.active_sockets.items()):
            if device_id in (None, owner):
                self.active_sockets.pop(ws, None)
                if not getattr(ws, "closed", False):
                    try:
                        asyncio.get_running_loop()
                        spawn(ws.close(code=4001, message=b"Device revoked"), "close revoked ws")
                    except RuntimeError:
                        pass

    def end_streams(self, how: str, device_id: int | None = None):
        """Close the open pages' event streams (of one device, or all). how: "bye" makes the
        page forget this PC (unpaired); after "closing" it connects again later."""
        for queue, owner in [*self.listeners.items(), *self.app_lines.items()]:
            if device_id in (None, owner):
                if queue.full():
                    queue.get_nowait()
                queue.put_nowait({"type": how})
                self.stop_listening(queue)

    def host_allowed(self, host: str) -> bool:
        return (host or "").lower() in self.hosts

    # Pairing and devices

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"^(?:pair|connect|link) (?:my |a |the )?(?:phone|companion)$",
                             r"^(?:set up|add) (?:the )?companion(?: app)?$"],
                   handler=self.pair, examples=["Pair my phone"]),
            Intent(patterns=[r"^(?:unpair|disconnect|forget) (?:my |all )?(?:phones?|companions?)$"],
                   handler=self.unpair, examples=["Unpair my phones"]),
            Intent(patterns=[r"^(?:no,? )?(?:call|ring|phone) (?:me|my phone)(?: back)?(?: on my (?:phone|mobile|cell))?(?: now)?$",
                             r"^(?:find|locate) my phone$", r"^i (?:can't|cannot|can not) find my phone$"],
                   handler=self.call_me, examples=["Call me", "Call me on my phone", "Find my phone"]),
            Intent(patterns=[rf"^(?:call|ring|phone) me(?: back)? in {LENGTH}$"],
                   handler=self.call_me_later, examples=["Call me in ten minutes"]),
            Intent(patterns=[r"^(?:don't|do not) call me(?: back)?(?: any ?more| later)?$"],
                   handler=self.no_call, examples=["Don't call me"]),
            Intent(patterns=[r"^cancel (?:the|my|your) call(?: to my phone)?$"],
                   handler=self.cancel_call, examples=["Cancel the call"]),
            Intent(patterns=[r"^(?:which|what) phones? (?:are|is) (?:paired|connected)$"],
                   handler=self.paired, examples=["Which phones are paired?"]),
            Intent(patterns=[
                r"^(?:how(?:'s| is)|what(?:'s| is)) (?:my |the )?phone(?:'s)? (?:battery|status|charge)(?: level| percentage| doing)?$",
                r"^is my phone charging$",
                r"^how much battery (?:does my phone have|is left on my phone)$",
            ], handler=self.phone_status_intent, priority=10,
                examples=["How's my phone battery?", "Is my phone charging?"]),
        ]

    async def pair(self, match: IntentMatch) -> str:
        if not self.runner:
            return self.trouble or STEPS["install"]
        code = self.devices.new_code()
        return PAIR_TEXT.format(url=self.url, code=" ".join(code[i:i + 3] for i in (0, 3)))

    async def unpair(self, match: IntentMatch) -> str:
        count = self.devices.revoke()
        self.refs.forget()
        await self.ctx.bus.publish("phone_feedback", {"do": "forget", "device": None})
        self.ctx.store.execute("DELETE FROM pushes")
        self.ctx.store.execute("DELETE FROM phone_state")
        self.ctx.store.execute("DELETE FROM phone_notifications")
        self.unlocked.clear()
        self.app_notes.clear()
        self.end_streams("bye")
        await self.ctx.bus.publish("live_call_end", {})
        self.close_sockets()
        return f"Unpaired {count} phone{'s' if count != 1 else ''}." if count else "No phone was paired."

    async def paired(self, match: IntentMatch) -> str:
        names = [d["name"] for d in self.phones()]
        return ("Paired: " + ", ".join(names) + ".") if names else "No phone is paired."

    async def call_me(self, match: IntentMatch) -> str:
        return (await self.ringer.ring())[1]

    async def call_me_later(self, match: IntentMatch) -> str | None:
        secs = spoken_length(match.groups)
        return self.plan_call(time.time() + secs, "")[1] if secs else None

    async def no_call(self, match: IntentMatch) -> str:
        return await self.cancel_call(match) or "I wasn't going to call you."

    async def cancel_call(self, match: IntentMatch) -> str | None:
        """None when no call of Jarvis to the phone rings or is planned: then Claude hears it, because the
        call that is meant may be the one to the dentist (plugins/calls)."""
        if self.ringer.now:
            self.ringer.now.end("declined")
        elif not self.ringer.cancel_planned():
            return None
        return "Okay, I won't call."

    def plan_call(self, due: float, words: str) -> tuple[bool, str]:
        """(whether it is planned, what to say)"""
        ahead = due - time.time()
        if not self.phones():
            return False, NO_PHONE
        if not SOONEST_CALL_SECS - 1 <= ahead <= LATEST_CALL_SECS:
            return False, "I can call you in 20 seconds at the soonest, and in a week at the latest."
        self.ringer.plan(due, words)
        when = f"in {say_duration(round(ahead))}" if ahead < 3600 else f"at {time.strftime('%H:%M', time.localtime(due))}"
        return True, f"I'll call your phone {when}."

    def take_ring(self, device: dict, ring_id: str) -> str | None:
        """This phone takes Jarvis's call; what Jarvis says first also stands in its chat."""
        says = self.ringer.answer(device, ring_id)
        if not says:
            return self.ringer.answered_by(device, ring_id)
        self.send(device["id"], {"type": "note", "text": says, "ts": self.log_chat(device["id"], "jarvis", says)})
        return says

    async def tell_phones(self, text: str, tag: str = ""):
        """A note from Jarvis on every paired phone: in the chat, and as a notification."""
        for device in self.phones():
            self.send(device["id"], {"type": "note", "text": text, "ts": self.log_chat(device["id"], "jarvis", text)})
        await self.notify(text, "chat", always=True, tag=tag)

    async def phone_status_intent(self, match: IntentMatch) -> str:
        if self.ctx.is_private():
            return PRIVATE
        return format_phone_status(self.phone_bridge.latest_states())

    def phones(self) -> list[dict]:
        return [device for device in self.devices.all() if not device["revoked"]]

    # The panel "Your phone" in the window

    async def panel(self, action: str = "", device_id: int | None = None) -> dict:
        """What the panel shows, after "check", "app" (a code that opens Tailscale's download on the phone),
        "pair", "unpair" (one phone), "test" (a notification), "call" (the phone rings), "calls" (why calls
        don't work) or "unblock" (Windows' firewall, after Windows asked the user)."""
        extra = {}
        if action == "check":
            await self.start(asked=True)
        elif action == "pair" and self.runner:
            code = self.devices.new_code()
            extra = {"code": code, "qr": svg_path(f"{self.url}/#code={code}")}
        elif action == "app":
            extra = {"get": TAILSCALE_APP, "qr": svg_path(TAILSCALE_APP)}
        elif action == "unpair" and device_id:
            self.forget_phone(int(device_id))
        elif action == "call":
            extra = {"call_said": (await self.ringer.ring())[1]}
        elif action == "calls":
            extra = {"calls": await self.check_calls()}
        elif action == "unblock":
            done = await asyncio.to_thread(call_check.unblock)
            extra = {"call_said": "Your own devices can reach Jarvis now." if done else "Nothing was changed.",
                     "calls": await self.check_calls()}
        elif action == "test":
            sent = await self.notify("This is a test. Notifications work.", always=True)
            extra = {"said": f"Sent to {sent} phone{'s' if sent != 1 else ''}." if sent else
                     "No phone has notifications on. Turn them on in the phone app, behind the button at the top right."}
        with_push = self.with_notices()
        phones = [{"id": one["id"], "name": one["name"], "seen": one["last_seen"], "push": one["id"] in with_push}
                  for one in self.phones()]
        return {"step": self.step, "text": self.trouble, "url": self.url, "phones": phones,
                "ringing": bool(self.ringer.now), "rang": self.ringer.last.state if self.ringer.last else "",
                "planned": [due for _, due, _ in self.ringer.planned()], **extra}

    async def check_calls(self) -> list[dict]:
        """What stands between the phones and this PC, each tried now (call_check.py)."""
        if not self.runner:
            return [call_check.line(False, self.trouble or "The phone's page isn't running yet. The steps above say what is missing.")]
        with_push, open_now = self.with_notices(), set(self.listeners.values())
        checks = [asyncio.to_thread(call_check.about_firewall)]
        checks += [asyncio.to_thread(call_check.about_phone, phone["name"], self.addresses.get(phone["id"], ""),
                                     phone["id"] in open_now, phone["id"] in with_push) for phone in self.phones()]
        door = call_check.line(True, "Jarvis's page for the phone answers.") if await self.answers() else \
            call_check.line(False, "Jarvis's page for the phone doesn't answer. It starts again by itself within a minute.")
        found = [door, *await asyncio.gather(*checks)]
        if not self.phones():
            found.append(call_check.line(False, "No phone is connected yet."))
        if self.last_way:
            found.append(call_check.line(True if self.last_way != "turns" else None, call_check.WAYS[self.last_way]))
        if self.ringer.last:
            found.append(call_check.line(True, f"I called you last at {time.strftime('%H:%M', time.localtime(self.ringer.last.began))}: "
                                               f"{call_check.RANG[self.ringer.last.state]}."))
        return found

    async def feedback_open(self, device: dict, request_id) -> dict:
        """A reference for feedback on this phone's own answer, with what it is tagged with already;
        {"off": why} when feedback can't be given on it."""
        opened = None if self.ctx.is_private() else self.refs.open(device["id"], str(request_id), time.time())
        if not opened:
            return {"off": PRIVATE if self.ctx.is_private() else "Feedback is for an answer you just got here."}
        ref, answer = opened
        event = {"do": "state", "device": device["id"], "answer": answer["answer"]}
        await self.ctx.bus.publish("phone_feedback", event)
        if not event.get("ok"):
            return {"off": event.get("error") or "Growth isn't running at the PC."}
        return {"ref": ref, "given": event["given"]}

    async def feedback(self, device: dict, ref, tag, undo: bool) -> tuple[int, dict]:
        """One tag on an answer, or taking it back. Which phone, answer and way it went come from
        the reference, never from the phone."""
        now = time.time()
        if self.refs.too_many(device["id"], now):
            return 429, {"error": "One moment. That was a lot of taps."}
        if tag not in TAGS:
            return 400, {"error": "Choose one of the four."}
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        answer = self.refs.find(device["id"], ref, now)
        if not answer:
            return 410, {"error": "That answer is too long ago for feedback."}
        event = {"do": "undo" if undo else "add", "device": device["id"], "answer": answer["answer"], "tag": tag}
        await self.ctx.bus.publish("phone_feedback", event)
        if not event.get("ok"):
            return 409, {"error": event.get("error") or "Growth isn't running at the PC."}
        return 200, {"given": event["given"]}

    def forget_phone(self, device_id: int):
        self.devices.revoke(device_id)
        self.refs.forget(device_id)
        spawn(self.ctx.bus.publish("phone_feedback", {"do": "forget", "device": device_id}), "forget feedback")
        self.ctx.store.execute("DELETE FROM pushes WHERE device=?", (device_id,))
        self.phone_bridge.clear_device(device_id)
        self.unlocked.pop(device_id, None)
        self.app_notes.pop(device_id, None)
        self.end_streams("bye", device_id)
        spawn(self.ctx.bus.publish("live_call_end", {"device": device_id}), "end the live call")
        self.close_sockets(device_id)

    # Live phone telemetry bridge

    def update_phone_state(self, device: dict, data: dict) -> tuple[int, dict]:
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        saved = self.phone_bridge.update_state(device["id"], device["name"], data)
        return 200, {"ok": True, "state": saved}

    def add_phone_notifications(self, device: dict, data: dict) -> tuple[int, dict]:
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        items = data.get("items") if isinstance(data.get("items"), list) else [data]
        count = self.phone_bridge.add_notifications(device["id"], items)
        return 200, {"ok": True, "added": count}

    def phone_states(self) -> list[dict]:
        if self.ctx.is_private():
            return []
        return self.phone_bridge.latest_states()

    async def on_phone_state_request(self, request: dict):
        """Bus helper for WatchersPlugin: returns live phone states or low-battery alerts."""
        if not isinstance(request, dict) or self.ctx.is_private():
            return
        if request.get("action") == "low_battery":
            threshold = int(request.get("threshold") or 15)
            request["alerts"] = self.phone_bridge.low_battery_alerts(threshold=threshold)
        else:
            request["phones"] = self.phone_bridge.latest_states()

    # What the phone sees

    def tools(self) -> list[Tool]:
        return [
            Tool(name="send_to_phone",
                 description="Send a text (the last answer, an address, a list) to the user's "
                             "own phone: the companion app, and their own Telegram chat if "
                             "set up (\"send this to my phone\", \"continue on the phone\").",
                 input_schema={"type": "object", "properties": {"text": {"type": "string"}},
                               "required": ["text"]},
                 handler=self.send_to_phone),
            Tool(name="call_me",
                 description="Call the user's own phone, like a phone call: it rings, and when they answer Jarvis "
                             "says the message and the conversation goes on there (\"call me\", \"call me at seven and "
                             "remind me of the pills\", \"call me when that is done\"). Now, in some minutes, or at a "
                             "time. Only for the user themself; calling somebody else is calls__plan.",
                 input_schema={"type": "object", "properties": {
                     "message": {"type": "string", "description": "What Jarvis says first when they answer: one or two short "
                                                                  "sentences, in the user's language. Empty: only a hello."},
                     "in_minutes": {"type": "number", "description": "Call after this many minutes instead of now"},
                     "at": {"type": "string", "description": "Or at this local time: YYYY-MM-DD HH:MM"},
                     "cancel": {"type": "boolean", "description": "true: drop the calls planned for later"}}},
                 handler=self.call_me_tool),
            Tool(name="phone_status",
                 description="Check the user's phone live status: battery level, charging, Wi-Fi "
                             "or network, place/location, Do Not Disturb, and active app "
                             "(\"how's my phone battery?\", \"is my phone charging?\", "
                             "\"where is my phone?\").",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.phone_status),
            Tool(name="phone_notifications",
                 description="Read recent notifications forwarded from the user's phone "
                             "(\"any notifications on my phone?\", \"what popped up on my phone?\").",
                 input_schema={"type": "object",
                               "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}}},
                 handler=self.phone_notifications),
        ]

    async def call_me_tool(self, args: dict) -> ToolResult:
        words = str(args.get("message") or "").strip()
        if args.get("cancel"):
            count = self.ringer.cancel_planned()
            return ToolResult(f"Dropped {count} planned call{'s' if count != 1 else ''}.")
        if args.get("at"):
            try:
                due = datetime.strptime(str(args["at"]).strip()[:16].replace("T", " "), "%Y-%m-%d %H:%M").timestamp()
            except ValueError:
                return ToolResult("The time must look like 2027-01-31 19:00.", is_error=True)
        elif args.get("in_minutes"):
            due = time.time() + float(args["in_minutes"]) * 60
        else:
            rings, said = await self.ringer.ring(words, by_itself=True)
            return ToolResult(said, is_error=not rings and said != TOO_OFTEN)
        planned, said = self.plan_call(due, words)
        return ToolResult(said, is_error=not planned)

    async def phone_status(self, args: dict) -> ToolResult:
        if self.ctx.is_private():
            return ToolResult(PRIVATE, is_error=True)
        return ToolResult(format_phone_status(self.phone_bridge.latest_states()))

    async def phone_notifications(self, args: dict) -> ToolResult:
        if self.ctx.is_private():
            return ToolResult(PRIVATE, is_error=True)
        limit = int(args.get("limit") or 10)
        items = self.phone_bridge.recent_notifications(limit=limit)
        if not items:
            return ToolResult("No recent phone notifications.")
        return ToolResult(format_phone_notifications(items), untrusted=True)

    async def send_to_phone(self, args: dict) -> ToolResult:
        text = str(args.get("text", "")).strip()[:4000]
        if not text:
            return ToolResult("Nothing to send.", is_error=True)
        paired = self.phones()
        await self.tell_phones(text)
        await self.ctx.bus.publish("phone", text)
        where = "the companion app" if paired else "your Telegram chat, if it is set up"
        return ToolResult(f"Sent to {where}.")

    def log_chat(self, device_id: int, role: str, text: str) -> float:
        """Keeps the line. Its time tells the page whether it has drawn this line already."""
        now = time.time()
        self.ctx.store.execute("INSERT INTO chat VALUES (?, ?, ?, ?)", (device_id, now, role, text))
        self.ctx.store.execute("DELETE FROM chat WHERE device=? AND ts < (SELECT ts FROM chat WHERE "
                               "device=? ORDER BY ts DESC LIMIT 1 OFFSET ?)",
                               (device_id, device_id, CHAT_KEPT - 1))
        return now

    def approvals(self) -> list[dict]:
        if self.ctx.is_private():
            return []
        return [{**a, "phone_ok": phone_may_answer(a)} for a in self.ctx.open_approvals()]

    async def jobs(self) -> list[dict]:
        if self.ctx.is_private() or not self.ctx.run_tool:
            return []
        result = await self.ctx.run_tool("tasks__list", {})
        if result.is_error:
            return []
        return [m.groupdict() for line in result.content.splitlines() if (m := JOB_LINE.match(line))]

    async def state(self, device: dict) -> dict:
        rows = self.ctx.store.execute("SELECT ts, role, text FROM chat WHERE device=? ORDER BY ts",
                                      (device["id"],)).fetchall()
        return {"device": device["name"], "private": self.ctx.is_private(),
                "can_approve": device["can_approve"] and bool(self.ctx.settings.get("phone_approvals")),
                "approvals": self.approvals(), "language": self.ctx.settings.app_settings.get("language", "en"),
                "push": bool(self.ctx.store.execute("SELECT 1 FROM pushes WHERE device=?", (device["id"],)).fetchone()),
                "push_key": push.to_text(push.public_bytes(self.push_key())),
                "jobs": await self.jobs(), "files": self.files(),
                "app": (phone_app() or ("",))[0],  # the version of the Android app that came with this Jarvis
                "chat": [dict(zip(("ts", "role", "text"), row, strict=True)) for row in rows]}

    async def growth_report(self) -> dict:
        """Growth's read-only report for the phone (plugins/growth/phone_report.py fills it in on bus topic
        "growth_report"). Nothing in private chat; "off" when Growth isn't there to answer."""
        if self.ctx.is_private():
            return {"private": True}
        report = {}
        await self.ctx.bus.publish("growth_report", report)
        return report or {"off": True}

    def folder(self) -> Path:
        return documents_folder() / "Jarvis"

    def made_files(self) -> list[Path]:
        """The files Jarvis made (documents, pictures, videos), newest first. Only regular
        files directly in Documents\\Jarvis: never a path the phone names."""
        folder = self.folder()
        if not folder.is_dir():
            return []
        found = [p for p in folder.iterdir()
                 if p.is_file() and not p.is_symlink() and ".tmp." not in p.name]
        return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)[:FILES_SHOWN]

    def files(self) -> list[dict]:
        if self.ctx.is_private():
            return []
        return [{"id": file_id(p), "name": p.name, "size": p.stat().st_size,
                 "made": p.stat().st_mtime} for p in self.made_files()]

    def file(self, wanted: str) -> Path | None:
        if self.ctx.is_private():
            return None
        return next((p for p in self.made_files() if file_id(p) == wanted), None)

    # Talking

    async def ask(self, device: dict, text: str, request_id: str = "", live: bool = False,
                  route: str = "phone_chat") -> str:
        """live: said in a live call, so the answer is spoken there. route: the way it came, for feedback."""
        request_id = request_id or new_id()
        self.owners[request_id] = device["id"]
        self.refs.question(request_id, "phone_live" if live else route, time.time())
        self.log_chat(device["id"], "you", text)
        question = {"text": text, "request_id": request_id, "channel": "phone", "device_id": device["id"]}
        if live:
            question["call"] = device["id"]
        await self.ctx.bus.publish("ask", question)
        return request_id

    async def take_call(self, device: dict, by_name: bool, **line) -> dict:
        """Bus topic "live_call": the voice engine takes the phone's call (voice/live_call.py). Without
        one (the hub, Jarvis still starting) the phone takes turns instead. by_name: the phone lies
        nearby and only sentences that start with "Jarvis" are asked. line: "offer" or "socket"."""
        async def ask(words: str, request_id: str):
            await self.ask(device, words[:LONGEST_SENTENCE], request_id, live=True)

        event = {"device": device["id"], "address": self.address, "ask": ask, "by_name": by_name,
                 "first_words": lambda: self.ringer.greeting(device["id"]), **line}
        await self.ctx.bus.publish("live_call", event)
        return event

    async def live_call(self, device: dict, offer: dict, by_name: bool = False) -> tuple[int, dict]:
        """The direct line (WebRTC): the answer to the phone's offer."""
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        event = await self.take_call(device, by_name, offer=offer)
        if not event.get("answer"):
            return 503, {"error": "Jarvis can't take a live call now."}
        self.last_way = "direct"  # when it doesn't join, the phone comes back another way
        return 200, event["answer"]

    async def socket_call(self, device: dict, send, close, by_name: bool = False):
        """The same call over the page's own connection, when no direct line joins. The call, or None."""
        call = (await self.take_call(device, by_name, socket=(send, close))).get("call")
        if call:
            self.last_way = "relay"
        return call

    async def hear(self, audio: bytes) -> str:
        app = self.ctx.settings.app_settings
        language = app.get("language", "en")
        extra = {}
        if app.get("both_languages"):
            extra["both"] = True
        if custom := app.get("custom_words"):
            extra["custom_words"] = custom
        if corrections := app.get("corrections"):
            extra["corrections"] = corrections
        try:
            return await asyncio.to_thread(words, audio, language, **extra)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Companion voice note failed: {type(error).__name__}")
            return ""

    async def speak(self, text: str, language: str = "") -> bytes:
        """Jarvis's own chosen voice as MP3 for the phone, b"" when it may not or can't speak.
        language: the one this answer is in, when the caller worked it out (say)."""
        if self.ctx.is_private():
            return b""
        settings = self.ctx.settings.app_settings.all()
        if language:
            settings = {**settings, "language": language, "both_languages": False}
        try:
            return await speak_mp3(text, settings)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Companion TTS failed: {type(error).__name__}")
            return b""

    async def say(self, text: str, device: dict) -> dict:
        """An answer's sound for this phone, and what the phone may do with it: "audio" (MP3 or b""),
        "language" ("en", "ro"), and "voice": "pc" (play the audio), "phone" (no audio, and the user
        allowed the phone's own built-in voice: setting phone_own_voice) or "text" (only show it).
        The decision is made here, never on the phone. An answer too short to tell its language
        takes the one of this phone's answer before."""
        settings = self.ctx.settings.app_settings.all()
        language = spoken_language(spoken_part(text), settings, self.spoke.get(device["id"], ""))
        self.spoke[device["id"]] = language
        audio = await self.speak(text, language)
        own = bool(settings.get("phone_own_voice")) and not self.ctx.is_private()
        return {"audio": audio, "language": language, "voice": "pc" if audio else "phone" if own else "text"}

    def nodes_list(self) -> list[dict]:
        return [node.to_dict() for node in self.node_hub.list_nodes()]

    async def search_knowledge(self, query: str) -> tuple[int, dict]:
        """Search all personal knowledge from the phone; paused in private mode."""
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        cleaned = (query or "").strip()
        if not cleaned:
            return 400, {"error": "Write something to search for."}
        if not (self.ctx.run_tool and self.ctx.safe_tools and "knowledge__search" in self.ctx.safe_tools()):
            return 503, {"error": "Knowledge search isn't ready right now."}
        result = await self.ctx.run_tool("knowledge__search", {"query": cleaned, "limit": 8})
        if result.is_error:
            return 500, {"error": result.content}
        if result.empty:
            return 200, {"items": [], "text": result.content}
        items = []
        for block in result.content.split("\n\n"):
            lines = [line.strip() for line in block.splitlines() if line.strip()]
            if not lines:
                continue
            items.append({"title": lines[0], "snippet": " ".join(lines[1:])[:280]})
        return 200, {"items": items, "text": result.content}

    async def wake_node(self, device: dict, node_id: str, pin: str = "") -> tuple[int, dict]:
        """PIN-gated Wake-on-LAN for a saved device node from the phone."""
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        if not self.open_with_pin(device, pin):
            return 403, {"error": WRONG_PIN if pin else PIN_FIRST, "need_pin": not pin}
        node = self.node_hub.find(node_id)
        if not node or not node.mac:
            return 404, {"error": "No MAC address is saved for that device."}
        from core.nodes import send_wake_on_lan
        try:
            sent_mac = await asyncio.to_thread(send_wake_on_lan, node.mac)
        except (ValueError, OSError) as error:
            return 500, {"error": f"Couldn't wake {node.name}: {error}"}
        return 200, {"ok": True, "said": f"Sent a Wake-on-LAN packet to {node.name} ({sent_mac})."}

    async def run_node(self, device: dict, node_id: str, action: str, args: dict,
                       pin: str = "") -> tuple[int, dict]:
        """PIN-gated whitelisted action (info, lock, find_file) on an online device node."""
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        if action not in {"info", "lock", "find_file"}:
            return 400, {"error": "That device action isn't allowed from the phone."}
        if not self.open_with_pin(device, pin):
            return 403, {"error": WRONG_PIN if pin else PIN_FIRST, "need_pin": not pin}
        node = self.node_hub.find(node_id, online_only=True)
        if not node:
            return 404, {"error": "That device is offline."}
        try:
            reply = await self.node_hub.invoke(node.node_id, action, args)
        except TimeoutError:
            return 504, {"error": f"{node.name} didn't answer in time."}
        except ConnectionError as error:
            return 502, {"error": str(error)}
        return 200, {"ok": bool(reply.get("ok", True)), "said": str(reply.get("result") or "Done.")}

    async def on_nodes_request(self, req: dict):
        """Bus bridge so plugins/devices can list, look up, or invoke nodes on this hub."""
        if not isinstance(req, dict):
            return
        op = req.get("op")
        if op == "list":
            req["nodes"] = self.nodes_list()
        elif op == "find":
            node = self.node_hub.find(str(req.get("device") or ""))
            req["node"] = node.to_dict() if node else None
        elif op == "invoke":
            node = self.node_hub.find(str(req.get("device") or ""), online_only=True)
            if not node:
                offline = self.node_hub.find(str(req.get("device") or ""))
                req["error"] = (
                    f"{offline.name} is offline right now." if offline
                    else f"No connected device named '{req.get('device')}'."
                )
                return
            try:
                req["reply"] = await self.node_hub.invoke(
                    node.node_id,
                    str(req.get("action") or ""),
                    req.get("args") if isinstance(req.get("args"), dict) else {},
                )
            except TimeoutError:
                req["error"] = f"{node.name} didn't answer in time."
            except ConnectionError as error:
                req["error"] = str(error)

    async def take_picture(self, device: dict, data: bytes) -> str:
        """A picture shared from the phone goes into the conversation at the PC. Returns what is wrong, or ""."""
        picture = {"data": data, "problem": "Jarvis can't take pictures right now",
                   "session": str(device["id"])}  # the hub keeps it for this phone's next question
        await self.ctx.bus.publish("shared_picture", picture)
        if not picture["problem"]:
            self.log_chat(device["id"], "jarvis", HAVE_PHOTO)
        return picture["problem"]

    def issue_call_ticket(self, device: dict) -> tuple[int, dict]:
        """Issue a 60-second single-use ticket for opening the /api/call/ws WebSocket."""
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        now = time.monotonic()
        for key in [k for k, (_, exp) in self.call_tickets.items() if exp <= now]:
            del self.call_tickets[key]
        ticket = secrets.token_urlsafe(24)
        self.call_tickets[ticket] = (device["id"], now + 60.0)
        return 200, {"ticket": ticket, "expires_in": 60}

    def redeem_call_ticket(self, ticket: str) -> dict | None:
        """Consume a single-use call ticket and return its paired non-revoked device."""
        entry = self.call_tickets.pop(ticket, None)
        if not entry or entry[1] <= time.monotonic():
            return None
        dev_id = entry[0]
        return next((d for d in self.phones() if d["id"] == dev_id), None)

    async def ask_and_wait(self, device: dict, text: str, timeout: float = CALL_ANSWER_SECS,
                           asked=None) -> tuple[str, str]:
        """Ask Jarvis and await the reply directly for a live WebSocket voice call turn. asked gets
        the request id before Jarvis hears the question. An answer that comes after the wait, or
        after the turn was dropped, goes to the phone's event stream like any other."""
        request_id = new_id()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.call_waiters[request_id] = future
        self.owners[request_id] = device["id"]
        self.refs.question(request_id, "phone_turns", time.time())
        self.log_chat(device["id"], "you", text)
        if asked:
            await asked(request_id)
        await self.ctx.bus.publish(
            "ask",
            {"text": text, "request_id": request_id, "channel": "phone", "device_id": device["id"]},
        )
        try:
            reply = await asyncio.wait_for(future, timeout)
            return request_id, reply
        finally:
            self.call_waiters.pop(request_id, None)

    def cancel_call_turn(self, request_id: str):
        """Drop an interrupted voice call turn so its cancelled reply doesn't leak to SSE/push."""
        if not request_id:
            return
        self.owners.pop(request_id, None)
        waiter = self.call_waiters.pop(request_id, None)
        if waiter and not waiter.done():
            waiter.cancel()

    async def on_call_link_request(self, request: dict):
        """Bus topic 'call_link_request': gives Telegram /call the live Companion call URL."""
        if not isinstance(request, dict):
            return
        if self.ctx.is_private():
            request["reason"] = PRIVATE
            return
        if self.runner and self.url:
            request["ready"] = True
            request["url"] = f"{self.url}/?tab=chat&call=1"
        else:
            request["reason"] = self.trouble or STEPS["install"]

    async def on_reply(self, event):
        if not isinstance(event, dict):
            return
        request_id = event.get("request_id") or ""
        device_id = self.owners.pop(request_id, None)
        if device_id is None:
            return
        text = event.get("text", "")
        written = self.log_chat(device_id, "jarvis", text)
        if answer := self.refs.answered(device_id, request_id):
            await self.ctx.bus.publish("phone_feedback", {"do": "answered", **answer})
        waiter = self.call_waiters.pop(request_id, None)
        if waiter and not waiter.done():
            waiter.set_result(text)  # the call's socket carries it; on the stream too it showed twice
            return
        self.reply_on_stream(device_id, request_id, text, written)

    def reply_on_stream(self, device_id: int, request_id: str, text: str, ts: float | None = None):
        """An answer for the page's event stream, or a notification when the page is closed."""
        self.send(device_id, {"type": "reply", "request_id": request_id,
                              "text": text, "ts": ts or time.time()})
        if device_id not in self.listeners.values() and text:
            # The page was closed while Jarvis worked on it. The sender doesn't wait for the push service.
            spawn(self.notify(spoken_part(text), "chat", device_id, always=True), "phone answer")

    async def on_reply_part(self, part: dict):
        """The answer as it is being written. Each part has the whole text so far, so a slow phone
        misses nothing when some are left out: they never take the place of the answer itself."""
        device_id = self.owners.get(part["request_id"])
        event = {"type": "part", "request_id": part["request_id"], "text": part["text"], "step": part["step"],
                 "steps": part.get("steps", [])}
        for queue, owner in list(self.listeners.items()):
            if owner == device_id and queue.qsize() < EVENTS_WAITING // 2:
                queue.put_nowait(event)

    async def on_approvals(self, approvals: list[dict]):
        self.broadcast({"type": "approvals", "approvals": self.approvals()})
        new = [one for one in approvals
               if one["id"] not in self.seen_approvals and one.get("source") in PHONE_SOURCES]
        self.seen_approvals = {one["id"] for one in approvals}
        for one in new:
            spawn(self.on_announce(Alert(f"Waiting for your yes: {one['summary']}", "approval")), "phone approval")

    # Notifications

    def push_key(self):
        saved = self.ctx.secrets.get("push_key")
        if not saved:
            saved = push.new_key()
            self.ctx.secrets.set("push_key", saved)
        return push.read_key(saved)

    def subscribe(self, device: dict, data: dict) -> bool:
        """This phone wants notifications; the address its browser sent is checked."""
        found = push.good_subscription(data)
        if not found:
            return False
        self.ctx.store.execute("DELETE FROM pushes WHERE device=?", (device["id"],))
        self.ctx.store.execute("INSERT OR REPLACE INTO pushes VALUES (?, ?, ?, ?)",
                               (found["endpoint"], device["id"], found["p256dh"], found["auth"]))
        return True

    def unsubscribe_push(self, device: dict):
        self.ctx.store.execute("DELETE FROM pushes WHERE device=?", (device["id"],))

    async def on_announce(self, text: str):
        """Timers, finished tasks, approvals... by the same choice of kinds as the ntfy plugin."""
        if self.ctx.settings.get("only_when_away") and seconds_since_input() < AWAY_AFTER_SECS:
            return
        if message := for_phone(self.ctx.settings.app_settings, text):
            if getattr(text, "category", "") != "approval" and not self.ctx.is_private():
                self.broadcast({"type": "alert", "text": message})  # an open page shows approvals already
            await self.notify(message, "tasks" if getattr(text, "category", "") in ("approval", "job_done") else "home")

    def with_notices(self) -> set[int]:
        """The phones that notes and calls reach while Jarvis is closed there."""
        return {row[1] for row in self.push_rows()} | set(self.app_lines.values())

    def push_rows(self) -> list[tuple]:
        """The phones whose browser takes notifications: (endpoint, device, p256dh, auth)."""
        return self.ctx.store.execute("SELECT endpoint, device, p256dh, auth FROM pushes").fetchall()

    async def notify(self, text: str, tab: str = "home", device_id: int | None = None, always: bool = False,
                     tag: str = "") -> int:
        """Show it on the phones that want notifications (or one). How many got it. Without
        `always`, a phone that has the page open is left out: the page shows it. tag: it takes the
        place of the notification with the same tag (a missed call that of the ringing one)."""
        if self.ctx.is_private():
            return 0

        def wanted(owner: int) -> bool:
            return device_id in (None, owner) and (always or owner not in self.listeners.values())

        note = {"title": "Jarvis", "body": text.strip()[:push.LONGEST_TEXT], "tab": tab} | ({"tag": tag} if tag else {})
        self.last_note = max(self.last_note + 1, round(time.time() * 1000))
        notice = {"type": "notice", **note, "id": self.last_note}
        for phone in self.phones():
            if wanted(phone["id"]):
                self.app_notes.setdefault(phone["id"], deque(maxlen=NOTES_KEPT)).append(notice)
        apps = [queue for queue, owner in self.app_lines.items() if wanted(owner) and not queue.full()]
        for queue in apps:
            queue.put_nowait(notice)
        return len(apps) + await self.push_note(note, [row for row in self.push_rows() if wanted(row[1])])

    def notes_since(self, device_id: int, last: int) -> list[dict]:
        """What this phone's app missed while it was out of reach. last: the newest note it has seen; 0 for an
        app that starts now."""
        oldest = (time.time() - push.KEPT_SECS) * 1000
        return [note for note in self.app_notes.get(device_id, ()) if last and note["id"] > max(last, oldest)]

    async def push_note(self, note: dict, rows: list[tuple], keep_secs: int = push.KEPT_SECS) -> int:
        """Send one notification to these phones (push_rows). keep_secs: how long it waits for a phone that is off."""
        if self.ctx.is_private() or not rows:
            return 0
        key = self.push_key()
        async with httpx.AsyncClient(timeout=10) as client:
            results = await asyncio.gather(*(
                push.send(client, {"endpoint": endpoint, "p256dh": p256dh, "auth": auth}, note, key, keep_secs)
                for endpoint, _, p256dh, auth in rows))
        for row, result in zip(rows, results, strict=True):
            if result == "gone":
                self.ctx.store.execute("DELETE FROM pushes WHERE endpoint=?", (row[0],))
        if "failed" in results:
            self.ctx.log.warning("A phone notification wasn't taken by the push service")
        return results.count("sent")

    async def on_work(self, snapshot: dict):
        """Each step of a job arrives here; the phone only hears when what it shows changes."""
        if snapshot.get("kind") != "background" or self.ctx.is_private():
            return
        job_id, shown = snapshot.get("id"), (snapshot.get("status"), snapshot.get("goal", ""))
        if self.told_jobs.get(job_id) != shown:
            self.told_jobs[job_id] = shown
            self.broadcast({"type": "job", "id": job_id, "status": shown[0], "goal": shown[1]})

    def listen(self, device: dict, app: bool = False, since: int | None = None) -> asyncio.Queue:
        """An open page, or the Android app's line for calls and notes, which waits also while it is closed.
        since: the newest note this app has seen (None: an app from before the notes had numbers)."""
        queue = asyncio.Queue(maxsize=EVENTS_WAITING)
        (self.app_lines if app else self.listeners)[queue] = device["id"]
        if since is not None:
            now = max(self.last_note, round(time.time() * 1000))
            for event in [*self.notes_since(device["id"], since), {"type": "seen", "id": now}]:
                queue.put_nowait(event)
        if self.ringer.now:  # a page opened while it rings (by the notification, or ntfy) rings too
            queue.put_nowait(self.ringer.now.event())
        return queue

    def stop_listening(self, queue: asyncio.Queue):
        self.listeners.pop(queue, None)
        self.app_lines.pop(queue, None)

    def send(self, device_id: int, event: dict):
        for queue, owner in list(self.listeners.items()):
            if owner == device_id and not queue.full():
                queue.put_nowait(event)

    def broadcast(self, event: dict, apps: bool = False):
        """To every open page; apps: also to the Android apps that wait."""
        for queue in [*self.listeners, *(self.app_lines if apps else ())]:
            if not queue.full():
                queue.put_nowait(event)

    # Acting

    def open_with_pin(self, device: dict, pin: str) -> bool:
        """True while NEEDS_PIN is open for this phone, or with the right PIN now."""
        if self.unlocked.get(device["id"], 0) > time.monotonic():
            return True
        if not pin or not self.right_pin(device, pin):
            return False
        self.unlocked[device["id"]] = time.monotonic() + UNLOCKED_SECS
        return True

    async def on_phone_pin(self, question: dict):
        """Whether the phone that asked this question has its PIN open (core/phone_pin.py)."""
        device_id = self.owners.get(question["request_id"])
        question["open"] = self.unlocked.get(device_id, 0) > time.monotonic()

    def right_pin(self, device: dict, pin: str) -> bool:
        """Counts a wrong one; the fifth disconnects the phone."""
        if self.devices.check_pin(device["id"], pin):
            return True
        if device["id"] not in {one["id"] for one in self.phones()}:
            self.forget_phone(device["id"])
        return False

    async def control(self, device: dict, action: str, args: dict, pin: str = "") -> tuple[int, dict]:
        """(HTTP status, answer) for one tap on the phone. The work is done by ui/phone_control.py."""
        if action not in TAPS | NEEDS_PIN:
            return 404, {"error": "There is no such button."}
        if self.ctx.is_private():
            return 403, {"error": PRIVATE}
        if action in NEEDS_PIN and not self.open_with_pin(device, pin):
            return 403, {"error": WRONG_PIN if pin else PIN_FIRST, "need_pin": True}
        event = {"action": action, "args": args, "ok": False, "said": "Jarvis's window isn't there to do that.",
                 "data": None}
        await self.ctx.bus.publish("phone_control", event)
        if not event["ok"]:
            return 422, {"error": event["said"]}
        return 200, {"said": "" if event["data"] is not None else event["said"], "data": event["data"]}

    def place_for(self, name: str) -> Path | None:
        """Where a file from the phone goes: always a new name directly in Documents\\Jarvis. None for
        kinds Jarvis doesn't take."""
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name.replace("\\", "/").rpartition("/")[2])
        stem, ending = Path(name).stem.strip(" .")[:80] or "File", Path(name).suffix.lower()
        if ending not in SENT_KINDS:
            return None
        folder = self.folder()
        folder.mkdir(parents=True, exist_ok=True)
        path, number = folder / f"From phone {stem}{ending}", 2
        while path.exists():
            path, number = folder / f"From phone {stem} ({number}){ending}", number + 1
        return path

    async def approve(self, device: dict, approval_id: str, yes: bool, pin: str) -> tuple[int, str]:
        """(HTTP status, text). Allowed only for a device that may approve, for an approval the
        rules allow, with the right PIN; a no needs the PIN too."""
        approval = next((a for a in self.approvals() if a["id"] == approval_id), None)
        if not approval:
            return 404, "It isn't waiting any more."
        if not (device["can_approve"] and self.ctx.settings.get("phone_approvals")
                and approval["phone_ok"]):
            return 403, NOT_FROM_PHONE
        if not self.right_pin(device, pin):
            return 403, WRONG_PIN
        await self.ctx.bus.publish("answer_approval", {"id": approval_id, "yes": yes})
        return 200, "Done." if yes else "Declined."

    async def cancel(self, job_id: str) -> str:
        if not self.ctx.run_tool or not re.fullmatch(r"task-\d+", job_id):
            return "No such job."
        return (await self.ctx.run_tool("tasks__cancel", {"id": job_id})).content
