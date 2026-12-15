"""Phase 09: the speech benchmark (voice/speech_bench.py, scripts/speech_bench.py).

Everything here runs on test doubles: a scripted model stream and simulated voices whose
timings are stated assumptions. Their numbers are never real performance, and the report says
so. The real-voice driver is checked with a fake voice too.
"""
import sqlite3
import subprocess
import sys
from collections import Counter

import pytest
from pipecat.frames.frames import TTSAudioRawFrame

from core.db import connect
from core.paths import PROJECT_DIR
from voice import speech_bench as bench

CORPUS = bench.load_corpus()


def test_the_corpus_has_thirty_synthetic_prompts_and_ten_for_screening():
    prompts = CORPUS["prompts"]
    assert CORPUS["version"] == "speech-corpus-1"
    assert len(prompts) == 30 and len({item["id"] for item in prompts}) == 30
    assert len(CORPUS["screen"]) == 10 and set(CORPUS["screen"]) <= {item["id"] for item in prompts}
    assert {item["route"] for item in prompts} == {"simple", "conversational"}
    assert {item["language"] for item in prompts} == {"en", "ro"}
    kinds = Counter(keep["kind"] for item in prompts for keep in item["keep"])
    assert {"date", "time", "price", "initials", "url", "diacritics", "name", "number"} <= set(kinds)
    assert all(keep["text"] in item["reply"] for item in prompts for keep in item["keep"])
    assert sum("written_marker" in item for item in prompts) >= 2
    assert sum("filler" in item for item in prompts) >= 3
    assert len(CORPUS["listening"]) == 10


async def test_screening_runs_ten_prompts_per_variant_and_says_it_is_simulated():
    result = await bench.screen(CORPUS)
    samples = result["samples"]
    assert Counter(sample["variant"] for sample in samples) == {name: 10 for name in bench.VARIANTS}
    assert all(sample["source"] == bench.SIMULATED for sample in samples)
    assert {sample["id"] for sample in samples} == set(CORPUS["screen"])
    assert "current" in result["viable"] and "first_clause" in result["viable"]


def test_a_variant_with_a_text_problem_or_more_gaps_is_not_viable():
    rows = {"current": {"problems": 0, "gap_rate": 10, "median": 900},
            "a": {"problems": 1, "gap_rate": 0, "median": 500},
            "b": {"problems": 0, "gap_rate": 30, "median": 500},
            "c": {"problems": 0, "gap_rate": 10, "median": 950},
            "d": {"problems": 0, "gap_rate": 0, "median": 700}}
    assert bench.viable(rows) == ["current", "d"]


async def test_the_full_run_alternates_variants_over_thirty_prompts_five_times():
    samples = await bench.full_run(CORPUS, ["current", "first_clause"], runs=5)
    assert len(samples) == 30 * 5 * 2
    firsts = Counter((sample["id"], sample["variant"]) for sample in samples if sample["order"] == 0)
    assert all(firsts[(item["id"], name)] in (2, 3) for item in CORPUS["prompts"]
               for name in ("current", "first_clause"))
    again = await bench.full_run(CORPUS, ["current", "first_clause"], runs=5)
    assert again == samples


async def test_filler_is_never_counted_as_the_answer():
    item = next(item for item in CORPUS["prompts"] if item.get("filler"))
    for variant in bench.VARIANTS:
        sample = await bench.simulate(item, variant, run=0)
        assert sample["first_pcm_ms"] < sample["useful_ms"]
        assert sample["first_clause_ms"] < sample["useful_ms"]
        assert sample["stages"]["tools"] > 0


async def test_a_cancelled_answer_is_recorded_and_left_out_of_the_times():
    item = next(item for item in CORPUS["prompts"] if item.get("cancel_at_ms"))
    sample = await bench.simulate(item, "current", run=0)
    assert sample["cancelled"] and sample["useful_ms"] is None
    rows = bench.summarize([sample])
    assert rows[0]["cancelled"] == 1 and rows[0]["n"] == 0


async def test_cold_start_and_cache_hits_are_reported_apart():
    samples = await bench.full_run(CORPUS, ["current"], runs=2)
    assert any(sample["cold"] for sample in samples) and not all(sample["cold"] for sample in samples)
    caches = {sample["cache"] for sample in samples}
    assert {"hit", "miss"} <= caches
    table = bench.split_rows(samples)
    assert {row["group"] for row in table} >= {"cold start", "warm service", "cache hit", "cache miss"}


