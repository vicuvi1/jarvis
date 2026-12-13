"""Regression checks for the local English speech path."""
import pytest

from voice.delivery import delivery, rate_for, speak_names, spoken_english
from voice.speech import FirstClauseAggregator, KOKORO_FIRST_CHUNK_MAX_WORDS


@pytest.mark.parametrize(("text", "expected"), [
    ("Chișinău and Chisinau", "Kee shee now and Kee shee now"),
    ("UTM and APIs", "U T M and A P I's"),
    ("14:05, 00:00, 12:00", "two oh five P M, midnight, noon"),
    ("7:30 PM", "seven thirty P M"),
    ("2026-12-13", "December 13th, 2026"),
    ("2026-02-31", "2026-02-31"),
    ("82.05%", "eighty two point zero five percent"),
    ("3,500 MB", "three thousand five hundred MB"),
    ("https://example.test/UTM/14:30", "https://example.test/UTM/14:30"),
    ("API@example.test", "API@example.test"),
    ("192.168.1.1", "192.168.1.1"),
    ("Room 007", "Room 007"),
])
def test_local_pronunciation(text, expected):
    assert spoken_english(text) == expected


async def test_override_beats_built_in():
    custom = speak_names("Mihai=My high")
    assert spoken_english(await custom("Mihai", "sentence")) == "My high"


async def test_keep_short_phrases_together():
    agg = FirstClauseAggregator(max_first_words=KOKORO_FIRST_CHUNK_MAX_WORDS)
    for piece in ("I think you ", "might want to ", "hear this"):
        assert not [x async for x in agg.aggregate(piece)]
    assert [x.text async for x in agg.aggregate(". ")] == ["I think you might want to hear this."]


def test_pacing():
    pace = lambda t: rate_for(t, "friendly")
    assert pace("Take your time.") < pace("Okay.") < pace("Well done!")
    assert pace("Are you sure?") < pace("Okay.")
    assert delivery("Good news.", "friendly") == "Good news!"
    assert delivery("Good news.", "formal") == "Good news."
