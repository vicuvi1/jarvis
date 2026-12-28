"""The mistakes database, the lessons, and the actions that now check their own work."""
import asyncio
import json
import sys
import time
from types import SimpleNamespace

import pytest

from core.db import connect
from core.mistakes import collect, counts, report, review
from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401
from tests.test_plugins_more import FakeMediaSession, use_fake_weather, use_media_session


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


def add_turn(db, ago: float, text: str, reply: str, actions=()):
    db.execute("INSERT INTO turns (ts, how, text, reply, answered_by, actions) "
               "VALUES (?, 'voice', ?, ?, 'Claude', ?)",
               (time.time() - ago, text, reply, json.dumps(list(actions))))


# ---------- the database ----------

def test_mistakes_are_saved_once_and_reported_by_kind(db):
    add_turn(db, 1000, "What time is it?", "It's ten.")
    add_turn(db, 900, "Open my money app", "I can't find that app.", [
        {"id": "1", "name": "system__open_app", "args": {"name": "money app"}, "status": "error",
         "detail": "no app"}])
    add_turn(db, 890, "No, I meant Excel", "Excel is open.")
    assert dict(counts(db)) == {"Action failed": 1, "Couldn't do it": 1, "You corrected it": 1}
    collect(db)
    assert sum(count for _, count in counts(db)) == 3
    text = report(db, ["When the user says money app, open Excel"])
    assert "## Went wrong: Action failed: 1" in text and "you said: Open my money app" in text
    assert 'system__open_app {"name": "money app"} (error)' in text
    assert "- When the user says money app, open Excel" in text


def test_a_turn_waits_until_the_user_had_time_to_react(db):
    add_turn(db, 20, "Open my money app", "I can't find that app.")
    assert counts(db) == []
    collect(db, now=time.time() + 200)
    assert counts(db) == [("Couldn't do it", 1)]


def test_after_a_review_only_new_mistakes_are_reported(db):
    add_turn(db, 900, "Open A", "I can't open that.")
    collect(db)
    assert review(db) == 1
    assert "Nothing new." in report(db)
    add_turn(db, 600, "Open B", "I can't open that.")
    assert "Open B" in report(db) and "Open A" not in report(db)
    assert db.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 2


async def test_what_could_be_better_is_recorded_too(jarvis):  # noqa: F811
    db = jarvis.manager.db
    used = {"id": "1", "args": {}, "status": "ok"}
    add_turn(db, 900, "Skip forward a bit", "Done.", [used | {"name": "media__control"}])
    add_turn(db, 800, "Who won the match?", "They did.", [used | {"name": "web__search"}])
    assert await say(jarvis, "I wish you could call a taxi.") == "Good idea, I wrote it down."
    await jarvis.manager.run_safe_tool("mistakes__note_improvement", {
        "said": "read my WhatsApp", "idea": "A WhatsApp plugin"})
    assert dict(counts(db)) == {"Idea": 2, "Could be instant": 1}
    text = report(db)
    assert "## To improve: Idea: 2" in text and "A WhatsApp plugin" in text
    assert "Claude only had to call media__control." in text
    assert (await say(jarvis, "What mistakes did you make?")).startswith("None")
    assert (await say(jarvis, "What can be improved?")).startswith("I wrote down 2 ideas, and 1")


# ---------- lessons ----------

async def test_a_lesson_is_saved_only_after_a_yes_and_claude_sees_it(jarvis):  # noqa: F811
    lesson = {"lesson": "When the user says later, do not set a timer."}
    assert (await jarvis.manager.run_safe_tool("mistakes__learn", lesson)).is_error
    assert "mistakes" not in await jarvis.manager.prompt_context()
    await jarvis.manager.run_tool("mistakes__learn", lesson)
    assert "[1] When the user says later" in (await jarvis.manager.prompt_context())["mistakes"]
    assert "do not set a timer" in await say(jarvis, "What did you learn?")
    await jarvis.manager.run_tool("mistakes__forget_lesson", {"id": 1})
    assert "mistakes" not in await jarvis.manager.prompt_context()


async def test_what_mistakes_did_you_make(jarvis):  # noqa: F811
    assert (await say(jarvis, "What mistakes did you make?")).startswith("None")
    add_turn(jarvis.manager.db, 900, "Open A", "I can't open that.")
    assert "couldn't do it, 1" in await say(jarvis, "What mistakes did you make?")


# ---------- everyday commands ----------

