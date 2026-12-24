"""The plugins for money, prices, Notion, lights, interpreting and the timetable, with stand-ins for every service."""
import json
import sys
import time
from datetime import date, datetime
from types import SimpleNamespace

import httpx
import pytest

from core.plugin import IntentMatch
from plugins.google.plugin import planned_line, repeated
from plugins.lights.plugin import good_address
from plugins.money.plugin import good_link, quick_line
from plugins.notion.plugin import blocks_of, page_id
from plugins.prices.plugin import amount, price_on
from plugins.timetable.plugin import classes_on, week_kind
from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401

LINK = "https://money.example.com/api/capture?k=secret"


def web(monkeypatch, answer):
    """Every httpx client answers with answer(request); returns the requests."""
    seen, real = [], httpx.AsyncClient

    def handle(request):
        seen.append(request)
        return answer(request)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handle), **kwargs))
    return seen


def plugin(jarvis, name):  # noqa: F811
    return jarvis.manager.plugins[name].plugin


def test_the_line_for_finance_helper():
    assert quick_line("35", " lei", "coffee.") == "35 lei coffee"
    assert quick_line("twenty five", None, "lunch yesterday") == "25 lunch yesterday"
    assert quick_line("500", "euros", "tutoring", income=True) == "500 eur tutoring +"
    assert quick_line("0", None, "nothing") is None
    assert good_link(LINK)
    assert not good_link("http://money.example.com/api/capture?k=secret")
    assert not good_link("https://money.example.com/api/capture")


@pytest.mark.parametrize("said, line", [
    ("coffee, write that down in my expenses", "35 lei coffee"),
    ("coffee. Write it down please", "35 lei coffee"),
    ("coffee yesterday and put it in my expenses", "35 lei coffee yesterday"),
    ("coffee in Finance Helper", "35 lei coffee"),
    ("a notebook to write in", "35 lei a notebook to write in"),
    ("a book on my list", "35 lei a book on my list"),
    ("in my expenses", "35 lei in my expenses"),
])
def test_the_instruction_is_not_part_of_the_expense(said, line):
    assert quick_line("35", "lei", said) == line


async def test_money_asks_before_it_writes(jarvis, monkeypatch):  # noqa: F811
    seen = web(monkeypatch, lambda request: httpx.Response(200, json={"ok": True, "saved": True, "text": "✅ 35 MDL · coffee\nSafe"}))
    assert "isn't connected yet" in await say(jarvis, "I spent 35 lei on coffee")
    monkeypatch.setattr(plugin(jarvis, "money").ctx.settings, "get", lambda key: LINK)
    assert "Write down 35 lei coffee?" in await say(jarvis, "I spent 35 lei on coffee")
    assert not seen
    assert "Saved: 35 MDL · coffee." in await confirm(jarvis)
    assert json.loads(seen[0].content)["quick"] == "35 lei coffee"


async def test_the_question_leaves_the_instruction_out(jarvis, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plugin(jarvis, "money").ctx.settings, "get", lambda key: LINK)
    answer = await say(jarvis, "I just paid 35 lei for coffee, write that down in my expenses")
    assert "Write down 35 lei coffee?" in answer


def test_time_is_not_money(jarvis):  # noqa: F811
    router = jarvis.manager
    for sentence in ("I spent 2 hours on the thesis", "log 3 hours of study"):
        assert not any(pattern.fullmatch(sentence) for intent in router.plugins["money"].intents for pattern in intent.compiled)


def test_prices_on_a_page():
    assert [amount(text) for text in ("1.299,00", "1,299.00", "1299", "12.5", "1.299", "free")] == [1299, 1299, 1299, 12.5, 1299, None]
    page = '<script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":"199.99","priceCurrency":"EUR"}}</script>'
    assert price_on(page) == (199.99, "EUR")
    assert price_on('<meta property="product:price:amount" content="49,90"><meta property="product:price:currency" content="RON">') == (49.9, "RON")
    assert price_on("<p>Only 5 left, 20% off</p>") is None


