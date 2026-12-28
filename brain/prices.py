"""A price as somebody says it on the phone, compared with the user's limit for a call.

    judge_price("€100 + €25 fee", {"max_price": 110})  ->  ("outside", "125 is over your limit of 110")

Three answers, never two: "fits" (surely within the limit), "outside" (surely over it) and
"unverified" (I can't tell: no price, "about 100", a fee without an amount, another currency,
"65 each" for an unknown number of people). Whatever isn't understood is "unverified": the
cheaper reading is never picked. Money is Decimal, never float.

A limit is {"max_price": number or None, "currency": "EUR" or "", "price_for": "total" or
"person", "people": how many or None} (brain/calls.py make_plan checks it).
"""
import re
from decimal import Decimal

CURRENCIES = {
    "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR", "$": "USD", "usd": "USD", "dollar": "USD",
    "dollars": "USD", "£": "GBP", "gbp": "GBP", "pound": "GBP", "pounds": "GBP", "ron": "RON", "lei": "RON",
    "leu": "RON", "chf": "CHF", "franc": "CHF", "francs": "CHF", "pln": "PLN", "zł": "PLN", "zloty": "PLN",
    "huf": "HUF", "forint": "HUF", "czk": "CZK", "bgn": "BGN", "leva": "BGN", "mdl": "MDL", "uah": "UAH",
    "try": "TRY", "lira": "TRY", "sek": "SEK", "nok": "NOK", "dkk": "DKK", "jpy": "JPY", "¥": "JPY", "yen": "JPY",
}
NUMBER = r"\d+(?:[.,]\d+)*"
SYMBOLS = re.compile(r"[€$£¥]")
RANGES = [
    re.compile(rf"\b(?:between|from|între|intre|de la)\s+({NUMBER})\s+(?:and|to|și|si|la|până la|pana la)\s+({NUMBER})"),
    re.compile(rf"({NUMBER})\s*(?:-|–|—|\bto\b|\bpână la\b|\bpana la\b)\s*({NUMBER})"),
]
UNSURE = re.compile(
    r"\b(about|around|approx\w*|roughly|circa|maybe|probably|perhaps|estimate\w*|from|starting|starts|at least|"
    r"or more|or so|or|tbc|tbd|unknown|not sure|depends|depending|varies|negotiable|aprox\w*|cam|în jur de|"
    r"in jur de|de la|sau|deposit|discount|off|(?:per|a|an|pe) (?:night|hour|day|week|month|noapte|oră|ora|zi))\b|"
    r"[~≈?]")
INCLUDED = re.compile(r"\b(incl\w*|inclusiv)\b[^+;]*")
OPTIONAL = re.compile(r"\b(optional\w*|if you (?:want|like|wish)|on request|opțional\w*|la cerere)\b")
FEE = re.compile(r"\b(fees?|tax(?:es)?|vat|tva|charges?|surcharge|service|cleaning|booking|taxă|taxa|comision)\b")
EACH = re.compile(r"\b(each|per person|per head|a head|pp|per guest|per adult|per ticket|apiece|a person|"
                  r"de persoană|de persoana|pe persoană|pe persoana|fiecare)\b")
IN_TOTAL = re.compile(r"\b(total|altogether|in all|all in|for everything|for all|în total|in total)\b")
COUNT = re.compile(r"(\d+)\s*(x|×|people|persons?|guests?|adults?|tickets?|persoane|bilete)(?![a-z])")
FREE = re.compile(r"\b(free|no charge|complimentary|gratis|gratuit)\b")
SPLIT = re.compile(r"(\+|\bplus\b|\band\b|\bși\b|\bsi\b|;|,\s)")


def amount(text) -> Decimal | None:
    """One written number as money: "1.234,56" and "1,234.56" are 1234.56, "40,50" is 40.50,
    "1.200" is 1200. None when it can't be read for sure."""
    text = re.sub(r"[\s\u00a0']", "", str(text))
    if not re.fullmatch(NUMBER, text):
        return None
    signs = re.findall(r"[.,]", text)
    if not signs:
        return Decimal(text)
    last = signs[-1]
    whole, _, cents = text.rpartition(last)
    if len(set(signs)) == 2:  # both signs: the last one is the decimal sign
        groups = re.split(r"[.,]", whole)
        if last in whole or not thousands(groups) or len(cents) > 2:
            return None
        return Decimal("".join(groups) + "." + cents)
    groups = text.split(last)
    if len(groups) > 2:  # 1.234.567
        return Decimal("".join(groups)) if thousands(groups) else None
    if len(cents) == 3:  # 1.200 is twelve hundred; 0.500 and 1234.567 are not money
        return Decimal(whole + cents) if whole != "0" and len(whole) <= 3 else None
    return Decimal(whole + "." + cents) if len(cents) <= 2 else None


def thousands(groups: list[str]) -> bool:
    return 1 <= len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:])


def currency_of(text: str) -> set[str]:
    """Every currency a text names, as codes."""
    text = str(text).lower()
    found = {CURRENCIES[sign] for sign in SYMBOLS.findall(text)}
    return found | {CURRENCIES[word] for word in re.findall(r"[a-zł]+", text) if word in CURRENCIES}


