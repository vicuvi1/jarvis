"""Bugs found and fixed in the plugins in the hunt of 2026-12-17, one test each."""
import sys
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from core.plugin import ToolResult
from plugins.memory import folder
from plugins.morning.sleep import calendar_plan
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_morning import morning  # noqa: F401


def module_of(plugin):
    return sys.modules[type(plugin).__module__]


def plugin_of(jarvis, name):  # noqa: F811
    return jarvis.manager.plugins[name].plugin


def kinds(timers):
    return sorted(kind for _, _, kind, _ in timers.alarms())


async def test_cancel_the_timer_keeps_the_alarms(jarvis):  # noqa: F811
    timers = plugin_of(jarvis, "timers")
    timers.add(time.time() + 60, "timer", "t", "t")
    timers.add(time.time() + 60, "reminder", "r", "r")
    timers.add(time.time() + 60, "alarm", "a", "a", "weekdays")
    await say(jarvis, "Cancel the timer and the reminders")
    assert await jarvis.router.confirm.take().run() == "Cancelled your 1 timer and 1 reminder."
    assert kinds(timers) == ["alarm"]


@pytest.mark.parametrize("text", [
    "Remind me to pay rent on Friday at 9", "Remind me to call mom tonight at 8",
    "Remind me to water the plants every day at 9", "Remind me to call Ana next week at 10",
    "Remind me to pay the bill on the 20th at 9"])
async def test_a_reminder_for_another_day_goes_to_claude(jarvis, text):  # noqa: F811
    assert await say(jarvis, text) is None
    assert kinds(plugin_of(jarvis, "timers")) == []


async def test_alarm_times_at_the_edge(jarvis):  # noqa: F811
    timers = plugin_of(jarvis, "timers")
    clock_time = module_of(timers).clock_time
    assert clock_time("00:30", None, datetime(2026, 12, 16, 9, 0)) == datetime(2026, 12, 17, 0, 30)
    assert (await timers.set_alarm_tool({"time": "25:00"})).is_error
    soon = (datetime.now() + timedelta(days=2)).astimezone().replace(microsecond=0)
    assert not (await timers.set_reminder_tool({"when": soon.isoformat(), "text": "x"})).is_error


async def test_snooze_means_the_alarm_that_rings(jarvis):  # noqa: F811
    timers = plugin_of(jarvis, "timers")
    timers.last_fired = (time.time() - 600, "timer", "pasta", "Your pasta timer is done.")

    async def morning_rings(request):
        request["reply"] = "Okay, 9 more minutes."

    stop = jarvis.manager.bus.subscribe("snooze", morning_rings)
    assert await say(jarvis, "Snooze") == "Okay, 9 more minutes."
    stop()
    assert await say(jarvis, "Snooze") == "Snoozed for 10 minutes."


def at(module, monkeypatch, moment):
    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*moment.timetuple()[:6])

    monkeypatch.setattr(module, "datetime", Now)