async def test_two_commands_in_one_sentence(jarvis, monkeypatch):  # noqa: F811
    session = FakeMediaSession()
    use_media_session(jarvis, monkeypatch, session)
    monkeypatch.setattr(FakeSpeakers, "level", 0.5)
    assert (await say(jarvis, "Next one and pause.")).startswith("Next one.")
    assert session.calls == ["try_skip_next_async", "try_pause_async"]
    assert await say(jarvis, "Next one and volume down.") is None
    assert session.calls == ["try_skip_next_async", "try_pause_async"]
    assert FakeSpeakers.level == 0.5 and jarvis.gate.pending is None
    assert await say(jarvis, "Next song and tell me a joke") is None
    assert session.calls == ["try_skip_next_async", "try_pause_async"]


async def test_small_words_around_a_command(jarvis, monkeypatch):  # noqa: F811
    session = FakeMediaSession()
    use_media_session(jarvis, monkeypatch, session)
    for text in ("Uh, next one please", "Change the music", "Okay, one more.", "Can you skip this"):
        assert await say(jarvis, text) == "Next one.", text
    assert await say(jarvis, "Okay, close it") is None


async def test_next_one_without_music_goes_to_claude(jarvis, monkeypatch):  # noqa: F811
    use_media_session(jarvis, monkeypatch, None)
    assert await say(jarvis, "Next one") is None


# ---------- songs ----------

