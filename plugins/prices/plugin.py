"""Watches prices in web shops and says it when one drops.

The price comes from what the shop's page says for search engines (JSON-LD offers, or its price tags in the
head), never from a guess in the text. A page without those can't be watched, and Jarvis says so.
"""
import asyncio
import html
import json
import re
import time
from urllib.parse import urlparse

from core.alerts import Alert
from core.loops import keep_running
from core.plugin import BasePlugin, Tool, ToolResult
from plugins.tasks.pictures import fetch

LOOK_EVERY_SECS = 900
PAGE_BYTES = 3_000_000
MOST_WATCHED = 30
GIVE_UP_AFTER = 6
JSON_LD = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE)
META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
PRICE_TAGS = ("product:price:amount", "og:price:amount", "price")
CURRENCY_TAGS = ("product:price:currency", "og:price:currency", "pricecurrency")


def amount(value) -> float | None:
    """ "1.299,00", "1,299.00", "1299" or 1299 -> 1299.0."""
    text = re.sub(r"[^\d.,]", "", str(value))
    if not re.search(r"\d", text):
        return None
    last = max(text.rfind("."), text.rfind(","))
    if last >= 0 and len(text) - last - 1 in (1, 2):
        text = re.sub(r"[.,]", "", text[:last]) + "." + text[last + 1:]
    else:
        text = re.sub(r"[.,]", "", text)
    found = float(text)
    return found if 0 < found < 10_000_000 else None


def offers_in(data):
    """Every {"price"...} of an offer in the JSON-LD, wherever it is nested."""
    if isinstance(data, list):
        for one in data:
            yield from offers_in(one)
    elif isinstance(data, dict):
        kind = str(data.get("@type", ""))
        if "Offer" in kind and (data.get("price") or data.get("lowPrice")):
            yield data.get("price") or data.get("lowPrice"), str(data.get("priceCurrency") or "")
        for value in data.values():
            if isinstance(value, (dict, list)):
                yield from offers_in(value)


def price_on(page: str) -> tuple[float, str] | None:
    """(price, currency) as the page itself states it, or None."""
    for block in JSON_LD.findall(page):
        try:
            for price, currency in offers_in(json.loads(block.strip())):
                if amount(price):
                    return amount(price), currency[:3].upper()
        except ValueError:
            continue
    tags = {}
    for tag in META.findall(page):
        name = re.search(r'(?:property|name|itemprop)=["\']([^"\']+)', tag, re.IGNORECASE)
        content = re.search(r'content=["\']([^"\']*)', tag, re.IGNORECASE)
        if name and content:
            tags.setdefault(name[1].lower(), html.unescape(content[1]))
    price = next((amount(tags[name]) for name in PRICE_TAGS if tags.get(name) and amount(tags[name])), None)
    currency = next((tags[name] for name in CURRENCY_TAGS if tags.get(name)), "")
    return (price, currency[:3].upper()) if price else None


def title_of(page: str) -> str:
    found = re.search(r"<title[^>]*>(.*?)</title>", page, re.DOTALL | re.IGNORECASE)
    return " ".join(html.unescape(found[1]).split())[:80] if found else ""


def money(price: float, currency: str) -> str:
    return f"{price:,.2f}".removesuffix(".00") + (f" {currency}" if currency else "")


