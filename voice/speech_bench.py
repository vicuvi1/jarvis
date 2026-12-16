"""Phase 09: compare ways of cutting replies for the voice, offline and reproducibly.

Two kinds of numbers, never mixed in one table:
- SIMULATED: a scripted model stream (the corpus replies, cut into random pieces with a fixed
  seed) and simulated voices whose timings are the stated ASSUMPTIONS. They show what a way of
  cutting does to the wait, not how fast any voice is: not real performance.
- MEASURED: the same scripted model stream spoken by a real voice service (measure_real): real
  synthesis time, CPU and peak memory; the model and the playback stay simulated. Needs the
  voice models (and, for the online voice, the user's go-ahead).

The text checks (check_chunks) are exact in both: they look at what the voice would be asked
to say, through the real WrittenPart and the real aggregators.
"""
import asyncio
import itertools
import json
import random
import sqlite3
import sys
import time
from pathlib import Path

from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from core.latency import median, percentile, route_of
from core.replies import split_reply
from voice.reply_cache import allowed
from voice.speech import (
    KOKORO_FIRST_CHUNK_MAX_WORDS,
    WARM_PHRASES,
    FirstClauseAggregator,
    PhraseAggregator,
    WholeReplyAggregator,
)
from voice.written import WrittenPart

SIMULATED = "SIMULATED (test doubles and assumed timings)"
MEASURED = "MEASURED synthesis (real voice, scripted model)"
CORPUS_FILE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "speech_corpus.json"
# First sound of the useful answer, from the end of the user's speech (CLAUDE.md targets).
TARGETS = {"simple": 500, "conversational": 1000}
GAP_NOTICED_MS = 150
LISTENING_SEED = 9
VARIANTS = {
    "current": {"voice": "online", "chunking": "current", "warm": False,
                "about": "default: online voice, whole reply (WholeReplyAggregator)"},
    "first_clause": {"voice": "online", "chunking": "first_clause", "warm": True,
                     "about": "candidate: online voice, first clause then longer phrases "
                              "(PhraseAggregator), generic replies warmed"},
    "local": {"voice": "local", "chunking": "current", "warm": False,
              "about": "local Kokoro only, warmed at start (FirstClauseAggregator)"},
}
# Assumed timings of the test doubles (ms unless named otherwise). Sources where there are
# any; the rest are round guesses. Change them and every simulated number changes with them.
ASSUMPTIONS = {
    "stt_ms": 250,                  # Parakeet 0.16-0.38 s per clip (CLAUDE.md)
    "router_ms": 5,
    "model_first_text_ms": 650,     # guess, plus up to model_jitter_ms either way
    "model_jitter_ms": 150,
    "token_ms": 15,                 # one streamed piece of 1-6 characters (~70 a second)
    "tool_ms": 900,                 # guess, plus up to tool_jitter_ms either way
    "tool_jitter_ms": 300,
    "words_per_second": 2.6,        # speaking rate
    "online_first_audio_ms": 420,   # guess, plus up to online_jitter_ms either way
    "online_jitter_ms": 120,
    "online_cold_ms": 250,          # first online request after a start (connection)
    "online_lead_ms": 100,          # silence at the start of every online piece
    "online_receive_share": 0.25,   # receiving a piece takes this share of its playing time
    "local_start_ms": 300,          # Kokoro: ~0.3 s + ~0.09 s per word (CLAUDE.md)
    "local_per_word_ms": 90,
    "cache_ms": 15,                 # a clip from the reply cache
}
STAGES = ("recognising", "model", "tools", "phrase", "voice")
NEXT_EXPERIMENT = {
    "recognising": "time Parakeet on the PC's own recordings (scripts/latency_report.py) and "
                   "try a shorter end-of-turn wait",
    "model": "measure Haiku's first text on the PC (talk log: request to answer_text) and check "
             "the prompt cache hit rate",
    "tools": "measure the slowest read-only tools on the PC and answer from saved data first",
    "phrase": "turn on speech_chunking first_clause on the PC for a week and compare with "
              "`scripts/speech_bench.py --db data/jarvis.db`",
    "voice": "compare the warmed local voice with the online voice on the PC "
             "(`scripts/speech_bench.py --real natural`, then `--real edge --allow-online`)",
}


