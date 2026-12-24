"""The companion: a small web app for the phone, served by this PC over Tailscale.

From the phone the user can chat or send a voice note, see background jobs and cancel them,
open the files Jarvis made, and answer approvals that the rules allow. The server binds only
to this PC's Tailscale address (100.64.0.0/10), speaks only HTTPS (the certificate from
`tailscale cert`) and refuses to start otherwise. A phone pairs once ("pair my phone": a code
shown on the PC, valid 5 minutes) and keeps a device token in the browser's storage; only its
hash is kept here. That is acceptable inside the private Tailscale network: whoever holds the
unlocked phone can chat, but approvals also need the PIN.

Phone approvals (the user's decision, 2026-12-14): only for background jobs, protocols and
schedules, never for payments, deleting or calls, each with the PIN. Everything else waits
for the PC. Questions from the phone go through the same router and confirm rules as typed
text, with channel "phone", and are not spoken at the PC.
"""
import asyncio
import hashlib
import ipaddress
import json
import re
import ssl
import subprocess
import time
from pathlib import Path

from aiohttp import web

from core.approvals import new_id
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.companion.devices import Devices
from plugins.companion.server import make_app
from plugins.documents.plugin import documents_folder
from voice.voice_note import words

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
PHONE_SOURCES = ("job", "protocol", "schedule")
NEVER_FROM_PHONE = {"hidden_browser__press_final"}
RISKY = re.compile(r"\b(pay|payment|paid|purchase|buy|order|checkout|check out|transfer|money|"
                   r"donate|subscribe|subscription|delete|deleting|remove|trash|erase|wipe|"
                   r"call|calls|dial|phone call|"
                   r"pl[aă]t\w*|cump[aă]r\w*|comand\w*|doneaz\w*|abon\w*|"
                   r"[sșş]terg\w*|elimin\w*|sun[aă])\b|__delete|__call",
                   re.IGNORECASE)
CHAT_KEPT = 50
FILES_SHOWN = 40
NO_CERT = ("The companion needs Tailscale and its HTTPS certificate: install Tailscale on this PC "
           "and the phone, run `tailscale cert <this PC's name>.ts.net` once, and enter the two "
           "file paths in the companion settings.")
NO_TAILSCALE = "The companion didn't start: this PC has no Tailscale address. Is Tailscale on?"
PAIR_TEXT = ("On your phone (with Tailscale on) open {url} and enter the code {code}. It works "
             "once, for 5 minutes.")
WRONG_PIN = "Wrong PIN."
NOT_FROM_PHONE = "This one can only be answered at the PC."
JOB_LINE = re.compile(r"^(?P<id>task-\d+) \[(?P<status>[a-z_]+)\] (?P<goal>.*)$")


