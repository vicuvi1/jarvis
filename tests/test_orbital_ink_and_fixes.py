"""Regression tests for v0.12.2: cross-channel PC continuity, custom-word false-positive guards,
balanced STT keyterm quotas, full-document knowledge chunking, call price ranges, instant-learning
preservation, idempotent EventBus unsubscribe, and Orbital Ink + Dot UI."""
import asyncio
from types import SimpleNamespace

from brain.calls import fits
from core.bus import EventBus
from core.db import add_history, connect, cross_channel_context, normalize_channel
from core.knowledge import MAX_FILE_CHUNKS
from voice.custom_words import fix_words


def test_cross_channel_context_pc_sees_phone_and_telegram_after_many_pc_turns(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_history(db, "user", "Pick up groceries on the way home", channel="phone")
    add_history(db, "user", "Flight is at 18:40", channel="telegram")
    # Flood 20 newer PC turns (stored as '', 'voice', 'typed')
    for i in range(20):
        add_history(db, "user", f"PC turn {i}", channel="" if i % 2 == 0 else "voice")
    assert normalize_channel("desktop") == "pc"
    assert normalize_channel("voice") == "pc"
    note, newest_id = cross_channel_context(db, "pc")
    assert "groceries" in note and "18:40" in note and newest_id > 0


def test_custom_words_no_longer_corrupt_ordinary_english_words():
    custom = ["Notion", "Sonnet", "Linear", "Chișinău", "Spotify", "Ștefan"]
    assert fix_words("The whole nation watched", custom) == "The whole nation watched"
    assert fix_words("She wore a blue bonnet", custom) == "She wore a blue bonnet"
    assert fix_words("Please line up outside", custom) == "Please line up outside"
    # Genuine names and exact/phonetic targets still work
    assert fix_words("Open notion please", custom) == "Open Notion please"
    assert fix_words("Weather in Kishino", custom) == "Weather in Chișinău"
    assert fix_words("Call Shtefan tomorrow", custom) == "Call Ștefan tomorrow"
    assert fix_words("Open Spotifi", custom) == "Open Spotify"


def test_call_price_range_parses_max_price_instead_of_concatenating_digits():
    assert fits({"price": "150 - 200 RON"}, {"max_price": 250}) is True
    assert fits({"price": "150 - 200 RON"}, {"max_price": 180}) is False
    assert fits({"price": "40,50 €"}, {"max_price": 45}) is True
    assert fits({"price": "1.200 RON"}, {"max_price": 1000}) is False


def test_knowledge_file_chunk_limit_covers_long_documents():
    assert MAX_FILE_CHUNKS >= 50


def test_event_bus_double_unsubscribe_is_safe():
    bus = EventBus()

    async def handler(_):
        pass

    unsub = bus.subscribe("ping", handler)
    unsub()
    unsub()  # must not raise ValueError
    asyncio.run(bus.publish("ping", {}))


def test_engine_stt_words_balances_projects_and_people_quotas():
    from voice.engine import VoiceEngine

    people_rows = [(f"Person {i}",) for i in range(60)]
    project_rows = [("Orbital Ink",), ("University Thesis",)]

    class FakeStore:
        def __init__(self, rows):
            self.rows = rows

        def execute(self, _query):
            return list(self.rows)

    mgr = SimpleNamespace(
        app_settings={"custom_words": "Chișinău"},
        plugins={
            "people": SimpleNamespace(status="loaded", store=FakeStore(people_rows)),
            "projects": SimpleNamespace(
                status="loaded",
                store=FakeStore(project_rows),
                plugin=SimpleNamespace(current_project_name=lambda: "University Thesis"),
            ),
        },
    )
    fake = SimpleNamespace(manager=mgr)
    words = VoiceEngine._stt_words(fake)
    assert words[0] == "Chișinău"
    assert words[1] == "University Thesis"
    assert "Orbital Ink" in words
    assert len(words) <= 50


def test_engine_on_dictated_handles_shutdown_with_none_started_with():
    from voice.engine import VoiceEngine

    typed = []
    fake = SimpleNamespace(
        words_input=2,
        cancelled_dictation=0,
        clean_dictation=True,
        started_with=None,
        _dictation_over=lambda: None,
        _type=typed.append,
        on_event=lambda ev: None,
    )
    VoiceEngine._on_dictated(fake, "hello world")
    assert typed == ["hello world"]