async def test_a_price_drop_is_told_once(jarvis):  # noqa: F811
    prices, now = plugin(jarvis, "prices"), [(200.0, "EUR", "Headphones")]

    async def read(url):
        return now[0]

    prices.read = read
    assert "it costs 200 EUR now" in (await prices.watch_tool({"url": "https://shop.example/x", "name": "The headphones"})).content
    later = time.time() + 86400
    now[0] = (180.0, "EUR", "Headphones")
    await prices.look(later)
    await prices.look(later + 86400)
    assert [str(text) for text in jarvis.announced] == ["The headphones is cheaper now: 180 EUR, it was 200 EUR."]
    now[0] = None
    for day in range(3, 12):
        await prices.look(later + day * 86400)
    assert "stopped watching" in jarvis.announced[-1] and len(jarvis.announced) == 2


async def test_notion_makes_one_page(jarvis, monkeypatch):  # noqa: F811
    seen = web(monkeypatch, lambda request: httpx.Response(200, json={"id": "p1"}))
    notion = plugin(jarvis, "notion")
    assert (await notion.save({"title": "Ideas", "text": "One"})).reason == "not_set_up"
    settings = {"token": "t", "page": "https://www.notion.so/me/Notes-" + "a" * 32 + "?pvs=4"}
    monkeypatch.setattr(notion.ctx.settings, "get", settings.get)
    assert page_id(settings["page"]) == "a" * 32
    result = await notion.save({"title": "Ideas", "text": "# Plan\n- one\ntwo"})
    assert result.receipt["verified"] and len(seen) == 1
    assert [block["type"] for block in blocks_of("# Plan\n- one\ntwo")] == ["heading_3", "bulleted_list_item", "paragraph"]


HOME = [{"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen light"}},
        {"entity_id": "light.bedroom", "state": "off", "attributes": {"friendly_name": "Bedroom"}},
        {"entity_id": "switch.garage_door", "state": "off", "attributes": {"friendly_name": "Garage"}},
        {"entity_id": "switch.kettle", "state": "off", "attributes": {"friendly_name": "Kettle"}}]


async def test_lights_at_once_the_rest_asks(jarvis, monkeypatch):  # noqa: F811
    seen = web(monkeypatch, lambda request: httpx.Response(200, json=HOME if request.method == "GET" else []))
    lights = plugin(jarvis, "lights")
    monkeypatch.setattr(lights.ctx.settings, "get", {"address": "http://homeassistant.local:8123", "token": "t"}.get)
    assert await say(jarvis, "Which lights are on?") == "On: Kitchen light."
    assert await say(jarvis, "Turn off the kitchen light") == "Kitchen light is off."
    assert await say(jarvis, "Dim the bedroom to 30 percent") == "Bedroom is at 30 percent."
    assert json.loads(seen[-1].content) == {"entity_id": ["light.bedroom"], "brightness_pct": 30}
    assert "garage" not in (await lights.list_tool({})).content.lower()
    assert (await lights.switch_tool({"id": "switch.garage_door", "on": True})).is_error
    risks = {tool.name: tool.risk for tool in lights.tools()}
    assert risks == {"set": "safe", "list": "safe", "switch": "confirm"}


def test_the_token_only_goes_home():
    assert good_address("http://192.168.1.20:8123") and good_address("https://home.example.com")
    assert not good_address("http://home.example.com") and not good_address("http://8.8.8.8:8123")


