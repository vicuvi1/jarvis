"""Phase 09 speech comparison: how replies are cut for the voice (voice/speech_bench.py).

    python scripts/speech_bench.py                     # simulated: screen 10, then 30 x 5
    python scripts/speech_bench.py --runs 1 --json     # the same, quicker, as JSON
    python scripts/speech_bench.py --sheet DIR         # listening score sheet and its key
    python scripts/speech_bench.py --db data/jarvis.db # real turns by speech_chunking (read only)
    python scripts/speech_bench.py --real natural      # real local voice (needs the model)
    python scripts/speech_bench.py --real edge --allow-online   # the online voice (internet)
    python scripts/speech_bench.py --real natural --listen DIR  # also the listening WAV files

Without --real or --db everything is SIMULATED with test doubles: not real performance.
Only synthetic text is used; with --db only counts and milliseconds are printed.
"""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from voice import speech_bench as bench


def make_voice(name: str, language: str, allow_online: bool):
    """A real voice service as the app builds it."""
    from core.settings import DEFAULTS
    from voice.edge import EdgeVoice
    from voice.speech import make_tts

    if name == "edge":
        if not allow_online:
            raise SystemExit("--real edge sends the synthetic text to Microsoft: add --allow-online")
        # The voices and speed a new profile speaks with (core/settings.py DEFAULTS).
        voice = EdgeVoice(DEFAULTS["edge_voice_ro" if language == "ro" else "edge_voice"],
                          DEFAULTS["edge_rate"], DEFAULTS["edge_pitch"])
        return make_tts(language, "natural", "bm_george_fable", voice, "auto")
    return make_tts(language, name, "bm_george_fable" if name != "piper" else None)


async def real(args, corpus) -> dict:
    from voice.speech import warm_phrases, warm_up

    voices, cold = {}, {}
    samples = []
    variants = ["current", "first_clause"] if args.real == "edge" else ["local"]
    for run in range(args.runs):
        for number, item in enumerate(corpus["prompts"]):
            order = variants if (run + number) % 2 == 0 else variants[::-1]
            for position, variant in enumerate(order):
                key = (variant, item["language"])
                if key not in voices:
                    began = time.perf_counter()
                    voices[key] = make_voice(args.real, item["language"], args.allow_online)
                    await warm_up(voices[key])
                    if bench.VARIANTS[variant]["warm"]:
                        await warm_phrases(voices[key], lambda: True, pause=0)
                    cold[f"{variant} {item['language']}"] = round(1000 * (time.perf_counter() - began))
                sample = await bench.measure_real(voices[key], item, variant, run)
                sample["order"] = position
                samples.append(sample)
    return {"label": bench.MEASURED, "cold_start_ms": cold, "rows": bench.summarize(samples),
            "splits": bench.split_rows(samples), "stages": bench.stage_rows(samples),
            "samples": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--sheet", type=Path, help="write the listening score sheet here (the key goes to <folder>-key)")
    parser.add_argument("--db", type=Path, help="a jarvis.db to read (never written)")
    parser.add_argument("--real", choices=("natural", "kokoro", "piper", "edge"))
    parser.add_argument("--allow-online", action="store_true")
    parser.add_argument("--listen", type=Path, help="with --real: write the listening WAV files here")
    args = parser.parse_args()
    corpus = bench.load_corpus()
    if args.sheet:
        pairs = bench.listening_pairs(corpus)
        args.sheet.mkdir(parents=True, exist_ok=True)
        (args.sheet / "listening-score-sheet.md").write_text(bench.score_sheet(pairs), encoding="utf-8")
        key = bench.key_path(args.sheet)
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text(bench.answer_key(pairs), encoding="utf-8")
        print(f"Wrote the score sheet to {args.sheet} and its key to {key.parent}")
        return
    if args.db:
        from core.baseline import open_read_only

        db = open_read_only(args.db)
        try:
            rows = bench.ab_from_db(db)
        finally:
            db.close()
        print(json.dumps(rows, indent=2) if args.json else bench.ab_markdown(rows), end="")
        return
    if args.real:
        if args.listen:
            voice = make_voice(args.real, "en", args.allow_online)
            paths = asyncio.run(bench.render_listening(voice, bench.listening_pairs(corpus), args.listen))
            print(f"Wrote {len(paths)} listening files to {args.listen}")
            return
        result = asyncio.run(real(args, corpus))
        print(json.dumps({key: value for key, value in result.items() if key != "samples"}, indent=2))
        return
    result = asyncio.run(bench.compare(corpus, args.runs))
    if args.json:
        print(json.dumps({key: value for key, value in result.items() if key != "samples"}, indent=2))
        return
    print(bench.markdown(result), end="")


if __name__ == "__main__":
    main()