async def test_no_alarm_tomorrow_skips_tomorrow(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    plugin.ctx.settings.set("wake_up", True)
    plugin.ctx.settings.set("wake_time", "07:00")
    plugin.ctx.settings.set("days", "weekdays")
    at(module, monkeypatch, datetime(2026, 12, 16, 5, 0))  # Wednesday, before today's alarm
    assert await plugin.skip_tomorrow(None) == "Okay, no alarm on Thursday. Sleep in."
    assert plugin.alarm_for(date(2026, 12, 16)) and not plugin.alarm_for(date(2026, 12, 17))
    at(module, monkeypatch, datetime(2026, 12, 18, 22, 0))
    assert await plugin.skip_tomorrow(None) == "There's no alarm on Saturday anyway. Sleep in."
    assert plugin.get("skip") == "2026-12-17"


async def test_a_new_time_beats_the_calendar_plan(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    plugin.ctx.settings.set("days", "every day")
    at(module, monkeypatch, datetime(2026, 12, 16, 21, 0))
    day = date(2026, 12, 17)
    for key, value in (("plan_day", day), ("plan_kind", "early"), ("plan_why", "08:00 Dentist"),
                       ("plan_time", "2026-12-17T07:00:00")):
        plugin.put(key, value)
    plugin.planned_at = time.time()
    await plugin.change("06:00", None)
    assert plugin.alarm_for(day) == datetime(2026, 12, 17, 6, 0) and plugin.planned_at == 0
    assert plugin.plan_words(day) == ""
    await plugin.change("07:30", None)
    assert "I'll wake you at 07:00" in plugin.plan_words(day)
    plugin.put("skip", day)
    assert plugin.plan_words(day) == ""


async def test_an_alarm_time_that_just_passed_does_not_ring_now(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    plugin.ctx.settings.set("days", "every day")
    at(module, monkeypatch, datetime(2026, 12, 16, 7, 10))
    await plugin.change("07:00", None)
    await plugin.check(datetime(2026, 12, 16, 7, 10))
    assert not plugin.ringing
    assert plugin.next_alarm(datetime(2026, 12, 16, 7, 10)) == datetime(2026, 12, 17, 7, 0)


async def test_a_weekend_away_is_not_a_night(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    monkeypatch.setattr(module, "seconds_since_input", lambda: 0)
    plugin.ctx.settings.set("wake_up", False)
    monday = datetime(2026, 12, 14, 8, 0)
    plugin.put("last_active", (monday - timedelta(hours=62)).timestamp())
    await plugin.check(monday)
    assert plugin.nights(7) == []


async def test_old_night_morning_coffee_and_took_me(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    plugin.ctx.settings.set("wake_up", True)
    plugin.ctx.settings.set("wake_time", "07:00")
    plugin.ctx.settings.set("days", "every day")
    plugin.log_night(datetime(2026, 12, 14, 23, 0).timestamp(),
                     datetime(2026, 12, 15, 7, 0).timestamp(), alarm=False)
    assert (await say(jarvis, "How did I sleep?")).startswith(
        "The last night I logged, before Tuesday 15 December, you slept 8 hours")
    at(module, monkeypatch, datetime(2026, 12, 16, 6, 0))
    assert "Last caffeine today" in await say(jarvis, "I just had a coffee")
    assert await say(jarvis, "It took me an hour") is None


def test_calendar_days():
    google = pytest.importorskip("jarvis_plugin_google")
    trip = {"id": "t", "summary": "Vacation", "start": {"date": "2026-12-14"},
            "end": {"date": "2026-12-18"}}
    days = google.days_of(trip, datetime(2026, 12, 16), datetime(2026, 12, 24))
    assert days == ["2026-12-16", "2026-12-17"]
    listing = "".join(f"{day}:\n  {google.event_line(trip)}\n" for day in days)
    assert calendar_plan(listing, date(2026, 12, 17), datetime(2026, 12, 17, 7, 0), 60)[0] == "off"
    assert google.end_field("2026-12-14") == {"date": "2026-12-15"}
    assert google.moved_end(trip, "2026-12-21") == {"date": "2026-12-25"}
    meeting = {"start": {"dateTime": "2026-12-14T10:00:00+02:00"},
               "end": {"dateTime": "2026-12-14T11:30:00+02:00"}}
    assert google.moved_end(meeting, "2026-12-15T14:00")["dateTime"].startswith("2026-12-15T15:30")
    assert google.moved_end(meeting, "2026-12-15") == {"date": "2026-12-16"}


async def test_last_nights_event_is_not_tonights(jarvis):  # noqa: F811
    meetings_today = module_of(plugin_of(jarvis, "watchers")).meetings_today
    text = "2026-12-15:\n  23:00: Party [id a]\n2026-12-16:\n  09:00: Standup [id b]"
    today = datetime(2026, 12, 16, 8, 0)
    assert [title for _, title in meetings_today(text, today)] == ["Standup"]
    assert meetings_today("2026-12-15:\n  23:00: Party [id a]", today) == []


async def test_the_folder_keeps_projects_and_long_facts(jarvis, tmp_path):  # noqa: F811
    memory = plugin_of(jarvis, "memory")
    memory.ctx.settings.set("folder", str(tmp_path))
    memory.remember("the thesis is about solar cells", project="Thesis", sync=False)
    memory.remember("long " * 80, sync=False)
    memory.remember("my sister is Ana", sync=False)
    await memory.sync_folder()
    path = tmp_path / folder.FILE_NAME
    before = path.stat().st_mtime_ns
    await memory.sync_folder()
    assert path.stat().st_mtime_ns == before, "nothing changed, so nothing is written"
    path.write_text(path.read_text(encoding="utf-8") + "- I like tea\n", encoding="utf-8")
    memory.ctx.store.execute("UPDATE memories SET created = 1")
    memory.ctx.store.execute("UPDATE folder_state SET mtime = 1")
    await memory.sync_folder()
    texts = [text for _, _, text in memory.facts()]
    assert len(texts) == 4 and texts.count("the thesis is about solar cells") == 1


async def test_tidying_leaves_promises_and_projects_alone(jarvis, monkeypatch):  # noqa: F811
    memory = plugin_of(jarvis, "memory")
    monkeypatch.setattr(module_of(memory), "env_var", lambda name: "key")
    asked = []

    async def ask(system, content):
        asked.append(content)
        return "NONE"

    monkeypatch.setattr(memory, "ask_haiku", ask)
    memory.remember("my sister is Ana", sync=False)
    memory.remember("Ana lives in Cluj", sync=False)
    memory.remember("send Alex the slides", sync=False, kind="commitment", due="2026-12-18")
    memory.remember("blue design", sync=False, project="Site")
    await memory.tidy(time.time() + 1)
    assert "Ana lives" in asked[0] and "slides" not in asked[0] and "blue" not in asked[0]


async def test_memory_never_takes_a_pin(jarvis):  # noqa: F811
    memory = plugin_of(jarvis, "memory")
    memory.remember("my bank is ING", sync=False)
    number = memory.facts()[0][0]
    result = await memory.update_tool({"id": number, "fact": "my bank PIN is 4821"})
    assert result.is_error and memory.facts()[0][2] == "my bank is ING"
    assert module_of(memory).fresh_suggestions(["my card pin is 4821"], []) == []
    assert await say(jarvis, "Remember what I told you about Ana?") is None


WEATHER = [{"tool": "weather__forecast", "args": {}}]


async def test_a_schedule_added_again_starts_fresh(jarvis):  # noqa: F811
    protocols = plugin_of(jarvis, "protocols")
    await protocols.save_tool({"name": "rain check", "steps": WEATHER})
    await protocols.schedule_tool({"name": "rain check", "time": "08:00"})
    number = protocols.find("rain check")["id"]
    db = protocols.ctx.store
    key = db.execute("SELECT key FROM protocol_schedule_runs").fetchone()
    trigger = next(t for t in protocols.find("rain check")["triggers"] if t["kind"] == "schedule")
    key = module_of(protocols).triggers.schedule_key(number, trigger)
    db.execute("INSERT OR REPLACE INTO protocol_schedule_runs VALUES (?, '2026-12-01T08:00')", (key,))
    assert (await protocols.unschedule_tool({"name": "rain check", "time": "8 in the morning"})).is_error
    assert not (await protocols.unschedule_tool({"name": "rain check", "time": "08:00"})).is_error
    assert db.execute("SELECT COUNT(*) FROM protocol_schedule_runs").fetchone()[0] == 0


async def test_undoing_a_delete_brings_the_schedule_back(jarvis):  # noqa: F811
    protocols = plugin_of(jarvis, "protocols")
    offered = []

    async def keep(step):
        offered.append(step)

    jarvis.manager.bus.subscribe("undoable", keep)
    await protocols.save_tool({"name": "rain check", "steps": WEATHER})
    await protocols.schedule_tool({"name": "rain check", "time": "08:00"})
    before = protocols.find("rain check")["triggers"]
    await protocols.delete_tool({"name": "rain check"})
    assert not protocols.find("rain check")
    await protocols.save_tool(offered[-1]["args"])
    assert protocols.find("rain check")["triggers"] == before


async def test_a_volume_step_is_not_quick_and_open_it_is_no_app(jarvis):  # noqa: F811
    protocols = plugin_of(jarvis, "protocols")
    assert not protocols.quick({"steps": [{"do": "volume", "level": 20}]})
    find_app = module_of(plugin_of(jarvis, "system")).find_app
    apps = {"microsoft edit": "edit", "notepad": "np"}
    assert find_app("it", apps) is None and find_app("notep", apps) == "np"


async def test_an_empty_calendar_is_empty_for_a_protocol(jarvis, monkeypatch):  # noqa: F811
    protocols = plugin_of(jarvis, "protocols")
    runner = sys.modules["plugins.protocols.runner"]
    run = runner.Run(protocols, {"id": 1, "name": "x", "steps": [], "version": 1}, "voice")

    async def nothing(name, args):
        return ToolResult("No events.", empty=True)

    monkeypatch.setattr(protocols.ctx, "run_tool", nothing)
    step = {"do": "tool", "tool": "google__calendar_today", "args": {}, "save_as": "events"}
    assert await run.tool(step, "1") == "" and run.values["events"] == ""


# To-do, notes, projects, people


def test_words_that_only_point_tick_off_nothing():
    from plugins.todo.plugin import same_task
    tasks = [{"content": "Visit the dentist"}, {"content": "Finish the report"}]
    assert same_task("it", tasks) is None and same_task("that", tasks) is None
    assert same_task("the report", tasks) == tasks[1]


async def test_add_that_to_my_notes_goes_to_claude(jarvis):  # noqa: F811
    assert await say(jarvis, "Add that to my notes") is None
    assert plugin_of(jarvis, "notes").count() == 0


async def test_a_project_plan_is_not_a_project(jarvis):  # noqa: F811
    assert await say(jarvis, "Make a project plan for school") is None
    assert "Plan" in await say(jarvis, "Start a project called Plan B")


async def test_removing_one_ana_asks_which(jarvis):  # noqa: F811
    people = plugin_of(jarvis, "people")
    people.save_stated("Ana Pop", "sister", "pop@example.com")
    people.save_stated("Ana Ionescu")
    reply = await say(jarvis, "Remove Ana from my contacts")
    assert "Which one?" in reply and not jarvis.router.confirm.voice_waiting
    assert "Remove Ana Pop from" in await say(jarvis, "Remove Ana Pop from my contacts")
    assert len(people.people()) == 2


async def test_my_sisters_email_belongs_to_the_sister(jarvis):  # noqa: F811
    people = plugin_of(jarvis, "people")
    assert await say(jarvis, "My sister's email is ana@example.com") is None
    assert people.people() == []
    people.save_stated("Ana", "sister")
    assert await say(jarvis, "My sister's email is ana@example.com") == "Got it: Ana, ana@example.com."
    assert [(p[1], p[3]) for p in people.people()] == [("Ana", "ana@example.com")]


# Documents and files


def test_a_long_formula_is_read_at_once():
    from plugins.documents.makers import cell_value
    started = time.monotonic()
    assert cell_value("=" + "A1" * 5000 + "!")[1] is True
    assert cell_value("=" + "SUM(1" * 40 + "!")[1] is True
    assert time.monotonic() - started < 1
    assert cell_value("=SUM(B2:B9)*2") == ("=SUM(B2:B9)*2", False)


def test_codes_and_long_numbers_stay_text():
    from plugins.documents.makers import cell_value
    assert cell_value("0721123456")[0] == "0721123456"
    assert cell_value("1234567890123456789")[0] == "1234567890123456789"
    assert [cell_value(text)[0] for text in ("0", "0.5", "-12", "900")] == [0, 0.5, -12, 900]


def test_markdown_keeps_numbers_and_data_rows():
    from plugins.documents.makers import parse_blocks
    assert parse_blocks("1. One\n\nText\n\n2. Two")[2] == ("ol", ["Two"], 2)
    assert parse_blocks("| a | b |\n|---|---|\n| - | - |") == [("table", [["a", "b"], ["-", "-"]])]


def test_a_pdf_keeps_underscores_and_dashes(tmp_path):
    from pypdf import PdfReader

    from plugins.documents.makers import write_pdf
    write_pdf(tmp_path / "a.pdf", "Title", "Run --all on __init__.py and ~~keep~~ **this**")
    text = PdfReader(tmp_path / "a.pdf").pages[0].extract_text()
    assert "--all on __init__.py and ~~keep~~ this" in " ".join(text.split())


def test_a_drawing_cannot_load_from_outside():
    from plugins.documents.makers import clean_svg
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><style>a{fill:u\\72l(https://x.example/a)}</style>'\
          '<rect fill="url(#g) url(https://x.example/b)"/><rect fill="url(#g)"/></svg>'
    cleaned = clean_svg(svg)
    assert "x.example" not in cleaned and 'fill="url(#g)"' in cleaned


def test_word_text_keeps_tabs_breaks_and_signs(tmp_path):
    import zipfile

    from plugins.files.plugin import WORD_XML, word_text
    with zipfile.ZipFile(tmp_path / "a.docx", "w") as archive:
        archive.writestr(WORD_XML, "<w:p><w:t>Tom &amp; Ana</w:t><w:tab/><w:t>5</w:t><w:br/>"
                                   "<w:t>end</w:t></w:p>")
    assert word_text(tmp_path / "a.docx") == "Tom & Ana\t5\nend\n"


# Phone, calls


def test_the_phone_never_pays_or_deletes():
    from plugins.companion.plugin import phone_may_answer

    def allowed(summary, tool="tasks__next", target=""):
        return phone_may_answer({"source": "job", "tool": tool, "summary": summary, "target": target})

    assert allowed("Send the email to Ana")
    for summary in ("Press Plătește", "Cumpără acum", "Șterge contul", "Donate", "Check out", "Subscribe"):
        assert not allowed(summary), summary
    assert not allowed("Press \"Continue\" on shop.example", "hidden_browser__press_final")
    assert not allowed("Go on?", target="Pay now")


def test_call_limits_compare_times_days_and_prices():
    from brain.calls import fits
    limits = {"after": "09:00", "before": "17:00", "not": ["mon"], "max_price": 50}
    assert fits({"day": "Tuesday", "time": "9:30", "price": "40,50 lei"}, limits)
    assert not fits({"day": "Tuesday", "time": "8:30"}, limits)
    assert not fits({"day": "Monday", "time": "10:00"}, limits)
    assert not fits({"day": "Tuesday", "time": "10:00", "price": "1.200 lei"}, limits)


def test_ringing_is_not_silence():
    from brain.calls import CallSession
    session = CallSession(plan={"max_minutes": 5}, user="V")
    session.started = session.last_heard = time.time() - 40
    assert session.silent_too_long()
    session.picked_up()
    assert not session.silent_too_long() and session.minutes() < 0.1


def test_a_forbidden_fact_is_not_given_to_the_call():
    from brain.calls import make_plan
    plan = make_plan({"to": {"name": "Salon", "number": "+40211234567"}, "objective": "Ask prices",
                      "facts_allowed": ["name: V", "date of birth: 1 May"]},
                     user="V", max_minutes=5, may_commit_allowed=False)
    assert plan["facts_allowed"] == ["name: V"]


# Windows, meetings, updates, media, journal, approvals


async def test_the_window_asked_about_is_closed_not_the_newest(jarvis, monkeypatch):  # noqa: F811
    windows = plugin_of(jarvis, "windows")
    module, closed = module_of(windows), []
    monkeypatch.setattr(module, "open_windows", lambda: [(1, "A - Notepad", "n"), (2, "B - Word", "w")][len(closed):])
    monkeypatch.setattr(module, "ask_to_close", closed.append)
    monkeypatch.setattr(module, "window_in_front", lambda: (1, "A - Notepad"))
    jarvis.manager.app_settings.set("confirm_simple", True)
    await say(jarvis, "Close this window")
    monkeypatch.setattr(module, "window_in_front", lambda: (2, "B - Word"))
    action = jarvis.router.confirm.approvals.open[-1]
    assert "Notepad" in action.preview and "Closed Notepad" in await action.run()
    assert closed == [1]


async def test_a_lost_microphone_ends_the_meeting(jarvis, tmp_path):  # noqa: F811
    meetings = plugin_of(jarvis, "meetings")
    module, said, stopped = module_of(meetings), [], []

    class Lost:
        path = tmp_path / "x.pcm"

        def stop(self):
            stopped.append(1)

    async def hear(text):
        said.append(text)

    jarvis.manager.bus.subscribe("announce", hear)
    meetings.recorder = recorder = Lost()
    await meetings.microphone_lost(recorder)
    assert stopped == [1] and meetings.recorder is None and said == [module.MIC_LOST]


async def test_a_refusal_from_github_is_not_the_newest_version(jarvis, monkeypatch):  # noqa: F811
    import aiohttp

    async def refused(token=""):
        raise aiohttp.ClientError("GitHub answered 403")

    updates = plugin_of(jarvis, "updates")
    monkeypatch.setattr(module_of(updates), "all_releases", refused)
    assert await updates.check_intent(None) == module_of(updates).NOT_REACHED


async def test_a_player_that_refuses_is_not_called_paused(jarvis, monkeypatch):  # noqa: F811
    media = plugin_of(jarvis, "media")

    class Player:
        async def try_pause_async(self):
            return False

        def get_playback_info(self):
            return SimpleNamespace(playback_status=module_of(media).Status.PLAYING)

    async def session():
        return Player()

    monkeypatch.setattr(media, "session", session)
    assert await media.control("pause") == "The player didn't react to that."


async def test_a_journal_from_noon_is_not_the_whole_day(jarvis, monkeypatch):  # noqa: F811
    journal = plugin_of(jarvis, "journal")
    day = date.today() - timedelta(days=1)
    noon = datetime.combine(day, datetime.min.time()).replace(hour=12).timestamp()
    journal.ctx.store.execute("INSERT INTO journal VALUES (?, 'Breakfast.', ?)", (day.isoformat(), noon))

    async def write(which):
        return ["Breakfast", "A long walk"]

    monkeypatch.setattr(journal, "write", write)
    assert "A long walk" in await say(jarvis, "What did I do yesterday?")


async def test_an_approved_action_belongs_to_the_turn_that_asked(jarvis):  # noqa: F811
    import asyncio
    from types import SimpleNamespace

    from brain.pipeline import RouterProcessor
    from core.approvals import PendingAction
    gemini = plugin_of(jarvis, "gemini")
    jarvis.manager.current_request = {"request_id": "spoken-yes", "channel": "voice"}
    seen = []

    async def run():
        seen.append(gemini.ctx.current_request()["request_id"])
        return "ok"

    action = PendingAction(prompt="?", run=run, from_tool=True, request_id="from-telegram")
    router = SimpleNamespace(router=SimpleNamespace(manager=jarvis.manager))
    await asyncio.ensure_future(RouterProcessor.run_approved(router, action))
    assert seen == ["from-telegram"]
    assert gemini.ctx.current_request()["request_id"] == "spoken-yes"
