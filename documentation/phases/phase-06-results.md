# Phase 06 of 13: Bound voice caching and prevent stale audio (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `fcad795` (Phase 05 result), clean working tree.
- Earlier partial attempt: branch `claude/project-thread-77zymp` had one commit, `26379ce`, with the
  regression tests only (no fix). It was cherry-picked onto `main` as `175e58e` and built on;
  nothing in it was changed. No other branch had Phase 06 work.
- `8c9050b`: the fix, two extra tests and a CLAUDE.md note. Then this report. Pushed to `main`.
- No Windows checkout, microphone, speakers, real voices or Victor's recordings or cache folder were
  used. Everything ran on synthetic PCM, stand-in voices, fake disk loaders and pytest temp folders.

## Reproduced behaviour (before)

The regression tests ran on the old `voice/reply_cache.py` here: **17 failed, 9 passed**.

- 80 distinct disk hits (`Volume 0.` … `Volume 79.`, fake `_load`, synthetic PCM, no speech
  service called): the memory cache grew past the bound (`assert 65 <= 64` on the 65th insert, all
  80 kept at the end). A disk hit was inserted without eviction. The same happened with a mix of disk
  hits and generated clips.
- Disk clips were read whole without checks: truncated, empty, 3-channel, 8-bit, 1 kHz and oversized
  WAV files were all used as audio (the test expected a miss and got 0 speech calls).
- An oversized file was opened and read in full.
- Clips were written in place (`wave.open(path, "wb")`): a reader could see half a clip, and a
  failed write could leave a broken file.
- The key had no engine and no format version: the two Kokoro models (int8 "kokoro" and full
  "natural") and Piper with the same voice name shared clips, and a format change could not retire
  old clips.
- No disk budget: the folder could only grow.

Already correct before (proven by tests that passed on the old code too): disallowed and personal
text is never cached, an interrupted or failed generation is never cached, a phrase the online voice
failed on is not stored under the online key (Phase 05), and a cached "Done." never stands in for
running the command (the plugin ran 3 times for 3 "lights on", the voice was asked once).

## Fix

`voice/reply_cache.py`:
- One helper, `_remember`, for generated and loaded clips: puts the key last and evicts the least
  recently used until at most `MAX_REPLIES` (64) remain. A read moves the key to the end.
- `allowed()`: the same `COMMON`/`NUMBERED` filter as before; `MAX_BYTES_PER_REPLY` (192 kB) kept.
- `_load`: `stat` first; a file not between 44 and 44 + 192,000 bytes is a miss without being opened.
  Then the header must say 16-bit, 1-2 channels, 8-48 kHz, and frames × channels × 2 + 44 must equal
  the file size; the read must return exactly that. Anything else (or any read error) is a miss and
  the phrase is spoken and saved again. A good disk hit touches the file's time (recency for pruning).
- `_save`: writes to `<name>.wav.<random>.tmp` in the same folder, then `os.replace` onto the clip.
  A failed write removes its temp file and logs only the error type. Only complete phrases with one
  rate/channel layout are saved (unchanged).
- Key (`_identity`): `FORMAT_VERSION` (2), and for the online voice only the speaker string
  (`edge:<voice> <rate> <pitch>`), since local settings do not change that sound; for local voices
  the engine (`voice_engine`), voice, language, speed / length scale, blend speed, polish and speaker.
  The transformed text (delivery, spoken English) stays part of the key, as before.
- Disk budget: `DISK_BUDGET_BYTES` = 50 MB; past it the least recently used own files are removed
  until `DISK_KEEP_BYTES` = 40 MB are left. "Own files" are only names matching `<20 hex>.wav` and
  leftover `<20 hex>.wav.<x>.tmp` directly in the cache folder; other files, other names and
  subfolders are never touched. The folder is scanned once per voice service (first save), then a
  running estimate is kept; it is scanned again only when the estimate passes the budget.

`voice/speech.py` `make_tts`: sets `tts.voice_engine` to the engine that really speaks
(`tts_for_language`, so German "natural" is "piper").

### Why 50 MB

A clip is 16-bit mono at 22-24 kHz, about 48 kB per second: "Done." ≈ 45 kB, "The volume is 45
percent." ≈ 90 kB, a time ≈ 70 kB. For one voice the ~36 fixed phrases and all 202 volume phrases
come to about 16 MB. The 1,440 possible times could add ~100 MB over months, and each voice or
speed change starts a new set. 50 MB keeps every fixed and volume phrase of the current voice plus
several hundred times; pruning down to 40 MB means a scan happens at most once per ~10 MB of new
clips. (Estimates from the byte rate, not measured on the PC.)

