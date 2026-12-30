"""Phase 09: how a reply is cut into pieces for the voice, and the one setting that picks it.

The current default (whole reply for the online voice, first clause for the local voices) must
stay exactly as it was; the candidate ("first_clause": a complete first clause, then longer
phrases) is opt-in. Both must never split a number, date, time, price, initials, a URL or a
name, never speak the written part, and flush a short reply exactly once.
"""
import re
from types import SimpleNamespace

import pytest

from core.db import connect
from core.settings import DEFAULTS, Settings
from tests.test_voice_choice import fake_services  # noqa: F401
from voice import speech
from voice.edge import EdgeVoice
from voice.speech_bench import check_chunks, chunk_reply, load_corpus, pieces

CORPUS = load_corpus()
MODEL_REPLIES = [item for item in CORPUS["prompts"] if item["route"] == "conversational"]
AGGREGATORS = {
    "current": speech.WholeReplyAggregator,
    "first_clause": speech.PhraseAggregator,
}


async def said(aggregator, *parts) -> list[str]:
    """What the voice is asked to say when the model writes these parts, then ends."""
    return [text for _, text in await chunk_reply("".join(parts), aggregator, list(parts))]


@pytest.mark.parametrize("item", MODEL_REPLIES, ids=lambda item: item["id"])
@pytest.mark.parametrize("variant", AGGREGATORS)
@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 1000])
async def test_no_reply_is_split_inside_kept_words_or_speaks_the_written_part(item, variant, size):
    text = item["reply"]
    chunks = await chunk_reply(text, AGGREGATORS[variant](), [text[i:i + size]
                                                             for i in range(0, len(text), size)])
    assert check_chunks(item, [chunk for _, chunk in chunks]) == []


@pytest.mark.parametrize("item", MODEL_REPLIES, ids=lambda item: item["id"])
async def test_the_candidate_is_safe_for_twenty_random_token_streams(item):
    for seed in range(20):
        chunks = await chunk_reply(item["reply"], speech.PhraseAggregator(),
                                   pieces(item["reply"], seed))
        assert check_chunks(item, [chunk for _, chunk in chunks]) == [], seed


async def test_the_first_piece_is_a_complete_clause_and_the_rest_one_longer_phrase():
    spoken = await said(speech.PhraseAggregator(), "Sure, the capital is Paris. ",
                        "It's big and old. ", "Bye.")
    assert spoken == ["Sure, the capital is Paris.", "It's big and old. Bye."]


async def test_a_clause_break_after_four_words_starts_speaking():
    spoken = await said(speech.PhraseAggregator(), "If you leave at eight, ",
                        "you'll make the train easily.")
    assert spoken == ["If you leave at eight,", "you'll make the train easily."]


async def test_the_first_piece_is_ready_before_the_model_finishes():
    text = "Yes, take the train today. It's faster than the bus and cheaper too."
    parts = re.findall(r"\S+\s*", text)
    chunks = await chunk_reply(text, speech.PhraseAggregator(), parts)
    first_at, first = chunks[0]
    assert first == "Yes, take the train today."
    assert first_at < len(parts) - 1
    whole = await chunk_reply(text, speech.WholeReplyAggregator(), parts)
    assert [index for index, _ in whole] == [len(parts) - 1]


@pytest.mark.parametrize("parts, kept", [
    (("It costs 3", ".", "5 dollars a month", ". Okay then."), "3.5 dollars"),
    (("The total is $1,", "299.99 with tax", ", which is fine."), "$1,299.99"),
    (("See you on Tuesday, December", " 22, at 9:", "30 AM", ". Bring the card."), "December 22, at 9:30 AM"),
    (("That book was by J. R. R. Tolkien in 1937. ", "He wrote it for his kids."), "J. R. R. Tolkien"),
    (("Dr. Mary-Ann O'Neil called about the report. ", "She wants a reply."), "Dr. Mary-Ann O'Neil"),
    (("Renew it online at gov.example.org/pass", "port, it takes ten minutes."), "gov.example.org/passport,"),
    (("Pack light this time, e.", "g. two shirts and a jacket."), "e.g. two shirts"),
    (("It's at 82% now and lasts 4", ".5 hours more. Plug it in."), "4.5 hours"),
])
async def test_punctuation_split_across_tokens_never_cuts_a_number_name_or_address(parts, kept):
    spoken = await said(speech.PhraseAggregator(), *parts)
    assert " ".join(spoken) == " ".join("".join(parts).split())
    assert any(kept in chunk for chunk in spoken), spoken