def tailscale(*args: str) -> str:
    """Output of the tailscale command, or "" when it isn't installed or fails."""
    try:
        done = subprocess.run(["tailscale", *args], check=False, capture_output=True, text=True, timeout=5,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def tailscale_address() -> str | None:
    for line in tailscale("ip", "-4").splitlines():
        try:
            if ipaddress.ip_address(line.strip()) in TAILSCALE_NET:
                return line.strip()
        except ValueError:
            continue
    return None


def tailscale_name() -> str:
    try:
        return json.loads(tailscale("status", "--json") or "{}")["Self"]["DNSName"].rstrip(".")
    except (ValueError, KeyError, TypeError):
        return ""


def bindable(address: str) -> bool:
    """Only a Tailscale address (or this PC itself, for tests); never 0.0.0.0 or a public one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip in TAILSCALE_NET or ip.is_loopback


def phone_may_answer(approval: dict) -> bool:
    words = " ".join(str(approval.get(key) or "") for key in ("tool", "summary", "target"))
    return (approval.get("source") in PHONE_SOURCES
            and approval.get("tool") not in NEVER_FROM_PHONE and not RISKY.search(words))


def file_id(path: Path) -> str:
    return hashlib.sha256(path.name.encode()).hexdigest()[:16]


class CompanionPlugin(BasePlugin):
    """Runs the companion server while set up, pairs phones and routes their answers."""

    async def setup(self):
        self.devices = Devices(self.ctx.store)
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS chat (device INTEGER, ts REAL, "
                               "role TEXT, text TEXT)")
        self.owners: dict[str, int] = {}
        self.listeners: dict[asyncio.Queue, int] = {}
        self.hosts: set[str] = set()
        self.url = ""
        self.trouble = ""
        self.runner: web.AppRunner | None = None
        self.unsubscribe = [
            self.ctx.bus.subscribe("reply", self.on_reply),
            self.ctx.bus.subscribe("approvals", self.on_approvals),
            self.ctx.bus.subscribe("work", self.on_work),
        ]
        await self.start()

    async def teardown(self):
        for unsubscribe in self.unsubscribe:
            unsubscribe()
        await self.stop()

    async def on_settings_changed(self, key: str, value):
        await self.stop()
        await self.start()

    def not_ready(self) -> str | None:
        return self.trouble or None

    def problem(self) -> str | None:
        """Only once the user started setting it up (a certificate entered)."""
        return self.trouble if self.trouble and self.ctx.settings.get("cert_file") else None

    async def start(self, address: str | None = None, name: str | None = None):
        """Start serving on the Tailscale address with the Tailscale certificate."""
        self.trouble = ""
        cert, key = (str(self.ctx.settings.get(k) or "").strip() for k in ("cert_file", "key_file"))
        if not (cert and key and Path(cert).is_file() and Path(key).is_file()):
            self.trouble = NO_CERT
            return
        address = address or await asyncio.to_thread(tailscale_address)
        if not address or not bindable(address):
            self.trouble = NO_TAILSCALE
            return
        name = name if name is not None else (str(self.ctx.settings.get("host_name") or "").strip()
                                              or await asyncio.to_thread(tailscale_name))
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        port = int(self.ctx.settings.get("port"))
        self.hosts = {f"{h}:{port}".lower() for h in (name, address) if h}
        self.url = f"https://{name or address}:{port}"
        self.runner = web.AppRunner(make_app(self), access_log=None, shutdown_timeout=3)
        await self.runner.setup()
        await web.TCPSite(self.runner, address, port, ssl_context=context).start()
        self.ctx.log.info(f"Companion serving on {address}:{port}")

    async def stop(self):
        self.end_streams("closing")
        if self.runner:
            await self.runner.cleanup()
        self.runner = None

    def end_streams(self, how: str, device_id: int | None = None):
        """Close the open pages' event streams (of one device, or all). how: "bye" makes the
        page forget this PC (unpaired); after "closing" it connects again later."""
        for queue, owner in list(self.listeners.items()):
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
            Intent(patterns=[r"^(?:which|what) phones? (?:are|is) (?:paired|connected)$"],
                   handler=self.paired, examples=["Which phones are paired?"]),
        ]

    async def pair(self, match: IntentMatch) -> str:
        if not self.runner:
            return self.trouble or NO_CERT
        code = self.devices.new_code()
        return PAIR_TEXT.format(url=self.url, code=" ".join(code[i:i + 3] for i in (0, 3)))

    async def unpair(self, match: IntentMatch) -> str:
        count = self.devices.revoke()
        self.end_streams("bye")
        return f"Unpaired {count} phone{'s' if count != 1 else ''}." if count else "No phone was paired."

    async def paired(self, match: IntentMatch) -> str:
        names = [d["name"] for d in self.devices.all() if not d["revoked"]]
        return ("Paired: " + ", ".join(names) + ".") if names else "No phone is paired."

    # What the phone sees

    def tools(self) -> list[Tool]:
        return [Tool(name="send_to_phone",
                     description="Send a text (the last answer, an address, a list) to the user's "
                                 "own phone: the companion app, and their own Telegram chat if "
                                 "set up (\"send this to my phone\", \"continue on the phone\").",
                     input_schema={"type": "object", "properties": {"text": {"type": "string"}},
                                   "required": ["text"]},
                     handler=self.send_to_phone)]

    async def send_to_phone(self, args: dict) -> ToolResult:
        text = str(args.get("text", "")).strip()[:4000]
        if not text:
            return ToolResult("Nothing to send.", is_error=True)
        paired = [d for d in self.devices.all() if not d["revoked"]]
        for device in paired:
            self.log_chat(device["id"], "jarvis", text)
        self.broadcast({"type": "note", "text": text})
        await self.ctx.bus.publish("phone", text)
        where = "the companion app" if paired else "your Telegram chat, if it is set up"
        return ToolResult(f"Sent to {where}.")

    def log_chat(self, device_id: int, role: str, text: str):
        self.ctx.store.execute("INSERT INTO chat VALUES (?, ?, ?, ?)", (device_id, time.time(), role, text))
        self.ctx.store.execute("DELETE FROM chat WHERE device=? AND ts < (SELECT ts FROM chat WHERE "
                               "device=? ORDER BY ts DESC LIMIT 1 OFFSET ?)",
                               (device_id, device_id, CHAT_KEPT - 1))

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
                "can_approve": device["can_approve"], "approvals": self.approvals(),
                "jobs": await self.jobs(), "files": self.files(),
                "chat": [dict(zip(("ts", "role", "text"), row, strict=True)) for row in rows]}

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

    async def ask(self, device: dict, text: str) -> str:
        request_id = new_id()
        self.owners[request_id] = device["id"]
        self.log_chat(device["id"], "you", text)
        await self.ctx.bus.publish("ask", {"text": text, "request_id": request_id, "channel": "phone"})
        return request_id

    async def hear(self, audio: bytes) -> str:
        language = self.ctx.settings.app_settings.get("language", "en")
        try:
            return await asyncio.to_thread(words, audio, language)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Companion voice note failed: {type(error).__name__}")
            return ""

    async def take_picture(self, data: bytes) -> str:
        """A picture shared from the phone goes into the conversation at the PC. Returns what is wrong, or ""."""
        picture = {"data": data, "problem": "Jarvis can't take pictures right now"}
        await self.ctx.bus.publish("shared_picture", picture)
        return picture["problem"]

    async def on_reply(self, event):
        if not isinstance(event, dict):
            return
        device_id = self.owners.pop(event.get("request_id") or "", None)
        if device_id is None:
            return
        self.log_chat(device_id, "jarvis", event.get("text", ""))
        self.send(device_id, {"type": "reply", "request_id": event["request_id"],
                              "text": event.get("text", "")})

    async def on_approvals(self, approvals: list[dict]):
        self.broadcast({"type": "approvals", "approvals": self.approvals()})

    async def on_work(self, snapshot: dict):
        if snapshot.get("kind") == "background" and not self.ctx.is_private():
            self.broadcast({"type": "job", "id": snapshot.get("id"), "status": snapshot.get("status"),
                            "goal": snapshot.get("goal", "")})

    def listen(self, device: dict) -> asyncio.Queue:
        queue = asyncio.Queue(maxsize=100)
        self.listeners[queue] = device["id"]
        return queue

    def stop_listening(self, queue: asyncio.Queue):
        self.listeners.pop(queue, None)

    def send(self, device_id: int, event: dict):
        for queue, owner in list(self.listeners.items()):
            if owner == device_id and not queue.full():
                queue.put_nowait(event)

    def broadcast(self, event: dict):
        for queue in list(self.listeners):
            if not queue.full():
                queue.put_nowait(event)

    # Acting

    async def approve(self, device: dict, approval_id: str, yes: bool, pin: str) -> tuple[int, str]:
        """(HTTP status, text). Allowed only for a device that may approve, for an approval the
        rules allow, with the right PIN; a no needs the PIN too."""
        approval = next((a for a in self.approvals() if a["id"] == approval_id), None)
        if not approval:
            return 404, "It isn't waiting any more."
        if not (device["can_approve"] and self.ctx.settings.get("phone_approvals")
                and approval["phone_ok"]):
            return 403, NOT_FROM_PHONE
        if not self.devices.check_pin(device["id"], pin):
            if any(d["id"] == device["id"] and d["revoked"] for d in self.devices.all()):
                self.end_streams("bye", device["id"])
            return 403, WRONG_PIN
        await self.ctx.bus.publish("answer_approval", {"id": approval_id, "yes": yes})
        return 200, "Done." if yes else "Declined."

    async def cancel(self, job_id: str) -> str:
        if not self.ctx.run_tool or not re.fullmatch(r"task-\d+", job_id):
            return "No such job."
        return (await self.ctx.run_tool("tasks__cancel", {"id": job_id})).content
