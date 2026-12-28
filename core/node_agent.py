"""Lightweight Device Node Agent: run on any laptop or secondary PC to join your Jarvis Hub
over Tailscale HTTPS/WSS:

  python -m core.node_agent --hub https://mypc.tail123.ts.net:8766 --pair 123456 --pin 4829 --name "Laptop"
  python -m core.node_agent --hub https://mypc.tail123.ts.net:8766 --token ... --name "Laptop"

Only executes explicitly whitelisted local capabilities (info by default, others via --allow) —
never arbitrary shell commands.
"""
import argparse
import asyncio
import getpass
import hashlib
import logging
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
import uuid
from collections import deque
from pathlib import Path

import aiohttp

logger = logging.getLogger("jarvis.node_agent")

DEFAULT_CAPABILITIES = ("info", "find_file", "read_excerpt", "open_app", "media_control", "lock")
RECONNECT_DELAYS = (2, 5, 10, 30)
HEARTBEAT_SECS = 25
MAX_FILE_HITS = 10
MAX_EXCERPT_CHARS = 4000
SAFE_ROOTS = ("Documents", "Downloads", "Desktop")
SAFE_APPS = {
    "notepad": ("notepad.exe", "open -a TextEdit", "gedit"),
    "calculator": ("calc.exe", "open -a Calculator", "gnome-calculator"),
    "chrome": ("chrome", "open -a 'Google Chrome'", "google-chrome"),
    "edge": ("msedge", "open -a 'Microsoft Edge'", "microsoft-edge"),
    "firefox": ("firefox", "open -a Firefox", "firefox"),
    "spotify": ("spotify", "open -a Spotify", "spotify"),
    "vscode": ("code", "open -a 'Visual Studio Code'", "code"),
}
DEFAULT_TOKEN_FILE = Path.home() / ".jarvis_node_token"
VALID_PIN = re.compile(r"^\d{4,6}$")


def local_mac() -> str:
    node = uuid.getnode()
    if (node >> 40) & 1:
        return ""
    return ":".join(f"{(node >> shift) & 0xFF:02X}" for shift in range(40, -1, -8))


def _is_in_safe_roots(target: Path) -> bool:
    try:
        resolved = target.expanduser().resolve()
    except OSError:
        return False
    for folder_name in SAFE_ROOTS:
        root = (Path.home() / folder_name).resolve()
        if resolved.is_relative_to(root):
            return True
    return False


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
        for folder_name in SAFE_ROOTS:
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
    if action == "read_excerpt":
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            return {"ok": False, "result": "Missing path."}
        target = Path(raw_path)
        if not _is_in_safe_roots(target) or not target.is_file():
            return {"ok": False, "result": "File is outside allowed folders (Documents/Downloads/Desktop) or not found."}
        try:
            with target.open(encoding="utf-8", errors="replace") as stream:
                text = stream.read(MAX_EXCERPT_CHARS)
        except OSError as exc:
            return {"ok": False, "result": f"Could not read file: {exc}"}
        return {"ok": True, "result": text, "data": {"path": str(target.resolve()), "chars": len(text)}}
    if action == "open_app":
        app_name = str(args.get("name") or "").strip().lower()
        if app_name not in SAFE_APPS:
            return {"ok": False, "result": f"App '{app_name}' is not in the safe node allowlist."}
        win_cmd, mac_cmd, lin_cmd = SAFE_APPS[app_name]
        try:
            if sys.platform == "win32":
                subprocess.Popen([win_cmd], shell=False)
            elif sys.platform == "darwin":
                subprocess.Popen(shlex.split(mac_cmd), shell=False)
            else:
                subprocess.Popen([lin_cmd], shell=False)
        except OSError as exc:
            return {"ok": False, "result": f"Could not open {app_name}: {exc}"}
        return {"ok": True, "result": f"Opened {app_name}."}
    if action == "media_control":
        command = str(args.get("command") or "").strip().lower()
        if command not in ("play_pause", "next", "previous"):
            return {"ok": False, "result": "Unsupported media command. Use play_pause, next, or previous."}
        if sys.platform == "win32":
            import ctypes
            vk = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1}[command]
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        return {"ok": True, "result": f"Sent media {command}."}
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


async def pair_with_hub(hub_url: str, code: str, pin: str, name: str) -> str:
    """Exchange a 6-digit pairing code from Jarvis for a long-lived device Bearer token."""
    clean_code = re.sub(r"\D", "", code or "")
    clean_pin = (pin or "").strip()
    if len(clean_code) != 6:
        raise ValueError("Pairing code must be 6 digits.")
    if not VALID_PIN.match(clean_pin):
        raise ValueError("PIN must be 4 to 6 digits.")
    url = hub_url.rstrip("/") + "/api/pair"
    async with (
        aiohttp.ClientSession() as session,
        session.post(url, allow_redirects=False, json={"code": clean_code, "pin": clean_pin, "name": name}, timeout=aiohttp.ClientTimeout(total=15)) as resp,
    ):
        data = await resp.json(content_type=None)
        if resp.status != 200 or not isinstance(data, dict) or not data.get("token"):
            msg = data.get("error") if isinstance(data, dict) else f"HTTP {resp.status}"
            raise RuntimeError(f"Pairing failed: {msg}")
        return str(data["token"])