async def test_romanian_diacritics_and_numbers_reach_the_voice_unchanged():
    text = "Mâine ai ședința cu Ștefan la ora 10:30 și plătești 245,50 lei. Restul zilei e liber."
    spoken = await said(speech.PhraseAggregator(), *[text[i:i + 3] for i in range(0, len(text), 3)])
    assert " ".join(spoken) == text
    assert any("245,50 lei" in chunk for chunk in spoken)


@pytest.mark.parametrize("variant", AGGREGATORS)
async def test_the_written_part_never_reaches_the_voice(variant):
    text = "Go with the ThinkPad, it's lighter and cheaper.\n---\n| | ThinkPad | XPS |\n| Price | $999 | $1,199 |\n"
    for size in (1, 4, 1000):
        spoken = await said(AGGREGATORS[variant](), *[text[i:i + size] for i in range(0, len(text), size)])
        assert " ".join(spoken) == "Go with the ThinkPad, it's lighter and cheaper."


@pytest.mark.parametrize("variant", AGGREGATORS)
@pytest.mark.parametrize("text", ["Anytime.", "Sure.\n---\n## Notes\n- one", "Yes, it is."])
async def test_a_short_reply_is_flushed_exactly_once(variant, text):
    chunks = await chunk_reply(text, AGGREGATORS[variant](), [text])
    assert len(chunks) == 1
    aggregator = AGGREGATORS[variant]()
    assert [item async for item in aggregator.aggregate("Anytime.")] == []
    assert (await aggregator.flush()).text == "Anytime."
    assert await aggregator.flush() is None


async def test_every_reply_starts_with_a_first_clause_again():
    aggregator = speech.PhraseAggregator()
    assert await said(aggregator, "Sure, the capital is Paris. ", "Big city.") == [
        "Sure, the capital is Paris.", "Big city."]
    for reset in (aggregator.handle_interruption, aggregator.reset):
        assert [item async for item in aggregator.aggregate("Well, I think it is fine. And ")]
        await reset()
        assert not aggregator.first_sent
        assert (await aggregator.flush()) is None


async def test_later_phrases_are_long():
    sentence = "This sentence has exactly eight words in it. "
    aggregator = speech.PhraseAggregator()
    spoken = await said(aggregator, "Okay, here is the whole plan. ", *[sentence] * 12)
    assert spoken[0] == "Okay, here is the whole plan."
    assert all(len(chunk.split()) >= speech.EDGE_CHUNK_MIN_WORDS for chunk in spoken[1:-1])
    assert len(spoken) <= 2 + (12 * 8) // speech.EDGE_CHUNK_MIN_WORDS


def test_the_setting_defaults_to_the_current_chunking():
    assert DEFAULTS["speech_chunking"] == "first_clause"
    assert set(speech.SPEECH_CHUNKING) == {"current", "first_clause"}


def test_one_setting_restores_the_previous_aggregation_and_engine(fake_services):  # noqa: F811
    edge = EdgeVoice("en-GB-RyanNeural")
    current = speech.make_tts("en", "natural", "bm_george", (edge,), False)
    assert type(current._text_aggregator) is speech.WholeReplyAggregator
    candidate = speech.make_tts("en", "natural", "bm_george", (edge,), False, "first_clause")
    assert type(candidate._text_aggregator) is speech.PhraseAggregator
    back = speech.make_tts("en", "natural", "bm_george", (edge,), False, "current")
    assert type(back._text_aggregator) is speech.WholeReplyAggregator
    assert type(speech.make_tts("en", "natural", "bm_george", (edge,), False, "nonsense")
                ._text_aggregator) is speech.WholeReplyAggregator
    for made in (current, candidate, back):
        assert made.edge is edge and made.order == (edge,) and not made.online_only and made.voice_engine == "natural"
    for chunking in ("current", "first_clause"):
        local = speech.make_tts("en", "natural", "bm_george", (), False, chunking)
        assert type(local._text_aggregator) is speech.FirstClauseAggregator
        assert local._text_aggregator.max_first_words == speech.KOKORO_FIRST_CHUNK_MAX_WORDS


def test_the_settings_page_saves_only_known_chunkings(tmp_path):
    from ui.app import JarvisApp

    db = connect(tmp_path / "jarvis.db")
    settings = Settings(db)
    api = SimpleNamespace(settings=settings, engine=None, settings_changed=lambda keys: None, choose_microphone=lambda index: None)
    JarvisApp.save_settings(api, settings.all() | {"speech_chunking": "first_clause"})
    assert settings.get("speech_chunking") == "first_clause"
    JarvisApp.save_settings(api, settings.all() | {"speech_chunking": "<script>"})
    assert settings.get("speech_chunking") == "first_clause"
    JarvisApp.save_settings(api, settings.all() | {"speech_chunking": "current"})
    assert settings.get("speech_chunking") == "current"
    db.close()


