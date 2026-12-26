"""Headless Always-On Jarvis Hub: runs Jarvis without a GUI, microphone, or Win32 dependencies
(for a Linux VPS, Raspberry Pi, mini-PC, or background server over Tailscale).

Replaces the single serialized desktop voice queue with concurrent per-device sessions so phone,
Telegram, and other connected devices never block each other, while reusing the exact same
PluginManager, Router, Approvals, Actions journal, and core/llm.complete() stack.

Run directly:
    python -m core.hub
"""
import argparse
import asyncio
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger

from brain.confirm import ConfirmGate
from brain.intelligence import EVERYDAY, choose, spent_today
from brain.pipeline import (
    VOLATILE_CONTEXT_PLUGINS,
    plugin_data_blocks,
    system_prompt,
    with_time_note,
)
from brain.router import Router
from brain.tool_bridge import SHOWS_THE_SCREEN, _include_in_voice
from core import llm, providers
from core.approvals import approved_request, new_id
from core.db import add_history, connect, cross_channel_context
from core.loops import spawn
from core.paths import DATA_DIR, PLUGINS_DIR
from core.phone_pin import SEE_SCREEN, pin_missing
from core.plugin import result_text
from core.plugin_manager import PluginManager
from core.settings import Settings
from core.usage import log_usage
from voice.speech import LLM_MODEL, voice_prompt

IDLE_RESET_SECS = 30 * 60
MAX_SESSION_MESSAGES = 40
MAX_TOOL_ROUNDS = 6
MAX_TOKENS = 1024
NEEDS_PC = ("That needs your yes at the PC, and I'm running without a window here, so I didn't do it. "
            "Ask me again at the PC.")


@dataclass
class Session:
    """One device/channel's isolated conversation state and turn lock."""

    key: str
    messages: list[dict] = field(default_factory=list)
    last_turn: float = field(default_factory=time.monotonic)
    last_cross_id: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def reset_if_idle(self):
        now = time.monotonic()
        if now - self.last_turn > IDLE_RESET_SECS:
            self.messages.clear()
        self.last_turn = now

    def trim(self):
        """Keeps the newest messages, from something the user said on: a tool's result without
        its call at the start would make every later request fail."""
        start = max(0, len(self.messages) - MAX_SESSION_MESSAGES)
        while start and start < len(self.messages) and not (
                self.messages[start]["role"] == "user" and isinstance(self.messages[start]["content"], str)):
            start += 1
        del self.messages[:start]


class SessionPool:
    """Manages concurrent per-device sessions so phone, Telegram, and PC never block each other."""

    def __init__(self):
        self._sessions: dict[str, Session] = {}

    def get(self, channel: str, session_id: str = "default") -> Session:
        key = f"{channel}:{session_id}"
        session = self._sessions.get(key)
        if session is None:
            session = Session(key=key)
            self._sessions[key] = session
        return session

    def active_keys(self) -> list[str]:
        return sorted(self._sessions)


def claude_tools_for(manager: PluginManager) -> list[dict]:
    """Build Anthropic-shaped tool definitions using the same voice readiness filter."""
    tools = []
    for full_name, (owner, tool) in manager.tools().items():
        if not _include_in_voice(full_name, owner):
            continue
        tools.append({
            "name": full_name,
            "description": tool.description,
            "input_schema": tool.input_schema,
        })
    return tools


