"""Multi-device mesh control: list online/offline devices connected to Jarvis, run authorized
actions on another device over Tailscale WSS, and wake sleeping PCs with Wake-on-LAN."""
import asyncio
import platform
import socket
import time

from core.nodes import send_wake_on_lan
from core.plugin import BasePlugin, Tool, ToolResult


class DevicesPlugin(BasePlugin):
    """Lists connected device nodes, invokes remote node actions, and sends Wake-on-LAN."""

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="list",
                description="List all known Jarvis devices (this PC and any connected or offline laptops/PCs) with their online status and capabilities.",
                input_schema={"type": "object", "properties": {}},
                handler=self.list_devices,
            ),
            Tool(
                name="run",
                risk="confirm", check_first=self.not_connected,
                confirm_prompt="Run {action} on {device}?",
                description=(
                    "Run a supported action on another connected device node (for example: info, "
                    "find_file with args {\"query\": \"...\"}, or lock)."
                ),
                input_schema={
                    "type": "object",
                    "required": ["device", "action"],
                    "properties": {
                        "device": {"type": "string", "minLength": 1, "maxLength": 80},
                        "action": {"type": "string", "minLength": 1, "maxLength": 40},
                        "args": {"type": "object", "default": {}},
                    },
                },
                handler=self.run_on_device,
                preview=lambda args: f"Device: {args['device']}\nAction: {args['action']}\nArgs: {args.get('args') or {}}",
            ),
            Tool(
                name="wake",
                risk="confirm",
                confirm_prompt="Send a Wake-on-LAN packet to {device}?",
                description="Wake a sleeping PC or laptop on the local network using Wake-on-LAN (by device name or MAC address).",
                input_schema={
                    "type": "object",
                    "required": ["device"],
                    "properties": {
                        "device": {"type": "string", "minLength": 1, "maxLength": 80},
                    },
                },
                handler=self.wake_device,
            ),
        ]

    async def _ask_hub(self, payload: dict) -> dict:
        await self.ctx.bus.publish("nodes_request", payload)
        return payload

    async def list_devices(self, args: dict) -> ToolResult:
        req = {"op": "list", "nodes": []}
        await self._ask_hub(req)
        lines = [f"- {socket.gethostname()} (this PC, online, {platform.system()} {platform.release()})"]
        for node in req["nodes"]:
            status = "online" if node["online"] else "offline"
            caps = ", ".join(node["capabilities"]) or "none"
            seen = time.strftime("%Y-%m-%d %H:%M", time.localtime(node["last_seen"])) if node["last_seen"] else "never"
            mac = f", MAC {node['mac']}" if node.get("mac") else ""
            lines.append(f"- {node['name']} ({node['kind']}, {status}, capabilities: {caps}{mac}, last seen {seen})")
        return ToolResult("\n".join(lines))

    async def not_connected(self, args: dict) -> str | None:
        """Before the question: is there such a device, and is it on?"""
        request = {"op": "find", "device": args["device"], "node": None}
        await self._ask_hub(request)
        if not request["node"]:
            return f"No connected device named '{args['device']}'."
        return None if request["node"].get("online", True) else f"{request['node']['name']} is offline right now."

    async def run_on_device(self, args: dict) -> ToolResult:
        if self.ctx.is_private():
            return ToolResult("Remote device control is paused in private mode.", is_error=True)
        req = {
            "op": "invoke",
            "device": args["device"],
            "action": args["action"],
            "args": args.get("args") if isinstance(args.get("args"), dict) else {},
            "reply": None,
            "error": "",
        }
        await self._ask_hub(req)
        if req["error"]:
            return ToolResult(req["error"], is_error=True)
        reply = req["reply"]
        if not reply:
            return ToolResult("No device mesh hub is running right now.", is_error=True)
        text = str(reply.get("result") or ("Done." if reply.get("ok") else "Action failed."))
        return ToolResult(text, is_error=not reply.get("ok", True), untrusted=True)

    async def wake_device(self, args: dict) -> ToolResult:
        target = str(args.get("device") or "").strip()
        mac = ""
        req = {"op": "find", "device": target, "node": None}
        await self._ask_hub(req)
        node = req.get("node")
        if node and node.get("mac"):
            mac = node["mac"]
            label = node["name"]
        else:
            mac = target
            label = target
        broadcast = str(self.ctx.settings.get("wol_broadcast") or "255.255.255.255").strip()
        try:
            sent_mac = await asyncio.to_thread(send_wake_on_lan, mac, broadcast)
        except ValueError:
            return ToolResult(
                f"I don't have a MAC address saved for {label}. Connect it once with the node agent or pass its MAC address.",
                is_error=True,
            )
        except OSError as error:
            return ToolResult(f"Couldn't send the Wake-on-LAN packet: {error}", is_error=True)
        return ToolResult(f"Sent a Wake-on-LAN packet to {label} ({sent_mac}).")
