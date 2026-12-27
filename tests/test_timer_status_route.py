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
    # Round 3 / 06: was "You have no timers, reminders or alarms."; a timer question now
    # answers about timers only, still locally and without writing anything.
    assert said == ["You have no running timers."]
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


# Round 3 / 06: a timer question is answered with timers only. Before, list_intent read every
# row, so a private reminder due sooner was spoken before the answer.

NOW = 1_800_000_000.0


@pytest.fixture
def mixed(env, monkeypatch):
    """A reminder in 1 minute, a pasta timer in 4, an alarm later and a tea timer in 7."""
    from plugins.timers import plugin as timers

    monkeypatch.setattr(timers.time, "time", lambda: NOW)
    plugin = env.manager.plugins["timers"].plugin
    plugin.add(NOW + 60, "reminder", "Private appointment", "Reminder: Private appointment.")
    plugin.add(NOW + 240, "timer", "pasta timer", "Your pasta timer is done.")
    plugin.add(NOW + 7200, "alarm", "09:00 alarm", "This is your alarm.")
    plugin.add(NOW + 420, "timer", "tea timer", "Your tea timer is done.")
    return plugin


async def ask(env, text):
    processor, gate, said = processor_for(env)
    before = rows(env)
    env.ran = []
    assert await processor.handle(text, local=True) is True
    assert env.ran == ["timers.list_intent"] and rows(env) == before and gate.voice_waiting is None
    assert len(said) == 1
    return said[0]


async def test_a_timer_question_reads_only_the_timers(env, mixed):
    said = await ask(env, "How much time remains on the timer?")
    assert said == "The pasta timer has 4 minutes left; the tea timer has 7 minutes left."
    assert "Private" not in said and "alarm" not in said


async def test_one_timer_among_other_things_gets_one_direct_answer(env, mixed):
    mixed.cancel(4)
    assert await ask(env, "How long is left on my timer?") == "The pasta timer has 4 minutes left."


async def test_no_timer_says_so_even_with_a_reminder_and_an_alarm(env, mixed):
    mixed.cancel(2)
    mixed.cancel(4)
    assert await ask(env, "How much longer does my timer have?") == "You have no running timers."
    assert await ask(env, "What timers do I have?") == "You have no running timers."


async def test_a_reminder_question_reads_only_the_reminders(env, mixed):
    said = await ask(env, "What reminders do I have?")
    assert "Private appointment" in said and "pasta" not in said and "alarm" not in said
    mixed.cancel(1)
    assert await ask(env, "Do I have any reminders?") == "You have no reminders."


async def test_several_timers_lead_with_the_nearest_and_count_the_rest(env, mixed):
    mixed.add(NOW + 600, "timer", "Égg timer", "Your Égg timer is done.")
    said = await ask(env, "How much time is left?")
    assert said == ("The pasta timer has 4 minutes left. 2 more: "
                    "the tea timer has 7 minutes, the Égg timer has 10 minutes.")


async def test_labels_keep_their_letters_and_equal_times_keep_their_order(env, monkeypatch):
    from plugins.timers import plugin as timers

    monkeypatch.setattr(timers.time, "time", lambda: NOW)
    plugin = env.manager.plugins["timers"].plugin
    plugin.add(NOW + 300, "timer", "Ștefan's NASA timer", "done")
    plugin.add(NOW + 300, "timer", "Ștefan's NASA timer", "done")
    plugin.add(NOW - 1, "timer", "rice timer", "done")
    said = await ask(env, "How much time remains on my timers?")
    assert said == ("The rice timer is due now. 2 more: the Ștefan's NASA timer has 5 minutes, "
                    "the Ștefan's NASA timer has 5 minutes.")


async def test_the_general_tool_still_lists_everything(env, mixed):
    listed = (await mixed.list_tool({})).content
    assert listed.count("\n") == 3 and "Private appointment" in listed and "alarm" in listed


async def test_a_timer_question_from_the_phone_reads_only_the_timers_too(env, mixed):
    """Round 3 / 11 (V3): the phone's questions go through the same router, so what the phone shows,
    speaks or reads aloud is this sentence."""
    processor, gate, said = processor_for(env)
    before = rows(env)
    env.ran = []
    assert await processor.handle("How much time remains on the timer?", local=False) is True
    assert said == ["The pasta timer has 4 minutes left; the tea timer has 7 minutes left."]
    assert env.ran == ["timers.list_intent"] and rows(env) == before and gate.voice_waiting is None
