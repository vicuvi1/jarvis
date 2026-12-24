"""Units and currencies by the names people say, and converting between two of the same kind."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    """size: how many of the kind's base unit it is (metres, grams...). Money has no size: its
    code is looked up in the day's rates."""

    kind: str
    one: str
    many: str
    size: float = 0
    code: str = ""


# kind, size, one, many, other names
TABLE = [
    ("length", 0.001, "millimeter", "millimeters", "mm millimetre millimetres"),
    ("length", 0.01, "centimeter", "centimeters", "cm centimetre centimetres"),
    ("length", 1, "meter", "meters", "m metre metres"),
    ("length", 1000, "kilometer", "kilometers", "km kms kilometre kilometres"),
    ("length", 0.0254, "inch", "inches", ""),
    ("length", 0.3048, "foot", "feet", "ft"),
    ("length", 0.9144, "yard", "yards", "yd"),
    ("length", 1609.344, "mile", "miles", "mi"),
    ("weight", 0.001, "milligram", "milligrams", "mg"),
    ("weight", 1, "gram", "grams", "g gr"),
    ("weight", 1000, "kilogram", "kilograms", "kg kgs kilo kilos"),
    ("weight", 1_000_000, "ton", "tons", "tonne tonnes"),
    ("weight", 28.349523125, "ounce", "ounces", "oz"),
    ("weight", 453.59237, "pound", "pounds", "lb lbs"),
    ("weight", 6350.29318, "stone", "stone", ""),
    ("volume", 0.001, "milliliter", "milliliters", "ml millilitre millilitres"),
    ("volume", 1, "liter", "liters", "l litre litres"),
    ("volume", 0.00492892159375, "teaspoon", "teaspoons", "tsp"),
    ("volume", 0.01478676478125, "tablespoon", "tablespoons", "tbsp"),
    ("volume", 0.0295735295625, "fluid ounce", "fluid ounces", "ounce ounces oz"),
    ("volume", 0.2365882365, "cup", "cups", ""),
    ("volume", 0.473176473, "pint", "pints", ""),
    ("volume", 3.785411784, "gallon", "gallons", ""),
    ("area", 1, "square meter", "square meters", "m2 sqm"),
    ("area", 0.09290304, "square foot", "square feet", "sqft"),
    ("area", 10_000, "hectare", "hectares", ""),
    ("area", 4046.8564224, "acre", "acres", ""),
    ("speed", 1 / 3.6, "kilometer per hour", "kilometers per hour", "km/h kmh kph"),
    ("speed", 0.44704, "mile per hour", "miles per hour", "mph"),
    ("speed", 1, "meter per second", "meters per second", "m/s"),
    ("time", 1, "second", "seconds", ""),
    ("time", 60, "minute", "minutes", ""),
    ("time", 3600, "hour", "hours", ""),
    ("time", 86400, "day", "days", ""),
    ("time", 604800, "week", "weeks", ""),
    ("data", 1, "megabyte", "megabytes", "mb"),
    ("data", 1000, "gigabyte", "gigabytes", "gb gigs"),
    ("data", 1_000_000, "terabyte", "terabytes", "tb"),
]
DEGREES = [("celsius", ["celsius", "degrees celsius", "degree celsius", "c", "°c", "centigrade"]),
           ("fahrenheit", ["fahrenheit", "degrees fahrenheit", "degree fahrenheit", "f", "°f"])]
MONEY = [
    ("USD", "dollar", "dollars", ["$", "usd", "us dollars", "american dollars", "bucks"]),
    ("EUR", "euro", "euros", ["€", "eur"]),
    ("GBP", "pound", "pounds", ["£", "gbp", "british pounds", "pounds sterling"]),
    ("RON", "Romanian leu", "lei", ["ron", "romanian lei", "leu", "lei"]),
    ("MDL", "Moldovan leu", "Moldovan lei", ["mdl", "moldovan lei", "moldovan leu"]),
    ("CHF", "Swiss franc", "Swiss francs", ["chf", "francs"]),
    ("CAD", "Canadian dollar", "Canadian dollars", ["cad"]),
    ("AUD", "Australian dollar", "Australian dollars", ["aud"]),
    ("JPY", "yen", "yen", ["jpy", "japanese yen"]),
    ("HUF", "forint", "forints", ["huf", "hungarian forints"]),
    ("PLN", "zloty", "zlotys", ["pln", "polish zlotys", "polish zloty"]),
    ("CZK", "Czech crown", "Czech crowns", ["czk", "koruna"]),
    ("SEK", "Swedish crown", "Swedish crowns", ["sek"]),
    ("NOK", "Norwegian crown", "Norwegian crowns", ["nok"]),
    ("DKK", "Danish crown", "Danish crowns", ["dkk"]),
    ("TRY", "Turkish lira", "Turkish lira", ["try", "lira", "liras"]),
    ("UAH", "hryvnia", "hryvnias", ["uah", "ukrainian hryvnia"]),
    ("INR", "rupee", "rupees", ["inr", "indian rupees"]),
    ("CNY", "yuan", "yuan", ["cny", "chinese yuan"]),
]


def by_name() -> dict[str, list[Unit]]:
    """Every name -> the units it can mean ("pounds": weight or money, "ounces": weight or volume)."""
    names: dict[str, list[Unit]] = {}
    for kind, size, one, many, others in TABLE:
        unit = Unit(kind, one, many, size)
        for name in dict.fromkeys([one, many, *others.split()]):
            names.setdefault(name, []).append(unit)
    for degree, called in DEGREES:
        unit = Unit("temperature", f"degree {degree.title()}", f"degrees {degree.title()}", code=degree)
        for name in called:
            names.setdefault(name, []).append(unit)
    for code, one, many, others in MONEY:
        unit = Unit("money", one, many, code=code)
        for name in dict.fromkeys([one.lower(), many.lower(), *others]):
            names.setdefault(name, []).append(unit)
    return names


NAMES = by_name()
CURRENCIES = {unit.code: unit for units in NAMES.values() for unit in units if unit.kind == "money"}


def meanings(name: str, own_currency: str) -> list[Unit]:
    """What a name can mean. "Lei" are Moldovan when that is the user's currency."""
    name = " ".join(name.lower().split())
    if name in ("lei", "leu") and own_currency == "MDL":
        return [CURRENCIES["MDL"]]
    return NAMES.get(name, [])


def pair(source: str, target: str, own_currency: str) -> tuple[Unit, Unit] | None:
    """The two units when both can be of one kind: "pounds" to "kilos" is weight, to "euros" money."""
    for first in meanings(source, own_currency):
        for second in meanings(target, own_currency):
            if first.kind == second.kind and first != second:
                return first, second
    return None


def convert(amount: float, source: Unit, target: Unit, rates: dict[str, float] | None = None) -> float:
    """rates: how much of each currency one dollar buys; only for money."""
    if source.kind == "money":
        return amount / rates[source.code] * rates[target.code]
    if source.kind == "temperature":
        return (amount - 32) * 5 / 9 if source.code == "fahrenheit" else amount * 9 / 5 + 32
    return amount * source.size / target.size
