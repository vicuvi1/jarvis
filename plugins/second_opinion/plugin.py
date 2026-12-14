"""Second opinion: "get a second opinion on that" sends the question to a stronger Claude model
for one careful answer, which Jarvis reads out.

One plain Messages API call (no Pipecat, no tools): adaptive thinking at effort high. That
can take longer than a plugin handler may run (25 s), so Jarvis first says "let me think",
and speaks the answer as an announcement when it arrives. The newest answer is also given
to Haiku as background (prompt_context), so "why?" afterwards works.
"""
import asyncio
import re
import time
from datetime import datetime

import anthropic

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.settings import env_var
from core.usage import cost

MAX_TOKENS = 16000
TIMEOUT_SECS = 180
FALLBACK_BETA = "server-side-fallback-2026-07-01"
LOOK_BACK_SECS = 30 * 60
EARLIER_MESSAGES = 3
KEPT_SECS = 3600
SAY_COST_FROM = 0.01
THINK_HARDER = (r"(?:can you |could you |please )?think (?:harder|more carefully|deeper|longer|"
                r"it through)(?: (?:about|on) .+?)?(?: please)?")
TRIGGERS = [
    (r"(?:can i |could i |let's )?(?:get|have|give me|i want|i'd like) (?:me )?a second opinion"
     r"(?: (?:on|about) (?P<question>.+?))?(?: please)?"),
    (r"(?:ask|check with) (?:a |the )?(?:smarter|stronger|bigger|better) (?:model|claude)"
     r"(?: (?:about|on) (?P<question>.+?))?"),
]
VAGUE = {"this", "that", "it", "that one", "this one", "the question", "that question",
         "the last question", "my last question", "your answer", "that answer"}
SYSTEM = (
    "You give a careful second opinion for Jarvis, a voice assistant on the user's PC. The "
    "user asked a quick assistant first and now wants a more thorough answer. Think it "
    "through, then answer in at most five short sentences of plain spoken words: no "
    "markdown, no lists, no links. Say how sure you are when it matters. You cannot look "
    "anything up: if the answer depends on recent facts, say so."
)
NO_QUESTION = ("I don't know which question to ask about. Say it again, like: get a second "
               "opinion on whether I should rent or buy.")


def is_trigger(text: str) -> bool:
    cleaned = text.strip().rstrip(".!?,").strip()
    return any(re.fullmatch(pattern, cleaned, re.IGNORECASE) for pattern in TRIGGERS + [THINK_HARDER])


def money(dollars: float) -> str:
    cents = round(dollars * 100)
    if dollars >= 1:
        return f"${dollars:.2f}"
    return "1 cent" if cents == 1 else f"{cents} cents"


class SecondOpinionPlugin(BasePlugin):
    """Asks a stronger model one question at a time and reads its answer."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS opinions (ts REAL, question TEXT, answer TEXT)")
        self.client = anthropic.AsyncAnthropic(api_key=env_var("ANTHROPIC_API_KEY"),
                                               timeout=TIMEOUT_SECS)
        self.running: asyncio.Task | None = None

    async def teardown(self):
        if self.running:
            self.running.cancel()
        await self.client.close()

    def intents(self) -> list[Intent]:
        return [Intent(patterns=TRIGGERS, handler=self.think_intent,
                       examples=["Get a second opinion on this",
                                 "Get a second opinion on whether I should rent or buy",
                                 "Ask a smarter model"])]

    def tools(self) -> list[Tool]:
        return [Tool(name="ask",
                     description="A second opinion from a stronger, slower model that thinks "
                                 "carefully (no tools, no web). Only when the user asks you to "
                                 "double-check or get a second opinion. Put the "
                                 "whole question and the context it needs in question: it "
                                 "doesn't see this conversation. Its answer is read aloud on "
                                 "its own within about a minute, so just say you're asking.",
                     input_schema={"type": "object", "required": ["question"],
                                   "properties": {"question": {"type": "string"}}},
                     handler=self.ask_tool)]

    def prompt_context(self) -> str:
        row = self.ctx.store.execute(
            "SELECT ts, question, answer FROM opinions WHERE ts > ? ORDER BY ts DESC LIMIT 1",
            (time.time() - KEPT_SECS,)).fetchone()
        if not row:
            return ""
        ts, question, answer = row
        return (f"Second opinion Jarvis read aloud at {datetime.fromtimestamp(ts):%H:%M}:\n"
                f"Question: {question}\nAnswer: {answer}")

    def last_question(self) -> str | None:
        """The user's newest message that isn't a request for a second opinion itself, with the few before
        it as context."""
        said = [text for _, text in self.ctx.user_messages(time.time() - LOOK_BACK_SECS)
                if not is_trigger(text)]
        if not said:
            return None
        earlier = said[-EARLIER_MESSAGES - 1:-1]
        if not earlier:
            return said[-1]
        return ("Earlier the user said:\n" + "\n".join(f"- {text}" for text in earlier)
                + f"\n\nThe question: {said[-1]}")

    async def think_intent(self, match: IntentMatch) -> str:
        question = (match.groups.get("question") or "").strip()
        if not question or question.lower() in VAGUE:
            question = self.last_question()
        if not question:
            return NO_QUESTION
        return self.start(question)

    async def ask_tool(self, args: dict) -> ToolResult:
        return ToolResult(self.start(args["question"].strip()))

    def start(self, question: str) -> str:
        if reason := self.ctx.pause_reason():
            return reason
        if self.running and not self.running.done():
            return "I'm still thinking about the last one. One moment."
        if not env_var("ANTHROPIC_API_KEY"):
            return "I can't: ANTHROPIC_API_KEY is not set."
        self.running = asyncio.create_task(self.think(question))
        return "Let me get a second opinion. One moment."

    async def think(self, question: str):
        """Ask, then announce the answer (and its cost when it is a cent or more)."""
        try:
            answer, dollars = await self.ask_claude(question)
        except anthropic.APIError as error:
            self.ctx.service_error()
            self.ctx.log.error(f"Second opinion failed: {error!r}")
            await self.ctx.bus.publish("announce", "Sorry, I couldn't reach the stronger model.")
            return
        self.ctx.store.execute("INSERT INTO opinions VALUES (?, ?, ?)",
                               (time.time(), question, answer))
        spoken = f"Second opinion: {answer}"
        if dollars >= SAY_COST_FROM:
            spoken += f" That cost about {money(dollars)}."
        await self.ctx.bus.publish("announce", spoken)

    async def ask_claude(self, question: str) -> tuple[str, float]:
        """One careful answer and what it cost in dollars."""
        response = await self.client.beta.messages.create(
            model=self.ctx.settings.get("model"), max_tokens=MAX_TOKENS, system=SYSTEM,
            messages=[{"role": "user", "content": question}],
            thinking={"type": "adaptive"}, output_config={"effort": "high"},
            betas=[FALLBACK_BETA], fallbacks="default",
        )
        usage = response.usage
        counts = (usage.input_tokens, usage.output_tokens, usage.cache_read_input_tokens or 0,
                  usage.cache_creation_input_tokens or 0)
        self.ctx.log_usage(response.model, *counts)
        self.ctx.log.info(f"Second opinion: {response.stop_reason}, {counts[0]} in, "
                          f"{counts[1]} out")
        if response.stop_reason == "refusal":
            return "The stronger model declined to answer that.", cost(response.model, *counts)
        answer = " ".join(b.text for b in response.content if b.type == "text").strip()
        return answer or "The stronger model gave no answer.", cost(response.model, *counts)
