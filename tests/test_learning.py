"""Learning by itself: a tidy memory, requests that repeat every day, and mistakes that repeat."""
import time
from datetime import datetime, timedelta

from core.mistakes import repeated
from plugins.memory.plugin import groups_in_reply
from plugins.routines.plugin import repeated_requests
from tests.test_first_plugins import jarvis  # noqa: F401


def at(days_ago: int, hour: int, minute: int = 0) -> float:
    day = datetime.now() - timedelta(days=days_ago)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()


def test_reads_groups_and_ignores_what_makes_no_sense():
    reply = ("3,7: my sister Ana lives in Cluj.\n[1], [2]: I like tea\n5: alone\n"
             "7,8: used twice\n90,91: unknown ids\nNONE")
    assert groups_in_reply(reply, {1, 2, 3, 5, 7, 8}) == [
        ([3, 7], "my sister Ana lives in Cluj"), ([1, 2], "I like tea")]


async def test_tidying_merges_facts_and_can_be_put_back(jarvis, monkeypatch):  # noqa: F811
    memory, sent = jarvis.manager.plugins["memory"].plugin, []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    for fact in ("my sister is Ana", "I work at X", "Ana lives in Cluj"):
        memory.remember(fact)

    async def ask_haiku(system, content):
        sent.append(content)
        return "1,3: my sister Ana lives in Cluj"

    memory.ask_haiku = ask_haiku
    await memory.tidy(time.time() + 1)
    assert [text for _, _, text in memory.facts()] == ["I work at X", "my sister Ana lives in Cluj"]
    change = memory.tidied()[0]
    assert change["was"] == ["my sister is Ana", "Ana lives in Cluj"]
    await memory.tidy(time.time() + 2)
    assert len(sent) == 1
    memory.put_back(change["id"])
    assert [text for _, _, text in memory.facts()] == [
        "my sister is Ana", "I work at X", "Ana lives in Cluj"]
    assert memory.tidied() == []


def test_finds_what_is_asked_at_the_same_time_every_day():
    messages = [(at(3, 8, 5), "What's the weather?"), (at(2, 8, 20), "what's the weather"),
                (at(1, 8, 0), "What's the weather?"),
                (at(3, 9), "Open Spotify"), (at(2, 14), "Open Spotify"), (at(1, 20), "Open Spotify"),
                (at(3, 8), "Okay"), (at(2, 8), "Okay"), (at(1, 8), "Okay")]
    assert repeated_requests(sorted(messages)) == [("what's the weather", at(1, 8, 0))]


async def test_a_daily_request_is_offered_once_and_can_be_scheduled(jarvis):  # noqa: F811
    routines, asked = jarvis.manager.plugins["routines"].plugin, []
    now = time.time()
    said = [(now - days * 86400, "What's the weather?") for days in (3, 2, 1, 0)]
    routines.ctx.user_messages = lambda since: said
    await routines.offer_habit(now)
    assert "what's the weather" in jarvis.announced[-1]
    assert '"ask"' in routines.prompt_context()
    count = len(jarvis.announced)
    await routines.offer_habit(now + 2 * 86400)
    assert len(jarvis.announced) == count

    async def on_ask(text):
        asked.append(text)

    jarvis.manager.bus.subscribe("ask", on_ask)
    soon = datetime.now()
    result = await routines.schedule_tool(
        {"kind": "ask", "what": "What's the weather?", "time": f"{soon:%H:%M}"})
    assert not result.is_error
    await routines.run_due(soon)
    await routines.run_due(soon)
    assert asked == ["What's the weather?"]


def wrong(db, said: str, turn: int, kind="You corrected it", by="Claude"):
    db.execute("INSERT INTO mistakes (ts, turn_id, kind, detail, said, answered_by, actions) "
               "VALUES (?, ?, ?, '', ?, ?, '[]')", (time.time(), turn, kind, said, by))


async def test_a_mistake_made_twice_is_asked_about_once(jarvis):  # noqa: F811
    db, mistakes = jarvis.manager.db, jarvis.manager.plugins["mistakes"].plugin
    wrong(db, "Open the helper", 1)
    wrong(db, "Next song", 2, "You repeated it", "instant: media")
    wrong(db, "Next song", 3, "You repeated it", "instant: media")
    assert repeated(db, 0) == []
    wrong(db, "Open the helper.", 4)
    await mistakes.ask_about_repeated(time.time())
    assert "Open the helper" in jarvis.announced[-1] and "mistakes__learn" in mistakes.prompt_context()
    count = len(jarvis.announced)
    await mistakes.ask_about_repeated(time.time() + 2 * 86400)
    assert len(jarvis.announced) == count
