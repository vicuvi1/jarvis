"""Spoken numbers: "5", "five", "twenty five", "a" -> int."""
UNITS = {
    "zero": 0, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}

# 0-99 said in words ("thirty", "fifty-five"), for a pattern: spoken_number() reads it.
WORDS = [word for word in UNITS if word not in ("a", "an")]
NUMBER_WORDS = (r"(?:(?:" + "|".join(TENS) + r")(?:[ -](?:"
                + "|".join(word for word in WORDS if 1 <= UNITS[word] <= 9) + r"))?|"
                + "|".join(WORDS) + ")")


def spoken_number(text: str) -> int | None:
    """The number in text, or None if it isn't one."""
    words = text.strip().lower().replace("-", " ").split()
    if len(words) == 1 and words[0].isdigit():
        return int(words[0])
    if not words:
        return None
    total = 0
    for word in words:
        if word in UNITS:
            total += UNITS[word]
        elif word in TENS:
            total += TENS[word]
        else:
            return None
    return total
