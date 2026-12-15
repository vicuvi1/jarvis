# Phase 01 of 13: Establish a trustworthy baseline (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Audited checkout: `413b11f` (2026-12-15 00:23, "Phase 1 & 2: shared TCPConnector ..."). It was
  never on `main`: it is the tip of `feature/my-day` (14 commits after `a04d8fd`).
- `main` before this phase: `16aca12` (2026-12-15 11:23, Signal workspace), 12 commits that
  `feature/my-day` did not have (roadmap phases 6 to 8, CI fixes, Signal workspace).
- So the audited code and `main` had diverged. Later phases target code that existed only on
  `feature/my-day` (WholeReplyAggregator, Cartesia option, review phases 1 to 7), so this phase
  first merged `feature/my-day` into `main` (`aeb7b68`). Conflicts and how they were kept:
  - `core/backup.py`: main's daily housekeeping backup kept; my-day's one-click
    `export_backup` (settings page) rebuilt on the same safe copy (`copy_database`, `.zip.part`).
  - `ui/web/index.html`, `ui/web/orb.js`: main's Signal stage and orb kept; my-day's audio
    badge (`stage-audio`) added. My-day's quick-ask pill and shortcut row are not in the page
    (their JS uses `?.` and does nothing without them).
  - `ui/app.py`: `NO_RESTART` is the union (`stop_key` plus the phone settings).
  - `brain/pipeline.py`: request ids (main) together with `can_approve` (my-day).
  - `voice/colour.py`: my-day's sentence-only pieces (shorter pauses) kept.
  - Tests: union of both sides' self-check stand-ins.
- Working tree at the start: clean. No local Windows changes were visible from here.
- Interpreter: CI Python 3.13.18 on Ubuntu; the app's own venv on Windows was not reachable.
  Pipecat `pipecat-ai==1.18.0` (requirements.lock). Entry point `jarvis.pyw` (PyInstaller
  `jarvis.spec`), `ui/app.py` in development. Packaged build version: unknown (not launched).

## Files edited

- `core/latency.py`: `percentile` fixed, `median` added.
- `core/baseline.py` (new): outcome classes, statistics, report, synthetic fixture, corpus scoring.
- `scripts/baseline.py` (new): the one command later phases rerun.
- `tests/fixtures/baseline_corpus.json` (new): 30 synthetic prompts.
- `tests/test_baseline.py` (new, standard library only), `tests/test_baseline_corpus.py` (new).
- `tests/test_latency_report.py`: two more percentile cases.
- Merge follow-ups: `ui/app.py` import order and `tests/test_results.py` (the two lint errors
  that made CI fail on `main` at `16aca12` before any test ran); `tests/test_group_b.py` and
  `tests/test_phase1_fixes.py` (below).

## Reproduced behaviour and fix

- Percentile: the old index `round(p * n + 0.5) - 1` used Python's round-half-to-even, so it
  picked one rank too high for some sizes: p50 of [10, 20, 30, 40, 50, 60] gave 40 (nearest
  rank is 30, conventional median 35), p90 of 1..10 gave 10 (should be 9), p95 of 1..20 gave 20
  (should be 19). None values were not skipped. Now: the ceil(p x n)-th smallest value, None
  left out. 8 of the new tests failed on the old code and pass now.
- Changed reports: `scripts/latency_report.py` and the window's p50/p90 can drop by one rank
  for some sample sizes (even n at p50, n = 10 at p90). The existing report tests still pass.
- Measurement scripts reviewed: `scripts/latency_report.py` reads the real `jarvis.db` and
  runs migrations on it through `connect()` (writes); `scripts/bench_voice.py` loads local
  voice models (may download one); `scripts/tts_latency.py` uses the online edge-tts service,
  the speakers and local models. None of these was run here. The new `scripts/baseline.py`
  needs no account, device, network, model or paid service, and opens a real database read only.

## The baseline command

    python scripts/baseline.py                      # fixture, simulated timings
    python scripts/baseline.py --previous-schema    # same fixture, turns table before roadmap phase 5
    python scripts/baseline.py --db data\jarvis.db  # the real talk log, read only, numbers only
    python scripts/baseline.py --json

