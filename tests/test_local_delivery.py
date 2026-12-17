"""Regression checks for the local English speech path."""
import pytest

from voice.delivery import delivery, rate_for, speak_names, spoken_english
from voice.speech import KOKORO_FIRST_CHUNK_MAX_WORDS, FirstClauseAggregator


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
    ("At 3:30 p.m. we go.", "At three thirty P M we go."),
    ("It ends at 9:30 a.m.", "It ends at nine thirty A M."),
    ("4:15 in the afternoon", "four fifteen in the afternoon"),
    ("This evening at 8:05.", "This evening at eight oh five."),
    ("1,500,000 people", "one million five hundred thousand people"),
    ("$3.50, $1,299.99 and 2.50€", "$3.50, $1,299.99 and 2.50€"),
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


async def first_chunk(*pieces):
    agg = FirstClauseAggregator(max_first_words=KOKORO_FIRST_CHUNK_MAX_WORDS)
    chunks = []
    for piece in pieces:
        chunks += [x.text async for x in agg.aggregate(piece)]
    return chunks, agg._text


async def test_kokoro_first_chunk_is_four_to_six_words():
    chunks, rest = await first_chunk("Looks like rain all day today and ", "tomorrow too. ")
    assert chunks[0] == "Looks like rain all day today"
    assert chunks[1:] == ["and tomorrow too."] or rest.strip() == "and tomorrow too."
    chunks, _ = await first_chunk("Sure thing, Victor, ", "I'll set it.")
    assert chunks[0] == "Sure thing, Victor,"
    chunks, _ = await first_chunk("Oh nice. ")
    assert chunks == ["Oh nice."]


async def test_kokoro_first_chunk_has_a_hard_limit():
    chunks, _ = await first_chunk("One two three four five six seven eight nine ten eleven ")
    assert len(chunks[0].split()) == 10
