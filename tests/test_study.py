# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Flashcards: saving, spaced repetition, and a whole spoken quiz through the real router."""
import time

import pytest

from brain.confirm import ConfirmGate
from brain.pipeline import RouterProcessor, build_brain
from brain.router import Router
from plugins.study.cards import DAY, surely_right
from tests.test_first_plugins import jarvis, say  # noqa: F401

CARDS = [{"question": "What makes energy in a cell?", "answer": "the mitochondria"},
         {"question": "What does DNA stand for?", "answer": "deoxyribonucleic acid (DNA)"},
         {"question": "Which gas do plants take in?", "answer": "carbon dioxide"}]


@pytest.fixture
async def study(jarvis):
    result = await jarvis.manager.run_tool("study__save_cards", {"deck": "Biology", "cards": CARDS})
    assert result.content == "Saved 3 new cards in the deck Biology."
    return jarvis.manager.plugins["study"].plugin


@pytest.fixture
def talk(jarvis, monkeypatch):
    """Say something through the real RouterProcessor: Jarvis's reply, or None when Claude gets it."""
    gate, said, handled = ConfirmGate(), [], []

    async def steer(words, question_of):
        event = {"text": words, "question_of": question_of, "reply": None}
        await jarvis.manager.bus.publish("steer", event)
        router.steered_by = event.get("plugin", "tasks")
        return event["reply"]

    router = RouterProcessor(Router(jarvis.manager, gate), gate, said.append, steer=steer,
                             on_handled=lambda kind, detail: handled.append((kind, detail)))

    async def push(frame, direction=None):
        return None

    monkeypatch.setattr(router, "push_frame", push)

    async def say_it(words, local=True):
        said.clear()
        return " ".join(said) if await router.handle(words, local=local) else None

    say_it.handled = handled
    return say_it


@pytest.mark.parametrize(("said", "answer", "right"), [
    ("Mitochondria.", "the mitochondria", True), ("Um, I think it's the mitochondria", "the mitochondria", True),
    ("deoxyribonucleic acid", "deoxyribonucleic acid (DNA)", True), ("1945", "1945", True),
    ("hypoglycemia", "hyperglycemia", False), ("not the mitochondria", "the mitochondria", False),
    ("mitochondria or ribosomes", "the mitochondria", False), ("", "the", False), ("the", "a", False),
    ("carbon", "carbon dioxide", False), ("-5", "5", False), ("no", "no", True)])
def test_only_the_answer_itself_is_surely_right(said, answer, right):
    assert surely_right(said, answer) == right


async def test_a_whole_quiz(study, talk):
    assert await talk("Quiz me on biology") == "3 cards. What makes energy in a cell?"
    assert await talk("I think it's the mitochondria") == "Right! Next: What does DNA stand for?"
    assert talk.handled[-1] == ("instant", "study")
    assert await talk("I don't know") == (
        "It's deoxyribonucleic acid (DNA). Next: Which gas do plants take in?")
    assert await talk("Repeat the question") == "Which gas do plants take in?"
    assert await talk("Carbon dioxide!") == "Right! Once more: What does DNA stand for?"
    assert await talk("deoxyribonucleic acid") == (
        "Right! That was the last one. You got 2 of 3. The one you missed comes back tomorrow.")
    assert study.running() is None
    boxes = {card.question: card.box for card in study.cards.read()}
    assert list(boxes.values()) == [1, 0, 1]
    assert await talk("Carbon dioxide") is None


async def test_other_words_go_on_as_usual_and_claude_judges_them(jarvis, study, talk):
    await talk("Quiz me")
    assert (await talk("What time is it?")).startswith("It's ")
    assert await talk("the powerhouse, those little organelles") is None
    context = (await jarvis.manager.prompt_context())["study"]
    card = study.quiz.card
    assert f"Card {card.id} is on the table" in context and "Right answer: the mitochondria" in context
    result = await jarvis.manager.run_tool("study__mark", {"card": card.id, "right": True})
    assert result.content == "Marked as right.\nNext: What does DNA stand for?" and result.untrusted
    late = await jarvis.manager.run_tool("study__mark", {"card": card.id, "right": False})
    assert late.is_error and study.cards.get(card.id).box == 1
    assert (await talk("Stop the quiz")) == "Quiz over. One out of one!"
    assert "study" not in await jarvis.manager.prompt_context()
    assert (await jarvis.manager.run_tool("study__mark", {"card": card.id, "right": True})).is_error


async def test_the_running_brain_offers_the_words_to_the_quiz(jarvis, study):
    brain = build_brain(jarvis.manager, "test-key", lambda text: None)
    study.begin("biology")
    assert await brain.router.steer("the mitochondria", None) == "Right! Next: What does DNA stand for?"
    assert brain.router.steered_by == "study"
    assert await brain.router.steer("what's the weather", None) is None
    assert brain.router.steered_by == "tasks"