def test_the_summary_has_median_p95_target_hit_rate_and_failures_per_route():
    samples = [{"variant": "v", "route": "conversational", "useful_ms": ms, "cancelled": False,
                "missing": False, "problems": [], "gaps": [], "first_clause_ms": ms - 100}
               for ms in (600, 800, 900, 1100, 1300)]
    samples.append({"variant": "v", "route": "conversational", "useful_ms": None, "cancelled": False,
                    "missing": True, "problems": ["split: price"], "gaps": [200],
                    "first_clause_ms": None})
    row = bench.summarize(samples)[0]
    assert (row["n"], row["missing"], row["problems"]) == (5, 1, 1)
    assert row["median"] == 900 and row["p95"] == 1300
    assert row["hit_rate"] == 60 and row["target"] == 1000
    assert row["gap_rate"] == 17


async def test_the_report_is_labelled_and_names_the_largest_stage():
    result = await bench.compare(CORPUS, runs=1)
    text = bench.markdown(result)
    assert bench.SIMULATED in text and "not real performance" in text
    assert "| current |" in text and "| first_clause |" in text
    assert "Largest remaining stage" in text
    assert "p95" in text and "hit rate" in text


def test_listening_pairs_are_blind_randomised_and_the_sheet_is_blank():
    pairs = bench.listening_pairs(CORPUS)
    assert len(pairs) == 10 and pairs == bench.listening_pairs(CORPUS)
    labels = Counter(pair["A"] for pair in pairs)
    assert 0 < labels["current"] < 10
    assert {len(pair["text"].split()) for pair in pairs} & {1, 2, 3, 4, 5, 6}
    assert max(len(pair["text"].split()) for pair in pairs) > 25
    sheet = bench.score_sheet(pairs)
    assert "current" not in sheet and "first_clause" not in sheet
    for word in ("Clarity", "Natural pauses", "Pronunciation", "Consistency"):
        assert word in sheet
    assert not any(str(score) in line.split("|")[3:]
                   for line in sheet.splitlines() if line.startswith("| l")
                   for score in range(1, 6))
    key = bench.answer_key(pairs)
    assert all(pair["id"] in key for pair in pairs)


def test_real_ab_comparison_reads_the_talk_log_by_chunking(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    rows = [("current", "model", 1400, 300), ("current", "model", 1600, 200),
            ("first_clause", "model", 900, 300), ("first_clause", "instant", 300, None),
            (None, "model", 1500, 100)]
    for chunking, route, answer, endpoint in rows:
        db.execute("INSERT INTO turns (ts, how, answered_by, answer_ms, endpoint_ms, route, "
                   "speech_chunking, reply) VALUES (1, 'key', ?, ?, ?, ?, ?, 'x')",
                   ("instant: clock" if route == "instant" else "claude", answer, endpoint,
                    route, chunking))
    db.commit()
    db.close()
    read = sqlite3.connect(f"file:{(tmp_path / 'jarvis.db').as_posix()}?mode=ro", uri=True)
    table = {(row["chunking"], row["route"]): row for row in bench.ab_from_db(read)}
    read.close()
    assert table[("current", "conversational")]["n"] == 2
    assert table[("current", "conversational")]["median"] == 1750
    assert table[("first_clause", "conversational")]["hit_rate"] == 0
    assert table[("first_clause", "simple")]["hit_rate"] == 100
    assert table[("unknown", "conversational")]["n"] == 1


class FakeVoice:
    """A stand-in for a real voice: a little audio per phrase, after a short wait."""

    def __init__(self):
        self.last_voice = None
        self.asked = []

    async def run_tts(self, text, context_id):
        import asyncio

        self.asked.append(text)
        await asyncio.sleep(0.002)
        for _ in range(2):
            yield TTSAudioRawFrame(audio=b"\0\0" * 240, sample_rate=24000, num_channels=1)


async def test_the_real_voice_driver_measures_synthesis_with_a_scripted_model():
    item = next(item for item in CORPUS["prompts"] if item["id"] == "c02")
    voice = FakeVoice()
    fast = bench.ASSUMPTIONS | {"model_first_text_ms": 5, "token_ms": 0, "tool_ms": 1}
    sample = await bench.measure_real(voice, item, "first_clause", run=0, assumptions=fast)
    assert sample["source"] == bench.MEASURED
    assert 0 <= sample["first_pcm_ms"] <= sample["last_frame_ms"]
    assert sample["useful_ms"] == sample["first_pcm_ms"]
    assert sample["cpu_ms"] is not None and sample["peak_mb"] is not None
    assert sample["provider"] == "local" and sample["problems"] == []
    assert " ".join(voice.asked) == " ".join(item["reply"].split())


@pytest.mark.slow
def test_the_command_prints_the_same_labelled_report_twice():
    command = [sys.executable, str(PROJECT_DIR / "scripts" / "speech_bench.py"), "--runs", "1"]
    first = subprocess.run(command, capture_output=True, text=True, check=True, cwd=PROJECT_DIR)
    second = subprocess.run(command, capture_output=True, text=True, check=True, cwd=PROJECT_DIR)
    assert first.stdout == second.stdout
    assert bench.SIMULATED in first.stdout
