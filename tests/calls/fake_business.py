"""A pretend business on the phone line, for tests: it connects to the call pipeline's WebSocket
the way Telnyx does (JSON events "connected", "start", "media" with base64 8 kHz mu-law, "stop")
and speaks a script. Each line is a burst of tone followed by silence, so the pipeline's speech
detection sees a sentence; StandInSTT in the test turns each burst into the script's next line.
"""
import asyncio
import base64
import json
import math

import websockets
from pipecat.audio.g711 import pcm_to_ulaw

RATE = 8000
CHUNK_MS = 20


def chunk(tone: bool) -> str:
    samples = RATE * CHUNK_MS // 1000
    pcm = b"".join(int(9000 * math.sin(2 * math.pi * 300 * n / RATE) if tone else 0)
                   .to_bytes(2, "little", signed=True) for n in range(samples))
    return base64.b64encode(pcm_to_ulaw(pcm)).decode()


async def send_media(socket, tone: bool, ms: int):
    payload = chunk(tone)
    for _ in range(ms // CHUNK_MS):
        await socket.send(json.dumps({"event": "media", "media": {"payload": payload}}))
        await asyncio.sleep(CHUNK_MS / 1000 / 4)


async def call(port: int, lines: list[str], call_control_id: str, *, answer_wait: float = 2.5) -> dict:
    """Answers the call and says lines; returns what it heard: media chunks back, closed or not."""
    heard = {"media": 0, "closed": False, "said": 0}
    async with websockets.connect(f"ws://127.0.0.1:{port}") as socket:
        await socket.send(json.dumps({"event": "connected"}))
        await socket.send(json.dumps({"event": "start", "stream_id": "s1",
                                      "start": {"call_control_id": call_control_id}}))

        async def listen():
            try:
                async for message in socket:
                    if json.loads(message).get("event") == "media":
                        heard["media"] += 1
            except websockets.ConnectionClosed:
                pass
            heard["closed"] = True

        listener = asyncio.create_task(listen())
        try:
            for _ in lines:
                if heard["closed"]:
                    break
                await send_media(socket, True, 600)
                await send_media(socket, False, 900)
                heard["said"] += 1
                await asyncio.sleep(answer_wait)
        except websockets.ConnectionClosed:
            heard["closed"] = True
        try:
            await asyncio.wait_for(listener, 10)
        except TimeoutError:
            listener.cancel()
    return heard
