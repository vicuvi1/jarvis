"""Money by voice, into the user's own Finance Helper.

Finance Helper has a private link for its phone app (its api/capture.mjs). We use the same two calls:
{"quick": "35 coffee", "at": ms} records one line exactly like typing it there, and q=safe answers what
is safe to spend today. The link is a secret: it is kept in the keyring and never logged.
"""
import re
import time
from urllib.parse import parse_qs, urlparse

import httpx

from core.numbers import NUMBER_WORDS, spoken_number
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

TIMEOUT_SECS = 15
MAX_LINE = 200
NOT_SET_UP = ("Finance Helper isn't connected yet. Copy the private link from its settings, under payments from your "
              "phone, into the money plugin's settings.")
NOT_REACHED = "I couldn't reach Finance Helper, so I don't know if it was saved. Look there before you say it again."
AMOUNT = rf"(?P<amount>\d{{1,3}}(?:,\d{{3}})+|\d+(?:[.,]\d+)?|{NUMBER_WORDS})"
NOT_MONEY = r"(?!(?:hours?|minutes?|days?|times?|kg|kilos?|km|steps|pages|cups?|glass(?:es)?)\b)"
CURRENCY = r"(?P<currency> ?(?:lei|leu|mdl|ron|euros?|eur|€|dollars?|usd|\$|pounds?|gbp))"
CODES = {"lei": "lei", "leu": "lei", "mdl": "mdl", "ron": "ron", "euro": "eur", "euros": "eur", "eur": "eur", "€": "eur",
         "dollar": "usd", "dollars": "usd", "usd": "usd", "$": "usd", "pound": "gbp", "pounds": "gbp", "gbp": "gbp"}

# "coffee, write that down in my expenses": what comes after the coffee is for Jarvis.
IN_EXPENSES = r"(?:in|to|into|under) (?:my (?:expenses|spending|budget|finances)|(?:my |the )?finance helper)"
INSTRUCTION = re.compile(rf"[,;.]?\s+(?:(?:and |please )*(?:write|put|log|record|note|add|save) (?:that|it|this)(?: down)?"
                         rf"(?: {IN_EXPENSES})?|{IN_EXPENSES})(?:,? please)?[ .!]*$", re.IGNORECASE)


def good_link(link: str) -> bool:
    parts = urlparse(link.strip())
    return parts.scheme == "https" and parts.path.endswith("/api/capture") and bool(parse_qs(parts.query).get("k"))


def number(said: str) -> str | None:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+", said):  # "1,500" is fifteen hundred
        return said.replace(",", "")
    said = said.replace(",", ".")
    if re.fullmatch(r"\d+(?:\.\d+)?", said):
        return said
    value = spoken_number(said.lower())
    return None if value is None else str(value)


def quick_line(amount: str, currency: str | None, what: str, income: bool = False) -> str | None:
    """ "35", "lei", "coffee yesterday" -> "35 lei coffee yesterday", as Finance Helper's quick add reads it."""
    value = number(amount)
    if value is None or float(value) <= 0:
        return None
    code = CODES.get((currency or "").strip().lower(), "")
    what = INSTRUCTION.sub("", what)
    return " ".join(filter(None, [value, code, what.strip(" .!"), "+" if income else ""]))[:MAX_LINE]


