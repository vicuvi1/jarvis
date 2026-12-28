"""Phase 08: common requests answered without the AI, and without misrouting near misses.

The corpus (tests/fixtures/routing_corpus.json) runs through the real RouterProcessor with every
plugin loaded and fakes for the speakers, the media player and the database
(tests/routing_harness.py). Counters prove which route ran and that nothing ran twice."""
from collections import Counter

import pytest

from brain import romanian
from brain.confirm import ConfirmGate
from brain.pipeline import RouterProcessor
from brain.router import Router
from tests import routing_harness as harness

INTENTS = ("clock_time", "clock_date", "timer_set", "timer_left", "volume")


@pytest.fixture
async def env():
    async with harness.Harness() as running:
        yield running


def processor_for(env):
    gate, said = ConfirmGate(), []
    processor = RouterProcessor(Router(env.manager, gate), gate, said.append)

    async def push_frame(frame, direction=None):
        return None

    processor.push_frame = push_frame
    return processor, gate, said


def test_the_corpus_has_enough_examples_per_intent():
    corpus = harness.load_corpus()
    items = corpus["items"]
    assert len({item["id"] for item in items}) == len(items)
    count = Counter((item["split"], item["intent"], item["kind"]) for item in items)
    for intent in INTENTS:
        assert count["dev", intent, "positive"] >= 5
        assert count["dev", intent, "near_miss"] >= 5
        assert count["dev", intent, "ambiguous"] == 2
        assert count["eval", intent, "positive"] >= 3
        assert count["eval", intent, "near_miss"] >= 3
        assert count["eval", intent, "ambiguous"] == 2
        assert any(item["language"] == "ro" for item in items if item["intent"] == intent)
    notes = " ".join(item["notes"] for item in items)
    for kind in ("politeness", "punctuation", "negation", "spoken number", "quoted command"):
        assert kind in notes
    assert count["dev", "compound", "safety"] >= 8


async def test_every_development_sentence_takes_its_route_and_target():
    corpus = harness.load_corpus()
    results = await harness.run_corpus(corpus, "dev")
    table = harness.summary(corpus, results)
    failed = sorted(name for row in table.values() for name in row["failed"])
    assert failed == []
    assert all(row["false_action"] == 0 for row in table.values())


async def test_no_near_miss_or_ambiguous_sentence_changes_or_asks_anything():
    """Both splits, the reserved evaluation sentences included."""
    corpus = harness.load_corpus()
    items = {item["id"]: item for item in corpus["items"]}
    results = await harness.run_corpus(corpus, "all")
    for result in results:
        item = items[result["id"]]
        verdict = harness.judge(item, result)
        assert not verdict["false_action"], item["id"]
        if item["kind"] in ("near_miss", "ambiguous"):
            assert harness.mutations(result) == 0 and result["route"] != "confirm", item["id"]


async def test_new_positives_run_exactly_once(env):
    for text, seconds in (("Put a timer on for 10 minutes.", 600),
                          ("Set a timer for 1 hour and 30 minutes", 5400),
                          ("Set a timer for an hour and a half", 5400),
                          ("Set a timer for 2 minutes and 30 seconds", 150)):
        processor, gate, _ = processor_for(env)
        before = len(env.timers())
        env.ran = []
        assert await processor.handle(text, local=True) is True
        assert env.ran == ["timers.timer_intent"]
        assert len(env.timers()) == before + 1
        assert gate.voice_waiting is None


async def test_a_wrong_order_of_lengths_goes_to_the_ai_without_a_timer(env):
    processor, _, _ = processor_for(env)
    before = len(env.timers())
    assert await processor.handle("Set a timer for 10 minutes and 5 minutes", local=True) is False
    assert len(env.timers()) == before


@pytest.mark.parametrize("text, level", [("Can you turn the volume up?", 60),
                                         ("Turn up the volume please", 60),
                                         ("Set the volume to thirty", 30),
                                         ("Turn the volume to 40", 40),
                                         ("Turn it down a little", 40),
                                         ("Jarvis, volume down", 40)])
async def test_polite_volume_requests_still_ask_and_run_once_after_the_yes(env, text, level):
    env.fakes.reset({"volume": 50})
    processor, _, said = processor_for(env)
    assert await processor.handle(text, local=True) is True
    assert said == [f"Set the volume to {level} percent? Say yes or no."]
    assert env.fakes.speakers.writes == 0
    assert await processor.handle("Yes.", local=True) is True
    assert env.fakes.speakers.writes == 1
    assert round(env.fakes.speakers.level * 100) == level
    await processor.handle("Yes.", local=True)
    assert env.fakes.speakers.writes == 1


