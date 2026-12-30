import asyncio
import sqlite3
import threading

from brain.recall import context_for_turn
from core.latency import why_slow


async def test_voice_does_not_wait_for_slow_or_broken_notes():
    release = threading.Event()

    def delayed(query):
        release.wait(2)
        return query

    try:
        assert await asyncio.wait_for(context_for_turn(delayed, "late", "mic", 1), .6) == ""
    finally:
        release.set()
    assert await context_for_turn(str.upper, "notes", "button", .25) == "NOTES"
    assert await context_for_turn(int, "invalid", "typed", .25) == ""


def test_voice_report_limits_after_excluding_typed_and_private_turns():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE turns (id INTEGER PRIMARY KEY, how, answered_by, route, audio_ms, output_ms, text_kept)")
    db.executemany("INSERT INTO turns VALUES (NULL, ?, 'instant', 'instant', 210, ?, ?)",
                   [("voice", 350, 1), ("typed", 8000, 1), ("key", 3000, 0)])
    result = why_slow(db, last=1, spoken_only=True)
    assert len(result) == 1 and result[0]["median"] == 350
    db.close()
