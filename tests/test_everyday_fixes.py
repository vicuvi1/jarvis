"""Bugs found by the study of the everyday plugins (timers, morning, google, todo, money, lights, notion,
people, habits, notes, media, journal), each with the sentence or case that went wrong."""
import re
import sys
import time
from datetime import datetime, timedelta

import httpx

from plugins.money.plugin import quick_line
from plugins.notion.plugin import page_id
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_morning import morning  # noqa: F401
from tests.test_new_plugins import web


def plugin_of(jarvis, name):  # noqa: F811
    return jarvis.manager.plugins[name].plugin


async def test_wake_me_in_two_hours_is_an_alarm_that_wakes_the_pc(jarvis):  # noqa: F811
    timers = plugin_of(jarvis, "timers")
    woken = []
    jarvis.manager.bus.subscribe("wake_at", woken.append)
    reply = await say(jarvis, "Wake me up in 2 hours")
    assert reply.startswith("Alarm set for ") and reply.endswith("in 2 hours.")
    [(_, due, kind, _)] = timers.alarms()
    assert kind == "alarm" and abs(due - time.time() - 7200) < 5
    await timers.send_next_alarm()
    assert woken[-1] == due
    assert (await say(jarvis, "Wake me in an hour and a half")).endswith("in 1 hour 30 minutes.")


async def test_a_length_we_cannot_read_goes_to_claude(jarvis):  # noqa: F811
    timers = plugin_of(jarvis, "timers")
    assert await say(jarvis, "Set a timer for half an hour") == "Timer set for 30 minutes."
    assert await say(jarvis, "Set a timer for a few minutes") is None
    assert await say(jarvis, "Set a timer for one hundred seconds") is None
    assert await say(jarvis, "Remind me in a few minutes to call mom") is None
    assert await say(jarvis, "Remind me at 25 to call mom") is None
    assert await say(jarvis, "Set an alarm for 25") is None
    assert len(timers.alarms()) == 1


async def test_until_six_is_a_time_not_the_sixth(jarvis, morning):  # noqa: F811
    assert await say(jarvis, "I'm not home until 6") is None
    assert await say(jarvis, "I'm away until 8 pm") is None
    assert not plugin_of(jarvis, "morning").get("away_until")
    assert (await say(jarvis, "I'm away until the 6th")).startswith("Okay, no alarm")
    assert plugin_of(jarvis, "morning").get("away_until")


async def test_a_bad_event_stops_add_many_before_anything_is_added(jarvis):  # noqa: F811
    google = plugin_of(jarvis, "google")
    inserted = []

    class Events:
        def list(self, **kwargs):
            return Request({"timeZone": "Europe/Chisinau", "items": []})

        def insert(self, calendarId, body):
            inserted.append(body["summary"])
            return Request({"id": f"e{len(inserted)}"})

        def get(self, **kwargs):
            return Request({"id": kwargs["eventId"], "status": "confirmed"})

    class Request:
        def __init__(self, result):
            self.result = result

        def execute(self):
            return self.result

    class Api:
        def events(self):
            return Events()

    async def service(*args, **kwargs):
        return Api()

    google.service = service
    weekly = {"start": "2027-02-01T09:00", "end": "2027-02-01T10:30", "weekly_until": "2027-06-04"}
    result = await google.calendar_add_many({"events": [
        {"title": "Algorithms", **weekly},
        {"title": "Sports day", "start": "2027-02-03", "end": "2027-02-03", "weekly_until": "2027-06-04"}]})
    assert result.is_error and result.content.startswith("Nothing was added") and inserted == []
    result = await google.calendar_add_many({"events": [{"title": "Algorithms", **weekly}, {"title": "Databases", **weekly}]})
    assert result.content == "Added 2 events." and inserted == ["Algorithms", "Databases"]


async def test_a_task_that_was_added_is_never_reported_as_failed(jarvis):  # noqa: F811
    todo = plugin_of(jarvis, "todo")
    failure = sys.modules[type(todo).__module__].TodoistError
    posts = []

    async def call(method, path, **options):
        if method == "POST":
            posts.append(path)
            return {"id": "abc", "content": "Call the bank"}
        raise failure("I can't reach Todoist right now.")

    todo.call = call
    result = await todo.add_tool({"task": "Call the bank"})
    assert len(posts) == 1 and not result.is_error and result.content.startswith("Added: ")
    assert result.receipt["verified"] is False


async def test_fifteen_hundred_with_a_comma(jarvis):  # noqa: F811
    assert quick_line("1,500", " lei", "rent") == "1500 lei rent"
    assert quick_line("12,345,678", None, "a flat") == "12345678 a flat"
    assert quick_line("3,5", " lei", "bread") == "3.5 lei bread"
    money = plugin_of(jarvis, "money")
    money.not_ready = lambda: None
    assert await say(jarvis, "I spent 1,500 lei on rent") == "Write down 1500 lei rent? Say yes or no."


