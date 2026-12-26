"""Calling Jarvis from your own mobile: you dial your Telnyx number, type your PIN and talk.

Telnyx reaches this PC through Tailscale Funnel, so the address is on the public internet and
a caller's number can be forged. What protects it, all in this file:
- every webhook must carry Telnyx's Ed25519 signature and a fresh timestamp (`signed`);
- the caller must be the number in "Your mobile", and inbound calls must be switched on;
- nothing can be asked before the PIN was typed on the phone's keypad (3 wrong ones hang up,
  5 in a day refuse calls until tomorrow);
- the call's sound comes over a WebSocket that opens only with a one-time token made for the
  call that was just answered, and whose first message must name that call;
- one call at a time ("phone_line"), the longest call and the month's cost limit.

The call itself is turn by turn, like the companion's call: the caller's 8 kHz sound, a simple
end-of-speech detector (`Listener`), the words (voice/voice_note.py), bus topic "ask" with
channel "phone", the answer in Jarvis's voice (voice/phone_tts.py) sent back as 8 kHz sound.
So a call asks exactly what the phone's chat can ask: nothing is approved by voice here, and
the screen, protocols and sleep stay behind the phone app's PIN.
"""
import asyncio
import base64
import binascii
import hmac
import io
import json
import re
import secrets
import time
import wave
from collections import deque
from dataclasses import dataclass, field

import av
import numpy as np
from aiohttp import web
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from core.alerts import Alert
from core.approvals import new_id
from core.loops import spawn
from core.replies import spoken_part
from core.resources import busy, hold
from plugins.calls import telnyx
from voice.phone_tts import speak_mp3
from voice.voice_note import words

RATE = 8000
FRAME = 160  # 20 ms
LOUD = 500  # a frame's loudness (RMS of 16-bit samples) that counts as a voice on a phone line
START_FRAMES = 4  # 80 ms of voice starts a sentence
OVER_VOICE_FRAMES = 12  # while Jarvis speaks it takes longer: its own voice can come back a little
QUIET_FRAMES = 40  # 0.8 s of quiet ends it
BEFORE_FRAMES = 15
SHORTEST_FRAMES = 12
LONGEST_FRAMES = 45 * 50
SOUND_PIECE = 4000  # half a second per message to Telnyx

SIGNATURE_HEADER = "telnyx-signature-ed25519"
TIMESTAMP_HEADER = "telnyx-timestamp"
SIGNED_WITHIN_SECS = 300
MAX_BODY = 64 * 1024
UNSIGNED_A_MINUTE = 60
TOKEN_SECS = 30
SOCKET_WAIT_SECS = 15
PIN_SECS = 45
ANSWER_SECS = 60
GOODBYE_SECS = 6
WRONG_A_CALL = 3
WRONG_A_DAY = 5
VALID_PIN = re.compile(r"^\d{4,8}$")
OWNER = "a call from your mobile"

SAYINGS = {
    "en": {"pin": "Hi. Type your PIN.", "wrong": "Wrong PIN. Try again.", "locked": "Wrong PIN. Goodbye.",
           "hello": "I'm listening.", "still": "Still working on it.", "limit": "I have to hang up now. Bye.",
           "private": "Private chat is on at the PC. Bye."},
    "ro": {"pin": "Bună. Tastează PIN-ul.", "wrong": "PIN greșit. Mai încearcă.", "locked": "PIN greșit. La revedere.",
           "hello": "Te ascult.", "still": "Încă lucrez la asta.", "limit": "Trebuie să închid acum. Pa.",
           "private": "Chatul privat e pornit la PC. Pa."},
}
NEEDS = {
    "telnyx": "Calling Jarvis needs Telnyx first: choose it as the phone provider and enter the API key.",
    "mobile": "Calling Jarvis needs your mobile number with the country code in \"Your mobile\".",
    "key": "Calling Jarvis needs Telnyx's public key (Mission Control > Keys & Credentials > Public Key).",
    "pin": "Calling Jarvis needs a PIN of 4 to 8 digits in the calls settings. You type it on the phone's keypad.",
    "funnel": "Calling Jarvis needs this PC's Tailscale Funnel name in the calls settings.",
}
PORT_TAKEN = "Calling Jarvis is off: port {port} on this PC is used by something else. Choose another in the calls settings."
WRONG_PINS = "A call from your mobile number gave a wrong PIN {count} times, so I hung up."


