"""A text remote for the phone: a small page served on the home network address.

What the phone sends is handled like a typed question (bus topic "ask") and answered on the
PC. Protection: off by default, bound to the PC's private network address only, every request
needs the long random token in its path (kept in the keyring, shown once as a link), and each
phone gets only a few requests a minute. A "yes" is never accepted from the phone, so actions
that need confirmation are still confirmed at the PC.

Plain http: browsers only allow the microphone on https, so the phone's own keyboard
dictation is the way to speak. Anyone who can read the Wi-Fi traffic can read the token.
"""
import asyncio
import ctypes
import hmac
import ipaddress
import secrets
import socket
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from brain.confirm import is_yes
from core.plugin import BasePlugin, Intent, IntentMatch

PAGE = Path(__file__).with_name("page.html")
MAX_REQUESTS_PER_MINUTE = 20
MAX_BODY_BYTES = 2000
MAX_TEXT = 500
NOT_ON = "The phone remote is off. Turn it on in Jarvis settings first."
NO_NETWORK = "The phone remote didn't start: this PC has no home network address right now."
LINK_SHOWN = "The link is on the PC screen. The old one no longer works."
LINK_TEXT = (
    "Open this link on your phone (same Wi-Fi as this PC):\n\n{link}\n\n"
    "It is shown only once. Anyone who has it can type to Jarvis, so don't share it.\n"
    "Press Ctrl+C to copy this text. Say \"new phone remote link\" to replace it."
)


def lan_address() -> str | None:
    """This PC's address on the local network, or None if it has none or it isn't a private
    one. Connecting a UDP socket sends nothing; it only makes Windows pick the network card."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("8.8.8.8", 80))
        except OSError:
            return None
        address = probe.getsockname()[0]
    return address if ipaddress.ip_address(address).is_private else None


def show_link(link: str):
    """A Windows message box on its own thread (it blocks until OK is pressed)."""
    box = ctypes.windll.user32.MessageBoxW
    threading.Thread(target=box, args=(0, LINK_TEXT.format(link=link), "Jarvis phone remote",
                                       0x40000), daemon=True).start()


class RateLimit:
    """At most MAX_REQUESTS_PER_MINUTE per address, counted before the token is checked."""

    def __init__(self):
        self.times: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allows(self, address: str, now: float | None = None) -> bool:
        now = now or time.monotonic()
        with self.lock:
            times = self.times[address]
            while times and now - times[0] > 60:
                times.popleft()
            if len(times) >= MAX_REQUESTS_PER_MINUTE:
                return False
            times.append(now)
            return True


class RemotePlugin(BasePlugin):
    """Runs the page's HTTP server (standard library) on its own thread while turned on."""

    async def setup(self):
        self.server: ThreadingHTTPServer | None = None
        self.loop = asyncio.get_running_loop()
        if self.ctx.settings.get("on"):
            self.start()

    async def teardown(self):
        self.stop()

    async def on_settings_changed(self, key: str, value):
        self.stop()
        if self.ctx.settings.get("on"):
            self.start()

    def intents(self) -> list[Intent]:
        return [Intent(
            patterns=[r"(?:make |give me |show )?(?:a |the )?new (?:phone )?remote link"],
            handler=self.new_link, risk="confirm",
            confirm_prompt="Make a new phone remote link? The old one stops working.",
            examples=["New phone remote link", "Make a new remote link"])]

    async def new_link(self, match: IntentMatch) -> str:
        if not self.server:
            return NOT_ON
        self.ctx.secrets.set("token", secrets.token_urlsafe(32))
        show_link(self.link())
        return LINK_SHOWN

    def link(self) -> str:
        host, port = self.server.server_address
        return f"http://{host}:{port}/{self.ctx.secrets.get('token')}"

    def start(self):
        address = lan_address()
        if not address:
            self.ctx.log.warning(NO_NETWORK)
            return
        handler = make_handler(self, PAGE.read_bytes(), RateLimit())
        self.server = ThreadingHTTPServer((address, self.ctx.settings.get("port")), handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.ctx.log.info(f"Phone remote listening on {address}")
        if not self.ctx.secrets.get("token"):
            self.ctx.secrets.set("token", secrets.token_urlsafe(32))
            show_link(self.link())

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def token_matches(self, path: str) -> bool:
        token = self.ctx.secrets.get("token") or ""
        return bool(token) and hmac.compare_digest(path.encode(), f"/{token}".encode())

    def ask(self, text: str):
        """Called on a server thread: hands the sentence to Jarvis on the app's event loop."""
        asyncio.run_coroutine_threadsafe(self.ctx.bus.publish("ask", text), self.loop)


def make_handler(plugin: RemotePlugin, page: bytes, limit: RateLimit):
    class Handler(BaseHTTPRequestHandler):
        """GET /<token> gives the page, POST /<token> takes one sentence. Nothing else."""

        timeout = 10
        server_version = "Jarvis"
        sys_version = ""

        def log_message(self, format, *args):
            """The default prints every request line, and the line contains the token."""

        def answer(self, status: int, body: bytes, kind: str = "text/plain; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self) -> bool:
            if not limit.allows(self.client_address[0]):
                self.answer(429, b"Too many requests. Wait a minute.")
                return False
            if not plugin.token_matches(self.path):
                self.answer(404, b"Not found.")
                return False
            return True

        def do_GET(self):
            if self.allowed():
                self.answer(200, page, "text/html; charset=utf-8")

        def do_POST(self):
            if not self.allowed():
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdigit() or int(length) > MAX_BODY_BYTES:
                self.answer(413, b"Too long.")
                return
            text = self.rfile.read(int(length)).decode("utf-8", "replace").strip()
            if not text or len(text) > MAX_TEXT:
                self.answer(400, f"Send 1 to {MAX_TEXT} characters.".encode())
            elif is_yes(text):
                self.answer(403, b"A yes only counts at the PC: say it or press Yes there.")
            else:
                plugin.ask(text)
                self.answer(200, b"Sent. Jarvis answers on the PC.")

    return Handler