- Fixture `baseline-fixture-1`: 14 turns (13 asked, 1 started by Jarvis) covering instant,
  AI, AI with a tool, yes/no answer, intentional silence, cancelled, talked over, reply without
  audio, failed and no answer; plus 4 performance rows. Every text is a SYNTHETIC marker; a test
  checks none reaches the report.
- Outcomes are counted over the user turns (denominator printed). Timings leave out missing
  values and print how many were left out. Percentiles are nearest rank; the median column is
  the conventional median, labelled.
- Two runs give identical output (tested in-process and through the command).
- Fixture output saved as `documentation/phases/phase-01-baseline.md`. All its timings are
  simulated; they are not device measurements and say nothing about the current build.
- On the previous schema the talked-over turn counts as an AI reply, because that table has no
  `interrupt_ms` column. That is a limit of the old data, shown in the report's "lacks" line.

## Benchmark corpus (`baseline-corpus-1`)

10 local commands, 10 brief model questions, 10 read-only tool questions; English and Romanian,
short and long, dates, numbers and near misses ("What time zone is Tokyo in?", "What time is
my first meeting on Monday?"). Each item has a stable id, expected route, expected side effects
and a scoring rule. `tests/test_baseline_corpus.py` sends all 30 through the real router with
every plugin loaded, a temporary database and fake speakers: 30 of 30 take the expected route
(local ones answered without AI, the other 20 left to the AI). Whether the AI then calls no tool
or only read-only tools is not scored yet: that needs the model (a later phase, with fakes).

## Commands and results

| Check | Where | Result |
|---|---|---|
| `pytest --noconftest tests/test_baseline.py` | this Linux session, no app packages | 26 passed |
| `ruff check .` | GitHub Actions, Ubuntu, Python 3.13 | all checks passed |
| full suite `pytest -m "not needs_models and not needs_hardware and not network"` | GitHub Actions run 49579493474 on `559cf3e` | 1349 passed, 37 skipped, 1 deselected, 0 failed |
| `git diff --check` | this session | clean |

Before this phase: `main` at `16aca12` failed CI at lint, so its tests had not run. The merge
alone ran 1319 passed, 2 failed:
- `test_group_b::test_opt_in_budget_and_reset` expected effort "low" for everyday Haiku, but
  `feature/my-day` (64d4b15) deliberately sends no effort when Haiku's thinking is off. The
  expectation now says `None`; Sonnet medium and Opus high are still checked.
- `test_phase1_fixes::test_orb_pauses_when_resting` looked for my-day's simpler pause rule; the
  kept Signal orb pauses while resting only when idle, with no job running and a still pose.
  The test now checks that rule.

Not run (with the procedure for the Windows PC):
- The PowerShell commands of the phase, in the app's venv:
  `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q tests/test_baseline.py tests/test_baseline_corpus.py tests/test_latency_report.py tests/test_turns.py tests/test_mistakes.py tests/test_shared_connection.py --tb=short`,
  then the full suite, `.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts` and `git diff --check`.
- The 37 skipped tests (Windows API, models, hardware) and anything with real audio devices.
- `python scripts/baseline.py --db data\jarvis.db` on the real talk log (gives recorded device
  timings; prints only counts and milliseconds).
- The local app on the Windows desktop was not updated: no connection to that PC from here.
  To update: `git fetch` and `git checkout main` / `git pull` in `C:\Users\victo\Projects\jarvis`
  (it is on `feature/my-day`; that branch is fully contained in `main` now).

## Remaining risks

- The merge was checked by the Linux test suite only. The page (`index.html`, `orb.js`) was
  syntax-checked but not looked at in a window.
- CLAUDE.md still says everyday Haiku gets effort low; the code sends none when thinking is off.
- Historical audit figures (median total 2,992 ms over 20 rows) are reference data only.

## Rollback

- Phase 01 only: `git revert 559cf3e` (the report path; keep the corpus if useful).
- The merge: `git revert -m 1 aeb7b68` brings `main` back to its own line without my-day's work.

## Next dependency

Phase 02 (approval across all action paths) can start on `main`. Rerun the baseline with
`python scripts/baseline.py`; compare device timings only from `--db` runs, never the fixture.