class PricesPlugin(BasePlugin):
    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS watched (id INTEGER PRIMARY KEY, url TEXT UNIQUE, name TEXT, below REAL, price REAL, "
            "currency TEXT, told REAL, looked REAL, failed INTEGER DEFAULT 0)")
        self.watching = asyncio.create_task(keep_running("prices", self.look, LOOK_EVERY_SECS))

    async def teardown(self):
        self.watching.cancel()

    async def read(self, url: str) -> tuple[float, str, str] | None:
        """(price, currency, the page's title)."""
        got = await fetch(url, PAGE_BYTES)
        if not got:
            return None
        page = got[0].decode("utf-8", "replace")
        found = price_on(page)
        return (*found, title_of(page)) if found else None

    async def look(self, now: float | None = None):
        now = now or time.time()
        every = self.ctx.settings.get("every_hours") * 3600
        for row in self.ctx.store.execute(
                "SELECT id, url, name, below, price, currency, told, failed FROM watched WHERE looked < ? AND failed < ?",
                (now - every, GIVE_UP_AFTER)).fetchall():
            await self.look_at(row, now)

    async def look_at(self, row: tuple, now: float):
        number, url, name, below, before, currency, told, failed = row
        found = await self.read(url)
        if not found or found[1] != currency:
            self.ctx.store.execute("UPDATE watched SET looked = ?, failed = failed + 1 WHERE id = ?", (now, number))
            if failed + 1 == GIVE_UP_AFTER:
                await self.ctx.bus.publish("announce", Alert(f"I can't read the price of {name} any more, so I stopped watching it."))
            return
        price = found[0]
        good = price <= below if below else price < before
        self.ctx.store.execute("UPDATE watched SET looked = ?, failed = 0, price = ?, told = ? WHERE id = ?", (
            now, price if below or price < before else before, price if good else told, number))
        if good and (told is None or price < told):
            await self.ctx.bus.publish("announce", Alert(
                f"{name} is cheaper now: {money(price, currency)}" + ("." if below else f", it was {money(before, currency)}.")))

    def tools(self) -> list[Tool]:
        return [
            Tool(name="watch", handler=self.watch_tool,
                 description="Watch the price on a shop's page and tell the user when it drops. url: the product page the user "
                             "gave or a tool returned. below: only tell them under this price (0: any drop). name: short, to say.",
                 input_schema={"type": "object", "required": ["url", "name"], "properties": {
                     "url": {"type": "string"}, "name": {"type": "string"}, "below": {"type": "number", "default": 0}}}),
            Tool(name="list", handler=self.list_tool, description="The prices being watched, with the last price seen.",
                 input_schema={"type": "object", "properties": {}}),
            Tool(name="stop", handler=self.stop_tool, description="Stop watching a price, by its [id].",
                 input_schema={"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}),
        ]

    async def watch_tool(self, args: dict) -> ToolResult:
        url, name = str(args["url"]).strip(), " ".join(str(args["name"]).split())[:80]
        if self.ctx.store.execute("SELECT COUNT(*) FROM watched").fetchone()[0] >= MOST_WATCHED:
            return ToolResult(f"{MOST_WATCHED} prices are watched already. Stop one first.", is_error=True)
        found = await self.read(url)
        if not found:
            return ToolResult("That page doesn't state a price Jarvis can read, so it can't be watched.", is_error=True)
        price, currency, title = found
        below = float(args.get("below") or 0)
        self.ctx.store.execute(
            "INSERT INTO watched (url, name, below, price, currency, told, looked) VALUES (?, ?, ?, ?, ?, NULL, ?) "
            "ON CONFLICT(url) DO UPDATE SET name=excluded.name, below=excluded.below, price=excluded.price, told=NULL, "
            "looked=excluded.looked, failed=0", (url, name or title, below, price, currency, time.time()))
        return ToolResult(f"Watching {name or title}: it costs {money(price, currency)} now on {urlparse(url).hostname}.", untrusted=True)

    async def list_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT id, name, price, currency, below, failed FROM watched ORDER BY id").fetchall()
        return ToolResult("\n".join(
            f"[{number}] {name}: {money(price, currency)}" + (f", tell below {money(below, currency)}" if below else "")
            + (" (stopped: the price can't be read any more)" if failed >= GIVE_UP_AFTER else "")
            for number, name, price, currency, below, failed in rows) or "No prices are watched.", untrusted=bool(rows), empty=not rows)

    async def stop_tool(self, args: dict) -> ToolResult:
        gone = self.ctx.store.execute("DELETE FROM watched WHERE id = ?", (args["id"],)).rowcount
        return ToolResult("Stopped watching it.") if gone else ToolResult("Nothing watched has that id.", is_error=True)
