"""Quick answers: sums, percentages, units, currencies and chance, answered without Claude.

The patterns only take sentences made of numbers, operations and units we know; anything else
goes to Claude, which gets the same calculator and converter as tools (so it never guesses a
sum). Exchange rates come once a day as one table: the amounts never leave the PC.
"""
import json
import random
import re
import time

import aiohttp

from core.failures import explain
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.quick.sums import (
    NUMBER,
    SPOKEN_LIMIT,
    BadSum,
    calculate,
    is_about,
    read_number,
    spoken,
)
from plugins.quick.units import CURRENCIES, NAMES, Unit, convert, meanings, pair

RATES_URL = "https://open.er-api.com/v6/latest/USD"
RATES_SERVICE = "the exchange rate service"
TIMEOUT = aiohttp.ClientTimeout(total=8)
FRESH_SECS = 12 * 3600
USABLE_SECS = 7 * 24 * 3600

ASK = r"(?:(?:what(?:'s| is| are)|how much(?:'s| is| are)|calculate|compute|work out) )?"
PERCENT = r"(?:%| ?percent)"
OPERATIONS = {"plus": "+", "+": "+", "minus": "-", "-": "-", "times": "*", "multiplied by": "*",
              "x": "*", "×": "*", "*": "*", "divided by": "/", "/": "/", "÷": "/",
              "to the power of": "**", "^": "**"}
OPERATION = "(?:" + "|".join(re.escape(name) for name in sorted(OPERATIONS, key=len, reverse=True)) + ")"
FIRST_NUMBER = re.compile(rf" ?({NUMBER})", re.IGNORECASE)
NEXT_OPERATION = re.compile(rf" ?({OPERATION})", re.IGNORECASE)
# "What's 9/11?" or "24/7" is hardly ever a sum.
MAYBE_A_DATE = re.compile(r"\d+(?:[/-]\d+)+")
UNIT = "(?:" + "|".join(re.escape(name) for name in sorted(NAMES, key=len, reverse=True)) + ")"
MONEY_UNIT = "(?:" + "|".join(re.escape(name) for name in sorted(
    (name for name, units in NAMES.items() if any(unit.kind == "money" for unit in units)),
    key=len, reverse=True)) + ")"
AMOUNT = rf"(?:{NUMBER}|half an?|an?)"
SYMBOL = r"[$€£]"
PEOPLE = r"(?: (?:people|ways|friends|of us|persons))?"


