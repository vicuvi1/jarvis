"""Lightweight Device Node Agent: run on any laptop or secondary PC to join your Jarvis Hub
over Tailscale HTTPS/WSS:

  python -m core.node_agent --hub https://mypc.tail123.ts.net:8766 --pair 123456 --pin 4829 --name "Laptop"
  python -m core.node_agent --hub https://mypc.tail123.ts.net:8766 --token ... --name "Laptop"

Only executes explicitly whitelisted local capabilities (info, find_file, clipboard, lock) —
never arbitrary shell commands.
"""
import argparse
import asyncio
import getpass
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import uuid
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
            text = target.read_text(encoding="utf-8", errors="replace")[:MAX_EXCERPT_CHARS]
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
                subprocess.Popen(mac_cmd.split(), shell=False)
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
        session.post(url, json={"code": clean_code, "pin": clean_pin, "name": name}, timeout=aiohttp.ClientTimeout(total=15)) as resp,
    ):
        data = await resp.json(content_type=None)
        if resp.status != 200 or not isinstance(data, dict) or not data.get("token"):
            msg = data.get("error") if isinstance(data, dict) else f"HTTP {resp.status}"
            raise RuntimeError(f"Pairing failed: {msg}")
        return str(data["token"])


def _save_token(path: Path, token: str):
    clean = token.strip()
    if path == DEFAULT_TOKEN_FILE:
        try:
            from core.secrets import Secrets
            Secrets("node_agent").set("bearer_token", clean)
        except Exception as exc:  # noqa: BLE001
            logger.debug("OS credential vault unavailable for node token: %s", exc)
    path.write_text(clean + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _load_token(path: Path) -> str:
    if path == DEFAULT_TOKEN_FILE:
        try:
            from core.secrets import Secrets
            saved = Secrets("node_agent").get("bearer_token")
            if saved:
                return saved.strip()
        except Exception as exc:  # noqa: BLE001
            logger.debug("OS credential vault read failed for node token: %s", exc)
    if path.is_file():
        return path.read_text(encoding="utf-8").strip()
    return ""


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
                        action = str(data.get("action") or "")
                        args = data.get("args") if isinstance(data.get("args"), dict) else {}
                        outcome = await asyncio.to_thread(handler, action, args)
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
    parser.add_argument("--token-file", default=str(DEFAULT_TOKEN_FILE), help="File to load/save paired Bearer token")
    parser.add_argument("--pair", default="", help="6-digit pairing code shown on the Jarvis PC")
    parser.add_argument("--pin", default="", help="4-6 digit PIN to set when pairing with --pair")
    parser.add_argument("--name", default=socket.gethostname(), help="Friendly name for this device")
    parser.add_argument("--kind", default="laptop", choices=("desktop", "laptop", "server", "pc"))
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
            _save_token(token_path, token)
            logger.info("Paired '%s' with Hub and saved token to %s", args.name, token_path)
        except Exception as error:  # noqa: BLE001
            sys.exit(str(error))
    elif not token and token_path.is_file():
        token = token_path.read_text(encoding="utf-8").strip()

    if not token:
        sys.exit("Pass --pair <code>, pass --token, or set JARVIS_NODE_TOKEN.")
    try:
        asyncio.run(run_node_agent(args.hub, token, args.name, args.kind))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