HOME = [{"entity_id": "light.kitchen", "state": "off", "attributes": {"friendly_name": "Kitchen"}},
        {"entity_id": "light.outdoor", "state": "off", "attributes": {"friendly_name": "Outdoor lamp"}},
        {"entity_id": "light.front_door", "state": "off", "attributes": {"friendly_name": "Front door light"}},
        {"entity_id": "switch.unlock_gate", "state": "off", "attributes": {"friendly_name": "Unlock"}}]


async def test_the_light_without_a_name_and_the_outdoor_lamp(jarvis, monkeypatch):  # noqa: F811
    web(monkeypatch, lambda request: httpx.Response(200, json=HOME if request.method == "GET" else []))
    lights = plugin_of(jarvis, "lights")
    monkeypatch.setattr(lights.ctx.settings, "get", {"address": "http://homeassistant.local:8123", "token": "t"}.get)
    assert await say(jarvis, "Turn on the light") == "All lights are on."
    assert await say(jarvis, "Turn the lamp off") == "All lights are off."
    assert await say(jarvis, "Set the lights to 50 percent") == "All lights are at 50 percent."
    assert await say(jarvis, "Dim the lights to 30 percent") == "All lights are at 30 percent."
    assert await say(jarvis, "Turn on the outdoor light") == "Outdoor lamp is on."
    assert (await say(jarvis, "Turn on the hallway light")).startswith("I found no light called hallway.")
    listed = (await lights.list_tool({})).content.lower()
    assert "outdoor lamp" in listed and "door light" not in listed and "unlock" not in listed


def test_a_notion_title_that_ends_in_hex_letters():
    real = "0123456789abcdef0123456789abcdef"
    assert page_id(f"https://www.notion.so/Journal-2026-{real}") == real
    assert page_id(f"https://www.notion.so/me/Cafe-feed-{real}?pvs=4") == real
    assert page_id("https://www.notion.so/me/01234567-89ab-cdef-0123-456789abcdef") == real
    assert page_id(real) == real
    assert page_id("https://www.notion.so/me/Notes") is None


async def test_a_phrase_is_not_a_person_and_bed_is_not_a_habit(jarvis):  # noqa: F811
    people = plugin_of(jarvis, "people")
    assert await say(jarvis, "Coffee is my best friend") is None
    assert await say(jarvis, "Time is my boss") is None
    assert people.people() == []
    assert await say(jarvis, "Mihai's email is mihai@firm.ro") == "Got it: Mihai, mihai@firm.ro."
    assert await say(jarvis, "Mihai is my boss") == "Got it: Mihai is your boss."
    habits = plugin_of(jarvis, "habits")
    habits.add("read before bed", 7)
    habits.add("evening gym", 7)
    assert await say(jarvis, "I went to bed") is None
    assert (await say(jarvis, "I went to the gym")).startswith("Nice. Evening gym")


async def test_take_a_note_of_this_is_for_claude(jarvis):  # noqa: F811
    notes = plugin_of(jarvis, "notes")
    assert await say(jarvis, "Take a note of this") is None
    assert notes.count() == 0
    assert await say(jarvis, "Note: buy milk") == "Noted."


def test_continue_and_go_back_alone_are_not_for_the_music():
    from plugins.media.plugin import MediaPlugin

    patterns = [pattern for intent in MediaPlugin.__new__(MediaPlugin).intents() for pattern in intent.patterns]

    def caught(text):
        return any(re.fullmatch(pattern, text, re.IGNORECASE) for pattern in patterns)

    assert not caught("continue") and not caught("go back")
    assert caught("continue the music") and caught("go back one song") and caught("resume") and caught("previous")


async def test_the_evening_journal_tries_again_when_claude_was_not_there(jarvis, monkeypatch):  # noqa: F811
    journal = plugin_of(jarvis, "journal")
    module = sys.modules[type(journal).__module__]
    monkeypatch.setattr(journal.ctx.settings, "get", {"evening_journal": True, "evening_hour": 21}.get)
    answers = [None, ["Planned the trip"]]
    asked = []

    async def write(day):
        asked.append(day)
        return answers.pop(0)

    journal.write = write
    evening = datetime.now().replace(hour=22, minute=0)

    def done():
        return journal.ctx.store.execute("SELECT COUNT(*) FROM evenings").fetchone()[0]

    await journal.evening(evening)
    assert len(asked) == 1 and done() == 0
    await journal.evening(evening + timedelta(minutes=1))
    assert len(asked) == 1
    monkeypatch.setattr(module.time, "time", lambda: journal.try_again_at + 1)
    await journal.evening(evening + timedelta(minutes=11))
    assert len(asked) == 2 and done() == 1
    await journal.evening(evening + timedelta(minutes=30))
    assert len(asked) == 2