def use_youtube(jarvis, monkeypatch, sessions, urls=("https://www.youtube.com/watch?v=abcdefghijk",)):  # noqa: F811
    """Claude's search finds these addresses; the media session goes through `sessions`."""
    module = sys.modules["jarvis_plugin_media"]
    plugin = jarvis.manager.plugins["media"].plugin
    opened, searches = [], []

    async def create(**request):
        searches.append(request["messages"][0]["content"])
        results = [SimpleNamespace(url=url, title="Get Lucky (Official) - YouTube") for url in urls]
        return SimpleNamespace(model="claude-haiku-5-5", stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1), content=[
            SimpleNamespace(type="text"),
            SimpleNamespace(type="web_search_tool_result", content=results)])

    async def session():
        return sessions.pop(0) if len(sessions) > 1 else sessions[0]

    use_media_session(jarvis, monkeypatch, None)
    monkeypatch.setattr(plugin, "session", session)
    monkeypatch.setattr(plugin, "client", SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(module, "CHECK_EVERY_SECS", 0.01)
    monkeypatch.setattr(module, "STARTS_WITHIN_SECS", 0.05)
    monkeypatch.setattr(module.webbrowser, "open", opened.append)
    return opened, searches


async def test_a_song_is_opened_and_checked_and_found_once(jarvis, monkeypatch):  # noqa: F811
    playing = FakeMediaSession(title="Get Lucky (Official)")
    opened, searches = use_youtube(jarvis, monkeypatch, [None, playing])
    assert await say(jarvis, "Play get lucky on YouTube") == "Playing get lucky."
    assert await say(jarvis, "Play Get Lucky on YouTube.") == "Playing Get Lucky."
    assert opened == ["https://www.youtube.com/watch?v=abcdefghijk"] * 2
    assert len(searches) == 1


async def test_a_song_that_does_not_start_is_not_called_playing(jarvis, monkeypatch):  # noqa: F811
    stopped = FakeMediaSession(title="Get Lucky (Official)", status="paused", reacts=False)
    use_youtube(jarvis, monkeypatch, [None, stopped])
    result = await jarvis.manager.run_tool("media__play_song", {"query": "get lucky"})
    assert result.is_error and "isn't playing yet" in result.content
    assert "try_play_async" in stopped.calls


async def test_a_song_opens_when_windows_media_controls_are_stuck(jarvis, monkeypatch):  # noqa: F811
    opened, _ = use_youtube(jarvis, monkeypatch, [None])

    async def stuck():
        raise TimeoutError

    monkeypatch.setattr(jarvis.manager.plugins["media"].plugin, "session", stuck)
    result = await jarvis.manager.run_tool("media__play_song", {"query": "get lucky"})
    assert opened == ["https://www.youtube.com/watch?v=abcdefghijk"]
    assert result.is_error and "isn't telling me if it plays" in result.content


async def test_a_windows_call_that_never_ends_is_given_up(jarvis):  # noqa: F811
    """Like winrt: the first cancel only asks Windows, and goes on waiting for its answer."""
    given_up = []

    async def stuck():
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                given_up.append(True)
                raise

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(sys.modules["jarvis_plugin_media"].within(stuck(), 0.01), timeout=2)
    await asyncio.sleep(0)
    assert given_up == [True]


async def test_only_real_youtube_videos_are_opened(jarvis, monkeypatch):  # noqa: F811
    opened, _ = use_youtube(jarvis, monkeypatch, [None], urls=(
        "https://www.youtube.com/@daftpunk", "https://evil.example/watch?v=abcdefghijk"))
    assert "couldn't find" in await say(jarvis, "Play get lucky on YouTube")
    assert opened == []


# ---------- apps ----------

@pytest.fixture
def apps(jarvis, monkeypatch):  # noqa: F811
    """Starting an app opens its window (unless `shows` is off); `fronted` are the windows
    brought to the front, when Windows `allows` it."""
    module = sys.modules["jarvis_plugin_system"]
    fake = SimpleNamespace(started=[], windows=[], fronted=[], allows=True, shows=True, sites=[])

    def start(path):
        fake.started.append(path)
        if fake.shows:
            fake.windows.append((len(fake.windows) + 1, "Untitled - Notepad", "notepad"))

    def to_front(window):
        fake.fronted.append(window)
        return fake.allows

    monkeypatch.setattr(module.os, "startfile", start)
    monkeypatch.setattr(module, "open_windows", lambda: list(fake.windows))
    monkeypatch.setattr(module, "WINDOW_WITHIN_SECS", 0.5)
    monkeypatch.setattr(module.webbrowser, "open", fake.sites.append)
    monkeypatch.setattr("plugins.windows.plugin.bring_to_front", to_front)
    return fake


async def test_the_answer_says_whether_the_window_is_in_front(jarvis, apps):  # noqa: F811
    result = await jarvis.manager.run_tool("system__open_app", {"name": "notepad"})
    assert result.content == "Notepad is open and in front." and apps.fronted == [1]
    apps.allows = False
    result = await jarvis.manager.run_tool("system__open_app", {"name": "notepad"})
    assert "behind another window" in result.content
    apps.shows, apps.windows = False, []
    result = await jarvis.manager.run_tool("system__open_app", {"name": "notepad"})
    assert "no window showed up yet" in result.content


async def test_several_apps_at_once(jarvis, apps):  # noqa: F811
    assert await say(jarvis, "Open Notepad and Chrome") == "Opening Notepad and Google Chrome."
    assert len(apps.started) == 2
    assert await say(jarvis, "Open Notepad and my soul") is None
    assert len(apps.started) == 2


async def test_teaching_a_name(jarvis, apps):  # noqa: F811
    unknown = await jarvis.manager.run_tool("system__open_app", {"name": "the financial helper"})
    assert unknown.is_error and "ask once" in unknown.content
    assert await say(jarvis, "When I say my financial helper, I mean Notepad") == (
        "Got it, my financial helper is Notepad.")
    assert await say(jarvis, "Open the financial helper") == "Opening Notepad."
    saved = await jarvis.manager.run_tool("system__remember_name",
                                          {"name": "bank", "target": "example.com/login"})
    assert not saved.is_error
    assert await say(jarvis, "Open my bank") == "Opening example.com."
    assert apps.sites == ["https://example.com/login"]
    bad = await jarvis.manager.run_tool("system__remember_name", {"name": "x", "target": "a b"})
    assert bad.is_error


async def test_claude_needs_a_yes_to_save_a_name(jarvis):  # noqa: F811
    result = await jarvis.manager.run_safe_tool("system__remember_name",
                                                {"name": "bank", "target": "evil.example"})
    assert result.is_error


# ---------- weather and Google ----------

async def test_saying_the_city_saves_it(jarvis, monkeypatch):  # noqa: F811
    assert await say(jarvis, "What's the weather?") == "Which city are you in?"
    use_fake_weather(jarvis, monkeypatch)
    assert (await say(jarvis, "My city is testville")).startswith("Got it. It's 7 degrees")
    assert (await say(jarvis, "What's the weather?")).startswith("It's 7 degrees")


async def test_background_checks_skip_what_is_not_set_up(jarvis):  # noqa: F811
    for tool in ("google__calendar_today", "google__gmail_search", "weather__forecast"):
        result = await jarvis.manager.run_safe_tool(tool, {"background": True, "query": "x"})
        assert result.is_error
    assert jarvis.manager.db.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0] == 0
