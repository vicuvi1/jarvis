"""The flashcards and when each comes back (spaced repetition, the Leitner way): every right answer
moves a card one box up, so it waits longer; a wrong one sends it back to the first box."""
import re
import sqlite3
import time
from dataclasses import dataclass

DAY = 24 * 3600
# Days until a card in box 1, 2, 3... is asked again. Box 0: new, or missed last time.
WAIT_DAYS = (1, 3, 7, 16, 35, 90)
# Due "tomorrow" means from the morning on, not 24 hours after a late evening's quiz.
EARLY_SECS = 8 * 3600
MAX_TEXT = 500
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY, deck TEXT, question TEXT, answer TEXT,
    box INTEGER DEFAULT 0, due REAL DEFAULT 0, made REAL
);
"""
NOT_AN_ANSWER = re.compile(r"\b(?:not|no|never|isn't|wasn't|don't|or)\b")
LEAD_IN = re.compile(r"^(?:(?:um|uh|well|okay|so|i think|i guess|i believe|maybe|probably|that's|that is|"
                     r"that would be|it's|it is|it was|is it|was it|the answer is|they are|they're)\b ?)+")


@dataclass
class Card:
    id: int
    deck: str
    question: str
    answer: str
    box: int
    due: float


def plain(text: str) -> str:
    """Lower case, no punctuation, no "I think it's", no articles: for comparing answers."""
    words = " ".join(re.sub(r"[^\w'%+-]+", " ", text.lower().replace("’", "'")).split())
    words = LEAD_IN.sub("", words)
    return " ".join(word for word in words.split() if word not in ("the", "a", "an"))


def surely_right(said: str, answer: str) -> bool:
    """Only when the words are the answer itself. Anything else is Claude's to judge: "hypoglycemia"
    looks almost like "hyperglycemia" and means the opposite."""
    said, wanted = plain(said), plain(answer)
    if not said or (NOT_AN_ANSWER.search(said) and said != wanted):
        return False
    without_brackets = plain(re.sub(r"\([^)]*\)", " ", answer))
    return said in (wanted, without_brackets)


class Cards:
    """The cards in the plugin's own SQLite file."""

    def __init__(self, store: sqlite3.Connection):
        self.store = store
        store.executescript(SCHEMA)

    def read(self, where: str = "1", values: tuple = ()) -> list[Card]:
        rows = self.store.execute(
            f"SELECT id, deck, question, answer, box, due FROM cards WHERE {where}", values)
        return [Card(*row) for row in rows.fetchall()]

    def get(self, card_id: int) -> Card | None:
        return next(iter(self.read("id = ?", (card_id,))), None)

    def decks(self, now: float) -> list[tuple[str, int, int]]:
        """(name, cards, due now) for each deck, by name."""
        return self.store.execute(
            "SELECT deck, COUNT(*), SUM(due <= ?) FROM cards GROUP BY deck ORDER BY deck COLLATE NOCASE",
            (now + EARLY_SECS,)).fetchall()

    def find_deck(self, said: str) -> str | None:
        """The deck they mean: its name, or the only one that shares the name's words."""
        names = [name for name, _, _ in self.decks(0)]
        said = plain(said)
        exact = [name for name in names if plain(name) == said]
        close = [name for name in names if said and set(said.split()) <= set(plain(name).split())]
        found = exact or close
        return found[0] if len(found) == 1 else None

    def add(self, deck: str, pairs: list[tuple[str, str]]) -> int:
        """Save new cards; a question the deck already has is left as it is. Gives how many are new."""
        known = {plain(card.question) for card in self.read("deck = ?", (deck,))}
        added = 0
        for question, answer in pairs:
            question, answer = " ".join(question.split())[:MAX_TEXT], " ".join(answer.split())[:MAX_TEXT]
            if not question or not answer or plain(question) in known:
                continue
            known.add(plain(question))
            self.store.execute("INSERT INTO cards (deck, question, answer, made) VALUES (?, ?, ?, ?)",
                               (deck, question, answer, time.time()))
            added += 1
        return added

    def pick(self, deck: str | None, count: int, now: float) -> list[Card]:
        """What to ask now: the due cards, the longest waiting first. With a deck named, cards
        that aren't due fill the round, the least known first."""
        cards = self.read("deck = ?", (deck,)) if deck else self.read()
        due = sorted((card for card in cards if card.due <= now + EARLY_SECS), key=lambda card: (card.due, card.id))
        early = sorted((card for card in cards if card.due > now + EARLY_SECS),
                       key=lambda card: (card.box, card.due))
        return (due + early if deck else due)[:count]

    def mark(self, card: Card, right: bool, now: float):
        """Right: one box up. A card asked before it was due keeps its place when right, also
        after it was first marked wrong ("I was right")."""
        if right and card.due > now + EARLY_SECS:
            box, due = card.box, card.due
        else:
            box = min(card.box + 1, len(WAIT_DAYS)) if right else 0
            due = now + (WAIT_DAYS[box - 1] if right else WAIT_DAYS[0]) * DAY
        self.store.execute("UPDATE cards SET box = ?, due = ? WHERE id = ?", (box, due, card.id))

    def change(self, card_id: int, question: str, answer: str):
        self.store.execute("UPDATE cards SET question = ?, answer = ? WHERE id = ?",
                           (question[:MAX_TEXT], answer[:MAX_TEXT], card_id))

    def delete_deck(self, deck: str) -> int:
        return self.store.execute("DELETE FROM cards WHERE deck = ?", (deck,)).rowcount