def load_corpus(path: Path = CORPUS_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def make_aggregator(variant: str):
    """The aggregator the voice service of this variant uses (voice/speech.py make_tts)."""
    if VARIANTS[variant]["voice"] == "local":
        return FirstClauseAggregator(max_first_words=KOKORO_FIRST_CHUNK_MAX_WORDS)
    if VARIANTS[variant]["chunking"] == "first_clause":
        return PhraseAggregator()
    return WholeReplyAggregator()


def pieces(text: str, seed) -> list[str]:
    """The text cut into pieces of 1-6 characters, like a model's stream; same seed, same cut."""
    rng = random.Random(seed)
    parts, start = [], 0
    while start < len(text):
        size = rng.randint(1, 6)
        parts.append(text[start:start + size])
        start += size
    return parts


async def chunk_reply(text: str, aggregator, parts: list[str]) -> list[tuple[int, str]]:
    """What the voice is asked to say, as (index of the piece that released it, text). The
    pieces go through the real WrittenPart, then to the aggregator the way Pipecat's TTS
    service feeds it: text frames to aggregate(), the end of the reply to flush()."""
    released, at = [], [0]

    async def to_voice(frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, LLMTextFrame):
            async for aggregation in aggregator.aggregate(frame.text):
                released.append((at[0], aggregation.text))
        elif isinstance(frame, LLMFullResponseEndFrame):
            rest = await aggregator.flush()
            if rest and rest.text.strip():
                released.append((at[0], rest.text))

    part = WrittenPart(lambda written: None)
    part.push_frame = to_voice
    await part.process_frame(LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM)
    for index, piece in enumerate(parts):
        at[0] = index
        await part.process_frame(LLMTextFrame(piece), FrameDirection.DOWNSTREAM)
    at[0] = max(0, len(parts) - 1)
    await part.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
    return [(index, chunk.strip()) for index, chunk in released]


def _words(text: str) -> str:
    return " ".join(text.replace("*", "").replace("`", "").split())


def check_chunks(item: dict, chunks: list[str]) -> list[str]:
    """What is wrong with these pieces for this corpus reply: written-only text in the audio,
    words lost or said twice, an empty piece, a kept phrase (date, price, name...) cut in two,
    or a number cut between two pieces."""
    problems = []
    spoken = _words(split_reply(item["reply"])[0])
    said = _words(" ".join(chunks))
    marker = item.get("written_marker")
    if marker and marker in said:
        problems.append("written part spoken")
    if said != spoken:
        problems.append("words lost or repeated")
    if any(not chunk.strip() for chunk in chunks):
        problems.append("empty piece")
    if len(chunks) > 1 and said == spoken:
        for keep in item.get("keep", []):
            if not any(keep["text"] in _words(chunk) for chunk in chunks):
                problems.append(f"split: {keep['kind']} ({keep['text']})")
    for before, after in itertools.pairwise(chunks):
        if before.rstrip()[-1:].isdigit() and after.lstrip()[:1].isdigit():
            problems.append("half number")
    return problems


class VoiceState:
    """A simulated voice service: each run starts it again (cold), its reply cache is kept on
    disk between runs. The first run is a fresh install or a new voice: nothing cached yet,
    except what the candidate warms at start."""

    def __init__(self, variant: str):
        self.variant = variant
        self.requests = 0
        self.cache = set(WARM_PHRASES) if VARIANTS[variant]["warm"] else set()


def _jitter(rng: random.Random, spread: float) -> float:
    return rng.uniform(-spread, spread)


def _responses(item: dict, rng: random.Random, a: dict) -> tuple[list, dict]:
    """The scripted model: (kind, text, time its first piece arrives), and the time taken by
    recognition and tools (the model's share is what is left before the answer's text)."""
    stt = a["stt_ms"]
    if item["route"] == "simple":
        return [("answer", item["reply"], stt + a["router_ms"])], {"recognising": stt, "tools": 0}
    first = a["model_first_text_ms"] + _jitter(rng, a["model_jitter_ms"])
    if not item.get("filler"):
        return [("answer", item["reply"], stt + first)], {"recognising": stt, "tools": 0}
    filler_end = stt + first + len(pieces(item["filler"], 0)) * a["token_ms"]
    tools = a["tool_ms"] + _jitter(rng, a["tool_jitter_ms"])
    second = a["model_first_text_ms"] / 2 + _jitter(rng, a["model_jitter_ms"] / 2)
    return [("filler", item["filler"], stt + first),
            ("answer", item["reply"], filler_end + tools + second)], {"recognising": stt, "tools": tools}


async def _released(item, variant, run, a) -> tuple[list[dict], dict, list[str]]:
    """Every piece the voice is asked for, with its release time, and the text problems."""
    rng = random.Random(f"{item['id']}:{run}")
    responses, stages = _responses(item, rng, a)
    released, problems = [], []
    for kind, text, start in responses:
        if item["route"] == "simple":
            chunks = [(0, text)]
        else:
            chunks = await chunk_reply(text, make_aggregator(variant), pieces(text, f"{item['id']}:{run}:{kind}"))
            if kind == "answer":
                problems += check_chunks(item, [chunk for _, chunk in chunks])
        released += [{"kind": kind, "text": chunk, "release": start + (index + 1) * a["token_ms"],
                      "start": start} for index, chunk in chunks]
    return released, stages, problems


def _timeline(item: dict, variant: str, run: int, played: list[dict], stages: dict,
              problems: list[str], source: str) -> dict:
    """The sample: when the useful answer was first heard, the gaps inside it and the stages.
    played: each piece with release, first (first audio) and done (last frame) in ms, audio_ms,
    hit (from the reply cache). Pieces play one after the other."""
    sample = {"id": item["id"], "route": item["route"], "language": item["language"],
              "variant": variant, "run": run, "order": 0, "source": source,
              "cold": False, "provider": None, "cache": None, "first_clause_ms": None,
              "first_pcm_ms": None, "useful_ms": None, "last_frame_ms": None, "gaps": [],
              "cpu_ms": None, "peak_mb": None, "pieces": len(played), "problems": problems,
              "cancelled": False, "missing": False, "stages": {}}
    answer = [piece for piece in played if piece["kind"] == "answer"]
    if not answer:
        sample["missing"] = True
        return sample
    if item.get("cancel_at_ms"):
        sample["cancelled"] = True
        return sample
    ended = None
    for piece in played:
        begins = piece["first"] if ended is None else max(piece["first"], ended)
        if piece["kind"] == "answer" and piece is not answer[0] and begins > ended:
            sample["gaps"].append(round(begins - ended))
        ended = begins + piece["audio_ms"]
    head = answer[0]
    sample |= {"provider": head["provider"], "cache": "hit" if head["hit"] else "miss",
               "first_clause_ms": round(head["release"]), "first_pcm_ms": round(played[0]["first"]),
               "useful_ms": round(head["first"]), "last_frame_ms": round(played[-1]["done"])}
    sample["stages"] = {"recognising": round(stages["recognising"]),
                        "model": round(head["start"] - stages["recognising"] - stages["tools"]),
                        "tools": round(stages["tools"]),
                        "phrase": round(head["release"] - head["start"]),
                        "voice": round(head["first"] - head["release"])}
    return sample


async def simulate(item: dict, variant: str, run: int, state: VoiceState | None = None,
                   assumptions: dict = ASSUMPTIONS) -> dict:
    """One prompt through one variant with the test doubles (SIMULATED)."""
    a = assumptions
    state = state or VoiceState(variant)
    cold = False
    released, stages, problems = await _released(item, variant, run, a)
    rng = random.Random(f"{item['id']}:{run}:voice")
    online = VARIANTS[variant]["voice"] == "online"
    free_at, played = 0.0, []
    for piece in released:
        start = max(piece["release"], free_at)
        words = len(piece["text"].split())
        audio_ms = 1000 * words / a["words_per_second"]
        hit = piece["text"] in state.cache
        cold = cold or (not hit and state.requests == 0)
        if hit:
            first = done = start + a["cache_ms"]
        elif online:
            first = (start + a["online_first_audio_ms"] + _jitter(rng, a["online_jitter_ms"])
                     + (a["online_cold_ms"] if state.requests == 0 else 0) + a["online_lead_ms"])
            done = first + audio_ms * a["online_receive_share"]
        else:
            first = done = start + a["local_start_ms"] + a["local_per_word_ms"] * words
        if allowed(piece["text"]):
            state.cache.add(piece["text"])
        state.requests += 0 if hit else 1
        free_at = done
        played.append(piece | {"first": first, "done": done, "audio_ms": audio_ms, "hit": hit,
                               "provider": "cache" if hit else VARIANTS[variant]["voice"]})
    sample = _timeline(item, variant, run, played, stages, problems, SIMULATED)
    sample["cold"] = cold
    return sample


def summarize(samples: list[dict]) -> list[dict]:
    """Per variant and route: n (answers heard), missing, cancelled, samples with a text
    problem, median, p95 (nearest rank), target hit rate, share of answers with a gap."""
    groups: dict[tuple, list] = {}
    for sample in samples:
        groups.setdefault((sample["variant"], sample["route"]), []).append(sample)
    rows = []
    for (variant, route), group in groups.items():
        times = [sample["useful_ms"] for sample in group if sample["useful_ms"] is not None]
        heard = [sample for sample in group if not sample["cancelled"]]
        target = TARGETS[route]
        middle = median(times)
        clauses = [sample["first_clause_ms"] for sample in group
                   if sample["first_clause_ms"] is not None and sample["useful_ms"] is not None]
        rows.append({
            "variant": variant, "route": route, "n": len(times),
            "missing": sum(sample["missing"] for sample in group),
            "cancelled": sum(sample["cancelled"] for sample in group),
            "problems": sum(bool(sample["problems"]) for sample in group),
            "median": None if middle is None else round(middle),
            "p95": percentile(times, 0.95), "target": target,
            "hit_rate": round(100 * sum(ms < target for ms in times) / len(times)) if times else None,
            "gap_rate": round(100 * sum(any(gap >= GAP_NOTICED_MS for gap in sample["gaps"])
                                        for sample in heard) / len(heard)) if heard else None,
            "first_clause": None if not clauses else round(median(clauses)),
        })
    return rows


def by_variant(samples: list[dict]) -> dict:
    """One line per variant over all routes, for the screening decision."""
    result = {}
    for variant in dict.fromkeys(sample["variant"] for sample in samples):
        group = [sample for sample in samples if sample["variant"] == variant]
        heard = [sample for sample in group if not sample["cancelled"]]
        times = [sample["useful_ms"] for sample in group if sample["useful_ms"] is not None]
        result[variant] = {
            "problems": sum(bool(sample["problems"]) for sample in group),
            "gap_rate": round(100 * sum(any(gap >= GAP_NOTICED_MS for gap in sample["gaps"])
                                        for sample in heard) / max(1, len(heard))),
            "median": median(times)}
    return result


def viable(rows: dict) -> list[str]:
    """Variants worth the full run: no text problem, no more answers with a gap than the current
    one, and a median no slower than the current one."""
    base = rows["current"]
    return [name for name, row in rows.items()
            if row["problems"] == 0 and row["gap_rate"] <= base["gap_rate"]
            and row["median"] is not None and row["median"] <= base["median"]]


async def screen(corpus: dict, variants=tuple(VARIANTS), assumptions: dict = ASSUMPTIONS) -> dict:
    """The ten screening prompts once per variant."""
    chosen = [item for item in corpus["prompts"] if item["id"] in corpus["screen"]]
    samples = await _run(chosen, list(variants), 1, assumptions)
    return {"samples": samples, "rows": summarize(samples), "viable": viable(by_variant(samples)),
            "by_variant": by_variant(samples)}


async def full_run(corpus: dict, variants, runs: int = 5, assumptions: dict = ASSUMPTIONS) -> list[dict]:
    """Every prompt `runs` times per variant, alternating which variant goes first."""
    return await _run(corpus["prompts"], list(variants), runs, assumptions)


async def _run(prompts: list[dict], variants: list[str], runs: int, assumptions: dict) -> list[dict]:
    samples = []
    states = {variant: VoiceState(variant) for variant in variants}
    for run in range(runs):
        for state in states.values():
            state.requests = 0
        for number, item in enumerate(prompts):
            order = variants if (run + number) % 2 == 0 else variants[::-1]
            for position, variant in enumerate(order):
                sample = await simulate(item, variant, run, states[variant], assumptions)
                sample["order"] = position
                samples.append(sample)
    return samples


def split_rows(samples: list[dict]) -> list[dict]:
    """Per variant: the first request to a freshly started voice (cold start) against later ones
    (warm service), both without the reply cache, and answers from the cache against the rest."""
    groups = {"cold start": lambda s: s["cold"] and s["cache"] == "miss",
              "warm service": lambda s: not s["cold"] and s["cache"] == "miss",
              "cache hit": lambda s: s["cache"] == "hit", "cache miss": lambda s: s["cache"] == "miss"}
    rows = []
    for variant in dict.fromkeys(sample["variant"] for sample in samples):
        for group, which in groups.items():
            times = [s["useful_ms"] for s in samples
                     if s["variant"] == variant and s["useful_ms"] is not None and which(s)]
            middle = median(times)
            rows.append({"variant": variant, "group": group, "n": len(times),
                         "median": None if middle is None else round(middle),
                         "p95": percentile(times, 0.95)})
    return rows


def stage_rows(samples: list[dict]) -> list[dict]:
    """Median of each stage of the useful answer's wait, per variant, model replies only."""
    rows = []
    for variant in dict.fromkeys(sample["variant"] for sample in samples):
        chosen = [s for s in samples if s["variant"] == variant and s["route"] == "conversational"
                  and s["stages"]]
        medians = {stage: round(median([s["stages"][stage] for s in chosen]) or 0) for stage in STAGES}
        largest = max(medians, key=medians.get)
        rows.append({"variant": variant, **medians, "largest": largest})
    return rows


async def compare(corpus: dict, runs: int = 5, assumptions: dict = ASSUMPTIONS) -> dict:
    """Screen every variant, then the full alternating run of the viable ones (and current)."""
    screened = await screen(corpus, assumptions=assumptions)
    chosen = list(dict.fromkeys(["current", *screened["viable"]]))
    samples = await full_run(corpus, chosen, runs, assumptions)
    return {"label": SIMULATED, "corpus": corpus["version"], "runs": runs, "screen": screened,
            "variants": chosen, "samples": samples, "rows": summarize(samples),
            "splits": split_rows(samples), "stages": stage_rows(samples),
            "assumptions": assumptions}


def _cell(value) -> str:
    return "-" if value is None else str(value)


def _table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def markdown(result: dict) -> str:
    """The comparison as Markdown, labelled with where its numbers come from."""
    label = result["label"]
    out = [f"# Speech comparison: {label}\n\n",
           f"Every number below is {label}: not real performance. It shows what each way of "
           "cutting replies does under the stated assumptions; only `--real` runs and the talk "
           "log (`--db`) measure a voice.\n\n",
           f"- Corpus: {result['corpus']} ({len(result['samples']) // max(1, result['runs'] * len(result['variants']))} prompts), "
           f"runs: {result['runs']}, order alternates between variants\n",
           *[f"- {name}: {VARIANTS[name]['about']}\n" for name in VARIANTS],
           "- Times: ms from the end of the user's speech to the first sound of the useful answer "
           "(never the filler before a tool); p95 is nearest rank; hit rate is the share under the "
           "target (simple 500 ms, conversational 1000 ms); gaps: answers with a pause of at "
           f"least {GAP_NOTICED_MS} ms between their pieces.\n\n",
           "## Screening (10 prompts, 1 run)\n\n"]
    screened = result["screen"]
    out.append(_table(["variant", "samples with a text problem", "answers with a gap %", "median"],
                      [[name, row["problems"], row["gap_rate"],
                        None if row["median"] is None else round(row["median"])]
                       for name, row in screened["by_variant"].items()]))
    out.append(f"\nViable for the full run: {', '.join(screened['viable']) or 'none'}\n\n")
    out.append(f"## Full run ({result['runs']} runs)\n\n")
    out.append(_table(["variant", "route", "n", "missing", "cancelled", "text problems", "median",
                       "p95", "hit rate %", "target", "gaps %", "first clause median"],
                      [[r["variant"], r["route"], r["n"], r["missing"], r["cancelled"],
                        r["problems"], r["median"], r["p95"], r["hit_rate"], r["target"],
                        r["gap_rate"], r["first_clause"]] for r in result["rows"]]))
    out.append("\n## Cold start, warm service, cache hit and miss\n\n")
    out.append(_table(["variant", "group", "n", "median", "p95"],
                      [[r["variant"], r["group"], r["n"], r["median"], r["p95"]]
                       for r in result["splits"]]))
    out.append("\n## Where the wait goes (conversational, medians)\n\n")
    out.append(_table(["variant", *STAGES, "largest"],
                      [[r["variant"], *[r[stage] for stage in STAGES], r["largest"]]
                       for r in result["stages"]]))
    for row in result["stages"]:
        out.append(f"\nLargest remaining stage for {row['variant']}: {row['largest']}. "
                   f"Next experiment: {NEXT_EXPERIMENT[row['largest']]}.\n")
    problems = [s for s in result["samples"] + screened["samples"] if s["problems"]]
    out.append("\n## Text problems\n\n")
    out.append("".join(f"- {s['variant']} {s['id']} run {s['run']}: {', '.join(s['problems'])}\n"
                       for s in problems) or "None.\n")
    out.append("\n## Assumptions of the test doubles\n\n")
    out.append(_table(["name", "value"], [[name, value] for name, value in result["assumptions"].items()]))
    return "".join(out)


def listening_pairs(corpus: dict, seed: int = LISTENING_SEED) -> list[dict]:
    """Ten A/B pairs of synthetic text: which version is A is random (fixed seed)."""
    rng = random.Random(seed)
    pairs = []
    for item in corpus["listening"]:
        first = rng.choice(["current", "first_clause"])
        second = "first_clause" if first == "current" else "current"
        pairs.append({"id": item["id"], "text": item["text"], "A": first, "B": second})
    return pairs


def score_sheet(pairs: list[dict]) -> str:
    """A blank 1-5 score sheet that does not say which version is which."""
    out = ["# Listening score sheet (phase 09)\n\n",
           "Listen to A, then B, of each pair (files `<pair>_A.wav`, `<pair>_B.wav`). Score each "
           "from 1 (poor) to 5 (excellent): clarity, natural pauses, pronunciation (names, "
           "numbers, dates), and consistency of the voice. Leave a cell empty if unsure. The key "
           "is in a separate file: open it only after scoring.\n\n## Texts\n\n"]
    out += [f"- {pair['id']}: {pair['text']}\n" for pair in pairs]
    out.append("\n## Scores\n\n| Pair | Version | Clarity | Natural pauses | Pronunciation | "
               "Consistency | Notes |\n|---|---|---|---|---|---|---|\n")
    for pair in pairs:
        for version in ("A", "B"):
            out.append(f"| {pair['id']} | {version} |  |  |  |  |  |\n")
    out.append("\nListener: ________  Device (speakers or headphones): ________  Date: ________\n")
    return "".join(out)


def key_path(sheet: Path) -> Path:
    """Where the answer key goes: its own folder beside the score sheet's, so whoever scores
    never has it in front of them."""
    return sheet.parent / f"{sheet.name}-key" / "listening-key.md"


def answer_key(pairs: list[dict]) -> str:
    out = ["# Listening key (phase 09): open only after scoring\n\n",
           f"Seed {LISTENING_SEED}. current = whole reply, first_clause = the candidate.\n\n",
           "| Pair | A | B |\n|---|---|---|\n"]
    out += [f"| {pair['id']} | {pair['A']} | {pair['B']} |\n" for pair in pairs]
    return "".join(out)


ROUTES = {"instant": "simple", "confirm": "simple", "model": "conversational",
          "model+tools": "conversational"}


def ab_from_db(db: sqlite3.Connection) -> list[dict]:
    """Real turns from the talk log, by the chunking that spoke them (core/db.py
    add_speech_chunking) and route: first sound of the useful answer from the end of speech.
    Only counts and milliseconds; never the words."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = ("speech_chunking", "route", "answered_by", "answer_ms", "endpoint_ms", "error", "how")
    select = ", ".join(column if column in have else f"NULL AS {column}" for column in columns)
    groups: dict[tuple, dict] = {}
    for row in db.execute(f"SELECT {select} FROM turns WHERE how IN ('key', 'voice')"):
        turn = dict(zip(columns, row, strict=True))
        route = ROUTES.get(route_of(turn))
        if not route:
            continue
        group = groups.setdefault((turn["speech_chunking"] or "unknown", route),
                                  {"times": [], "missing": 0, "failed": 0})
        if turn["error"]:
            group["failed"] += 1
        if turn["answer_ms"] is None:
            group["missing"] += 1
        else:
            group["times"].append(turn["answer_ms"] + (turn["endpoint_ms"] or 0))
    rows = []
    for (chunking, route), group in sorted(groups.items()):
        times, target = group["times"], TARGETS[route]
        middle = median(times)
        rows.append({"chunking": chunking, "route": route, "n": len(times),
                     "missing": group["missing"], "failed": group["failed"],
                     "median": None if middle is None else round(middle),
                     "p95": percentile(times, 0.95), "target": target,
                     "hit_rate": round(100 * sum(ms < target for ms in times) / len(times))
                     if times else None})
    return rows


def ab_markdown(rows: list[dict]) -> str:
    return ("# Real turns by speech chunking (talk log, read only)\n\n"
            + _table(["chunking", "route", "n", "missing", "failed", "median", "p95",
                      "hit rate %", "target"],
                     [[r["chunking"], r["route"], r["n"], r["missing"], r["failed"], r["median"],
                       r["p95"], r["hit_rate"], r["target"]] for r in rows]))


def peak_memory_mb() -> float | None:
    """The process's peak memory so far (Windows: peak working set; elsewhere max RSS)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t),
                            ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t),
                            ("PeakPagefileUsage", ctypes.c_size_t)]

            counters = Counters()
            counters.cb = ctypes.sizeof(counters)
            ctypes.windll.psapi.GetProcessMemoryInfo(
                ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
            return round(counters.PeakWorkingSetSize / 1e6, 1)
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (1e6 if sys.platform == "darwin" else 1e3), 1)
    except Exception:  # noqa: BLE001 - a missing number, not a failed run
        return None


