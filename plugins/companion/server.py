"""The companion's HTTPS server (aiohttp, on Jarvis's own event loop).

Everything under /api/ except /api/pair needs "Authorization: Bearer <device token>". The page
itself (HTML, CSS, scripts, icons, the manifest and a service worker for the shell) needs no
token: it holds no data. The colours, the font and answer.js are the desktop window's own files. Every request must name this PC in its Host header, and each device
and address gets only a few requests a minute. What the phone sends is untrusted text.
"""
import asyncio
import json
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web

from plugins.companion import call_speed
from plugins.companion.devices import PIN
from plugins.companion.phone_app import phone_app
from voice.phone_tts import silent_mp3

WEB = Path(__file__).with_name("web")
WINDOW = Path(__file__).parents[2] / "ui" / "web"
SHARED = {"/scenes.js": ("scenes.js", "text/javascript"),
          "/wave.js": ("wave.js", "text/javascript"),
          "/answer.js": ("answer.js", "text/javascript"), "/steps.js": ("steps.js", "text/javascript"), "/tokens.css": ("tokens.css", "text/css"),
          "/fonts/Urbanist-Latin.woff2": ("fonts/Urbanist-Latin.woff2", "font/woff2"),
          "/fonts/Urbanist-LatinExt.woff2": ("fonts/Urbanist-LatinExt.woff2", "font/woff2")}
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/control.js": ("control.js", "text/javascript"), "/phone.js": ("phone.js", "text/javascript"),
          "/live.js": ("live.js", "text/javascript"), "/icon-180.png": ("icon-180.png", "image/png"), "/icon-192.png": ("icon-192.png", "image/png"),
          "/icon-512.png": ("icon-512.png", "image/png"), "/badge.png": ("badge.png", "image/png"),
          "/app.css": ("app.css", "text/css"), "/manifest.json": ("manifest.json", "application/manifest+json"),
          "/sw.js": ("sw.js", "text/javascript"), "/icon.svg": ("icon.svg", "image/svg+xml"),
          "/theme.js": ("theme.js", "text/javascript"), "/in-app.js": ("in-app.js", "text/javascript"), "/call.js": ("call.js", "text/javascript"),
          "/timing.js": ("timing.js", "text/javascript"), "/line-sound.js": ("line-sound.js", "text/javascript"),
          "/ring.js": ("ring.js", "text/javascript"),
          **{f"/fonts/SourceSerif4-{name}.woff2": (f"fonts/SourceSerif4-{name}.woff2", "font/woff2")
             for name in ("Latin", "LatinExt", "Italic-Latin", "Italic-LatinExt")}}
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                               "style-src 'self'; script-src 'self'; connect-src 'self' wss: ws:; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
# A notification can't know the token: declining a call needs only the ring's own secret id
WITHOUT_TOKEN = {"/api/pair", "/api/ring/decline"}
PER_MINUTE = 150
PAIR_PER_MINUTE = 5
MAX_TEXT = 1000
MAX_OFFER = 50_000
MAX_AUDIO = 5_000_000
MAX_SOUND = 64_000  # one piece of a live call: two seconds, a hundred times what the page sends
MAX_PICTURE = 15_000_000
MAX_FILE = 100_000_000
VOICE_RULES = 2  # a page that says so shows an answer without sound instead of reading it out itself
LOOK_SECS = 2  # how soon a closed page is noticed, so an answer comes as a notification
BEAT_SECS = 20
APP_BEAT_SECS = 240  # the app's waiting line: each word wakes a sleeping phone for a moment


async def read_all(request: web.Request, most: int) -> bytes | None:
    """The whole body, however many pieces it comes in, or None when it is longer than `most`."""
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        data += chunk
        if len(data) > most:
            return None
    return bytes(data)


class RateLimit:
    """At most `limit` requests a minute per key."""

    def __init__(self, limit: int):
        self.limit = limit
        self.times: dict[str, deque] = defaultdict(deque)

    def allows(self, key: str, now: float | None = None) -> bool:
        now = now or time.monotonic()
        times = self.times[key]
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= self.limit:
            return False
        times.append(now)
        return True


