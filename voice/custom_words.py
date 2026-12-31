"""Custom words: names and terms the user listed are put right in what the STT heard.

"Open spot if I" -> "Open Spotify", "call anna maria" -> "call Ana-Maria". A stretch of the
transcript is replaced when its letters are the same as a listed word's (fixes capitals and
spacing) or, for words of at least MIN_LETTERS letters, nearly the same (SIMILAR). A stretch
of several heard words only counts when every word in it helps: "hey Jarvis" stays, because
"Jarvis" alone matches better.
"""
import re
import unicodedata
from collections.abc import Callable
from difflib import SequenceMatcher

from pipecat.frames.frames import TranscriptionFrame
from pipecat.processors.frame_processor import FrameProcessor

from voice.corrections import apply_corrections

SIMILAR = 0.8
SHORT_SIMILAR = 0.85
PHONETIC_SIMILAR = 0.92
PHONETIC_MIN_ORTHO = 0.5
PHONETIC_MIN_LETTERS = 7
MIN_LETTERS = 5
EXTRA_WORDS = 2
NAME_ENDINGS = ("", "a", "e", "u", "ia", "ian", "ina")
END_PUNCTUATION = re.compile(r"[.,!?;:]+$")
PHONETIC_RULES = (
    (re.compile(r"ch|ck|qu"), "k"),
    (re.compile(r"sh"), "s"),
    (re.compile(r"ph"), "f"),
    (re.compile(r"x"), "ks"),
    (re.compile(r"c"), "k"),
    (re.compile(r"z"), "s"),
    (re.compile(r"y"), "i"),
    (re.compile(r"w"), "v"),
    (re.compile(r"j"), "g"),
    (re.compile(r"[aeiou]+"), "a"),
    (re.compile(r"(.)\1+"), r"\1"),
)


def letters(text: str) -> str:
    """Lowercase letters and digits of any alphabet, without accents: "Chișinău" -> "chisinau"."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[\W_]", "", folded)


def phonetic(folded: str) -> str:
    """Coarse consonant-and-vowel-group skeleton for catching phonetic STT errors."""
    out = folded
    for pattern, replacement in PHONETIC_RULES:
        out = pattern.sub(replacement, out)
    return out


def parse_words(setting: str) -> list[str]:
    """The settings text ("Ana, VS Code, Spotify") as a list."""
    return [word.strip() for word in re.split(r"[,\n]", setting or "") if word.strip()]


def another_name(heard: str, target: str) -> bool:
    """ "Daniel" and "Daniela", "Cristian" and "Cristina", "Marian" and "Maria" are different people: words
    that differ only in an ending for a man or a woman are never put in each other's place."""
    def without_ending(word):
        return {word.removesuffix(ending) for ending in NAME_ENDINGS if len(word) - len(ending) >= 3}

    return heard != target and bool(without_ending(heard) & without_ending(target))


def likeness(heard: str, target: str) -> float:
    """1.0 for the same letters (ignoring diacritics); else orthographic similarity, or a strict
    phonetic match for longer names/places ("Kishino" -> "Chișinău")."""
    if heard == target:
        return 1.0
    if min(len(heard), len(target)) < MIN_LETTERS or another_name(heard, target):
        return 0.0
    if heard[0] != target[0] and phonetic(heard)[:1] != phonetic(target)[:1]:
        return 0.0
    ortho = SequenceMatcher(None, heard, target).ratio()
    needed = SHORT_SIMILAR if len(target) < PHONETIC_MIN_LETTERS else SIMILAR
    if ortho >= needed:
        return ortho
    if len(target) >= PHONETIC_MIN_LETTERS and ortho >= PHONETIC_MIN_ORTHO:
        sound = SequenceMatcher(None, phonetic(heard), phonetic(target)).ratio()
        if sound >= PHONETIC_SIMILAR:
            return max(ortho, SIMILAR)
    return 0.0


def fix_words(text: str, custom: list[str]) -> str:
    """Replace stretches of the transcript that sound like a custom word with that word."""
    targets = [(word, letters(word), len(word.split())) for word in custom if letters(word)]
    heard = text.split()
    fixed = []
    position = 0
    while position < len(heard):
        best = (0.0, 1, heard[position])
        for word, target, length in targets:
            for size in range(1, min(length + EXTRA_WORDS, len(heard) - position) + 1):
                stretch = heard[position:position + size]
                score = likeness(letters("".join(stretch)), target)
                if size > 1:
                    parts = letters("".join(stretch[1:])), letters("".join(stretch[:-1]))
                    shorter = max(likeness(part, target) for part in parts)
                    whole_name = shorter >= SIMILAR or any(another_name(part, target) for part in parts)
                    if score <= shorter or (score < 1 and whole_name):  # "Andre is": "is" is no part of the name
                        continue
                if score >= SIMILAR and (score, size) > best[:2]:
                    ending = END_PUNCTUATION.search(stretch[-1])
                    best = (score, size, word + (ending[0] if ending else ""))
        fixed.append(best[2])
        position += best[1]
    return " ".join(fixed)


class CustomWords(FrameProcessor):
    """Sits right after the STT and fixes the custom words in every transcript, then what the
    user corrected in the talk log, so the router, Claude, dictation and the chat window all
    get the corrected text. Both lists are asked for each time: a new word works at once."""

    def __init__(self, custom: Callable[[], list[str]], corrections: Callable[[], list[dict]] = list):
        super().__init__()
        self.custom = custom
        self.corrections = corrections

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            fixed = fix_words(frame.text, self.custom())
            if fixed != frame.text:
                frame.metadata["custom_fixed"] = True
            corrected = apply_corrections(fixed, self.corrections())
            if corrected != fixed:
                frame.metadata["corrected"] = True
            frame.text = corrected
        await self.push_frame(frame, direction)