async def measure_real(tts, item: dict, variant: str, run: int,
                       assumptions: dict = ASSUMPTIONS) -> dict:
    """One prompt spoken by a real voice service (MEASURED synthesis): the scripted model
    releases each piece at its time, the voice makes them one after the other, and playback is
    computed from the audio's length (no speakers)."""
    a = assumptions
    released, stages, problems = await _released(item, variant, run, a)
    began, cpu = time.perf_counter(), time.process_time()
    played = []
    for number, piece in enumerate(released):
        wait = piece["release"] / 1000 - (time.perf_counter() - began)
        if wait > 0:
            await asyncio.sleep(wait)
        start = (time.perf_counter() - began) * 1000
        first = done = None
        audio = 0.0
        async for frame in tts.run_tts(piece["text"], f"bench-{item['id']}-{run}-{number}"):
            if isinstance(frame, TTSAudioRawFrame) and frame.audio:
                now = (time.perf_counter() - began) * 1000
                first = first if first is not None else now
                done = now
                audio += 1000 * len(frame.audio) / (2 * frame.num_channels * frame.sample_rate)
        if first is None:
            first = done = start
        hit = bool(getattr(tts, "from_cache", False))
        voice = getattr(tts, "last_voice", None) or "local"
        played.append(piece | {"first": first, "done": done, "audio_ms": audio, "hit": hit,
                               "provider": "cache" if hit else voice})
    sample = _timeline(item, variant, run, played, stages, problems, MEASURED)
    sample["cpu_ms"] = round(1000 * (time.process_time() - cpu))
    sample["peak_mb"] = peak_memory_mb()
    sample["missing"] = sample["missing"] or all(piece["audio_ms"] == 0 for piece in played)
    return sample