def _ulaw_table() -> np.ndarray:
    table = np.zeros(256, np.int16)
    for byte in range(256):
        code = ~byte & 0xFF
        size = ((((code & 0x0F) << 3) + 0x84) << ((code >> 4) & 7)) - 0x84
        table[byte] = -size if code & 0x80 else size
    return table


ULAW = _ulaw_table()


def from_ulaw(data: bytes) -> np.ndarray:
    """The phone network's 8-bit sound (G.711 mu-law) as 16-bit samples."""
    return ULAW[np.frombuffer(data, np.uint8)]


def to_ulaw(samples: np.ndarray) -> bytes:
    wide = samples.astype(np.int32)
    size = np.minimum(np.abs(wide), 32635) + 0x84
    exponent = np.floor(np.log2(size)).astype(np.int32) - 7
    mantissa = (size >> (exponent + 3)) & 0x0F
    sign = np.where(wide < 0, 0x80, 0)
    return (~(sign | (exponent << 4) | mantissa) & 0xFF).astype(np.uint8).tobytes()


def mp3_to_ulaw(mp3: bytes) -> bytes:
    chunks = []
    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    with av.open(io.BytesIO(mp3)) as container:
        for frame in container.decode(audio=0):
            chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
    chunks += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]
    return to_ulaw(np.concatenate(chunks)) if chunks else b""


def as_wav(samples: np.ndarray) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(samples.astype(np.int16).tobytes())
    return out.getvalue()


