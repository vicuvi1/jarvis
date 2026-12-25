"""Flashcards and spoken quizzes.

Claude writes the cards (from a file, a page or what it knows) and saves them with save_cards.
A quiz runs here: Jarvis asks, the user answers. The words come in on bus topic "steer", before
anything else answers them; an exact answer, "I don't know" and "skip" are settled at once. Any
other sentence goes on as usual: a command still works in the middle of a quiz, and Claude, which
sees the card on the table in prompt_context, judges an answer in other words with mark.
"""
import re
import time

from brain.confirm import words_only
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.study.cards import MAX_TEXT, WAIT_DAYS, Cards, surely_right
from plugins.study.quiz import Quiz

MAX_NEW_CARDS = 40
MAX_LISTED = 60
DONT_KNOW = re.compile(r"(?:um |uh |well |sorry )?(?:i (?:really )?(?:don't|do not) (?:know|remember)(?: (?:it|that|this one))?"
                       r"|no (?:idea|clue)|i have no (?:idea|clue)|i forgot|i give up|(?:tell|show|give) me the answer"
                       r"|what(?:'s| is) the answer)")
SKIP = re.compile(r"skip(?: (?:it|this|that|this one|this card|this question))?|pass|next (?:card|question)")
AGAIN = re.compile(r"(?:can you |please )?(?:repeat (?:the question|that|it)|say (?:that|it|the question) again"
                   r"|what(?:'s| is| was) the question(?: again)?)")
WAS_RIGHT = re.compile(r"(?:no |but )?(?:i was right|that was (?:right|correct)|(?:count|mark) (?:it|that) (?:as )?"
                       r"(?:right|correct))")
NO_CARDS = ('You have no flashcards yet. Say "make flashcards about photosynthesis", or drop a file here and '
            'say "make flashcards from this".')
NAME = r"(?P<deck>.+?)(?: (?:deck|cards|flashcards))?"


def many(count: int, what: str) -> str:
    return f"{count} {what}{'s' if count != 1 else ''}"


