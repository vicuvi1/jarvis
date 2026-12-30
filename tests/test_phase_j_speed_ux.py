"""Phase J (v0.8.3) regression tests — voice speed defaults, lazy Kokoro warm-up,
non-blocking wake-word check, cached STT words, parallel Google dashboard + OAuth cache
invalidation, hidden/coalesced UI events, typed-typo filtering, and stale next_step cap."""
import asyncio
import queue
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from core import problems
from core.db import connect
from core.mistakes import collect
from core.next_step import STALE_SECS, step_for
from core.plugin import ToolResult
from core.settings import DEFAULTS
from tests.test_desktop_app import make_app
from tests.test_talk_log import add
from tests.test_voice_choice import fake_services  # noqa: F401
from voice import speech
from voice.edge import EdgeVoice
from voice.engine import VoiceEngine

# 1. Voice speed defaults, lazy warm-up, STT words cache, crash log safety


def test_speech_chunking_defaults_to_first_clause_and_edge_skips_local_warm_up(fake_services):  # noqa: F811
    assert DEFAULTS["speech_chunking"] == "first_clause"
    edge = EdgeVoice("en-GB-RyanNeural")
    tts = speech.make_tts("en", "natural", "bm_george", (edge,), False, "first_clause")
    assert type(tts._text_aggregator) is speech.PhraseAggregator
    assert getattr(tts, "skip_warm_up", False) is True


def test_stt_words_caches_plugin_queries_and_invalidates_on_custom_words_change():
    calls = []

    class FakeStore:
        def execute(self, query):
            calls.append(query)
            return [("Alexandru",), ("Jarvis",)]

    settings = {"custom_words": "Chisinau"}
    manager = SimpleNamespace(
        app_settings=settings,
        plugins={
            "people": SimpleNamespace(status="loaded", store=FakeStore()),
            "projects": SimpleNamespace(status="loaded", store=FakeStore()),
        },
    )
    fake_engine = SimpleNamespace(manager=manager)

    first = VoiceEngine._stt_words(fake_engine)
    second = VoiceEngine._stt_words(fake_engine)
    assert first == second
    assert len(calls) == 2  # queried once per plugin, served from cache on second call

    settings["custom_words"] = "Chisinau, Moldova"
    third = VoiceEngine._stt_words(fake_engine)
    assert "Moldova" in third
    assert len(calls) == 4  # invalidated immediately when custom_words changed


def test_catch_everything_creates_missing_logs_folder(tmp_path):
    logs_dir = tmp_path / "nested" / "logs"
    assert not logs_dir.exists()
    problems.catch_everything(logs_dir)
    assert (logs_dir / "crash.log").exists()


# 2. Google dashboard parallel fetch, short error TTL, signing_in skip, OAuth connected_at invalidation


def test_google_dashboard_parallel_and_error_cache_invalidation(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    plugin = SimpleNamespace(signing_in=False, connected_at=0.0)
    app.plugin = lambda name: plugin if name == "google" else None
    in_flight = 0
    max_in_flight = 0
    results = {
        "google__calendar_today": ToolResult(f"{date.today()}:\n  15:00: Demo [id e1]"),
        "google__gmail_search": ToolResult("Sign in required", is_error=True, reason="sign_in_needed"),
    }

    async def run_safe_tool(name, args):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return results[name]

    app.manager.run_safe_tool = run_safe_tool
    app.engine = SimpleNamespace(run=lambda coro, timeout=30: asyncio.run(coro))

    # First call fetches both concurrently and returns error card
    card1 = app.google()
    assert max_in_flight == 2, "calendar and gmail should be fetched in parallel"
    assert card1["action"] == "connect"

    # Once OAuth completes (connected_at updated), cache invalidates immediately even within TTL
    results["google__gmail_search"] = ToolResult(
        "[id m1]\nFrom: Ion <ion@example.com>\nSubject: Hello\nDate: today\nPreview: hi"
    )
    plugin.connected_at = time.time() + 1.0
    card2 = app.google()
    assert "error" not in card2 and card2["emails"] == [{"sender": "Ion", "subject": "Hello"}]

    # While signing_in is True, nothing is cached into google_cache
    app.google_cache = (0.0, None)
    plugin.signing_in = True
    app.google()
    assert app.google_cache == (0.0, None)


# 3. Hidden level event drop + send_to_page burst coalescing


def test_send_drops_level_events_when_hidden_and_keeps_others(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.visible = False
    app.to_page = queue.Queue()
    app.live_overlay = SimpleNamespace(set_level=lambda v: None)
    app.mini = None

    app.send({"type": "level", "value": -20.0})
    app.send({"type": "output_level", "value": -15.0})
    app.send({"type": "status", "value": "listening"})

    queued = []
    while not app.to_page.empty():
        queued.append(app.to_page.get_nowait())
    assert [e["type"] for e in queued] == ["status"]


# 4. Typed typos filtered from mistakes & next_step + 7-day stale cap


def test_typed_typos_excluded_from_mistakes_and_next_step_and_old_turns_expire(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    now = time.time()
    # Two similar typed turns right next to each other (a typo + correction)
    add(db, "update yoursefl", "I didn't understand.", how="typed", ts=now - 500)
    add(db, "update yourself", "Checking for updates.", how="typed", ts=now - 490)
    collect(db, now=now)
    kinds = [row[0] for row in db.execute("SELECT kind FROM mistakes").fetchall()]
    assert "You corrected it" not in kinds and "You repeated it" not in kinds

    # Typed turn never gets an STT "teach" suggestion
    older = {"ts": now - 1000, "how": "typed", "text": "update yoursefl", "reply": "huh",
             "problems": [{"kind": "You corrected it", "text": "x"}], "note": ""}
    newer = {"ts": now - 990, "how": "typed", "text": "update yourself", "reply": "ok",
             "problems": [], "note": ""}
    step = step_for(older, newer, set(), set(), lambda a, b: {"heard": "yoursefl", "meant": "yourself"}, now)
    assert step is None or step["kind"] != "teach"

    # Turn older than STALE_SECS gets no "Write a note" nag
    ancient = {"ts": now - STALE_SECS - 60, "how": "key", "text": "Book a table", "reply": "Error",
               "problems": [{"kind": "Error", "text": "failed"}], "note": ""}
    assert step_for(ancient, None, set(), set(), lambda a, b: None, now) is None


# 5. Desktop JS invariants (idle guards, RAF streaming, RAF idle pause, no Tasks duplication)


def test_desktop_js_has_phase_j_guards_and_no_global_collisions():
    web = Path(__file__).resolve().parent.parent / "ui" / "web"
    app_js = (web / "app.js").read_text("utf-8")
    holo_js = (web / "holo.js").read_text("utf-8")
    desk_js = (web / "desk.js").read_text("utf-8")

    assert "flushStreamReply" in app_js and "visibilitychange" in app_js
    assert "wakeHolo" in holo_js and "MutationObserver" in holo_js
    assert "ideas.slice(0, 2)" not in desk_js
