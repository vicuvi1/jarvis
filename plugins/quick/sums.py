"""Sums: numbers as people say them, a safe calculator, and how a result is spoken.

calculate() never uses eval: it reads the expression with Python's own parser and only walks
through numbers, + - * / // % ** and a short list of functions."""
import ast
import math
import operator
import re

UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
         "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
         "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
SCALES = {"thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
# Longest first, so "sixteen" isn't read as "six".
WORD = "(?:" + "|".join(sorted([*UNITS, *TENS, "hundred", *SCALES], key=len, reverse=True)) + ")"
DIGITS = r"\d[\d,]*(?:\.\d+)?"
# "1,500", "2.5 million", "a hundred", "two hundred and fifty", "three point five".
NUMBER = (rf"(?:(?:minus |negative |-)?(?:{DIGITS}(?: (?:{'|'.join(SCALES)}))?"
          rf"|(?:a (?=hundred|{'|'.join(SCALES)}))?{WORD}(?:(?: and |[ -]){WORD})*"
          rf"(?: point(?: {WORD})+)?))")

MAX_LENGTH = 300
MAX_BITS = 10_000
SPOKEN_LIMIT = 1e15
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
             ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}


def rounded_to(value, digits=0):
    """round() with a sane number of digits: round(5, -10**9) would keep the PC busy for hours."""
    if not -20 <= digits <= 20:
        raise BadSum("I can round to 20 digits at most.")
    return round(value, digits) if digits else round(value)


FUNCTIONS = {"sqrt": math.sqrt, "abs": abs, "round": rounded_to, "floor": math.floor, "ceil": math.ceil,
             "min": min, "max": max, "log10": math.log10, "ln": math.log, "exp": math.exp,
             "sin": math.sin, "cos": math.cos, "tan": math.tan, "radians": math.radians,
             "degrees": math.degrees}
CONSTANTS = {"pi": math.pi, "e": math.e}


class BadSum(ValueError):
    """The expression can't be worked out; the message says why."""


def digits_number(text: str) -> int | float | None:
    """ "1,500" -> 1500, "3.5" -> 3.5, and "3,5" -> 3.5 (a decimal comma)."""
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", text):
        text = text.replace(",", "")
    elif re.fullmatch(r"\d+,\d{1,2}", text):
        text = text.replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        return None
    return float(text) if "." in text else int(text)


def whole_number(words: list[str]) -> int | None:
    """ "two hundred and fifty" -> 250. None for words that aren't one number ("five six")."""
    total = group = 0
    last = None  # what may come next depends on the word before: "twenty" can take "five"
    for word in words:
        if word == "and":
            if last not in ("hundred", "scale"):
                return None
            continue
        if word in UNITS:
            if last == "unit" or (last == "ten" and not 1 <= UNITS[word] <= 9):
                return None
            group, last = group + UNITS[word], "unit"
        elif word in TENS:
            if last in ("unit", "ten"):
                return None
            group, last = group + TENS[word], "ten"
        elif word == "hundred":
            if group > 99 or last == "hundred":
                return None
            group, last = (group or 1) * 100, "hundred"
        elif word in SCALES:
            if last == "scale":
                return None
            total, group, last = total + (group or 1) * SCALES[word], 0, "scale"
        else:
            return None
    return None if last is None else total + group


def read_number(text: str) -> int | float | None:
    """A number in digits or words, or None."""
    text = text.strip().lower()
    sign = 1
    for minus in ("minus ", "negative ", "-"):
        if text.startswith(minus):
            sign, text = -1, text[len(minus):]
            break
    first, _, scale = text.partition(" ")
    if first[:1].isdigit():
        number = digits_number(first)
        if number is None or (scale and scale not in SCALES):
            return None
        return sign * number * SCALES.get(scale, 1)
    whole, point, decimals = text.replace("-", " ").removeprefix("a ").partition(" point ")
    number = whole_number(whole.split())
    if number is None:
        return None
    if point:
        digits = [UNITS.get(word, 10) for word in decimals.split()]
        if any(digit > 9 for digit in digits):
            return None
        number = float(f"{number}.{''.join(map(str, digits))}")
    return sign * number


def power(base, exponent):
    whole = isinstance(base, int) and isinstance(exponent, int)
    if whole and base.bit_length() * exponent > MAX_BITS:
        raise BadSum("That number is too big.")
    return base ** exponent


def work_out(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in CONSTANTS:
        return CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        value = work_out(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left, right = work_out(node.left), work_out(node.right)
        if isinstance(node.op, ast.Pow):
            return power(left, right)
        if type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](left, right)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in FUNCTIONS and not node.keywords):
        return FUNCTIONS[node.func.id](*[work_out(arg) for arg in node.args])
    raise BadSum("I can only work out numbers, + - * / ** and simple functions.")


def calculate(expression: str) -> int | float:
    """The value of "2 * (3 + 4)". Raises BadSum for anything that isn't a sum."""
    if len(expression) > MAX_LENGTH:
        raise BadSum("That sum is too long.")
    try:
        value = work_out(ast.parse(expression.replace("^", "**").strip(), mode="eval").body)
    except ZeroDivisionError as error:
        raise BadSum("You can't divide by zero.") from error
    except BadSum:
        raise
    except (SyntaxError, ValueError, TypeError, OverflowError, RecursionError, MemoryError) as error:
        raise BadSum("I couldn't work that out.") from error
    if isinstance(value, complex) or not (isinstance(value, int) or math.isfinite(value)):
        raise BadSum("That has no ordinary answer.")
    if isinstance(value, int) and value.bit_length() > MAX_BITS:
        raise BadSum("That number is too big.")
    return value


def spoken(value: float) -> tuple[str, bool]:
    """(the number to say, whether it was rounded): 84.0 -> "84", 1/3 -> ("0.3333", True)."""
    if isinstance(value, float):
        value = float(f"{value:.12g}")  # 0.1 + 0.2 is 0.3
        if value.is_integer():
            value = int(value)
    if isinstance(value, int):
        return (f"{value:,}" if abs(value) >= 10_000 else str(value)), False
    decimals = 2 if abs(value) >= 1 else 3 - math.floor(math.log10(abs(value)))
    rounded = round(value, decimals)
    text = f"{rounded:,.{decimals}f}" if abs(value) >= 10_000 else f"{rounded:.{decimals}f}"
    return text.rstrip("0").rstrip("."), rounded != value


def is_about(value: float) -> str:
    """ "is 36", or "is about 3.33" when it was rounded."""
    number, rounded = spoken(value)
    return f"is {'about ' if rounded else ''}{number}"