class QuickPlugin(BasePlugin):
    """Sums and conversions in milliseconds."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS rates (ts REAL, rates TEXT)")

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[
                    rf"{ASK}(?P<part>{NUMBER}){PERCENT} of {SYMBOL}?(?P<whole>{NUMBER})",
                    rf"{ASK}(?P<whole>{NUMBER}) (?P<change>plus|minus) (?P<part>{NUMBER}){PERCENT}",
                    rf"{ASK}{SYMBOL}?(?P<whole>{NUMBER}) with (?P<part>{NUMBER}){PERCENT} (?P<change>off)",
                    rf"{ASK}(?P<part>{NUMBER}){PERCENT} (?P<change>off)(?: of)? {SYMBOL}?(?P<whole>{NUMBER})",
                    rf"{ASK}(?:a |the )?(?P<part>{NUMBER}){PERCENT} (?P<change>tip) (?:on|for) "
                    rf"{SYMBOL}?(?P<whole>{NUMBER})",
                ],
                handler=self.percent_intent,
                examples=["What's 15 percent of 240?", "80 with 25% off", "10 percent tip on 85"],
            ),
            Intent(
                patterns=[rf"{ASK}(?:the )?(?P<root>square|cube) root of (?P<number>{NUMBER})",
                          rf"{ASK}(?P<number>{NUMBER}) (?P<power>squared|cubed)"],
                handler=self.root_intent,
                examples=["What's the square root of 144?", "12 squared"],
            ),
            Intent(
                patterns=[rf"(?:how much is |what's )?{SYMBOL}?(?P<whole>{NUMBER}) split "
                          rf"(?:between|by|among|in) (?P<parts>{NUMBER}){PEOPLE}",
                          rf"split {SYMBOL}?(?P<whole>{NUMBER}) (?:between|by|among|in) "
                          rf"(?P<parts>{NUMBER}){PEOPLE}"],
                handler=self.split_intent,
                examples=["Split 86 between 4 people"],
            ),
            Intent(
                patterns=[rf"{ASK}(?P<sum>{NUMBER}(?: ?{OPERATION} ?{NUMBER})+)(?: equals)?"],
                handler=self.sum_intent,
                examples=["What's 12 times 7?", "Calculate 340 divided by 8 plus 5"],
            ),
            Intent(
                patterns=[
                    rf"(?:convert |{ASK})(?P<amount>{AMOUNT}) ?(?P<source>{UNIT}) (?:in|to|into|as) "
                    rf"(?P<target>{UNIT})",
                    rf"(?:convert |{ASK})(?P<source>{SYMBOL})(?P<amount>{NUMBER}) (?:in|to|into|as) "
                    rf"(?P<target>{UNIT})",
                    rf"how (?:many|much) (?P<target>{UNIT}) (?:are |is )?(?:there )?(?:in |are |is )?"
                    rf"(?P<amount>{AMOUNT}) (?P<source>{UNIT})",
                    rf"how much (?:is|are) (?P<amount>{AMOUNT}) (?P<source>{MONEY_UNIT})",
                    rf"how much (?:is|are) (?P<source>{SYMBOL})(?P<amount>{NUMBER})",
                ],
                handler=self.convert_intent,
                examples=["Convert 5 miles to kilometers", "How many ounces are in 500 grams?",
                          "100 dollars in lei", "How much is 50 euros?"],
            ),
            Intent(
                patterns=[r"(?:flip|toss) a coin", r"heads or tails"],
                handler=self.coin_intent,
                examples=["Flip a coin"],
            ),
            Intent(
                patterns=[r"roll (?:a|the|one) (?:dice|die)", r"roll (?P<two>two|2) dice"],
                handler=self.dice_intent,
                examples=["Roll a die", "Roll two dice"],
            ),
            Intent(
                patterns=[rf"(?:pick|choose|give me|say) a (?:random )?number (?:between|from) "
                          rf"(?P<low>{NUMBER}) (?:and|to) (?P<high>{NUMBER})"],
                handler=self.number_intent,
                examples=["Pick a number between 1 and 10"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="calculate",
                 description="Work out a sum exactly. Use it for any arithmetic that isn't trivial "
                             "instead of doing it yourself. Knows + - * / // % ** ( ), pi, e, sqrt, "
                             "abs, round, floor, ceil, min, max, ln, log10, exp, sin, cos, tan "
                             "(radians), radians, degrees.",
                 input_schema={"type": "object", "required": ["expression"], "properties": {
                     "expression": {"type": "string", "description": "like 1250 * 1.19 ** 3"}}},
                 handler=self.calculate_tool),
            Tool(name="convert",
                 description="Convert an amount between units (length, weight, volume, area, speed, "
                             "temperature, time, data) or currencies at today's rate.",
                 input_schema={"type": "object", "required": ["amount", "from", "to"], "properties": {
                     "amount": {"type": "number"},
                     "from": {"type": "string", "description": "like miles, kg, celsius, EUR"},
                     "to": {"type": "string"}}},
                 handler=self.convert_tool),
        ]

    async def percent_intent(self, match: IntentMatch) -> str | None:
        part, whole = read_number(match.groups["part"]), read_number(match.groups["whole"])
        if part is None or whole is None or abs(whole) > SPOKEN_LIMIT:
            return None
        share, change = whole * part / 100, match.groups.get("change", "").lower()
        said, total = spoken(part)[0], spoken(whole)[0]
        if change == "tip":
            return (f"A {said} percent tip on {total} {is_about(share)}. "
                    f"That makes {spoken(whole + share)[0]}.")
        if change == "off":
            return f"{total} with {said} percent off {is_about(whole - share)}."
        if change:
            result = whole + share if change == "plus" else whole - share
            return f"{total} {change} {said} percent {is_about(result)}."
        return f"{said} percent of {total} {is_about(share)}."

    async def root_intent(self, match: IntentMatch) -> str | None:
        number = read_number(match.groups["number"])
        if number is None or abs(number) > SPOKEN_LIMIT:
            return None
        said = spoken(number)[0]
        if power := match.groups.get("power"):
            result = number ** (2 if power.lower() == "squared" else 3)
            return f"{said} {power.lower()} {is_about(result)}." if abs(result) < SPOKEN_LIMIT else None
        if number < 0:
            return None
        root = match.groups["root"].lower()
        return f"The {root} root of {said} {is_about(number ** (1 / 2 if root == 'square' else 1 / 3))}."

    async def split_intent(self, match: IntentMatch) -> str | None:
        whole, parts = read_number(match.groups["whole"]), read_number(match.groups["parts"])
        if whole is None or not isinstance(parts, int) or parts < 1 or abs(whole) > SPOKEN_LIMIT:
            return None
        number, rounded = spoken(whole / parts)
        return f"{'About ' if rounded else ''}{number} each."

    async def sum_intent(self, match: IntentMatch) -> str | None:
        said = match.groups["sum"]
        if MAYBE_A_DATE.fullmatch(said):
            return None
        expression, at, reading = "", 0, FIRST_NUMBER
        while found := reading.match(said, at):
            at = found.end()
            if reading is NEXT_OPERATION:
                expression += OPERATIONS[found[1].lower()]
                reading = FIRST_NUMBER
                continue
            value = read_number(found[1])
            if value is None:
                return None
            expression += f"({value})"
            reading = NEXT_OPERATION
        if at < len(said) or reading is FIRST_NUMBER:
            return None
        try:
            result = calculate(expression)
        except BadSum as error:
            return str(error)
        if abs(result) >= SPOKEN_LIMIT:
            return None
        return f"{said[0].upper()}{said[1:]} {is_about(result)}."

    async def convert_intent(self, match: IntentMatch) -> str | None:
        groups = match.groups
        own = self.ctx.settings.get("currency")
        said = groups["amount"].lower()
        amount = 0.5 if said.startswith("half a") else 1 if said in ("a", "an") else read_number(said)
        units = (pair(groups["source"], groups["target"], own) if "target" in groups
                 else self.to_own_currency(groups["source"], own))
        if amount is None or not units:
            return None
        result = await self.converted(amount, *units)
        return result.content

    def to_own_currency(self, source: str, own: str) -> tuple[Unit, Unit] | None:
        money = [unit for unit in meanings(source, own) if unit.kind == "money"]
        return (money[0], CURRENCIES[own]) if money and money[0].code != own else None

    async def converted(self, amount: float, source: Unit, target: Unit) -> ToolResult:
        """The sentence with the answer, or why there are no exchange rates."""
        note, rates = "", None
        if source.kind == "money":
            rates, age, reason = await self.rates()
            if not rates:
                return ToolResult(explain(reason, service=RATES_SERVICE), is_error=True, reason=reason)
            missing = [unit for unit in (source, target) if unit.code not in rates]
            if missing:
                return ToolResult(f"I have no exchange rate for {missing[0].many} today.", is_error=True)
            if age > 2 * 24 * 3600:
                note = f" That rate is {round(age / 86400)} days old."
        value = convert(amount, source, target, rates)
        number, rounded = spoken(round(value, 2) if source.kind == "money" and abs(value) >= 1 else value)
        about = "about " if rounded or source.kind == "money" else ""
        first = f"{spoken(amount)[0]} {source.one if amount == 1 else source.many}"
        return ToolResult(f"{first} is {about}{number} {target.one if number == '1' else target.many}.{note}")

    async def fetch_rates(self) -> dict:
        async with (aiohttp.ClientSession(timeout=TIMEOUT) as session,
                    session.get(RATES_URL) as response):
            response.raise_for_status()
            return await response.json()

    async def rates(self) -> tuple[dict | None, float, str]:
        """(rates per dollar, their age in seconds, failure code). The saved table is used for
        12 hours, and up to a week when the service can't be reached."""
        row = self.ctx.store.execute("SELECT ts, rates FROM rates").fetchone()
        age = time.time() - row[0] if row else 0
        if row and 0 <= age < FRESH_SECS:
            return json.loads(row[1]), age, ""
        try:
            answer = await self.fetch_rates()
            rates = {code: float(rate) for code, rate in answer["rates"].items() if float(rate) > 0}
            if answer.get("result") != "success" or "USD" not in rates:
                raise ValueError("no rates")
        except TimeoutError:
            reason = "timeout"
        except aiohttp.ContentTypeError:
            reason = "bad_answer"
        except aiohttp.ClientResponseError as error:
            reason = "rate_limited" if error.status == 429 else "service_down"
        except (aiohttp.ClientError, OSError):
            reason = "offline"
        except (ValueError, KeyError, TypeError, AttributeError):
            reason = "bad_answer"
        else:
            self.ctx.store.execute("DELETE FROM rates")
            self.ctx.store.execute("INSERT INTO rates VALUES (?, ?)", (time.time(), json.dumps(rates)))
            return rates, 0, ""
        if row and 0 <= age < USABLE_SECS:
            return json.loads(row[1]), age, ""
        return None, 0, reason

    async def coin_intent(self, match: IntentMatch) -> str:
        return random.choice(["Heads.", "Tails."])

    async def dice_intent(self, match: IntentMatch) -> str:
        first, second = random.randint(1, 6), random.randint(1, 6)
        return f"{first} and {second}, {first + second} together." if "two" in match.groups else f"{first}."

    async def number_intent(self, match: IntentMatch) -> str | None:
        low, high = read_number(match.groups["low"]), read_number(match.groups["high"])
        if not (isinstance(low, int) and isinstance(high, int) and low < high):
            return None
        return f"{random.randint(low, high)}."

    async def calculate_tool(self, args: dict) -> ToolResult:
        try:
            value = calculate(args["expression"])
        except BadSum as error:
            return ToolResult(str(error), is_error=True)
        return ToolResult(f"{value:.12g}" if isinstance(value, float) else str(value))

    async def convert_tool(self, args: dict) -> ToolResult:
        units = pair(args["from"], args["to"], self.ctx.settings.get("currency"))
        if not units:
            return ToolResult(f"I can't convert {args['from']} to {args['to']}.", is_error=True)
        return await self.converted(args["amount"], *units)