class StudyPlugin(BasePlugin):
    """Decks of flashcards, and one quiz at a time."""

    async def setup(self):
        self.cards = Cards(self.ctx.store)
        self.quiz: Quiz | None = None
        self.unsubscribe = self.ctx.bus.subscribe("steer", self.on_words)

    async def teardown(self):
        self.unsubscribe()

    def running(self) -> Quiz | None:
        """The quiz that is on; one left alone too long is dropped."""
        if self.quiz and self.quiz.over():
            self.quiz = None
        return self.quiz

    def prompt_context(self) -> str:
        """The card on the table, so Claude can judge an answer said in other words."""
        quiz = self.running()
        if not quiz:
            return ""
        return (f"A flashcard quiz is on. Card {quiz.card.id} is on the table.\n"
                f"Question: {quiz.card.question}\nRight answer: {quiz.card.answer}")

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[rf"(?:quiz|test) me(?: (?:on|about) (?:my |the )?{NAME})?",
                          r"(?:start|begin) (?:a |the |my )?(?:quiz|flashcards)",
                          r"(?:let's |i want to )?(?:review|study|practi[cs]e) my (?:flash)?cards"],
                handler=self.start_intent,
                examples=["Quiz me", "Quiz me on biology", "Let's review my flashcards"],
            ),
            Intent(
                patterns=[r"(?:stop|end|finish|quit) (?:the |this |my )?(?:quiz|flashcards|quizzing(?: me)?)",
                          r"(?:i'm |i am )?done (?:with the quiz|studying)"],
                handler=self.stop_intent,
                examples=["Stop the quiz"],
            ),
            Intent(
                patterns=[r"(?:what|which) (?:flashcards|decks|flashcard decks) do i have",
                          r"(?:list|show me) my (?:decks|flashcard decks)",
                          r"how many (?:flash)?cards (?:are due|do i have)(?: today| to review)?",
                          r"what should i (?:study|review)(?: today)?"],
                handler=self.decks_intent,
                examples=["What decks do I have?", "How many flashcards are due today?"],
            ),
        ]

    def tools(self) -> list[Tool]:
        deck = {"type": "string", "description": "the deck's name, like Biology"}
        return [
            Tool(name="save_cards",
                 description="Save flashcards the user can be quizzed on. For \"make flashcards from this "
                             "file/about X\", or when they want a quiz on something that has no deck yet: "
                             "read the source first, then write 8 to 20 cards. One fact per card, a question "
                             "that makes sense when read aloud, an answer of 1 to 8 words. Set quiz to true "
                             "when they want to start now, then ask them the question you get back.",
                 input_schema={"type": "object", "required": ["deck", "cards"], "properties": {
                     "deck": deck,
                     "cards": {"type": "array", "maxItems": MAX_NEW_CARDS, "items": {
                         "type": "object", "required": ["question", "answer"], "properties": {
                             "question": {"type": "string"}, "answer": {"type": "string"}}}},
                     "quiz": {"type": "boolean", "default": False}}},
                 handler=self.save_tool),
            Tool(name="quiz",
                 description="Start a spoken flashcard quiz. Without a deck: the cards due today from every "
                             "deck. Ask the user the question you get back, word for word.",
                 input_schema={"type": "object", "properties": {"deck": deck}},
                 handler=self.quiz_tool),
            Tool(name="mark",
                 description="While plugin data says a flashcard quiz is on: when the user's words are their "
                             "answer to the card on the table, call this with whether they got it right. Judge "
                             "the meaning, not the wording; speech recognition may have misspelled a term. "
                             "Then say if it was right (and the right answer if not) in a few words and ask "
                             "the next question word for word. Don't call it when they ask for a hint or talk "
                             "about something else, and never give the answer away before they tried.",
                 input_schema={"type": "object", "required": ["card", "right"], "properties": {
                     "card": {"type": "integer", "description": "the number of the card on the table"},
                     "right": {"type": "boolean"}}},
                 handler=self.mark_tool),
            Tool(name="decks",
                 description="The user's flashcard decks and how many cards are due; with a deck, its cards "
                             "with their ids.",
                 input_schema={"type": "object", "properties": {"deck": deck}},
                 handler=self.decks_tool),
            Tool(name="change_card",
                 description="Correct one flashcard (its id comes from decks, or it is on the table).",
                 input_schema={"type": "object", "required": ["id", "question", "answer"], "properties": {
                     "id": {"type": "integer"}, "question": {"type": "string"}, "answer": {"type": "string"}}},
                 handler=self.change_tool,
                 risk="confirm", confirm_prompt="Change the flashcard {verified_target}?",
                 target=self.card_target,
                 preview=lambda args: f"Question: {args['question']}\nAnswer: {args['answer']}"),
            Tool(name="delete_deck",
                 description="Delete a whole deck of flashcards.",
                 input_schema={"type": "object", "required": ["deck"], "properties": {"deck": deck}},
                 handler=self.delete_tool,
                 risk="confirm", confirm_prompt="Delete {verified_target}?", target=self.deck_target),
        ]

    # The quiz

    def begin(self, said: str | None) -> tuple[str, bool]:
        """(the first question, or why there is none; whether a quiz is on)."""
        decks = self.cards.decks(time.time())
        if not decks:
            return NO_CARDS, False
        deck = self.cards.find_deck(said) if said else None
        if said and not deck:
            names = ", ".join(name for name, _, _ in decks)
            return f"I found no deck called {said}. You have: {names}.", False
        cards = self.cards.pick(deck, self.ctx.settings.get("round_size"), time.time())
        if not cards:
            return (f"Nothing is due today. To practise anyway, name a deck, like: quiz me on "
                    f"{decks[0][0]}."), False
        self.quiz = Quiz(self.cards, cards)
        return f"{many(len(cards), 'card')}. {cards[0].question}", True

    def next_up(self) -> str:
        """The next question, or how the quiz went."""
        if self.quiz.card:
            again = any(self.quiz.card.id == missed.id for missed in self.quiz.missed)
            return f"{'Once more: ' if again else 'Next: '}{self.quiz.card.question}"
        score, self.quiz = self.quiz.score(), None
        return f"That was the last one. {score}"

    async def on_words(self, said: dict):
        """Bus topic "steer": the user's words, before intents and Claude. Leaves "reply" at None
        for everything that isn't surely about the card on the table."""
        quiz = self.running()
        if not quiz or said["reply"] is not None or said.get("question_of") is not None:
            return
        words = words_only(said["text"])
        if surely_right(said["text"], quiz.card.answer):
            quiz.mark(True)
            reply = f"Right! {self.next_up()}"
        elif WAS_RIGHT.fullmatch(words) and quiz.was_right():
            reply = f"Okay, counted as right. {self.next_up()}"
        elif DONT_KNOW.fullmatch(words):
            answer = quiz.card.answer.rstrip(".")
            quiz.mark(False)
            reply = f"It's {answer}. {self.next_up()}"
        elif SKIP.fullmatch(words):
            quiz.skip()
            reply = self.next_up()
        elif AGAIN.fullmatch(words):
            reply = quiz.card.question
        else:
            return
        said["reply"], said["plugin"] = reply, "study"

    async def start_intent(self, match: IntentMatch) -> str | None:
        """None for a deck we don't have: Claude can make the cards, or knows what "this" is."""
        deck = match.groups.get("deck")
        if deck and not self.cards.find_deck(deck):
            return None
        return self.begin(deck)[0]

    async def stop_intent(self, match: IntentMatch) -> str:
        quiz = self.running()
        if not quiz:
            return "There's no quiz going on."
        self.quiz = None
        return f"Quiz over. {quiz.score()}"

    async def decks_intent(self, match: IntentMatch) -> str | None:
        """Without any cards "what should I study today?" is about the user's courses: Claude's."""
        decks = self.cards.decks(time.time())
        if not decks:
            return None if match.text.lower().startswith("what should") else NO_CARDS
        due = sum(count for _, _, count in decks)
        names = ", ".join(f"{name} with {many(count, 'card')}" for name, count, _ in decks[:6])
        more = f" and {len(decks) - 6} more" if len(decks) > 6 else ""
        return f"You have {names}{more}. " + (f"{due} due today: say quiz me." if due else "Nothing is due today.")

    async def quiz_tool(self, args: dict) -> ToolResult:
        text, started = self.begin(args.get("deck"))
        return ToolResult(text, is_error=not started, untrusted=started)

    async def mark_tool(self, args: dict) -> ToolResult:
        quiz = self.running()
        if not quiz:
            return ToolResult("There is no quiz going on.", is_error=True)
        if args["card"] != quiz.card.id:
            return ToolResult(f"Card {args['card']} isn't on the table any more. Nothing was marked.", is_error=True)
        answer = quiz.card.answer
        quiz.mark(bool(args["right"]))
        marked = "Marked as right." if args["right"] else f"Marked as wrong. The right answer: {answer}"
        return ToolResult(f"{marked}\n{self.next_up()}", untrusted=True)

    # The cards

    async def save_tool(self, args: dict) -> ToolResult:
        name = " ".join(args["deck"].split())[:60]
        pairs = [(str(card.get("question", "")), str(card.get("answer", "")))
                 for card in args["cards"][:MAX_NEW_CARDS] if isinstance(card, dict)]
        if not name or not pairs:
            return ToolResult("A deck needs a name and at least one card.", is_error=True)
        same = [deck for deck, _, _ in self.cards.decks(0) if deck.casefold() == name.casefold()]
        deck = same[0] if same else name
        added = self.cards.add(deck, pairs)
        saved = f"Saved {many(added, 'new card')} in the deck {deck}."
        if added < len(pairs):
            saved += f" {len(pairs) - added} were already there or empty."
        if not args.get("quiz"):
            return ToolResult(saved)
        return ToolResult(f"{saved}\nThe quiz is on: {self.begin(deck)[0]}", untrusted=True)

    async def decks_tool(self, args: dict) -> ToolResult:
        """args "due": only what is due (the morning briefing), empty when nothing is."""
        now = time.time()
        if not args.get("deck"):
            decks = [row for row in self.cards.decks(now) if row[2] or not args.get("due")]
            lines = [f"{name}: {many(count, 'card')}, {due} due today" for name, count, due in decks]
            return ToolResult("\n".join(lines) or "No flashcards.", empty=not lines)
        deck = self.cards.find_deck(args["deck"])
        if not deck:
            return ToolResult(f"No deck called {args['deck']}.", is_error=True)
        cards = self.cards.read("deck = ? ORDER BY id", (deck,))
        lines = [f"[id {card.id}] {card.question} = {card.answer} (known {card.box} of {len(WAIT_DAYS)})"
                 for card in cards[:MAX_LISTED]]
        if len(cards) > MAX_LISTED:
            lines.append(f"...and {len(cards) - MAX_LISTED} more")
        return ToolResult("\n".join(lines), untrusted=True)

    async def card_target(self, args: dict) -> str:
        card = self.cards.get(args["id"])
        return f'"{card.question}"' if card else ""

    async def deck_target(self, args: dict) -> str:
        deck = self.cards.find_deck(args["deck"])
        count = len(self.cards.read("deck = ?", (deck,))) if deck else 0
        return f"the deck {deck} with {many(count, 'card')}" if deck else ""

    async def change_tool(self, args: dict) -> ToolResult:
        question, answer = " ".join(args["question"].split()), " ".join(args["answer"].split())
        if not question or not answer:
            return ToolResult("A card needs a question and an answer.", is_error=True)
        self.cards.change(args["id"], question, answer)
        for card in (self.quiz.waiting + self.quiz.missed) if self.quiz else []:
            if card.id == args["id"]:
                card.question, card.answer = question[:MAX_TEXT], answer[:MAX_TEXT]
        return ToolResult("The card is changed.")

    async def delete_tool(self, args: dict) -> ToolResult:
        deck = self.cards.find_deck(args["deck"])
        if not deck:
            return ToolResult(f"No deck called {args['deck']}.", is_error=True)
        if self.quiz and any(card.deck == deck for card in self.quiz.waiting):
            self.quiz = None
        return ToolResult(f"Deleted {deck} and its {many(self.cards.delete_deck(deck), 'card')}.")
