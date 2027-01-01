"""How soon Cartesia's voice is heard, over HTTPS (one request per phrase, as Jarvis does it) and over one open
WebSocket (only here, to find out whether it would be worth having).

    python scripts/cartesia_speed.py                 # a pretend Cartesia on this PC: free, offline, half a minute
    python scripts/cartesia_speed.py --rtt 40        # the same with another network distance (ms, there and back)
    python scripts/cartesia_speed.py --real          # the real one with your key: about 900 credits

What the pretend one can't tell: how fast Cartesia is and how far away it is. Its numbers are ASSUMED (THINKS_MS
to the first sound, --rtt for the way, two more trips to open a connection: TCP and TLS). It shows only what a way
of asking adds to that. --real is counted like every phrase Jarvis speaks, and stops when the free amount is used up.

Cases: "ready" the connection was opened while the user talked; "after a Stop" the phrase before was cut off in
the middle; "cold" nobody prepared anything; "next phrase" the second one of an answer, right after the first.
"""
import argparse
import asyncio
import base64
import json
import statistics
import sys
import tempfile
import time
import uuid
from contextlib import aclosing, suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

THINKS_MS = 90  # the pretend one's time to its first sound
PIECE_SECS, PIECE_EVERY = 0.1, 0.02  # five times as fast as it is spoken
SAMPLE_RATE = 24000
PHRASE = "It looks dry until six, so leave the umbrella."
CASES = ("ready", "after a Stop", "cold", "next phrase")


def sound(text: str) -> list[bytes]:
    pieces = max(2, round(len(text.split()) / 2.6 / PIECE_SECS))
    return [b"\x00\x10" * int(SAMPLE_RATE * PIECE_SECS)] * pieces


class PretendCartesia:
    """/tts/bytes and /tts/websocket, as docs.cartesia.ai describes them (2026-12-30)."""

    async def bytes(self, request):
        from aiohttp import web

        text = (await request.json())["transcript"]
        await asyncio.sleep(THINKS_MS / 1000)
        reply = web.StreamResponse()
        await reply.prepare(request)
        with suppress(ConnectionError):  # the phrase was stopped
            for piece in sound(text):
                await reply.write(piece)
                await asyncio.sleep(PIECE_EVERY)
        return reply

    async def socket(self, request):
        from aiohttp import web

        ws = web.WebSocketResponse()
        await ws.prepare(request)
        tasks = set()

        async def speak(asked):
            context = {"context_id": asked["context_id"], "status_code": 206}
            await asyncio.sleep(THINKS_MS / 1000)
            for piece in sound(asked["transcript"]):
                await ws.send_json({"type": "chunk", "data": base64.b64encode(piece).decode(), "done": False} | context)
                await asyncio.sleep(PIECE_EVERY)
            await ws.send_json({"type": "done", "done": True} | context)

        async for message in ws:
            asked = json.loads(message.data)
            if not asked.get("cancel"):
                tasks.add(task := asyncio.create_task(speak(asked)))
                task.add_done_callback(tasks.discard)
        for task in tasks:
            task.cancel()
        return ws


async def far_away(port: int, rtt: float):
    """A way to a port on this PC that takes as long as one over the internet."""

    async def one_way(reader, writer, opened: float):
        queue = asyncio.Queue()

        async def read():
            while data := await reader.read(65536):
                queue.put_nowait((max(time.perf_counter(), opened) + rtt / 2, data))
            queue.put_nowait((time.perf_counter() + rtt / 2, b""))

        reading = asyncio.create_task(read())
        try:
            while True:
                due, data = await queue.get()
                await asyncio.sleep(max(0, due - time.perf_counter()))
                if not data:
                    break
                writer.write(data)
                await writer.drain()
        except OSError:
            pass
        finally:
            reading.cancel()
            writer.close()

    async def connect(reader, writer):
        there, back = await asyncio.open_connection("127.0.0.1", port)
        opened = time.perf_counter() + 2 * rtt  # TCP and TLS
        await asyncio.gather(one_way(reader, back, opened), one_way(there, writer, 0), return_exceptions=True)

    return await asyncio.start_server(connect, "127.0.0.1", 0)


