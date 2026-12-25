"""Lightweight Device Node Agent: run on any laptop or secondary PC to join your Jarvis Hub
over Tailscale HTTPS/WSS (`python -m core.node_agent --hub https://... --token ... --name "Laptop"`).

Only executes explicitly whitelisted local capabilities (info, find_file, clipboard, lock) —
never arbitrary shell commands.
"""
import argparse
import asyncio
import os
import platform
import socket
import subprocess
import sys
import uuid
from pathlib import Path

import aiohttp

DEFAULT_CAPABILITIES = ("info", "find_file", "lock")
RECONNECT_DELAYS = (2, 5, 10, 30)
HEARTBEAT_SECS = 25
MAX_FILE_HITS = 10


def local_mac() -> str:
    node = uuid.getnode()
    if (node >> 40) & 1:
        return ""
    return ":".join(f"{(node >> shift) & 0xFF:02X}" for shift in range(40, -1, -8))


def execute_action(action: str, args: dict) -> dict:
    """Execute one whitelisted local node action safely."""
    if action == "info":
        return {
            "ok": True,
            "result": f"{socket.gethostname()} ({platform.system()} {platform.release()})",
            "data": {"hostname": socket.gethostname(), "platform": platform.platform()},
        }
    if action == "find_file":
        query = str(args.get("query") or "").strip().lower()
        if not query:
            return {"ok": False, "result": "Missing query."}
        hits: list[str] = []
        for folder_name in ("Documents", "Downloads", "Desktop"):
            root = Path.home() / folder_name
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in {"node_modules", "__pycache__", "venv"}]
                for filename in filenames:
                    if query in filename.lower():
                        hits.append(str(Path(dirpath) / filename))
                        if len(hits) >= MAX_FILE_HITS:
                            break
                if len(hits) >= MAX_FILE_HITS:
                    break
            if len(hits) >= MAX_FILE_HITS:
                break
        if not hits:
            return {"ok": True, "result": "No matching files found.", "data": []}
        return {"ok": True, "result": "\n".join(hits), "data": hits}
    if action == "lock":
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.LockWorkStation()
            return {"ok": True, "result": "Locked workstation."}
        if sys.platform == "darwin":
            subprocess.run(["pmset", "displaysleepnow"], check=False, timeout=5)
            return {"ok": True, "result": "Locked display."}
        subprocess.run(["loginctl", "lock-session"], check=False, timeout=5)
        return {"ok": True, "result": "Requested session lock."}
    return {"ok": False, "result": f"Action '{action}' is not supported on this device."}


async def run_node_agent(
    hub_url: str,
    token: str,
    name: str,
    kind: str = "laptop",
    capabilities: tuple[str, ...] = DEFAULT_CAPABILITIES,
    handler=execute_action,
    stop_event: asyncio.Event | None = None,
):
    """Connect outbound to the Jarvis Hub `/api/node/ws` endpoint and serve remote commands."""
    ws_url = hub_url.rstrip("/") + "/api/node/ws"
    headers = {"Authorization": f"Bearer {token}"}
    attempt = 0
    while stop_event is None or not stop_event.is_set():
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.ws_connect(ws_url, headers=headers, heartbeat=HEARTBEAT_SECS) as ws,
            ):
                attempt = 0
                await ws.send_json({
                    "type": "hello",
                    "name": name,
                    "kind": kind,
                    "capabilities": list(capabilities),
                    "platform": f"{platform.system()} {platform.release()}",
                    "mac": local_mac(),
                })
                async for msg in ws:
                    if msg.type != aiohttp.WSMsgType.TEXT:
                        continue
                    data = msg.json()
                    if data.get("type") == "invoke":
                        req_id = str(data.get("id") or "")
                        action = str(data.get("action") or "")
                        args = data.get("args") if isinstance(data.get("args"), dict) else {}
                        outcome = await asyncio.to_thread(handler, action, args)
                        await ws.send_json({"type": "result", "id": req_id, **outcome})
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - retry on network / hub restart
            if stop_event and stop_event.is_set():
                break
            delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            attempt += 1
            await asyncio.sleep(delay)


def main():
    parser = argparse.ArgumentParser(description="Connect this device to your Jarvis Hub over Tailscale.")
    parser.add_argument("--hub", required=True, help="Jarvis Companion/Hub URL, e.g. https://mypc.tail123.ts.net:8765")
    parser.add_argument("--token", default=os.environ.get("JARVIS_NODE_TOKEN", ""), help="Paired device Bearer token")
    parser.add_argument("--name", default=socket.gethostname(), help="Friendly name for this device")
    parser.add_argument("--kind", default="laptop", choices=("desktop", "laptop", "server", "pc"))
    args = parser.parse_args()
    if not args.token:
        sys.exit("Pass --token or set JARVIS_NODE_TOKEN.")
    try:
        asyncio.run(run_node_agent(args.hub, args.token, args.name, args.kind))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
