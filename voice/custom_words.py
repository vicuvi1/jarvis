"""Custom words: names and terms the user listed are put right in what the STT heard.

"Open spot if I" -> "Open Spotify", "call anna maria" -> "call Ana-Maria". A stretch of the
transcript is replaced when its letters are the same as a listed word's (fixes capitals and
spacing) or, for words of at least MIN_LETTERS letters, nearly the same (SIMILAR). A stretch
of several heard words only counts when every word in it helps: "hey Jarvis" stays, because
"Jarvis" alone matches better.
"""
import re
from collections.abc import Callable
from difflib import SequenceMatcher

from pipecat.frames.frames import TranscriptionFrame
from pipecat.processors.frame_processor import FrameProcessor

from voice.corrections import apply_corrections

SIMILAR = 0.8
MIN_LETTERS = 5
EXTRA_WORDS = 2
END_PUNCTUATION = re.compile(r"[.,!?;:]+$")


def letters(text: str) -> str:
    """Lowercase letters and digits only: "VS Code" -> "vscode"."""
    return re.sub(r"[\W_]", "", text.lower())


def parse_words(setting: str) -> list[str]:
    """The settings text ("Ana, VS Code, Spotify") as a list."""
    return [word.strip() for word in re.split(r"[,\n]", setting or "") if word.strip()]


def likeness(heard: str, target: str) -> float:
    """1.0 for the same letters; else how similar they are, 0 when the word is too short to
    guess at ("Ana" must not replace "and")."""
    if heard == target:
        return 1.0
    if len(target) < MIN_LETTERS:
        return 0.0
    return SequenceMatcher(None, heard, target).ratio()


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
                if size > 1 and score <= max(likeness(letters("".join(stretch[1:])), target),
                                             likeness(letters("".join(stretch[:-1])), target)):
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