def _vault(hub: str):
    from core.secrets import Secrets

    scope = hashlib.sha256(hub.rstrip("/").encode()).hexdigest()
    return Secrets(f"node_agent.{scope}")


def _save_token(path: Path, token: str, hub: str):
    if path == DEFAULT_TOKEN_FILE:
        _vault(hub).set("bearer_token", token.strip())
        return
    # A custom token file is explicit opt-in. Restrict it before writing.
    with open(path, "w", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as file:
        os.chmod(path, 0o600)
        file.write(token.strip() + "\n")


def _load_token(path: Path, hub: str) -> str:
    if path == DEFAULT_TOKEN_FILE:
        return (_vault(hub).get("bearer_token") or "").strip()
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


async def _invoke(data, capabilities, recent, handler):
    req_id = data.get("id")
    action = data.get("action")
    if not isinstance(req_id, str) or not req_id or len(req_id) > 128 or req_id in recent:
        return {"ok": False, "result": "Missing, invalid or repeated request ID."}
    if action not in capabilities:
        return {"ok": False, "result": "Capability disabled on this node."}
    recent.append(req_id)
    args = data.get("args") if isinstance(data.get("args"), dict) else {}
    return await asyncio.to_thread(handler, action, args)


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
    recent = deque(maxlen=1024)
    headers = {"Authorization": f"Bearer {token}"}
    attempt = 0
    while stop_event is None or not stop_event.is_set():
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.ws_connect(ws_url, headers=headers, heartbeat=HEARTBEAT_SECS) as ws,
            ):
                attempt = 0
                logger.info("Connected node '%s' to %s", name, ws_url)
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
                        outcome = await _invoke(data, capabilities, recent, handler)
                        await ws.send_json({"type": "result", "id": req_id, **outcome})
                if ws.close_code == 4001:
                    logger.error("Hub revoked this device (code 4001). Re-pair with --pair <code>.")
                    break
        except asyncio.CancelledError:
            raise
        except aiohttp.WSServerHandshakeError as error:
            if error.status == 401:
                logger.error("Hub rejected token (HTTP 401). Re-pair with --pair <code>.")
                break
            if stop_event and stop_event.is_set():
                break
            delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            logger.warning("Hub handshake failed (HTTP %s); retrying in %ss", error.status, delay)
            attempt += 1
            await asyncio.sleep(delay)
        except Exception as error:  # noqa: BLE001 - retry on network / hub restart
            if stop_event and stop_event.is_set():
                break
            delay = RECONNECT_DELAYS[min(attempt, len(RECONNECT_DELAYS) - 1)]
            logger.warning("Node connection error (%s); retrying in %ss", type(error).__name__, delay)
            attempt += 1
            await asyncio.sleep(delay)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Connect this device to your Jarvis Hub over Tailscale.")
    parser.add_argument("--hub", required=True, help="Jarvis Companion/Hub URL, e.g. https://mypc.tail123.ts.net:8766")
    parser.add_argument("--token", default=os.environ.get("JARVIS_NODE_TOKEN", ""), help="Paired device Bearer token")
    parser.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE), help="Opt into a plaintext token file instead of the OS vault")
    parser.add_argument("--pair", default="", help="6-digit pairing code shown on the Jarvis PC")
    parser.add_argument("--pin", default="", help="4-6 digit PIN to set when pairing with --pair")
    parser.add_argument("--name", default=socket.gethostname(), help="Friendly name for this device")
    parser.add_argument("--kind", default="laptop", choices=("desktop", "laptop", "server", "pc"))
    parser.add_argument("--allow", action="append", choices=DEFAULT_CAPABILITIES, default=[],
                        help="Enable one additional capability on this node. Repeat as needed. Default is info only.")
    return parser


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = build_parser().parse_args()
    token_path = Path(args.token_file).expanduser()
    token = (args.token or "").strip()

    if args.pair:
        pin = (args.pin or "").strip()
        if not pin:
            pin = getpass.getpass("Choose a 4-6 digit PIN for this device: ").strip()
        try:
            token = asyncio.run(pair_with_hub(args.hub, args.pair, pin, args.name))
            _save_token(token_path, token, args.hub)
            logger.info("Paired %r with Hub", args.name)
        except Exception as error:  # noqa: BLE001
            sys.exit(str(error))
    elif not token:
        try:
            token = _load_token(token_path, args.hub)
        except Exception:  # noqa: BLE001
            sys.exit("Credential vault unavailable. Unlock it or provide JARVIS_NODE_TOKEN.")

    if not token:
        sys.exit("Pair this hub with --pair <code> or set JARVIS_NODE_TOKEN. Older unscoped tokens require re-pairing.")
    try:
        asyncio.run(run_node_agent(args.hub, token, args.name, args.kind, tuple(dict.fromkeys(["info", *args.allow]))))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
