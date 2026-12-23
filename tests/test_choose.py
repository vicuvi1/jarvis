"""Roadmap phase 3, slice 1: which model answers, the spoken commands, the cost line and
budgets. No live models: scripted Claude replies only."""
import pytest
from pipecat.frames.frames import LLMUpdateSettingsFrame

from brain.confirm import ConfirmGate
from brain.intelligence import EVERYDAY, HAIKU, OPUS, SONNET, choose, classify, cost_line
from core.settings import DEFAULTS, Settings
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

EVERYDAY_SENTENCES = [
    "What's the weather in detail?", "Explain photosynthesis in detail",
    "Describe the plot of Dune in detail", "Give me a detailed weather forecast",
    "What time is it", "Summarize this email", "Play some jazz", "Who won the match last night?",
    "Liverpool versus Arsenal score", "Set a timer for ten minutes",
    "What's on my calendar tomorrow?", "How tall is the Eiffel Tower?", "Write an email to Alex",
    "Translate good morning to Spanish", "What is a pear?", "Read my latest email",
    "Remind me to call mom at five", "How do I boil an egg?", "Open Spotify", "Tell me a joke",
]
OTHER_SENTENCES = [
    ("Compare three monitors", "deep"), ("What are the pros and cons of an electric car?", "deep"),
    ("Analyze this business opportunity", "deep"),
    ("Think carefully about whether I should rent or buy", "deep"),
    ("Reason it through: should I change jobs?", "deep"), ("Be thorough: is this contract fair?", "deep"),
    ("What's the root cause of my sleep problems?", "deep"),
    ("Walk me through the trade-offs of SQLite and Postgres", "deep"),
    ("Which one is better for me, a Kindle or an iPad?", "deep"),
    ("What are the differences between stocks and bonds?", "deep"),
    ("Write me an essay about memory", "deep"),
    ("Research weather patterns in Europe", "research"),
    ("Investigate why my laptop overheats", "research"),
    ("Fact-check the claim that bananas are radioactive", "research"),
    ("Use maximum intelligence: choose a strategy", "maximum"),
    ("Deep reasoning: plan my week", "maximum"),
    ("Think harder", "think"), ("Think harder about the mortgage", "think"),
    ("Can you think it through please", "think"),
    ("Build an application for my notes", "coding"),
]


@pytest.mark.parametrize("sentence", EVERYDAY_SENTENCES)
def test_everyday_sentences_stay_on_haiku(sentence):
    assert classify(sentence) == "everyday"
    assert choose(sentence, DEFAULTS, 0) == EVERYDAY


@pytest.mark.parametrize(("sentence", "kind"), OTHER_SENTENCES)
def test_harder_sentences_are_recognised(sentence, kind):
    assert classify(sentence) == kind


def test_the_rules_and_their_order():
    automatic = dict(DEFAULTS)
    assert DEFAULTS["intelligence"] == "adaptive" and DEFAULTS["daily_limit"] == 6
    assert choose("Compare three monitors", automatic, 0).model == SONNET
    assert choose("Research weather patterns in Europe", automatic, 0).mode == "research"
    think = choose("Think harder about the mortgage", automatic, 0)
    assert (think.model, think.effort, think.reason) == (OPUS, "high", "You asked me to think harder.")

    reached = choose("Compare three monitors", automatic, 6.5)
    assert reached.model == HAIKU and "$6 limit is reached" in reached.reason
    assert choose("Think harder about it", automatic, 6.5).model == HAIKU
    cheap = choose("Think harder about it", automatic, 0, cheapest=True)
    assert cheap.model == HAIKU and cheap.reason == "You asked for the cheapest model."

    haiku_only = automatic | {"intelligence": "standard"}
    assert choose("Compare three monitors", haiku_only, 0) == EVERYDAY
    assert choose("Think harder about it", haiku_only, 0).model == OPUS
    no_limit = automatic | {"daily_limit": 0}
    assert choose("Compare three monitors", no_limit, 100) == EVERYDAY
    assert choose("Think harder about it", no_limit, 100).model == OPUS


def test_the_cost_line():
    assert cost_line(HAIKU, 0.0021) == "Haiku · $0.002"
    assert cost_line(OPUS, 0.04, "You asked me to think harder.") == (
        "Opus · $0.04 · You asked me to think harder.")
    assert cost_line("Ollama", None) == "Ollama · price unknown"


def test_old_defaults_move_once_and_a_users_choice_stays(manager):  # noqa: F811
    settings = Settings(manager.db)
    settings.set("intelligence", "standard")
    settings.set("daily_limit", 5)
    settings.set("pause_paid_jobs", False)
    settings.update_old_defaults()
    assert (settings.get("intelligence"), settings.get("daily_limit"), settings.get("pause_paid_jobs")) == (
        "adaptive", 5, True)
    settings.set("intelligence", "standard")
    settings.update_old_defaults()
    assert settings.get("intelligence") == "standard"