## Files edited

voice/reply_cache.py, voice/speech.py, tests/test_reply_cache.py (from the earlier attempt, plus 2
tests), tests/test_edge_tts.py (+1), tests/test_voice_choice.py (+1), CLAUDE.md, this report.

## Tests

`tests/test_reply_cache.py` (Phase 06 part): 80 disk hits keep exactly the newest 64 (`Volume 16.`
… `Volume 79.`, bound checked after every insert, 0 speech calls, 80 loads); 150 mixed disk/generated
inserts stay bounded and a frequently used "Done." survives; a memory hit refreshes recency;
disallowed text in neither cache; 7 malformed clips (garbage, truncated, empty, 3 channels, 8-bit,
oversized, 1 kHz) are safe misses and are replaced by a good clip; an oversized clip is refused
without `wave.open`; failed/interrupted generation leaves nothing on disk; the clip is written whole
in the same folder then moved; a failed move leaves no clip and no temp file; two writer threads and
one reader thread never see half a clip; same text under two voices and two engines → 4 separate
clips; a clip of an older format is not reused; the budget prunes only the oldest own clips and keeps
`notes.txt`, `123.wav` and a subfolder; a clip used from disk survives pruning; the folder is scanned
at most once for 15 phrases; a leftover temp clip is pruned first and a foreign `download.tmp` stays;
cancelling a disk replay keeps the clip and the bound; a cached reply never replaces running the
command.
`tests/test_edge_tts.py`: an online clip is keyed by the online voice only (another local voice,
engine and speed reuse it; another edge rate does not).
`tests/test_voice_choice.py`: `make_tts` sets `voice_engine` (piper, natural, German → piper).

## Commands and results (Linux, Python 3.13.18, pipecat-ai 1.18.0, venv from `pip install -e ".[dev]"`)

| Command | Result |
|---|---|
| `pytest tests/test_reply_cache.py` on the old code (`175e58e`) | 17 failed, 9 passed (verified failing before) |
| `pytest tests/test_reply_cache.py tests/test_edge_tts.py tests/test_local_delivery.py tests/test_voice_choice.py` | 94 passed |
| same + `tests/test_speech_recovery.py` (under `xvfb-run`) | 118 passed |
| `xvfb-run -a pytest -q -p no:cacheprovider -m "not needs_models and not needs_hardware and not network"` (whole suite incl. slow) | 1493 passed, 37 skipped, 1 deselected, 0 failed |
| `ruff check brain core plugins voice ui tests scripts` and `ruff check .` | All checks passed |
| `git diff --check` | clean |

Without `xvfb-run` one existing test (`test_the_window_has_a_keyboard_reachable_replay_button`) cannot
import pynput (no X display); CI uses `xvfb-run` as well. Not related to this phase.

## Not run (needs the Windows PC)

- The phase's PowerShell commands on Windows; the same files ran here on Linux.
- `os.replace` while another process has the clip open (Windows can refuse it: the code then logs,
  removes its temp file and keeps playing; tested only with a simulated `PermissionError`).
- Real Kokoro/Piper/edge-tts clips, real sizes on disk and playback of cached clips through the
  speakers; the real `data/tts_cache` folder was not opened or changed.

## Remaining risks

- The key changed (format version 2, engine): every existing clip is a miss once and is spoken and
  saved again. The old files are not deleted on purpose; they match the cache's own name pattern, so
  the budget removes them as the least recently used once the folder passes 50 MB.
- The byte estimate is per voice service; two services writing to one folder (engine restart while
  one still runs) can overshoot until the next scan. Each starts with a real scan.
- Pruning can remove another writer's in-progress temp file only when everything older is already
  gone; that write then fails and is logged (no broken clip).
- Disk budget numbers are estimates from the byte rate, not measured on Victor's PC.

## Rollback

- If disk validation causes misses or errors: make `ReplyCache._load` return `None` (bypass disk
  reads). The bounded memory path (`_remember`) stays.
- Full rollback: revert `8c9050b` (and `175e58e` for the tests). Existing cache files are left as
  they are in both cases; nothing deletes the user's cache.

## Next dependency

Phase 07 can rely on: the reply cache holding at most 64 clips, only allowed fixed phrases, keyed by
engine/voice/format, and disk clips that are complete or ignored. Victor's desktop still needs the
pull/update after the phases.