async def test_stop_talking_is_not_stop_the_timer(env):
    processor, gate, _ = processor_for(env)
    await processor.handle("Set a timer for 5 minutes", local=True)
    timers = len(env.timers())
    handled = []
    processor.on_handled = lambda kind, detail: handled.append(kind)
    assert await processor.handle("Stop talking", local=True) is True
    assert handled == ["stop"] and gate.voice_waiting is None and len(env.timers()) == timers
    for text in ("Stop the timer", "Can you stop the timer?"):
        processor, gate, _ = processor_for(env)
        assert await processor.handle(text, local=True) is True
        assert gate.voice_waiting.tool == "timers__cancel_all_intent"
        assert len(env.timers()) == timers
    assert await processor.handle("Yes", local=True) is True
    assert len(env.timers()) == 0


async def test_tell_me_the_volume_reads_and_turn_it_up_asks(env):
    env.manager.app_settings.set("confirm_simple", True)
    env.fakes.reset({"volume": 50})
    processor, gate, said = processor_for(env)
    env.ran = []
    assert await processor.handle("Tell me the volume", local=True) is True
    assert said == ["The volume is 50 percent."] and env.ran == ["system.say_volume"]
    assert gate.voice_waiting is None and env.fakes.speakers.writes == 0
    assert await processor.handle("Turn it up", local=True) is True
    assert gate.voice_waiting.tool == "system__apply_volume"
    assert env.fakes.speakers.writes == 0
    processor, gate, said = processor_for(env)
    assert await processor.handle("Tell me the volume and turn it up", local=True) is False
    assert gate.voice_waiting is None and env.fakes.speakers.writes == 0


@pytest.mark.parametrize("text", ['Say "set a timer for 5 minutes"', 'What does "volume up" mean?',
                                  'How do I say "what time is it" in French?',
                                  'Is "pause the music" a command?'])
async def test_a_quoted_command_inside_a_question_runs_nothing(env, text):
    processor, gate, _ = processor_for(env)
    timers = len(env.timers())
    env.ran = []
    assert await processor.handle(text, local=True) is False
    assert env.ran == [] and gate.voice_waiting is None
    assert len(env.timers()) == timers and env.fakes.media == []


@pytest.mark.parametrize("text", ["No, don't turn it up", "Please don't turn the volume up",
                                  "Okay, don't mute", "Can you not mute?",
                                  "Next song and turn up the volume please"])
async def test_negations_and_compounds_with_volume_never_ask_or_change(env, text):
    env.fakes.reset({"volume": 50})
    processor, gate, _ = processor_for(env)
    assert await processor.handle(text, local=True) is False
    assert gate.voice_waiting is None
    assert env.fakes.speakers.writes == 0 and env.fakes.media == []


async def test_a_compound_runs_each_part_once_and_never_falls_back_after_an_action(env):
    processor, _, said = processor_for(env)
    assert await processor.handle("Pause the music and next song", local=True) is True
    assert env.fakes.media == ["pause", "next"]
    media = env.manager.plugins["media"].plugin
    calls = []

    async def first_declines(action):
        calls.append(action)
        return None if action == "pause" else "Next."

    media.control = first_declines
    processor, _, _ = processor_for(env)
    assert await processor.handle("Pause the music and next song", local=True) is False
    assert calls == ["pause"]

    async def second_declines(action):
        calls.append(action)
        return None if action == "next" else "Paused."

    calls.clear()
    media.control = second_declines
    processor, _, said = processor_for(env)
    assert await processor.handle("Pause the music and next song", local=True) is True
    assert calls == ["pause", "next"] and said == ["Paused."]


async def test_a_repaired_compound_runs_each_part_once(env):
    processor, _, _ = processor_for(env)
    assert await processor.handle("No, I meant pause the music and next song", local=True) is True
    assert env.fakes.media == ["pause", "next"]


def test_romanian_patterns_never_catch_the_english_corpus():
    for item in harness.load_corpus()["items"]:
        if item["language"] == "en":
            assert romanian.translate(item["text"]) is None, item["id"]
            assert romanian.time_or_date(item["text"]) is None, item["id"]


def test_the_table_shows_every_denominator():
    corpus = {"items": [
        {"id": "A", "intent": "x", "kind": "positive", "expect": {"route": "instant"}},
        {"id": "B", "intent": "x", "kind": "near_miss", "expect": {"route": "ai"}}]}
    results = [{"id": "A", "route": "ai", "plugin": "", "handlers": [], "tool": "", "question": "",
                "timers_added": [], "speaker_writes": 0, "media_calls": [], "routing_ms": 0.2,
                "tool_ms": 0.0},
               {"id": "B", "route": "instant", "plugin": "p", "handlers": ["p.h"], "tool": "",
                "question": "", "timers_added": [1], "speaker_writes": 0, "media_calls": [],
                "routing_ms": 0.3, "tool_ms": 0.1}]
    table = harness.summary(corpus, results)
    assert table["x"]["unneeded_model"] == 1 and table["x"]["false_action"] == 1
    assert table["x"]["wrongly_local"] == 1 and table["x"]["failed"] == ["A", "B"]
    text = harness.format_table(table)
    assert "| x | 0/2 | 0/1 | 1/2 | 0/2 | 1/2 | 1/2 | 1/2 |" in text