async def test_the_interpreter_says_and_never_does(jarvis, monkeypatch):  # noqa: F811
    module = sys.modules[type(plugin(jarvis, "interpreter")).__module__]
    interpreter, asked = plugin(jarvis, "interpreter"), []

    async def complete(messages, **kwargs):
        asked.append(messages[0]["content"])
        return SimpleNamespace(text="Unde este gara?")

    monkeypatch.setattr(module.llm, "complete", complete)
    match = IntentMatch("start interpreting", {})
    assert "Turn on English and Romanian" in await interpreter.start(match)
    jarvis.manager.app_settings.set("both_languages", True)
    said = {"text": "Where is the station?", "reply": None, "question_of": None}
    await interpreter.on_words(said)
    assert said["reply"] is None
    await interpreter.start(match)
    await interpreter.on_words(said)
    assert said["reply"] == "Unde este gara?" and asked == ["Where is the station?"]
    stop = {"text": "Stop interpreting.", "reply": None, "question_of": None}
    await interpreter.on_words(stop)
    after = {"text": "Hello", "reply": None, "question_of": None}
    await interpreter.on_words(after)
    assert stop["reply"] == "I stopped interpreting." and after["reply"] is None


CLASSES = [{"title": "Algorithms", "day": "Monday", "start": "09:00", "end": "10:30", "place": "Room 2"},
           {"title": "Physics lab", "day": "Monday", "start": "11:00", "end": "13:00", "weeks": "odd"}]


async def test_the_timetable(jarvis):  # noqa: F811
    table = plugin(jarvis, "timetable")
    assert "don't have your timetable" in await say(jarvis, "What's my next class?")
    assert (await table.save_tool({"classes": [CLASSES[0] | {"end": "08:00"}]})).is_error
    exam = {"title": "Algorithms", "date": (date.today()).isoformat(), "start": "09:00"}
    assert (await table.save_tool({"classes": CLASSES, "exams": [exam]})).content == "Saved 2 classes and 1 exams."
    assert await say(jarvis, "When is my algorithms exam?") == "Algorithms is today at 09:00."
    saved = table.data()["classes"]
    first, second = date(2027, 2, 1), date(2027, 2, 8)
    assert (week_kind(first, "2027-02-03"), week_kind(second, "2027-02-03"), week_kind(first, "")) == ("odd", "even", "")
    assert [len(classes_on(saved, day, "2027-02-01")) for day in (first, second, date(2027, 2, 2))] == [2, 1, 0]
    assert table.next_class(datetime(2027, 2, 1, 9, 30))[1]["title"] == "Physics lab"
    assert "first week of the semester" in (await table.events_tool({"until": "2027-06-04"})).content
    table.ctx.settings.set("first_week", "2027-02-01")
    events = json.loads((await table.events_tool({"until": "2099-06-04"})).content)
    assert [event.get("every_weeks") for event in events] == [1, 2, None]


async def test_a_class_is_said_once_before_it_starts(jarvis):  # noqa: F811
    table = plugin(jarvis, "timetable")
    await table.save_tool({"classes": CLASSES[:1]})
    await table.remind(datetime(2027, 2, 1, 8, 50))
    assert jarvis.announced == []
    table.ctx.settings.set("remind_minutes", 15)
    for minute in (40, 50, 51):
        await table.remind(datetime(2027, 2, 1, 8, minute))
    assert [str(text) for text in jarvis.announced] == ["Algorithms starts in 10 minutes in Room 2."]


def test_weekly_events_for_google():
    event = {"title": "Algorithms", "start": "2027-02-01T09:00", "end": "2027-02-01T10:30", "weekly_until": "2027-06-04", "every_weeks": 2}
    body = repeated(event, "Europe/Bucharest")
    assert body["recurrence"] == ["RRULE:FREQ=WEEKLY;INTERVAL=2;UNTIL=20270604T235959Z"]
    assert body["start"] == {"dateTime": "2027-02-01T09:00:00", "timeZone": "Europe/Bucharest"}
    assert planned_line(event) == "Algorithms: Mon 01 Feb 09:00-10:30, every second week until 2027-06-04"
    with pytest.raises(ValueError):
        repeated(event | {"start": "2027-02-01"}, "UTC")