async def test_think_harder_asks_the_last_question_again_with_opus(manager):  # noqa: F811
    said = []
    proc = router_processor(manager, ConfirmGate(), said)
    proc.claude = True
    assert await proc.handle("Think harder", local=True)
    assert said == ["Which question should I think harder about?"]
    assert not await proc.handle("Should I rent or buy?", local=True)
    assert not await proc.handle("Think harder", local=True)
    assert proc.request == "Think harder about this: Should I rent or buy?"
    assert proc.selection.model == OPUS
    changes = [f.delta for f in proc.pushed if isinstance(f, LLMUpdateSettingsFrame)]
    assert (changes[-1].model, changes[-1].effort) == (OPUS, "high")

    assert await proc.handle("Why did you use Opus?", typed=True)
    assert said[-1] == "I used Opus. You asked me to think harder."
    proc.spent = 0.0
    proc.add_cost(0.031)
    assert proc.cost_line() == "Opus · $0.03 · You asked me to think harder."
    proc.add_cost(None)
    assert proc.cost_line().startswith("Opus · price unknown")


async def test_the_cheapest_model_for_the_rest_of_the_conversation(manager):  # noqa: F811
    said = []
    proc = router_processor(manager, ConfirmGate(), said)
    proc.claude = True
    assert await proc.handle("Use the cheapest model", local=True)
    assert said == ["Okay, the cheapest model for the rest of this conversation."]
    assert not await proc.handle("Compare three cars", local=True)
    assert proc.selection.model == HAIKU and "cheapest" in proc.selection.reason
    proc.reset_requested = True
    assert not await proc.handle("Compare three cars", local=True)
    assert proc.selection.model == SONNET


async def test_commands_from_other_channels_do_not_change_the_model(manager):  # noqa: F811
    proc = router_processor(manager, ConfirmGate(), [])
    proc.claude = True
    assert not await proc.handle("Use maximum intelligence: explain entropy")
    assert proc.selection == EVERYDAY
    assert not await proc.handle("Use the cheapest model")
    assert not proc.cheapest


async def test_a_budget_in_the_sentence_is_passed_on(manager):  # noqa: F811
    proc = router_processor(manager, ConfirmGate(), [])
    proc.claude = True
    assert not await proc.handle("Write a market report on bikes, spend up to $2 on this", typed=True)
    assert proc.request.startswith("Write a market report on bikes\n")
    assert "pass budget 2 to tasks__start" in proc.request


async def test_spend_up_to_stops_a_research_job_at_its_budget(jarvis, monkeypatch):  # noqa: F811
    step = claude_says(text("Still looking."), tool_call("clock__now", {}), stop_reason="tool_use")
    step.usage.input_tokens = 50_000
    plugin, sent = tasks_with(jarvis, monkeypatch, [step] * 6)
    said = []
    proc = router_processor(jarvis.manager, ConfirmGate(), said)
    proc.claude = True
    assert await proc.handle("Research laptop prices in Europe, spend up to $0.50 on this", typed=True)
    await plugin.latest.running
    assert len(sent) == 3
    assert plugin.latest.progress.status == "partial"
    assert jarvis.announced[-1].startswith("Some steps need attention. I stopped at the $0.5 you allowed")
    assert "Research laptop prices in Europe\n" in sent[0]["messages"][0]["content"]


async def test_a_running_job_asks_once_at_the_daily_limit(jarvis, monkeypatch):  # noqa: F811
    steps = [claude_says(text("Looking."), tool_call("clock__now", {}), stop_reason="tool_use")
             for _ in range(2)] + [claude_says(text("Done looking."))]
    plugin, sent = tasks_with(jarvis, monkeypatch, steps)
    jarvis.manager.app_settings.set("daily_limit", 0.01)
    asked = []

    async def ask_yes(question):
        asked.append(question["prompt"])
        await question["run"]()

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Find a monitor"})
    await plugin.latest.running
    assert len(sent) == 3 and len(asked) == 1
    assert asked[0].endswith("Today's spending limit is reached. May it go on?")


async def test_a_no_at_the_daily_limit_stops_the_job(jarvis, monkeypatch):  # noqa: F811
    steps = [claude_says(text("Looking."), tool_call("clock__now", {}), stop_reason="tool_use")
             for _ in range(3)]
    plugin, sent = tasks_with(jarvis, monkeypatch, steps)
    jarvis.manager.app_settings.set("daily_limit", 0.01)

    async def ask_yes(question):
        question["declined"]()

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Find a monitor"})
    await plugin.latest.running
    assert len(sent) == 1
    assert "limit" in jarvis.announced[-1]
