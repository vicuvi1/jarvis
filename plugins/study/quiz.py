"""One quiz: which card is on the table, what is still to come, and how it went."""
import time
from dataclasses import dataclass, field

from plugins.study.cards import Card, Cards

# A quiz nobody answered for this long is over.
QUIET_SECS = 10 * 60


@dataclass
class Quiz:
    """waiting: the cards still to ask; the first one is on the table. A missed card comes back
    once at the end, which doesn't count for the score."""

    cards: Cards
    waiting: list[Card]
    asked: int = 0
    right: int = 0
    missed: list[Card] = field(default_factory=list)
    # The card marked last, as it was before (for "I was right").
    last: Card | None = None
    last_right: bool = False
    touched: float = field(default_factory=time.monotonic)

    @property
    def card(self) -> Card | None:
        return self.waiting[0] if self.waiting else None

    def over(self) -> bool:
        return not self.waiting or time.monotonic() - self.touched > QUIET_SECS

    def mark(self, right: bool):
        """Mark the card on the table and go to the next one."""
        card = self.waiting.pop(0)
        self.touched = time.monotonic()
        again = any(card.id == missed.id for missed in self.missed)
        self.last, self.last_right = None, right
        if again:
            return
        self.last = card
        self.asked += 1
        self.cards.mark(card, right, time.time())
        if right:
            self.right += 1
        else:
            self.missed.append(card)
            self.waiting.append(card)

    def was_right(self) -> bool:
        """The last answer was marked wrong but was right: count it after all."""
        if not self.last or self.last_right:
            return False
        card = self.last
        self.missed = [missed for missed in self.missed if missed.id != card.id]
        self.waiting = [waiting for waiting in self.waiting if waiting.id != card.id]
        self.cards.mark(card, True, time.time())
        self.right += 1
        self.last_right = True
        self.touched = time.monotonic()
        return True

    def skip(self):
        """To the end of the round, unmarked. Skipping the only card left ends the quiz."""
        self.touched = time.monotonic()
        card = self.waiting.pop(0)
        if self.waiting:
            self.waiting.append(card)

    def score(self) -> str:
        if not self.asked:
            return "You didn't answer any cards this time."
        if self.right == self.asked:
            return f"All {self.asked} right!" if self.asked > 1 else "One out of one!"
        missed = len(self.missed)
        return (f"You got {self.right} of {self.asked}. The {'one' if missed == 1 else missed} "
                f"you missed come{'s' if missed == 1 else ''} back tomorrow.")