def normalize_phone(number: str) -> str:
    """A phone number as "+" and digits for exact matching, or "" when it isn't one."""
    cleaned = re.sub(r"[\s().-]+", "", (number or "").strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if cleaned and not cleaned.startswith("+") and cleaned.isdigit():
        cleaned = "+" + cleaned
    return cleaned if re.fullmatch(r"\+\d{8,15}", cleaned) else ""


def public_key(text: str) -> Ed25519PublicKey | None:
    """Telnyx's public key as Mission Control shows it (base64 of 32 bytes), or None."""
    try:
        raw = base64.b64decode((text or "").strip(), validate=True)
        return Ed25519PublicKey.from_public_bytes(raw) if len(raw) == 32 else None
    except (binascii.Error, ValueError):
        return None


def signed(key: Ed25519PublicKey | None, headers, body: bytes, now: float | None = None) -> bool:
    """True when Telnyx signed this webhook within the last five minutes. Telnyx signs
    "<timestamp>|<body>" and sends the signature (base64) and the timestamp as headers."""
    stamp = headers.get(TIMESTAMP_HEADER, "")
    try:
        signature = base64.b64decode(headers.get(SIGNATURE_HEADER, ""), validate=True)
        age = abs((time.time() if now is None else now) - int(stamp))
    except (binascii.Error, ValueError):
        return False
    if key is None or age > SIGNED_WITHIN_SECS:
        return False
    try:
        key.verify(signature, stamp.encode() + b"|" + body)
    except InvalidSignature:
        return False
    return True


class Listener:
    """Finds the caller's sentences in the call's sound: a moment of voice starts one, 0.8 s of
    quiet ends it. Quiet line noise is learned (`floor`), so a noisy line doesn't count as a voice."""

    def __init__(self):
        self.left = np.zeros(0, np.int16)
        self.floor = 0.0
        self.reset()

    def reset(self):
        self.before: list[np.ndarray] = []
        self.frames: list[np.ndarray] = []
        self.loud_run = 0
        self.quiet = 0
        self.talking = False

    def feed(self, samples: np.ndarray, start_frames: int = START_FRAMES) -> np.ndarray | None:
        """Takes the next sound; gives a whole sentence back when one just ended."""
        samples = np.concatenate([self.left, samples])
        sentence = None
        while len(samples) >= FRAME:
            ended = self.frame(samples[:FRAME], start_frames)
            sentence = ended if ended is not None else sentence
            samples = samples[FRAME:]
        self.left = samples
        return sentence

    def frame(self, frame: np.ndarray, start_frames: int) -> np.ndarray | None:
        level = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
        loud = level > max(LOUD, 3 * self.floor)
        if not loud:
            self.floor = 0.95 * self.floor + 0.05 * level
        if not self.talking:
            self.before = [*self.before[-BEFORE_FRAMES:], frame]
            self.loud_run = self.loud_run + 1 if loud else 0
            if self.loud_run >= start_frames:
                self.talking, self.frames, self.quiet = True, self.before, 0
            return None
        self.frames.append(frame)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet < QUIET_FRAMES and len(self.frames) < LONGEST_FRAMES:
            return None
        frames, voiced = self.frames, len(self.frames) - self.quiet
        self.reset()
        return np.concatenate(frames) if voiced >= SHORTEST_FRAMES else None


@dataclass
class Call:
    """The one call that is on: from the answer to the hang-up."""

    id: str
    control_id: str
    token: str
    token_until: float
    socket: asyncio.Future
    started: float = field(default_factory=time.monotonic)
    ws: web.WebSocketResponse | None = None
    task: asyncio.Task | None = None
    unlocked: bool = False
    locked: bool = False  # too many wrong PINs: no key counts any more, also before the call has ended
    wrong: int = 0
    keys: dict = field(default_factory=lambda: {"socket": "", "webhook": ""})
    taken: int = 0
    entry: str = ""
    listener: Listener = field(default_factory=Listener)
    voice: asyncio.Lock = field(default_factory=asyncio.Lock)
    thinking: bool = False
    speaking_until: float = 0.0
    ending: bool = False
    how: str = ""
    timers: list = field(default_factory=list)
    tasks: set = field(default_factory=set)


class Inbound:
    """The small server Telnyx talks to, and the call it carries. Owned by the calls plugin."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.ctx = plugin.ctx
        self.runner: web.AppRunner | None = None
        self.port = 0
        self.trouble = ""
        self.call: Call | None = None
        self.asked: dict[str, asyncio.Future] = {}
        self.recent: deque[float] = deque()
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS inbound_wrong (day TEXT PRIMARY KEY, count INTEGER)")
        self.unsubscribe = self.ctx.bus.subscribe("reply", self.on_reply)

    # Settings

    def setting(self, name: str) -> str:
        return str(self.ctx.settings.get(name) or "").strip()

    def pin(self) -> str:
        pin = self.setting("inbound_pin")
        return pin if VALID_PIN.match(pin) else ""

    def missing(self) -> str:
        """What the user still has to enter before Jarvis can be called, in one sentence, or ""."""
        if not self.plugin.phone_works():
            return NEEDS["telnyx"]
        if not normalize_phone(self.setting("your_mobile")):
            return NEEDS["mobile"]
        if not public_key(self.setting("telnyx_public_key")):
            return NEEDS["key"]
        if not self.pin():
            return NEEDS["pin"]
        if not self.setting("funnel_host"):
            return NEEDS["funnel"]
        return ""

    def sentence(self, what: str) -> str:
        language = self.ctx.settings.app_settings.get("language", "en")
        return SAYINGS.get(language, SAYINGS["en"])[what]

    def public_address(self) -> str:
        port = int(self.ctx.settings.get("inbound_funnel_port") or 443)
        return self.setting("funnel_host") + ("" if port == 443 else f":{port}")

    # The server

    async def apply(self):
        """Start, stop or restart the server so that it fits the settings as they are now."""
        on = bool(self.ctx.settings.get("allow_inbound_from_owner"))
        self.trouble = self.missing() if on else ""
        port = int(self.ctx.settings.get("inbound_port") or 8768)
        wanted = on and not self.trouble
        if self.runner and (not wanted or port != self.port):
            await self.stop()
        if wanted and not self.runner:
            runner = web.AppRunner(self.make_app())
            await runner.setup()
            try:
                await web.TCPSite(runner, "127.0.0.1", port).start()
            except OSError:
                await runner.cleanup()
                self.trouble = PORT_TAKEN.format(port=port)
                return
            self.runner, self.port = runner, port

    async def stop(self):
        if self.call and self.call.task:
            self.call.task.cancel()
            await asyncio.gather(self.call.task, return_exceptions=True)
        if self.runner:
            await self.runner.cleanup()
        self.runner, self.port = None, 0

    async def teardown(self):
        self.unsubscribe()
        await self.stop()

    def make_app(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_post("/telnyx/inbound", self.webhook)
        app.router.add_get("/telnyx/media", self.media)
        return app

    # Telnyx's webhooks

    async def webhook(self, request: web.Request) -> web.Response:
        body = await request.read()
        if not signed(public_key(self.setting("telnyx_public_key")), request.headers, body):
            # Only these are counted: junk from anybody must never keep Telnyx's own requests out.
            now = time.monotonic()
            while self.recent and self.recent[0] < now - 60:
                self.recent.popleft()
            if len(self.recent) <= UNSIGNED_A_MINUTE:
                self.recent.append(now)
            return web.Response(status=429 if len(self.recent) > UNSIGNED_A_MINUTE else 403)
        try:
            data = json.loads(body)["data"]
            event, info = str(data["event_type"]), data["payload"]
            control_id = str(info["call_control_id"])
        except (ValueError, KeyError, TypeError):
            return web.Response(status=400)
        call = self.call
        if event == "call.initiated" and info.get("direction") == "incoming":
            if (call and control_id == call.control_id) or self.known(control_id):
                return web.json_response({"action": "ignored"})  # Telnyx sent it again
            return web.json_response({"action": await self.ring(control_id, str(info.get("from") or ""))})
        if not call or control_id != call.control_id:  # also every event of a call Jarvis made itself
            return web.json_response({"action": "ignored"})
        if event == "call.dtmf.received":
            self.key_pressed(call, "webhook", str(info.get("digit") or ""))
        elif event == "call.hangup":
            self.hang_up(call, "You hung up")
        return web.json_response({"action": "noted"})

    def known(self, control_id: str) -> bool:
        return bool(self.ctx.store.execute("SELECT 1 FROM calls WHERE provider_call_id=?", (control_id,)).fetchone())

    def why_not(self, caller: str) -> tuple[str, str]:
        """Why this call isn't answered ("" when it is), and what Telnyx tells the caller."""
        mobile = normalize_phone(self.setting("your_mobile"))
        if not self.ctx.settings.get("allow_inbound_from_owner") or self.missing():
            return "calling Jarvis is off", "CALL_REJECTED"
        if self.ctx.is_private():
            return "private chat is on", "CALL_REJECTED"
        if not hmac.compare_digest(normalize_phone(caller).encode(), mobile.encode()):
            return "not your mobile number", "CALL_REJECTED"
        if self.wrong_today() >= WRONG_A_DAY:
            return "too many wrong PINs today", "CALL_REJECTED"
        if self.call or self.plugin.session or busy("phone_line"):
            return "another call is on", "USER_BUSY"
        if self.plugin.over_limit(free=False, inbound=True):
            return "the calls limit is reached", "USER_BUSY"
        return "", ""

    async def ring(self, control_id: str, caller: str) -> str:
        key = self.plugin.key()
        why, cause = self.why_not(caller)
        if why:
            self.ctx.log.warning(f"A call to Jarvis was refused: {why}")
            try:
                await telnyx.reject(key, control_id, cause)
            except telnyx.ProviderError as problem:
                self.ctx.log.warning(f"Couldn't refuse a call: {problem}")
            return "rejected"
        token = secrets.token_urlsafe(24)
        call = self.call = Call(new_id(), control_id, token, time.monotonic() + TOKEN_SECS,
                                asyncio.get_running_loop().create_future())
        try:
            await telnyx.answer(key, control_id, f"wss://{self.public_address()}/telnyx/media?token={token}")
        except telnyx.ProviderError as problem:
            self.call = None
            self.ctx.log.warning(f"Couldn't answer a call: {problem}")
            return "failed"
        plan = {"to": {"name": "You (you called Jarvis)", "number": ""}, "via": "phone", "objective": "You called Jarvis"}
        self.ctx.store.execute("INSERT INTO calls (id, plan, request_id, created, started, status, provider_call_id, "
                               "inbound) VALUES (?, ?, '', ?, ?, 'talking', ?, 1)",
                               (call.id, json.dumps(plan), time.time(), time.time(), control_id))
        call.task = spawn(self.run(call), "call to Jarvis")
        return "answered"

    # The call's sound

    async def media(self, request: web.Request) -> web.StreamResponse:
        call, token = self.call, request.query.get("token", "")
        if (not call or not call.token or time.monotonic() > call.token_until
                or not hmac.compare_digest(token.encode(), call.token.encode())):
            return web.Response(status=403)
        call.token = ""
        ws = web.WebSocketResponse(max_msg_size=MAX_BODY)
        await ws.prepare(request)
        call.socket.set_result(ws)
        await asyncio.gather(call.task, return_exceptions=True)
        return ws

    async def run(self, call: Call):
        """The whole call, holding the phone line."""
        try:
            async with hold("phone_line", OWNER):
                call.ws = await asyncio.wait_for(asyncio.shield(call.socket), SOCKET_WAIT_SECS)
                await self.listen(call)
        except TimeoutError:
            call.how = "The call's sound never came"
        except Exception:
            self.ctx.log.exception("A call to Jarvis broke off")
            call.how = "It broke off"
        finally:
            await self.close(call)

    async def listen(self, call: Call):
        started = False
        loop = asyncio.get_running_loop()
        async for message in call.ws:
            try:
                data = json.loads(message.data) if message.type == web.WSMsgType.TEXT else None
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            event = data.get("event")
            if event == "start" and not started:
                if (data.get("start") or {}).get("call_control_id") != call.control_id:
                    call.how = "It wasn't this call's sound"
                    return
                started = True
                minutes = int(self.ctx.settings.get("max_minutes"))
                call.timers = [loop.call_later(PIN_SECS, self.pin_time_over, call),
                               loop.call_later(minutes * 60, self.time_over, call)]
                self.later(call, self.say(call, self.sentence("pin")))
            elif not started:
                continue
            elif event == "dtmf":
                self.key_pressed(call, "socket", str((data.get("dtmf") or {}).get("digit") or ""))
            elif event == "media":
                self.sound(call, str((data.get("media") or {}).get("payload") or ""))
            elif event == "stop":
                return

    def later(self, call: Call, work):
        """Something that speaks, beside the loop that reads the call's sound."""
        task = spawn(work, "call to Jarvis")
        call.tasks.add(task)
        task.add_done_callback(call.tasks.discard)

    def pin_time_over(self, call: Call):
        if not call.unlocked:
            self.later(call, self.finish(call, "No PIN", ""))

    def time_over(self, call: Call):
        self.later(call, self.finish(call, "The longest call", "limit"))

    def key_pressed(self, call: Call, source: str, digit: str):
        """A key of the phone's keypad. Telnyx tells it in the call's sound socket and as a webhook:
        whichever has told more keys so far counts, so none is taken twice."""
        call.keys[source] += digit[:1]
        typed = max(call.keys.values(), key=len)
        new, call.taken = typed[call.taken:], len(typed)
        pin = self.pin()
        for one in new:
            if call.unlocked or call.locked or call.ending:
                return
            call.entry = call.entry + one if one.isdigit() else ""
            if len(call.entry) < len(pin):
                continue
            right = hmac.compare_digest(call.entry.encode(), pin.encode())
            call.entry = ""
            if right:
                call.unlocked = True
                self.later(call, self.say(call, self.sentence("hello")))
                continue
            call.wrong += 1
            self.ctx.store.execute("INSERT INTO inbound_wrong VALUES (?, 1) ON CONFLICT(day) "
                                   "DO UPDATE SET count = count + 1", (time.strftime("%Y-%m-%d"),))
            if call.wrong >= WRONG_A_CALL or self.wrong_today() >= WRONG_A_DAY:
                call.locked = True
                self.later(call, self.finish(call, "Wrong PIN", "locked"))
                self.later(call, self.ctx.bus.publish("announce", Alert(WRONG_PINS.format(count=call.wrong), "error")))
            else:
                self.later(call, self.say(call, self.sentence("wrong")))

    def wrong_today(self) -> int:
        row = self.ctx.store.execute("SELECT count FROM inbound_wrong WHERE day=?",
                                     (time.strftime("%Y-%m-%d"),)).fetchone()
        return int(row[0]) if row else 0

    def sound(self, call: Call, payload: str):
        if not call.unlocked or call.ending:
            return
        if call.thinking:
            call.listener.reset()
            return
        try:
            samples = from_ulaw(base64.b64decode(payload))
        except (binascii.Error, ValueError):
            return
        speaking = time.monotonic() < call.speaking_until
        sentence = call.listener.feed(samples, OVER_VOICE_FRAMES if speaking else START_FRAMES)
        if speaking and call.listener.talking:
            call.speaking_until = 0.0
            self.later(call, call.ws.send_json({"event": "clear"}))
        if sentence is not None:
            call.thinking = True
            self.later(call, self.answer(call, sentence))

    # A question and its answer

    async def hear(self, samples: np.ndarray) -> str:
        app = self.ctx.settings.app_settings
        try:
            return await asyncio.to_thread(
                words, as_wav(samples), app.get("language", "en"), both=bool(app.get("both_languages")),
                custom_words=app.get("custom_words") or (), corrections=app.get("corrections") or ())
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Couldn't hear a sentence of a call: {type(error).__name__}")
            return ""

    async def speak(self, text: str) -> bytes:
        """Jarvis's own voice as the phone network's sound, or b"" when it can't be made now."""
        try:
            mp3 = await speak_mp3(text, self.ctx.settings.app_settings.all())
            return await asyncio.to_thread(mp3_to_ulaw, mp3) if mp3 else b""
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Couldn't make the voice for a call: {type(error).__name__}")
            return b""

    async def answer(self, call: Call, samples: np.ndarray):
        try:
            if self.ctx.is_private():
                return await self.finish(call, "Private chat", "private")
            text = await self.hear(samples)
            if not text:
                return
            request_id = new_id()
            reply = self.asked[request_id] = asyncio.get_running_loop().create_future()
            await self.ctx.bus.publish("ask", {"text": text, "request_id": request_id, "channel": "phone"})
            try:
                await asyncio.wait_for(asyncio.shield(reply), ANSWER_SECS)
            except TimeoutError:
                await self.say(call, self.sentence("still"))
                reply.add_done_callback(lambda late: late.cancelled() or self.later(call, self.say(call, late.result())))
                return
            await self.say(call, reply.result())
        finally:
            call.thinking = False

    async def on_reply(self, event):
        """Bus topic "reply": only the answers to what this call asked."""
        reply = self.asked.pop(event.get("request_id") or "", None) if isinstance(event, dict) else None
        if reply and not reply.done():
            reply.set_result(event.get("text", ""))

    async def say(self, call: Call, text: str):
        async with call.voice:
            if not call.ws or call.ws.closed:
                return
            text = spoken_part(text or "").strip()
            sound = await self.speak(text)
            if call.ws.closed:
                return
            if not sound and text:  # Telnyx's own voice, rather than silence
                language = "ro-RO" if self.ctx.settings.app_settings.get("language") == "ro" else "en-US"
                try:
                    await telnyx.speak(self.plugin.key(), call.control_id, text, language)
                except telnyx.ProviderError as problem:
                    self.ctx.log.warning(f"Couldn't speak on a call: {problem}")
                return
            for start in range(0, len(sound), SOUND_PIECE):
                piece = base64.b64encode(sound[start:start + SOUND_PIECE]).decode()
                await call.ws.send_json({"event": "media", "media": {"payload": piece}})
            call.speaking_until = time.monotonic() + len(sound) / RATE

    # The end

    async def finish(self, call: Call, how: str, goodbye: str):
        """Jarvis ends the call, with a last sentence."""
        if call.ending:
            return
        call.ending, call.how = True, how
        if goodbye:
            await self.say(call, self.sentence(goodbye))
            await asyncio.sleep(max(0.0, min(call.speaking_until - time.monotonic(), GOODBYE_SECS)))
        if call.ws:
            await call.ws.close()

    def hang_up(self, call: Call, how: str):
        call.ending, call.how = True, call.how or how
        if call.ws:
            self.later(call, call.ws.close())
        elif call.task:
            call.task.cancel()

    async def close(self, call: Call):
        for timer in call.timers:
            timer.cancel()
        for task in list(call.tasks):
            task.cancel()
        for reply in self.asked.values():
            reply.cancel()
        self.asked.clear()
        if call.ws and not call.ws.closed:
            await call.ws.close()
        try:
            await telnyx.hangup(self.plugin.key(), call.control_id)
        except telnyx.ProviderError:
            pass  # the caller hung up first
        minutes = (time.monotonic() - call.started) / 60
        cost = round(minutes * float(self.ctx.settings.get("dollars_per_minute")), 3)
        self.ctx.store.execute("UPDATE calls SET status='done', ended=?, how_ended=?, cost=? WHERE id=?",
                               (time.time(), call.how or "You hung up", cost, call.id))
        if self.call is call:
            self.call = None
