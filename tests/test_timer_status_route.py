"""Speed assignment 01: two timer-status paraphrases the offline exam sent to the AI
(TLE01, TLE04) are answered by the timers' own read-only list intent, without a model call.

The sentences here are new, not the exam's: the exam's score alone proves nothing about other
wordings. Near misses must stay with the AI (False from handle) or keep their own route."""
import pytest

from tests import routing_harness as harness
from tests.test_routing_phase08 import processor_for


@pytest.fixture
async def env():
    async with harness.Harness() as running:
        yield running


def rows(env):
    store = env.manager.plugins["timers"].store
    return store.execute("SELECT * FROM alarms ORDER BY id").fetchall()


STATUS = ["How much longer does my timer have?",
          "how much longer do the timers have",
          "How long does the timer have left?",
          "How much more time does my timer have left?",
          "What time remains on my timer?",
          "How much time is remaining on my timers?",
          "Jarvis, how much time remains on the timer please"]


@pytest.mark.parametrize("text", STATUS)
async def test_a_timer_status_question_is_answered_locally_and_changes_nothing(env, text):
    plugin = env.manager.plugins["timers"].plugin
    plugin.start_timer(600, "")
    before = rows(env)
    processor, gate, said = processor_for(env)
    env.ran = []
    assert await processor.handle(text, local=True) is True
    assert env.ran == ["timers.list_intent"]
    assert len(said) == 1 and said[0] == "The timer for 10 minutes has 10 minutes left."
    assert rows(env) == before and gate.voice_waiting is None


async def test_no_timer_one_timer_and_several_timers(env):
    plugin = env.manager.plugins["timers"].plugin
    processor, _, said = processor_for(env)
    assert await processor.handle("How much time remains on the timer?", local=True) is True
    assert said == ["You have no timers, reminders or alarms."]
    plugin.start_timer(300, "")
    plugin.start_timer(1200, "pasta")
    assert await processor.handle("How much longer does the timer have?", local=True) is True
    assert said[1].count("left") == 2 and "pasta" in said[1]


NOT_A_STATUS = ["How long should the timer be?",
                "How much time remains before I cancel my booking?",
                "How much longer does the download have?",
                "How much time remains on the parking meter?",
                "How long does my timer have to be for rice?",
                "How much longer does the timer have and delete it",
                "How long is left and delete it",
                "She asked \"how much time remains on the timer\" twice",
                "What time remains on my timer app subscription?"]


@pytest.mark.parametrize("text", NOT_A_STATUS)
async def test_a_near_miss_is_not_answered_by_the_timers_and_changes_nothing(env, text):
    env.manager.plugins["timers"].plugin.start_timer(600, "")
    before = rows(env)
    processor, gate, _ = processor_for(env)
    env.ran = []
    assert await processor.handle(text, local=True) is False
    assert env.ran == [] and rows(env) == before and gate.voice_waiting is None


async def test_setting_a_timer_still_sets_one(env):
    processor, _, _ = processor_for(env)
    env.ran = []
    assert await processor.handle("Set a timer for ten minutes", local=True) is True
    assert env.ran == ["timers.timer_intent"] and len(rows(env)) == 1