def problem(status: int, text: str) -> web.Response:
    return web.json_response({"error": text}, status=status, headers=HEADERS)


def make_app(companion) -> web.Application:
    """companion: the plugin (devices, ask, state, events, approve, cancel, files)."""
    limit, pair_limit = RateLimit(PER_MINUTE), RateLimit(PAIR_PER_MINUTE)

    @web.middleware
    async def guard(request: web.Request, handler):
        if not companion.host_allowed(request.host):
            return problem(421, "Unknown host")
        if not limit.allows(request.remote or "?"):
            return problem(429, "Too many requests")
        if request.path.startswith("/api/") and request.path not in WITHOUT_TOKEN:
            token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            device = companion.devices.find(token) if token else None
            if not device and request.path in ("/api/call/ws", "/api/call/live"):
                ticket = str(request.rel_url.query.get("ticket") or "").strip()
                device = companion.redeem_call_ticket(ticket) if ticket else None
            if not device:
                return problem(401, "Not paired")
            if not limit.allows(f"device {device['id']}"):
                return problem(429, "Too many requests")
            request["device"] = device
            companion.addresses[device["id"]] = request.remote
        response = await handler(request)
        response.headers.update({k: v for k, v in HEADERS.items() if k not in response.headers})
        return response

    async def static(request: web.Request):
        if request.path in SHARED:
            name, kind = SHARED[request.path]
            return web.FileResponse(WINDOW / name, headers={"Content-Type": kind})
        name, kind = STATIC[request.path]
        return web.FileResponse(WEB / name, headers={"Content-Type": kind})

    async def android_app(request: web.Request):
        """The Android app itself. Like the page it holds no data, so a phone can get it before it is paired."""
        app = phone_app()
        if not app:
            return problem(404, "This Jarvis has no Android app with it")
        return web.FileResponse(app[1], headers={
            "Content-Type": "application/vnd.android.package-archive",
            "Content-Disposition": f'attachment; filename="{app[1].name}"'})

    async def body(request: web.Request) -> dict:
        try:
            data = await request.json()
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    async def pair(request: web.Request):
        if not pair_limit.allows(request.remote or "?"):
            return problem(429, "Too many tries")
        data = await body(request)
        if not PIN.match(str(data.get("pin", ""))):
            return problem(400, "Choose a PIN of 4 to 6 digits")  # the code stays good
        token = companion.devices.pair(str(data.get("code", "")), str(data.get("pin", "")),
                                       str(data.get("name", "Phone")))
        if not token:
            return problem(403, "That code is wrong or too old. Show a new one at the PC")
        return web.json_response({"token": token})

    async def state(request: web.Request):
        return web.json_response(await companion.state(request["device"]))

    async def growth(request: web.Request):
        return web.json_response(await companion.growth_report())

    async def ask(request: web.Request):
        text = str((await body(request)).get("text", "")).strip()
        if not text or len(text) > MAX_TEXT:
            return problem(400, f"Write 1 to {MAX_TEXT} characters")
        return web.json_response({"request_id": await companion.ask(request["device"], text)})

    async def voice(request: web.Request):
        audio = await read_all(request, MAX_AUDIO)
        if not audio:
            return problem(400, "The recording is empty or too long")
        text = await companion.hear(audio)
        if not text:
            return problem(422, "I couldn't make out any words")
        return web.json_response({"text": text, "request_id": await companion.ask(request["device"], text, route="phone_note")})

    async def feedback_open(request: web.Request):
        asked = await body(request)
        return web.json_response(await companion.feedback_open(request["device"], str(asked.get("request_id", ""))[:80]))

    async def feedback(request: web.Request):
        asked = await body(request)
        status, answer = await companion.feedback(request["device"], asked.get("ref"), asked.get("tag"),
                                                  asked.get("undo") is True)
        return web.json_response(answer) if status == 200 else problem(status, answer["error"])

    async def picture(request: web.Request):
        data = await read_all(request, MAX_PICTURE)
        if data is None:
            return problem(400, "That picture is too big")
        wrong = await companion.take_picture(request["device"], data) if data else "There is no picture in it"
        return problem(422, wrong) if wrong else web.json_response({"ok": True})

    async def events(request: web.Request):
        """What the page shows as it happens; the Android app waits on its own one for calls and notes."""
        app = request.path == "/api/app/events"
        beat = APP_BEAT_SECS if app else BEAT_SECS
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", **HEADERS})
        await response.prepare(request)
        last = request.query.get("since", "")
        queue = companion.listen(request["device"], app, int(last[:20]) if app and last.isdecimal() else None)
        written = time.monotonic()
        try:
            while request.transport and not request.transport.is_closing():
                try:
                    event = await asyncio.wait_for(queue.get(), LOOK_SECS)
                    await response.write(f"data: {json.dumps(event)}\n\n".encode())
                    if event.get("type") in ("bye", "closing"):
                        break
                except TimeoutError:
                    if time.monotonic() - written > beat:
                        await response.write(b": still here\n\n")
                        written = time.monotonic()
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            companion.stop_listening(queue)
        return response

    async def file_list(request: web.Request):
        return web.json_response(companion.files())

    async def file(request: web.Request):
        path = companion.file(request.match_info["file_id"])
        if not path:
            return problem(404, "No such file")
        return web.FileResponse(path, headers={
            "Content-Disposition": f'inline; filename="{path.name.replace(chr(34), "")}"'})

    async def take_file(request: web.Request):
        """A file from the phone, written next to its final name first, so half a file never shows."""
        path = None if companion.ctx.is_private() else companion.place_for(unquote(request.headers.get("X-File-Name", "")))
        if not path:
            return problem(422, "Jarvis takes pictures, documents, sound and video, and nothing in private chat")
        half, size = path.with_name(f"{path.stem}.tmp.{secrets.token_hex(4)}{path.suffix}"), 0
        try:
            with half.open("wb") as file:
                async for chunk in request.content.iter_chunked(65536):
                    size += len(chunk)
                    if size > MAX_FILE:
                        return problem(400, "That file is too big")
                    file.write(chunk)
            if not size:
                return problem(400, "That file is empty")
            half.rename(path)
        except OSError:
            return problem(500, "Windows couldn't save it")
        finally:
            half.unlink(missing_ok=True)
        return web.json_response({"said": f"Saved as {path.name} on your PC."})

    async def control(request: web.Request):
        data = await body(request)
        args = data.get("args")
        status, answer = await companion.control(request["device"], request.match_info["action"],
                                                 args if isinstance(args, dict) else {}, str(data.get("pin", "")))
        if status == 200 and isinstance(answer["data"], bytes):
            return web.Response(body=answer["data"], content_type="image/jpeg")
        return web.json_response(answer, status=status)

    async def push_on(request: web.Request):
        ok = companion.subscribe(request["device"], await body(request))
        return web.json_response({"ok": True}) if ok else problem(400, "This browser's notifications aren't supported")

    async def push_off(request: web.Request):
        companion.unsubscribe_push(request["device"])
        return web.json_response({"ok": True})

    async def leave(request: web.Request):
        companion.forget_phone(request["device"]["id"])
        return web.json_response({"ok": True})

    async def approve(request: web.Request):
        data = await body(request)
        status, text = await companion.approve(request["device"], request.match_info["approval_id"],
                                               data.get("yes") is True, str(data.get("pin", "")))
        return problem(status, text) if status != 200 else web.json_response({"ok": True, "said": text})

    async def cancel(request: web.Request):
        return web.json_response({"said": await companion.cancel(request.match_info["job_id"])})

    async def speak(request: web.Request):
        asked = await body(request)
        text = str(asked.get("text", "")).strip()
        if not text:
            return problem(400, "Nothing to say")
        said = await companion.say(text[:1500], request["device"])
        how = {"X-Jarvis-Voice": said["voice"], "X-Jarvis-Language": said["language"]}
        if said["audio"]:
            return web.Response(body=said["audio"], content_type="audio/mpeg", headers=how)
        if asked.get("v") != VOICE_RULES and (quiet := silent_mp3()):
            # A page from before the voice rules reads "no sound" out with any voice its browser has
            return web.Response(body=quiet, content_type="audio/mpeg")
        return web.Response(status=204, headers=how)

    async def nodes(request: web.Request):
        return web.json_response({"nodes": companion.nodes_list()})

    async def knowledge_search(request: web.Request):
        query = str(request.rel_url.query.get("q") or "").strip()[:200]
        status, payload = await companion.search_knowledge(query)
        return web.json_response(payload, status=status)

    async def node_wake(request: web.Request):
        data = await body(request)
        status, payload = await companion.wake_node(
            request["device"], request.match_info["node_id"], str(data.get("pin", "")),
        )
        return web.json_response(payload, status=status)

    async def node_run(request: web.Request):
        data = await body(request)
        args = data.get("args")
        status, payload = await companion.run_node(
            request["device"], request.match_info["node_id"], str(data.get("action", "")),
            args if isinstance(args, dict) else {}, str(data.get("pin", "")),
        )
        return web.json_response(payload, status=status)

    async def node_ws(request: web.Request):
        device = request["device"]
        ws = web.WebSocketResponse(heartbeat=BEAT_SECS)
        await ws.prepare(request)
        companion.register_socket(device["id"], ws)
        node_id = f"dev-{device['id']}"
        registered = False
        send = ws.send_json
        try:
            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("type") == "hello":
                    companion.node_hub.register(
                        node_id,
                        str(data.get("name") or device["name"]),
                        str(data.get("kind") or "pc"),
                        data.get("capabilities") if isinstance(data.get("capabilities"), list) else [],
                        send,
                        platform=str(data.get("platform") or ""),
                        mac=str(data.get("mac") or ""),
                    )
                    registered = True
                    await ws.send_json({"type": "welcome", "node_id": node_id})
                elif registered:
                    reply = companion.node_hub.handle_message(node_id, data)
                    if reply:
                        await ws.send_json(reply)
        finally:
            companion.unregister_socket(ws)
            if registered:
                companion.node_hub.unregister(node_id, send)
        return ws

    async def phone_state_post(request: web.Request):
        status, payload = companion.update_phone_state(request["device"], await body(request))
        return web.json_response(payload, status=status)

    async def phone_state_get(request: web.Request):
        return web.json_response({"phones": companion.phone_states()})

    async def phone_notifications_post(request: web.Request):
        status, payload = companion.add_phone_notifications(request["device"], await body(request))
        return web.json_response(payload, status=status)

    async def call_ticket(request: web.Request):
        status, payload = companion.issue_call_ticket(request["device"])
        return web.json_response(payload, status=status)

    async def call_timing(request: web.Request):
        """How long a sentence call's answer took, measured by the phone: a few numbers."""
        return web.Response(status=call_speed.take_timing(companion, await body(request)))

    async def call_offer(request: web.Request):
        """The phone offers a live line (WebRTC); the answer joins both sides."""
        offer = await body(request)
        sdp = offer.get("sdp")
        if offer.get("type") != "offer" or not isinstance(sdp, str) or not 0 < len(sdp) <= MAX_OFFER:
            return problem(400, "That isn't an offer for a call")
        status, payload = await companion.live_call(request["device"], {"type": "offer", "sdp": sdp},
                                                    offer.get("by_name") is True)
        return web.json_response(payload, status=status)

    async def ring_answer(request: web.Request):
        """The user takes Jarvis's call; the page then calls like any other time (call.js)."""
        says = companion.take_ring(request["device"], str((await body(request)).get("id", "")))
        return problem(410, "It stopped ringing.") if says is None else web.json_response({"says": says})

    async def ring_decline(request: web.Request):
        said = await body(request)
        companion.ringer.decline(str(said.get("id", "")), busy=said.get("busy") is True)
        return web.json_response({"ok": True})

    async def call_live(request: web.Request):
        """A live call over the page's own connection, for when the direct line (WebRTC) doesn't join:
        the phone sends 16 kHz sound and gets Jarvis's voice and the call's state (voice/live_call.py)."""
        device = request["device"]
        if companion.ctx.is_private():
            return problem(403, "Private chat is on at the PC, so phone calls are paused.")
        ws = web.WebSocketResponse(heartbeat=BEAT_SECS, max_msg_size=MAX_SOUND)
        await ws.prepare(request)
        companion.register_socket(device["id"], ws)

        async def send(what: bytes | dict):
            if ws.closed:
                return
            await (ws.send_bytes(what) if isinstance(what, bytes) else ws.send_json(what))

        call = None
        try:
            call = await companion.socket_call(device, send, ws.close, request.query.get("by_name") == "1")
            if not call:
                await ws.send_json({"type": "busy"})
                return ws
            async for msg in ws:
                if msg.type == web.WSMsgType.BINARY and len(msg.data) % 2 == 0:
                    await call.connection.microphone.take(msg.data)
                elif msg.type == web.WSMsgType.TEXT and msg.data == '{"type":"quiet"}':
                    await call.phone_says(None, {"type": "quiet"})
        finally:
            companion.unregister_socket(ws)
            if call:
                call.hang_up()
        return ws

    async def call_ws(request: web.Request):
        """Bi-directional streaming voice call over WebSocket with instant barge-in interrupt."""
        device = request["device"]
        if companion.ctx.is_private():
            return problem(403, "Private chat is on at the PC, so phone calls are paused.")
        companion.last_way = "turns"
        companion.ringer.greeting(device["id"])  # a call that takes turns reads Jarvis's first words out itself
        ws = web.WebSocketResponse(heartbeat=BEAT_SECS, max_msg_size=MAX_AUDIO + 1024)
        await ws.prepare(request)
        companion.register_socket(device["id"], ws)
        active_turn: asyncio.Task | None = None
        active_request_id: str = ""
        plays_pieces = False  # the page said it plays an answer's sound in pieces (call_speed.py)
        knows_voice_rules = request.query.get("v") == "2"  # else "no sound" would be read by the browser's voice

        async def cancel_turn(*, drop_owner: bool = False):
            nonlocal active_turn, active_request_id
            if drop_owner and active_request_id:
                companion.cancel_call_turn(active_request_id)
                active_request_id = ""
            if active_turn and not active_turn.done():
                active_turn.cancel()
                try:
                    await active_turn
                except asyncio.CancelledError:
                    return
                finally:
                    active_turn = None
            active_turn = None

        async def run_turn(*, audio: bytes | None = None, text: str = ""):
            nonlocal active_request_id
            try:
                if audio is not None:
                    await ws.send_json({"type": "status", "state": "thinking"})
                    heard = await companion.hear(audio)
                    if not heard:
                        await ws.send_json({"type": "error", "error": "I couldn't make out any words."})
                        await ws.send_json({"type": "status", "state": "listening"})
                        return
                    await ws.send_json({"type": "transcript", "text": heard})
                    text = heard
                else:
                    await ws.send_json({"type": "status", "state": "thinking"})
                req_id = ""

                async def asked(request_id: str):
                    nonlocal req_id, active_request_id
                    req_id = request_id
                    active_request_id = request_id
                    if not ws.closed:
                        await ws.send_json({"type": "asked", "request_id": request_id})

                try:
                    _, reply = await companion.ask_and_wait(device, text, asked=asked)
                except TimeoutError:
                    if active_request_id == req_id:
                        active_request_id = ""
                    await ws.send_json({"type": "late", "request_id": req_id})
                    await ws.send_json({"type": "status", "state": "listening"})
                    return
                if active_request_id == req_id:
                    active_request_id = ""
                if ws.closed:
                    companion.reply_on_stream(device["id"], req_id, reply)
                    return
                await ws.send_json({"type": "reply_text", "request_id": req_id, "text": reply})
                sounded, said = await call_speed.send_voice(companion, ws, reply, req_id, device, plays_pieces,
                                                            knows_voice_rules)
                await ws.send_json({"type": "audio_end", "request_id": req_id, "has_audio": sounded,
                                    "voice": said["voice"], "language": said["language"]})
                await ws.send_json({"type": "status", "state": "listening"})
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                await ws.send_json({"type": "error", "error": "Jarvis took too long to answer."})
                await ws.send_json({"type": "status", "state": "listening"})
            except Exception:  # noqa: BLE001
                if not ws.closed:
                    await ws.send_json({"type": "error", "error": "Call turn failed."})
                    await ws.send_json({"type": "status", "state": "listening"})

        await ws.send_json({"type": "status", "state": "listening"})
        try:
            async for msg in ws:
                if all(one["id"] != device["id"] for one in companion.phones()):
                    break
                if msg.type == web.WSMsgType.BINARY:
                    if not msg.data or len(msg.data) > MAX_AUDIO:
                        await ws.send_json({"type": "error", "error": "Recording empty or too long."})
                        continue
                    await cancel_turn(drop_owner=True)
                    active_turn = asyncio.create_task(run_turn(audio=msg.data))
                elif msg.type == web.WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    kind = data.get("type")
                    if kind == "ping":
                        await ws.send_json({"type": "pong"})
                    elif kind == "can":
                        plays_pieces = data.get("pieces") is True
                    elif kind == "interrupt":
                        await cancel_turn(drop_owner=True)
                        await ws.send_json({"type": "status", "state": "listening"})
                    elif kind == "text":
                        said = str(data.get("text") or "").strip()[:MAX_TEXT]
                        if said:
                            await cancel_turn(drop_owner=True)
                            active_turn = asyncio.create_task(run_turn(text=said))
        finally:
            companion.unregister_socket(ws)
            await cancel_turn()
        return ws

    app = web.Application(middlewares=[guard], client_max_size=MAX_AUDIO + 1024)
    for path in [*STATIC, *SHARED]:
        app.router.add_get(path, static)
    app.router.add_get("/Jarvis.apk", android_app)
    app.router.add_post("/api/pair", pair)
    app.router.add_get("/api/state", state)
    app.router.add_get("/api/growth", growth)
    app.router.add_post("/api/ask", ask)
    app.router.add_post("/api/voice", voice)
    app.router.add_post("/api/speak", speak)
    app.router.add_post("/api/call/ticket", call_ticket)
    app.router.add_post("/api/call/timing", call_timing)
    app.router.add_get("/api/call/ws", call_ws)
    app.router.add_get("/api/call/live", call_live)
    app.router.add_post("/api/ring/answer", ring_answer)
    app.router.add_post("/api/ring/decline", ring_decline)
    app.router.add_post("/api/call/offer", call_offer)
    app.router.add_post("/api/feedback/open", feedback_open)
    app.router.add_post("/api/feedback", feedback)
    app.router.add_post("/api/picture", picture)
    app.router.add_get("/api/events", events)
    app.router.add_get("/api/app/events", events)
    app.router.add_get("/api/knowledge", knowledge_search)
    app.router.add_get("/api/nodes", nodes)
    app.router.add_post("/api/nodes/{node_id}/wake", node_wake)
    app.router.add_post("/api/nodes/{node_id}/run", node_run)
    app.router.add_get("/api/node/ws", node_ws)
    app.router.add_post("/api/phone/state", phone_state_post)
    app.router.add_get("/api/phone/state", phone_state_get)
    app.router.add_post("/api/phone/notifications", phone_notifications_post)
    app.router.add_get("/api/files", file_list)
    app.router.add_post("/api/files", take_file)
    app.router.add_get("/api/files/{file_id}", file)
    app.router.add_post("/api/control/{action}", control)
    app.router.add_post("/api/push", push_on)
    app.router.add_delete("/api/push", push_off)
    app.router.add_delete("/api/device", leave)
    app.router.add_post("/api/approvals/{approval_id}", approve)
    app.router.add_post("/api/jobs/{job_id}/cancel", cancel)
    return app
