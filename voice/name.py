"""The name that wakes Jarvis: is a sentence said to Jarvis, and what is left without the name.

"Jarvis, what time is it?" and "Hey Jarvis, stop." are; "I told Jarvis about it" is not,
because the name must come first. Near misses of speech recognition ("Yarvis") count too.
Why not a shorter or softer name: in a test with six voices "Jarvis" was recognized 24 of 24
times (20 in noise), "Astra" 19 of 24 (8 in noise, mostly heard as "ask her").
"""
import re
from difflib import SequenceMatcher

NAME = "jarvis"
SIMILAR = 0.8
GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "so", "hei", "salut", "băi", "bai", "măi", "mai"}
NAME_AT_THE_END = re.compile(rf",\s*{NAME}\s*([.!?]*)$", re.IGNORECASE)


def is_name(word: str) -> bool:
    heard = re.sub(r"\W", "", word.lower())
    return SequenceMatcher(None, heard, NAME).ratio() >= SIMILAR


def after_name(text: str) -> str | None:
    """What follows the name at the start of the sentence ("" for just the name), or None
    when the sentence doesn't start with the name."""
    words = text.split()
    start = 1 if words and re.sub(r"\W", "", words[0].lower()) in GREETINGS else 0
    if len(words) <= start or not is_name(words[start]):
        return None
    return " ".join(words[start + 1:])


def without_name(text: str) -> str:
    """The request itself. Just "Jarvis" stays as it is, so it still gets an answer."""
    rest = after_name(text) or NAME_AT_THE_END.sub(r"\1", text)
    return text if rest == text else rest[:1].upper() + rest[1:]