async def test_i_was_right_counts_a_wrong_mark_after_all(jarvis, study, talk):
    await talk("Quiz me")
    card = study.quiz.card
    await jarvis.manager.run_tool("study__mark", {"card": card.id, "right": False})
    assert study.cards.get(card.id).box == 0
    assert await talk("I was right") == "Okay, counted as right. Next: What does DNA stand for?"
    assert study.cards.get(card.id).box == 1 and study.quiz.right == 1 and not study.quiz.missed
    assert await talk("I was right") is None


async def test_skip_a_quiet_quiz_and_live_mode(study, talk):
    await talk("Quiz me")
    assert await talk("Skip") == "Next: What does DNA stand for?"
    event = {"text": "deoxyribonucleic acid", "question_of": None, "reply": "Okay."}
    await study.on_words(event)
    assert event["reply"] == "Okay."
    waiting = {"text": "deoxyribonucleic acid", "question_of": "task-3", "reply": None}
    await study.on_words(waiting)
    assert waiting["reply"] is None
    study.quiz.touched -= 11 * 60
    assert await talk("deoxyribonucleic acid") is None and study.quiz is None
    assert await talk("Stop the quiz") == "There's no quiz going on."


async def test_known_cards_wait_longer_and_missed_ones_come_back(study):
    now = time.time()
    card = study.cards.read()[0]
    for days in (1, 3, 7, 16, 35, 90, 90):
        study.cards.mark(card, True, now)
        card = study.cards.get(card.id)
        assert round((card.due - now) / DAY) == days
        now = card.due
    study.cards.mark(card, False, now)
    card = study.cards.get(card.id)
    assert card.box == 0 and round((card.due - now) / DAY) == 1


async def test_nothing_due_and_practising_anyway(jarvis, study):
    now = time.time()
    for card in study.cards.read():
        study.cards.mark(card, True, now)
    assert await say(jarvis, "Quiz me") == (
        "Nothing is due today. To practise anyway, name a deck, like: quiz me on Biology.")
    assert (await say(jarvis, "Quiz me on my biology flashcards")).startswith("3 cards. ")
    study.quiz.mark(True)
    assert study.cards.read()[0].box == 1  # early and right: it keeps its place
    assert await say(jarvis, "What decks do I have?") == "You have Biology with 3 cards. Nothing is due today."


async def test_an_unknown_deck_goes_to_claude_who_can_make_it(jarvis, study):
    assert await say(jarvis, "Quiz me on the French Revolution") is None
    assert await say(jarvis, "Quiz me on this PDF") is None
    result = await jarvis.manager.run_tool("study__save_cards", {
        "deck": "French Revolution", "quiz": True,
        "cards": [{"question": "When did it start?", "answer": "1789"}, {"question": " ", "answer": "x"}]})
    assert result.content.splitlines() == [
        "Saved 1 new card in the deck French Revolution. 1 were already there or empty.",
        "The quiz is on: 1 card. When did it start?"]
    again = await jarvis.manager.run_tool("study__save_cards", {"deck": "biology", "cards": CARDS})
    assert again.content.startswith("Saved 0 new cards in the deck Biology.")


async def test_changing_and_deleting_cards_need_a_yes(jarvis, study):
    tools = jarvis.manager.tools()
    for name in ("study__change_card", "study__delete_deck"):
        assert tools[name][1].risk == "confirm"
        assert (await jarvis.manager.run_safe_tool(name, {})).is_error
    change, delete = tools["study__change_card"][1], tools["study__delete_deck"][1]
    assert await change.target({"id": 1}) == '"What makes energy in a cell?"'
    assert await change.target({"id": 99}) == ""
    study.begin("biology")
    await change.handler({"id": 1, "question": "Powerhouse of the cell?", "answer": "mitochondrion"})
    assert study.quiz.card.answer == "mitochondrion"
    assert await delete.target({"deck": "biology"}) == "the deck Biology with 3 cards"
    assert (await delete.handler({"deck": "biology"})).content == "Deleted Biology and its 3 cards."
    assert study.quiz is None and study.cards.read() == []


async def test_the_briefing_mentions_cards_only_when_some_are_due(jarvis, study):
    briefing = await jarvis.manager.run_tool("briefing__today", {})
    assert "Flashcards to review today:\nBiology: 3 cards, 3 due today" in briefing.content
    study.cards.delete_deck("Biology")
    briefing = await jarvis.manager.run_tool("briefing__today", {})
    assert "lashcards" not in briefing.content


async def test_without_cards_jarvis_says_how_to_make_them(jarvis):
    assert (await say(jarvis, "Quiz me")).startswith("You have no flashcards yet.")
