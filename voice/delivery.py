"""Delivery controls for the local voices. The transcript and tools keep the original words."""
import re

RATES = {"friendly": 1.0, "professional": .98, "cinematic": .93, "minimal": 1.08,
         "cheeky": 1.03, "calm": .94, "formal": .98}
WORD = re.compile(r"[^\W\d_][^\W\d_ '-]{0,25}(?:[ '-][^\W\d_]{1,25}){0,3}")


def dictionary(value):
    """Only literal name pairs. Reject markup, regexes, digits and excessive length."""
    names = {}
    for item in value[:1000].split(",")[:24]:
        name, _, sound = item.partition("=")
        name, sound = name.strip(), sound.strip()
        if WORD.fullmatch(name) and WORD.fullmatch(sound):
            names[name.casefold()] = sound
    return names


def speak_names(value):
    names = dictionary(value)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                         + r")(?!\w)", re.IGNORECASE) if names else None

    async def transform(text, text_type):
        if not pattern or "://" in text or "@" in text:
            return text
        return pattern.sub(lambda m: names.get(m[0].casefold(), m[0]), text)
    return transform


def rate_for(text, style):
    rate = RATES.get(style, 1.0)
    if re.search(r"\d|say yes or no|is that right", text, re.IGNORECASE):
        return min(rate, .94)
    if text.rstrip().endswith("?"):
        return round(rate * .98, 3)
    if len(text.split()) > 22:
        return min(rate, .97)
    return rate


def delivery(text, style):
    """Give the synthesizer phrase boundaries without inserting artificial audio."""
    if style in ("cinematic", "professional", "calm"):
        return re.sub(r"\s+[\u2014\u2013]\s+", ", ", text)
    return text
