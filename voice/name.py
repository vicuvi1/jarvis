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
NEAR_MISSES = {"charvis", "gervis", "jarvus", "jarvez", "jervus", "djarvis", "harvis", "carvis"}
GREETINGS = {
    "hey", "hi", "hello", "ok", "okay", "yo", "so", "hei", "salut", "băi", "bai", "măi", "mai",
    "um", "uh", "hmm", "hm", "er", "ah", "oh", "well", "please", "listen", "wait",
    "there", "good", "morning", "afternoon", "evening", "bună", "buna", "dimineața", "dimineata", "ziua", "seara",
}
NAME_AT_THE_END = re.compile(rf",\s*{NAME}\s*([.!?]*)$", re.IGNORECASE)


def is_name(word: str) -> bool:
    heard = re.sub(r"\W", "", word.lower())
    return heard in NEAR_MISSES or SequenceMatcher(None, heard, NAME).ratio() >= SIMILAR


def after_name(text: str) -> str | None:
    """What follows the name at the start of the sentence ("" for just the name), or None
    when the sentence doesn't start with the name."""
    words = text.split()
    start = 0
    while start < min(2, len(words)) and re.sub(r"\W", "", words[start].lower()) in GREETINGS:
        start += 1
    if len(words) <= start:
        return None
    if is_name(words[start]):
        return " ".join(words[start + 1:])
    if len(words) > start + 1 and is_name(words[start] + words[start + 1]):
        return " ".join(words[start + 2:])
    return None


def says_name(text: str) -> bool:
    """ "Jarvis, stop." and "Stop, Jarvis." were said to Jarvis."""
    return after_name(text) is not None or bool(NAME_AT_THE_END.search(text))


def without_name(text: str) -> str:
    """The request itself. Just "Jarvis" stays as it is, so it still gets an answer."""
    rest = after_name(text) or NAME_AT_THE_END.sub(r"\1", text)
    return text if rest == text else rest[:1].upper() + rest[1:]