def test_changing_the_chunking_restarts_the_voice():
    from ui.app import LIVE, NO_RESTART

    assert "speech_chunking" not in NO_RESTART | LIVE


def test_the_talk_log_records_which_chunking_spoke(tmp_path):
    from voice.engine import VoiceEngine

    db = connect(tmp_path / "jarvis.db")
    assert "speech_chunking" in {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    db.close()
    fake = SimpleNamespace(language="en", tts=None, chunking="first_clause")
    assert VoiceEngine._voice_details(fake)["speech_chunking"] == "first_clause"


class FakeVoice:
    """Counts what it is asked to say; yields two audio pieces per phrase."""

    def __init__(self):
        self.said, self.last_voice, self.fallback, self.from_cache = [], "edge", "", False

    async def run_tts(self, text, context_id):
        self.said.append((text, context_id))
        self.last_voice, self.fallback, self.from_cache = None, "offline", True
        for _ in range(2):
            yield SimpleNamespace(audio=b"\0\0")


async def test_warming_makes_only_approved_generic_phrases():
    from voice.reply_cache import allowed

    voice = FakeVoice()
    made = await speech.warm_phrases(voice, lambda: True, pause=0)
    assert made == len(speech.WARM_PHRASES) == len(voice.said)
    assert all(allowed(text) for text, _ in voice.said)
    assert all(context.startswith("warm-up-") for _, context in voice.said)
    assert (voice.last_voice, voice.fallback, voice.from_cache) == ("edge", "", False)
    voice = FakeVoice()
    assert await speech.warm_phrases(voice, lambda: True, ["Your PIN is 1234.", "Done."], pause=0) == 1
    assert voice.said == [("Done.", "warm-up-1")]


async def test_warming_stops_as_soon_as_jarvis_is_busy():
    voice = FakeVoice()
    assert await speech.warm_phrases(voice, lambda: False, pause=0) == 0
    assert voice.said == []
    answers = iter([True, True, False])
    voice = FakeVoice()
    assert await speech.warm_phrases(voice, lambda: next(answers, False), pause=0) == 0
    assert len(voice.said) == 1


def test_warming_runs_only_with_the_candidate_and_never_in_private():
    from voice.engine import VoiceEngine

    tts = object()
    engine = SimpleNamespace(chunking="first_clause", private=False, status="idle", tts=tts,
                             claude_busy=False, gate=SimpleNamespace(held=False))
    idle = VoiceEngine._idle_for_warming
    assert idle(engine, tts)
    for change in ({"private": True}, {"status": "listening"}, {"claude_busy": True},
                   {"gate": SimpleNamespace(held=True)}, {"tts": object()},
                   {"chunking": "current"}):
        assert not idle(SimpleNamespace(**(vars(engine) | change)), tts), change


def test_random_token_streams_are_reproducible():
    text = "It's 12:45, sir."
    assert pieces(text, 3) == pieces(text, 3)
    assert "".join(pieces(text, 3)) == text
    assert any(pieces(text, seed) != pieces(text, 3) for seed in range(4, 9))


@pytest.mark.parametrize("item", MODEL_REPLIES, ids=lambda item: item["id"])
@pytest.mark.parametrize("max_words", [speech.KOKORO_FIRST_CHUNK_MAX_WORDS, speech.FIRST_CHUNK_MAX_WORDS])
async def test_the_local_first_chunk_never_splits_initials_or_a_date(item, max_words):
    """Found by the phase 09 benchmark: Kokoro's first chunk ended at "That was J." and at
    "on Tuesday," (before "December 22")."""
    for seed in range(10):
        chunks = await chunk_reply(item["reply"], speech.FirstClauseAggregator(max_first_words=max_words),
                                   pieces(item["reply"], seed))
        assert check_chunks(item, [chunk for _, chunk in chunks]) == [], seed


@pytest.mark.parametrize("words,expected", [
    ("   ", ""),
    ("Mâine vom merge cu toții la gară dimineața dar ", "Mâine vom merge cu toții la gară dimineața"),
    ("You can safely leave the package at the door because ", "You can safely leave the package at the door"),
    ("Următoarea ședință este pe 12 februarie, ", ""),
])
def test_first_break_handles_whitespace_conjunctions_and_romanian_dates(words, expected):
    aggregator = speech.PhraseAggregator()
    aggregator._text = words
    assert words[:aggregator._first_piece_end()].strip() == expected