class MoneyPlugin(BasePlugin):
    def not_ready(self) -> str | None:
        return None if good_link(self.ctx.settings.get("link")) else NOT_SET_UP

    async def call(self, body: dict, question: str = "") -> dict:
        """Asked once and never repeated by us; Finance Helper itself ignores the same line sent twice."""
        async with httpx.AsyncClient(timeout=TIMEOUT_SECS, follow_redirects=False) as client:
            reply = await client.post(self.ctx.settings.get("link").strip() + (f"&q={question}" if question else ""), json=body)
        if reply.status_code == 404:
            raise PermissionError
        reply.raise_for_status()
        return reply.json()

    async def record(self, line: str) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            answer = await self.call({"quick": line, "at": int(time.time() * 1000)})
        except PermissionError:
            return ToolResult("Finance Helper doesn't know that link any more. Copy the new one into the money plugin's settings.",
                              is_error=True, reason="sign_in_needed")
        except (httpx.HTTPError, ValueError) as error:
            self.ctx.log.warning(f"Finance Helper: {type(error).__name__}")
            return ToolResult(NOT_REACHED, is_error=True, reason="unknown_outcome")
        said = str(answer.get("text") or "").split("\n")[0].replace("✅", "").strip()
        if not answer.get("saved"):
            return ToolResult(said or "Finance Helper didn't save it.", is_error=True)
        return ToolResult(f"Saved: {said}." if said else "Saved in Finance Helper.")

    async def safe_to_spend(self) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        try:
            return ToolResult(str((await self.call({}, "safe")).get("line") or "Finance Helper has no number for today."))
        except (httpx.HTTPError, ValueError, PermissionError):
            return ToolResult("I couldn't reach Finance Helper.", is_error=True, reason="offline")

    async def test_connection(self) -> str:
        """What is wrong, or ""."""
        result = await self.safe_to_spend()
        return result.content if result.is_error else ""

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[rf"i (?:just )?(?:spent|paid) {AMOUNT}{CURRENCY}? (?:on|for) (?P<what>.+)",
                             rf"(?:log|record|write down) (?:an expense (?:of )?)?{AMOUNT}{CURRENCY}? (?:(?:on|for) )?{NOT_MONEY}(?P<what>.+)"],
                   handler=self.record_intent, risk="confirm", confirm_prompt="Write down {line}?", prepare=self.spent,
                   examples=["I spent 35 lei on coffee", "Log 120 lunch yesterday"]),
            Intent(patterns=[rf"i (?:just )?(?:got|earned|received|was paid) {AMOUNT}{CURRENCY} (?:for|from) (?P<what>.+)"],
                   handler=self.record_intent, risk="confirm", confirm_prompt="Write down {line} as income?", prepare=self.got,
                   examples=["I got 500 lei for tutoring"]),
            Intent(patterns=[r"(?:what|how much) (?:can|may) i (?:still )?spend(?: today)?"],
                   handler=self.safe_intent, examples=["How much can I spend today?"]),
        ]

    def spent(self, match: IntentMatch, income: bool = False) -> str | None:
        """Before the question: the line as it will be saved. Returns what is wrong, or None."""
        if self.not_ready():
            return NOT_SET_UP
        line = quick_line(match.groups["amount"], match.groups.get("currency"), match.groups["what"], income)
        if not line:
            return "I didn't get the amount. Say it like: I spent 35 lei on coffee."
        match.groups["line"] = line
        return None

    def got(self, match: IntentMatch) -> str | None:
        return self.spent(match, income=True)

    async def record_intent(self, match: IntentMatch) -> str:
        return (await self.record(match.groups["line"])).content

    async def safe_intent(self, match: IntentMatch) -> str:
        return (await self.safe_to_spend()).content

    def tools(self) -> list[Tool]:
        return [
            Tool(name="log", risk="confirm", confirm_prompt="Write down {line}?",
                 description="Record one expense or income in the user's Finance Helper. line: amount, currency if said, what "
                             "for, and the day if not today: \"35 lei coffee\", \"120 lunch yesterday\", \"500 tutoring +\" (+ is income).",
                 input_schema={"type": "object", "required": ["line"], "properties": {"line": {"type": "string", "maxLength": MAX_LINE}}},
                 handler=lambda args: self.record(str(args["line"]))),
            Tool(name="safe_to_spend", description="What Finance Helper says is safe to spend today.",
                 input_schema={"type": "object", "properties": {}}, handler=lambda args: self.safe_to_spend()),
        ]