async def pretend(rtt: float):
    """The pretend Cartesia behind that way; returns its address."""
    from aiohttp import web

    service, app = PretendCartesia(), web.Application()
    app.router.add_post("/tts/bytes", service.bytes)
    app.router.add_get("/tts/websocket", service.socket)
    runner = web.AppRunner(app, shutdown_timeout=0.1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    way = await far_away(site._server.sockets[0].getsockname()[1], rtt)
    return f"http://127.0.0.1:{way.sockets[0].getsockname()[1]}"


def by_socket(key: str):
    """The same voice, counted the same way, but its phrases go over one WebSocket that stays open."""
    import aiohttp
    import httpx

    from voice import cartesia

    certificates = httpx.create_ssl_context()

    class SocketVoice(cartesia.CartesiaVoice):
        session = ws = opening = None

        def prepare(self):
            if not self.opening:
                self.opening = asyncio.create_task(self.open())

        async def open(self):
            self.session = self.session or aiohttp.ClientSession(trust_env=True)
            self.ws = await self.session.ws_connect(cartesia.API.replace("http", "ws", 1) + "/tts/websocket",
                                                    headers=self.headers(), ssl=certificates)

        async def _fetch(self, text: str):
            self.prepare()
            await self.opening
            context = uuid.uuid4().hex
            await self.ws.send_json(self.body(text) | {"context_id": context, "continue": False, "max_buffer_delay_ms": 0})
            async for message in self.ws:  # sound of the stopped phrase may still come: it has another id
                said = json.loads(message.data)
                if said.get("type") == "error":
                    raise RuntimeError(f"Cartesia said {said.get('status_code')} {said.get('error_code')}")
                if said.get("context_id") != context:
                    continue
                if said["type"] == "chunk":
                    yield base64.b64decode(said["data"])
                elif said["type"] == "done":
                    return
            raise RuntimeError("the WebSocket ended")

        async def aclose(self):
            if self.session:
                await self.session.close()
            await super().aclose()

    return SocketVoice(key, "")


async def first_sound(voice, text: str = PHRASE, stop: bool = False) -> float:
    """Milliseconds to the first sound. stop: the user stops it then."""
    began, first = time.perf_counter(), None
    async with aclosing(voice.stream(text)) as pieces:
        async for _ in pieces:
            first = first or (time.perf_counter() - began) * 1000
            if stop:
                break
    if first is None:
        raise RuntimeError("no sound")
    return first


async def talk_begins(voice):
    """What the engine does when the user starts to talk, and the second they talk for."""
    voice.prepare()
    await asyncio.sleep(1.0)


async def measure(make, runs: int) -> dict[str, list[float]]:
    found = {case: [] for case in CASES}
    for _ in range(runs):
        voice = make()
        try:
            found["cold"].append(await first_sound(voice))
            await talk_begins(voice)
            found["ready"].append(await first_sound(voice))
            found["next phrase"].append(await first_sound(voice))
            await first_sound(voice, stop=True)
            await talk_begins(voice)
            found["after a Stop"].append(await first_sound(voice))
        finally:
            await voice.aclose()
    return found


async def main(args):
    from core.settings import CARTESIA_KEY, env_var
    from voice import cartesia

    key = "pretend"
    if args.real:
        key = env_var(CARTESIA_KEY) or sys.exit("There is no Cartesia key on this PC.")
    else:
        cartesia.FILE = Path(tempfile.mkdtemp()) / "cartesia.json"
        address = await pretend(args.rtt / 1000)
        cartesia.API = cartesia.CartesiaVoice.warm_url = address
        cartesia.CartesiaVoice.url = f"{address}/tts/bytes"
    ways = {"HTTPS": lambda: cartesia.CartesiaVoice(key, ""), "WebSocket": lambda: by_socket(key)}
    print("REAL Cartesia" if args.real else f"PRETEND Cartesia: {THINKS_MS} ms to its first sound, {args.rtt:g} ms there and back")
    print(f"\n{'ms to the first sound':<24}" + "".join(f"{case:>16}" for case in CASES))
    for name, make in ways.items():
        found = await measure(make, args.runs)
        print(f"{name:<24}" + "".join(f"{f'{statistics.median(found[case]):.0f} ({max(found[case]):.0f})':>16}" for case in CASES))
    print(f"\nHalf of {args.runs} were under the first number; the slowest is in brackets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--real", action="store_true", help="ask the real Cartesia (uses credits)")
    parser.add_argument("--rtt", type=float, default=120, help="the pretend network, ms there and back")
    parser.add_argument("--runs", type=int, default=2)
    asyncio.run(main(parser.parse_args()))