class JarvisHub:
    """Always-on headless Jarvis core with concurrent multi-channel sessions."""

    def __init__(
        self,
        db_path: Path = DATA_DIR / "jarvis.db",
        plugins_dir: Path = PLUGINS_DIR,
        data_dir: Path = DATA_DIR / "plugins",
        client=None,
    ):
        self.db_path = db_path
        self.plugins_dir = plugins_dir
        self.data_dir = data_dir
        self.client = client
        self.db = None
        self.settings: Settings | None = None
        self.manager: PluginManager | None = None
        self.router: Router | None = None
        self.confirm: ConfirmGate | None = None
        self.sessions = SessionPool()
        self._unsubs: list = []

    async def start(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = connect(self.db_path)
        self.settings = Settings(self.db)
        self.manager = PluginManager(self.settings, self.db, plugins_dir=self.plugins_dir, data_dir=self.data_dir)
        await self.manager.load_all()
        self.confirm = ConfirmGate(approvals=self.manager.approvals)
        self.router = Router(self.manager, self.confirm)
        self._unsubs = [
            self.manager.bus.subscribe("ask", self._on_ask),
            self.manager.bus.subscribe("answer_approval", self._on_answer_approval),
        ]
        loaded = sum(1 for info in self.manager.plugins.values() if info.status == "loaded")
        logger.info(f"JarvisHub started ({loaded} plugins loaded).")

    async def stop(self):
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self.manager:
            await self.manager.teardown_all()
        if self.db:
            self.db.close()
            self.db = None

    async def _on_answer_approval(self, answer):
        """Execute or decline an approval answered remotely from Companion or Telegram."""
        if not isinstance(answer, dict) or not answer.get("id"):
            return
        yes = bool(answer.get("yes"))
        via = answer.get("via") if answer.get("via") in ("phone", "telegram") else "phone"
        action = self.manager.approvals.take(answer["id"], "yes" if yes else "no", via)
        if action and yes:
            if action.request_id:
                approved_request.set({"request_id": action.request_id, "channel": via})
            result = await action.run()
            await self.manager.bus.publish("announce", result)

    async def _on_ask(self, event):
        if not isinstance(event, dict):
            return
        spawn(self._handle_ask_event(event), "hub ask")

    async def _handle_ask_event(self, event: dict):
        text = str(event.get("text") or "").strip()
        request_id = str(event.get("request_id") or new_id())
        channel = str(event.get("channel") or "hub")
        session_id = str(event.get("session_id") or event.get("device_id") or channel)
        if not text:
            return
        reply = await self.ask(text, channel=channel, session_id=session_id, request_id=request_id)
        await self.manager.bus.publish("reply", {
            "request_id": request_id,
            "channel": channel,
            "text": reply,
        })

    async def ask(
        self,
        text: str,
        *,
        channel: str = "hub",
        session_id: str = "default",
        request_id: str | None = None,
    ) -> str:
        """Answer one message inside its own per-device session lock (concurrent across devices)."""
        if self.manager.private:
            return "Private chat is on, so remote requests are paused."
        req_id = request_id or new_id()
        session = self.sessions.get(channel, session_id)
        async with session.lock:
            session.reset_if_idle()
            # Each question runs in its own task, so this is its own: plugins read it through
            # ctx.current_request(). The manager's shared one would be the newest question's.
            approved_request.set({"request_id": req_id, "channel": channel})

            if self.router.route(text) == "asks":
                return NEEDS_PC
            instant = await self.router.answer(text)
            if instant is not None:
                session.messages.append({"role": "user", "content": text})
                session.messages.append({"role": "assistant", "content": instant.text})
                session.trim()
                if self.settings.get("keep_history"):
                    add_history(self.db, "user", text, channel=channel)
                    add_history(self.db, "assistant", instant.text, channel=channel)
                return instant.text

            answer = await self._run_llm(session, text, channel, req_id)
            if self.settings.get("keep_history"):
                add_history(self.db, "user", text, channel=channel)
                add_history(self.db, "assistant", answer, channel=channel)
            return answer

    async def _run_llm(self, session: Session, text: str, channel: str, request_id: str) -> str:
        language = self.settings.get("language", "en")
        both = bool(self.settings.get("both_languages"))
        contexts = await self.manager.prompt_context()
        stable = {k: v for k, v in contexts.items() if k not in VOLATILE_CONTEXT_PLUGINS}
        volatile = {k: v for k, v in contexts.items() if k in VOLATILE_CONTEXT_PLUGINS}
        sys_text = system_prompt(voice_prompt(language, both), stable)

        user_content = with_time_note(text)
        if not self.manager.private and self.settings.get("keep_history"):
            note, newest_id = cross_channel_context(
                self.db, channel, since_id=session.last_cross_id
            )
            if note:
                user_content += f"\n\n{note}"
                session.last_cross_id = newest_id
        if not self.manager.private:
            kp_info = self.manager.plugins.get("knowledge")
            kp = getattr(kp_info, "plugin", None) if kp_info and kp_info.status == "loaded" else None
            if kp and hasattr(kp, "recall"):
                recalled_bg = await asyncio.to_thread(kp.recall, text)
                if recalled_bg:
                    user_content += f"\n\n{recalled_bg}"
        if blocks := plugin_data_blocks(volatile):
            user_content += f"\n\n{blocks}"
        before = len(session.messages)
        session.messages.append({"role": "user", "content": user_content})

        tools = claude_tools_for(self.manager)
        provider = providers.chosen(self.settings, "brain")
        choice = EVERYDAY if provider else choose(text, self.settings, spent_today(self.db))
        model = provider["model"] if provider else (choice.model or LLM_MODEL)

        def record_usage(used_model, inp, out, cache_read, cache_write, **extra):
            log_usage(self.db, f"hub:{channel}", used_model, inp, out, cache_read, cache_write, **extra)

        for _ in range(MAX_TOOL_ROUNDS):
            try:
                reply = await llm.complete(
                    session.messages,
                    system=sys_text,
                    model=model,
                    max_tokens=MAX_TOKENS,
                    tools=tools,
                    effort=choice.effort if not provider and choice.model != LLM_MODEL else None,
                    cache=not provider,
                    provider=provider,
                    client=self.client,
                    log_usage=record_usage,
                )
            except llm.LLMError as error:
                del session.messages[before:]
                return f"I couldn't reach the AI right now ({error.kind}). Try again in a moment."

            assistant_blocks = []
            for block in reply.content:
                if block.type == "text":
                    assistant_blocks.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    assistant_blocks.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input,
                    })
            session.messages.append({"role": "assistant", "content": assistant_blocks or reply.text})

            if not reply.tool_calls:
                session.trim()
                return reply.text or "Done."

            tool_results = []
            for call in reply.tool_calls:
                output = await self._execute_tool(call.name, call.input or {}, channel, request_id)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": output,
                })
            session.messages.append({"role": "user", "content": tool_results})

        session.trim()
        return "I hit the step limit on that request. Ask me to continue if needed."

    async def _execute_tool(self, full_name: str, args: dict, channel: str, request_id: str) -> str:
        entry = self.manager.tools().get(full_name)
        if not entry:
            return f"Error: unknown tool {full_name}."
        _, tool = entry
        if full_name in SHOWS_THE_SCREEN and await pin_missing(
            self.manager.bus, {"request_id": request_id, "channel": channel}
        ):
            return f"Error: {SEE_SCREEN}"
        if tool.risk == "confirm":
            # Nobody could answer the question here: a yes from the phone or Telegram doesn't
            # count for what was asked there, and this mode has no window and no microphone.
            return f"Error: {NEEDS_PC}"
        result = await self.manager.run_tool(full_name, args)
        return result_text(result)


async def run_forever(db_path: Path, plugins_dir: Path, data_dir: Path):
    hub = JarvisHub(db_path=db_path, plugins_dir=plugins_dir, data_dir=data_dir)
    await hub.start()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        await stop_event.wait()
    finally:
        await hub.stop()


def main():
    parser = argparse.ArgumentParser(description="Run Jarvis in headless Always-On Hub mode.")
    parser.add_argument("--db", type=Path, default=DATA_DIR / "jarvis.db")
    parser.add_argument("--plugins", type=Path, default=PLUGINS_DIR)
    parser.add_argument("--data", type=Path, default=DATA_DIR / "plugins")
    args = parser.parse_args()
    try:
        asyncio.run(run_forever(args.db, args.plugins, args.data))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
