"""Multi-device mesh: registry, WebSocket command broker, and Wake-on-LAN for Jarvis device nodes.

Each device (desktop PC, laptop, home server, phone) connects outbound to Jarvis over Tailscale
HTTPS/WSS using its paired device Bearer token, registers its name, capabilities, and optional MAC
address, and receives authorized remote commands (`invoke`) correlated by request id.
"""
import asyncio
import json
import re
import secrets
import socket
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS device_nodes (
    node_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'pc',
    capabilities TEXT NOT NULL DEFAULT '[]',
    platform TEXT NOT NULL DEFAULT '',
    mac TEXT NOT NULL DEFAULT '',
    last_seen REAL NOT NULL DEFAULT 0
);
"""

MAC_RE = re.compile(r"^[0-9a-fA-F]{12}$")
DEFAULT_TIMEOUT_SECS = 20.0


@dataclass(frozen=True)
class NodeInfo:
    """One known device node (online or offline)."""

    node_id: str
    name: str
    kind: str
    capabilities: tuple[str, ...]
    platform: str
    mac: str
    online: bool
    last_seen: float

    def to_dict(self) -> dict:
        return {
            "node_id": self.node_id,
            "name": self.name,
            "kind": self.kind,
            "capabilities": list(self.capabilities),
            "platform": self.platform,
            "mac": self.mac,
            "online": self.online,
            "last_seen": self.last_seen,
        }


def normalize_mac(mac: str) -> str:
    """Validate and normalize a MAC address to AA:BB:CC:DD:EE:FF, or raise ValueError."""
    cleaned = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if not MAC_RE.match(cleaned):
        raise ValueError("MAC address must have 12 hex digits, like AA:BB:CC:DD:EE:FF.")
    upper = cleaned.upper()
    return ":".join(upper[i:i + 2] for i in range(0, 12, 2))


def send_wake_on_lan(mac: str, broadcast: str = "255.255.255.255", port: int = 9) -> str:
    """Send a Wake-on-LAN magic packet over UDP broadcast. Returns the normalized MAC."""
    normalized = normalize_mac(mac)
    raw_mac = bytes.fromhex(normalized.replace(":", ""))
    packet = b"\xff" * 6 + raw_mac * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast, port))
    return normalized


class NodeHub:
    """Tracks paired device nodes, persists metadata for offline/WoL lookup, and brokers commands."""

    def __init__(self, db: sqlite3.Connection | None = None):
        self.db = db
        if self.db is not None:
            self.db.executescript(SCHEMA)
        self._nodes: dict[str, NodeInfo] = {}
        self._senders: dict[str, Callable[[dict], Awaitable[None]]] = {}
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}
        self._load()

    def _load(self):
        if self.db is None:
            return
        for row in self.db.execute(
            "SELECT node_id, name, kind, capabilities, platform, mac, last_seen FROM device_nodes"
        ):
            node_id, name, kind, caps_json, plat, mac, last_seen = row
            try:
                caps = tuple(str(c) for c in json.loads(caps_json or "[]"))
            except ValueError:
                caps = ()
            self._nodes[node_id] = NodeInfo(
                node_id=node_id, name=name, kind=kind, capabilities=caps,
                platform=plat or "", mac=mac or "", online=False, last_seen=float(last_seen or 0),
            )

    def _save(self, node: NodeInfo):
        if self.db is None:
            return
        self.db.execute(
            "INSERT OR REPLACE INTO device_nodes "
            "(node_id, name, kind, capabilities, platform, mac, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (node.node_id, node.name, node.kind, json.dumps(list(node.capabilities)),
             node.platform, node.mac, node.last_seen),
        )
        self.db.commit()

    def register(
        self,
        node_id: str,
        name: str,
        kind: str,
        capabilities: list[str] | tuple[str, ...],
        send_fn: Callable[[dict], Awaitable[None]],
        *,
        platform: str = "",
        mac: str = "",
    ) -> NodeInfo:
        """Mark a connected device node online and persist its capabilities/MAC."""
        clean_mac = ""
        if mac and mac.strip():
            try:
                clean_mac = normalize_mac(mac)
            except ValueError:
                clean_mac = ""
        prev = self._nodes.get(node_id)
        node = NodeInfo(
            node_id=node_id,
            name=(name or (prev.name if prev else node_id)).strip()[:80],
            kind=(kind or "pc").strip().lower()[:32],
            capabilities=tuple(dict.fromkeys(str(c).strip().lower() for c in capabilities if str(c).strip())),
            platform=platform.strip()[:64],
            mac=clean_mac or (prev.mac if prev else ""),
            online=True,
            last_seen=time.time(),
        )
        self._nodes[node_id] = node
        self._senders[node_id] = send_fn
        self._save(node)
        return node

    def unregister(self, node_id: str, send_fn: Callable[[dict], Awaitable[None]] | None = None):
        """Mark a device offline and fail any in-flight command waiting on it. With send_fn, only
        if that connection is still the device's: an old socket that closes after the device
        connected again must not take the new one offline."""
        if send_fn is not None and self._senders.get(node_id) is not send_fn:
            return
        self._senders.pop(node_id, None)
        if prev := self._nodes.get(node_id):
            node = NodeInfo(
                node_id=prev.node_id, name=prev.name, kind=prev.kind,
                capabilities=prev.capabilities, platform=prev.platform,
                mac=prev.mac, online=False, last_seen=time.time(),
            )
            self._nodes[node_id] = node
            self._save(node)
        for req_id, (owner, fut) in list(self._pending.items()):
            if owner == node_id and not fut.done():
                fut.set_exception(ConnectionError(f"Device {node_id} disconnected."))
                self._pending.pop(req_id, None)

    def touch(self, node_id: str):
        if prev := self._nodes.get(node_id):
            node = NodeInfo(
                node_id=prev.node_id, name=prev.name, kind=prev.kind,
                capabilities=prev.capabilities, platform=prev.platform,
                mac=prev.mac, online=node_id in self._senders, last_seen=time.time(),
            )
            self._nodes[node_id] = node

    def list_nodes(self) -> list[NodeInfo]:
        return sorted(self._nodes.values(), key=lambda n: (not n.online, -n.last_seen, n.name.lower()))

    def find(self, query: str, capability: str = "", *, online_only: bool = False) -> NodeInfo | None:
        """Find a node by exact id/name, kind, or substring match (preferring online nodes)."""
        wanted = (query or "").strip().lower()
        cap = (capability or "").strip().lower()
        nodes = [n for n in self.list_nodes() if (not online_only or n.online) and (not cap or cap in n.capabilities)]
        if not wanted:
            return nodes[0] if len(nodes) == 1 else None
        for node in nodes:
            if node.node_id.lower() == wanted or node.name.lower() == wanted:
                return node
        for node in nodes:
            if wanted in node.name.lower() or node.kind == wanted:
                return node
        tokens = [t for t in re.findall(r"[a-z0-9]+", wanted) if t not in {"my", "the", "on", "device"}]
        for node in nodes:
            hay = f"{node.name.lower()} {node.kind}"
            if tokens and all(tok in hay for tok in tokens):
                return node
        return None

    async def invoke(self, node_id: str, action: str, args: dict | None = None,
                     timeout: float = DEFAULT_TIMEOUT_SECS, *, req_id: str | None = None) -> dict:
        """Send one authorized command to an online device node and await its reply."""
        sender = self._senders.get(node_id)
        if not sender:
            raise ConnectionError(f"Device {node_id} is offline.")
        seen = getattr(self, "_seen_invokes", None)
        if seen is None:
            seen = self._seen_invokes = {}
        rid = req_id or f"cmd-{secrets.token_hex(8)}"
        if req_id and rid in seen:
            return seen[rid]
        if req_id and rid in self._pending:
            owner, existing = self._pending[rid]
            if owner == node_id:
                return await asyncio.wait_for(asyncio.shield(existing), timeout=timeout)
            raise ValueError("Request ID already bound to another device.")
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending[rid] = (node_id, future)
        try:
            await sender({"type": "invoke", "id": rid, "action": action, "args": args or {}})
            result = await asyncio.wait_for(future, timeout=timeout)
            if req_id:
                seen[rid] = result
                while len(seen) > 1024:
                    seen.pop(next(iter(seen)))
            return result
        finally:
            self._pending.pop(rid, None)

    def resolve(self, node_id: str, req_id: str, payload: dict) -> bool:
        """Complete a pending invoke() call when the device replies."""
        entry = self._pending.get(req_id)
        if not entry or entry[0] != node_id:
            return False
        _, fut = entry
        if not fut.done():
            fut.set_result(payload)
        return True

    def handle_message(self, node_id: str, data: dict) -> dict | None:
        """Process one JSON message from a connected node. Returns an optional immediate reply."""
        self.touch(node_id)
        kind = data.get("type")
        if kind == "ping":
            return {"type": "pong", "ts": time.time()}
        if kind == "result" and (req_id := str(data.get("id") or "")):
            self.resolve(node_id, req_id, {
                "ok": data.get("ok") is True,
                "result": str(data.get("result") or ""),
                "data": data.get("data"),
            })
        return None