async def render_listening(tts, pairs: list[dict], folder: Path) -> list[Path]:
    """Write <pair>_A.wav and <pair>_B.wav: each text cut by that version's aggregator and
    spoken by the real voice, with the pauses its timeline would leave. Needs the models."""
    import wave

    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for pair in pairs:
        for version in ("A", "B"):
            chunks = await chunk_reply(pair["text"], make_aggregator(pair[version]),
                                       pieces(pair["text"], pair["id"]))
            pcm, rate, ended, began = b"", 24000, None, time.perf_counter()
            for number, (_, text) in enumerate(chunks):
                piece, first = b"", None
                async for frame in tts.run_tts(text, f"listen-{pair['id']}-{version}-{number}"):
                    if isinstance(frame, TTSAudioRawFrame) and frame.audio:
                        first = first if first is not None else time.perf_counter() - began
                        piece += frame.audio
                        rate = frame.sample_rate
                if ended is not None and first is not None and first > ended:
                    pcm += b"\0\0" * int(rate * (first - ended))
                pcm += piece
                ended = max(ended or 0, first or 0) + len(piece) / (2 * rate)
            path = folder / f"{pair['id']}_{version}.wav"
            with wave.open(str(path), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(rate)
                file.writeframes(pcm)
            written.append(path)
    return written