def read_price(text: str) -> dict:
    """What a spoken price comes to: {"low", "high"} (a fixed sum, in total), {"each_low",
    "each_high"} (per person, for a number of people nobody said), "people" (the one count that
    was said, or None), "currency" ("" when none was named) and "extras" (optional things left
    out). Or {"unclear": why} when it can't be worked out for sure."""
    text = " ".join(str(text or "").lower().split())
    if not text:
        return {"unclear": "no price was given"}
    currencies = currency_of(text)
    if len(currencies) > 1:
        return {"unclear": "more than one currency was named"}
    work = SYMBOLS.sub(" ", text)
    work = re.sub(r"[a-zł]+", lambda word: " " if word[0] in CURRENCIES else word[0], work)
    work = INCLUDED.sub(" ", work)
    ranges = []

    def keep(match):
        ranges.append((amount(match[1]), amount(match[2])))
        return f" range{len(ranges) - 1} "

    for pattern in RANGES:
        work = pattern.sub(keep, work)
    if any(low is None or high is None or low > high for low, high in ranges):
        return {"unclear": "the range can't be read"}
    if unsure := UNSURE.search(work):
        return {"unclear": f"the price isn't definite (“{unsure[0].strip()}”)"}

    total = {"low": Decimal(0), "high": Decimal(0), "each_low": Decimal(0), "each_high": Decimal(0)}
    percents, counts, extras, mains, priced = [], set(), False, 0, False
    pieces = SPLIT.split(work)
    for index in range(0, len(pieces), 2):
        part, joined_by = pieces[index].strip(), pieces[index - 1].strip() if index else ""
        if not part:
            continue
        if OPTIONAL.search(part):
            extras = True
            continue
        percent = re.findall(rf"({NUMBER})\s*%", part)
        part = re.sub(rf"{NUMBER}\s*%", " ", part)
        count = COUNT.search(part)
        part = COUNT.sub(lambda match: f" {match[2]} ", part)
        sums = [ranges[int(number)] for number in re.findall(r"range(\d+)", part)]
        sums += [(amount(number), amount(number)) for number in re.findall(NUMBER, re.sub(r"range\d+", " ", part))]
        is_fee, each = bool(FEE.search(part)), bool(EACH.search(part)) or bool(count and count[2] in "x×")
        if percent:
            if not is_fee or sums or len(percent) > 1 or amount(percent[0]) is None:
                return {"unclear": "a percentage I can't work out"}
            percents.append(amount(percent[0]))
            continue
        if not sums:
            if FREE.search(part):
                priced = True
            elif is_fee or each or count:
                return {"unclear": "a fee or a per-person price without its amount"}
            continue
        if len(sums) > 1 or sums[0][0] is None:
            return {"unclear": "more than one number, and I can't tell which is the price"}
        low, high = sums[0]
        if not is_fee:
            mains += 1
            if mains > 1 and joined_by not in ("+", "plus"):
                return {"unclear": "more than one price was named"}
        if count:
            counts.add(int(count[1]))
            if each:
                low, high = low * int(count[1]), high * int(count[1])
            elif not IN_TOTAL.search(part):
                return {"unclear": f"for {count[1]}: each or in total?"}
            each = False
        priced = True
        total["each_low" if each else "low"] += low
        total["each_high" if each else "high"] += high
    if not priced:
        return {"unclear": "no amount was named"}
    if len(counts) > 1:
        return {"unclear": "two different numbers of people"}
    for percent in percents:  # tax or service on top of the prices before it
        for key in ("low", "high", "each_low", "each_high"):
            total[key] += total[key] * percent / 100
    return total | {"people": counts.pop() if counts else None, "currency": currencies.pop() if currencies else "",
                    "extras": extras}


def money(value: Decimal) -> str:
    """ "125" and "40.50": as people say a price."""
    return f"{value:.2f}".removesuffix(".00")


def judge_price(text: str, limits: dict) -> tuple[str, str]:
    """("fits" | "outside" | "unverified", why) for one offered price under the plan's limits."""
    cap = limits.get("max_price")
    if cap is None:
        return "fits", ""
    cap = Decimal(str(cap))
    price = read_price(text)
    if "unclear" in price:
        return "unverified", price["unclear"]
    wanted = limits.get("currency") or ""
    if wanted and price["currency"] != wanted:
        named = price["currency"] or "no currency"
        return "unverified", f"your limit is in {wanted} and they named {named}"
    people = price["people"] or limits.get("people")
    per_person = limits.get("price_for") == "person"
    low, high = price["low"], price["high"]
    if price["each_high"]:
        if per_person and not high:
            low, high, per_person = price["each_low"], price["each_high"], False
        elif people:
            low, high = low + price["each_low"] * people, high + price["each_high"] * people
        else:
            return "unverified", "the price is per person and I don't know for how many"
    if per_person:
        if not people:
            return "unverified", "your limit is per person and they gave a total for I don't know how many"
        low, high = low / people, high / people
    what = "per person" if limits.get("price_for") == "person" else "in total"
    if high > cap:
        return "outside", f"{money(high)} {what} is over your limit of {money(cap)}"
    return "fits", ""
