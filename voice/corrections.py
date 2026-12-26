"""Corrections the user taught in the talk log: what was heard -> what they really said.

Custom words only fix words that sound nearly the same. Here "Open this code for me",
corrected to "Open VS Code for me", teaches "open this code" -> "open VS Code": the words that
changed plus the word before them (and the one after, when only small words changed). "Explain this code" therefore stays as it is.
"""
import re

from brain.confirm import is_no, is_stop, is_yes
from voice.name import without_name

MAX_LENGTH = 300
SMALL_WORDS = {"a", "an", "the", "this", "that", "these", "those", "it", "them", "my", "me", "your",
               "to", "in", "on", "at", "of", "for", "and", "is", "up"}


def split_words(text: str) -> list[str]:
    """The words without the punctuation around them."""
    return [word for word in (part.strip(".,!?;:\"“”") for part in text.split()) if word]


def control_phrase(text: str) -> bool:
    return is_stop(text) or is_yes(text) or is_no(text)


def learn(heard: str, meant: str) -> dict:
    """The correction to remember, as {heard, meant, whole}. whole: it only counts for a
    sentence that is exactly this, because there is no word before the change to tell
    it apart, or because words were only left out or added. Raises ValueError with a
    message for the user."""
    old, new = split_words(heard), split_words(meant)
    if not new or len(meant) > MAX_LENGTH:
        raise ValueError("Type what you really said.")
    if old == new:
        raise ValueError("That is what Jarvis heard. Change the words that are wrong.")
    start = 0
    while start < min(len(old), len(new)) and old[start].lower() == new[start].lower():
        start += 1
    end = 0
    while (end < min(len(old), len(new)) - start
           and old[-1 - end].lower() == new[-1 - end].lower()):
        end += 1
    old_part, new_part = old[start:len(old) - end], new[start:len(new) - end]
    only_small = all(word.lower() in SMALL_WORDS for word in old_part)
    if (control_phrase(meant) or not start or not old_part or not new_part
            or (only_small and not end)):
        return {"heard": " ".join(old), "meant": " ".join(new), "whole": True}
    if only_small:
        end -= 1
    return {"heard": " ".join(old[start - 1:len(old) - end]),
            "meant": " ".join(new[start - 1:len(new) - end]), "whole": False}


def add_correction(corrections: list[dict], new: dict) -> list[dict]:
    """A second correction of the same words replaces the first."""
    kept = [c for c in corrections if c["heard"].lower() != new["heard"].lower()]
    return [*kept, new]


def _match_case(found_text: str, meant: str) -> str:
    """Keep explicit casing/acronyms (like 'VS Code' or 'iPhone'); otherwise match sentence start case.
    The word before a mistake, which learn() puts first, stays as it was said."""
    if not meant:
        return meant
    before = found_text.split()[0]
    if meant.split()[0].lower() == before.lower():
        return before + meant[len(before):]
    if any(ch.isupper() for ch in meant):
        return meant
    if found_text and found_text[0].isupper():
        return meant[0].upper() + meant[1:]
    return meant


def apply_corrections(text: str, corrections: list[dict]) -> str:
    for correction in corrections:
        meant = correction["meant"]
        if correction["whole"] or control_phrase(meant):
            said = split_words(without_name(text))
            if [word.lower() for word in said] == correction["heard"].lower().split():
                return meant
            continue
        words = r"\W+".join(re.escape(word) for word in correction["heard"].split())
        text = re.sub(
            rf"(?<!\w){words}(?!\w)",
            lambda found, meant=meant: _match_case(found[0], meant),
            text, flags=re.IGNORECASE)
    return text
