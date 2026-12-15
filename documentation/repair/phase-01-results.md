# Phase 01 results: a trustworthy baseline

**Status: complete offline. Nothing live was run, so this phase gives no new speed figure for this PC.**

## What was examined

| | |
|---|---|
| Checkout | the Jarvis source repository, branch `feature/my-day`, HEAD `413b11f`, clean at the start |
| Interpreter | Python 3.13.15 in `.venv`, Pipecat 1.18.0, Windows 11 |
| Entry points | source: `pythonw -m ui.app`; build: `jarvis.pyw` through `jarvis.spec` |
| Running app | `dist\Jarvis\Jarvis.exe`, built 2026-12-14 21:11. **Not this source**: see below |

The running build was identified from its files, without starting it. 17 of its 131 plugin and page
files differ from HEAD. Its `app.js` is the one of `29f59ad`, 54 commits before HEAD. The exact commit
of its Python code is unknown. A newer folder, `dist\Jarvis-3775222`, is 14 commits before HEAD by its
name. The desktop shortcuts start the source, not a build. So old and new measurements can come from
different code, and the talk log doesn't record which.

## Reproduced and fixed

`percentile` in `core/latency.py` said "nearest rank" but used `round(p * n + 0.5)`. Python rounds
halves to the even number, so some ranks were one too high.

| Input | Before | Nearest rank, now |
|---|---|---|
| p50 of 10, 20, 30, 40, 50, 60 | 40 | 30 (the conventional median is 35) |
| p90 of 1 to 10 | 10 | 9 |
| p95 of 1 to 20 | 20 | 19 |
| a list with a missing value | error | missing value left out |

**Reports that change:** p50 for 2, 6, 10, 14... values and p90 for 10, 30, 50... values. They can only
go down. The table in `PLAN.md` (5, 139, 247 and 129 turns) is not affected.

`turn_report` also changed: each row now has the conventional median, p95, how many turns it applies to
and how many of those have no measurement. "Talking over Jarvis" applies only to turns where that
happened. A database without the newer columns is read as it is.

## What was added

- `core/latency.py`: `summary`, `read_rows`, `outcome`, `outcomes`; `percentile` fixed
- `scripts/baseline.py`: the one command for later phases
- `scripts/baseline_corpus.json`: 30 made-up sentences (10 local, 10 model, 10 read-only tool;
  21 English, 9 Romanian) with a fixed id, expected route, expected side effects and scoring rule
- `tests/test_baseline.py`: 23 tests
- `CLAUDE.md`: two lines about the command
- `documentation/repair/phase-01-baseline.md`: the saved report

## The command to rerun

```powershell
.\.venv\Scripts\python.exe -B scripts/baseline.py --save documentation/repair/phase-01-baseline.md
```

Use another file name in later phases and compare the two files. Only the "Source" line may change
unless routing or the arithmetic changed.

## Simulated or measured

- The default report is **simulated**. Its times are fixed numbers that test the arithmetic and the
  counting. They will not improve when Jarvis gets faster.
- The 30 sentences go through the **real router and real sentence patterns** with fake commands. This
  does show routing regressions.
- **Measured** times come only from `--db`, which opens a talk log read-only and prints counts and
  times, never words. It was tested on made-up data only.

The audit's figures (median total 2,992 ms, synthesis 1,474.5 ms, newest 20 rows) were not checked
again. They remain reference data.

## The three existing scripts

| Script | Touches |
|---|---|
| `latency_report.py` | The real talk log. It opens it for writing: creates a missing file and adds missing columns |
| `bench_voice.py` | Real local voice models on the CPU; may download one the first time. No account or speakers |
| `tts_latency.py` | Microsoft's online voice (edge-tts), local models, and the speakers unless `--quiet` |

None of the three calls a paid service. None was run.

## Commands and results

| Command | Before | After |
|---|---|---|
| The four named test files | 33 passed | 33 passed, plus 23 in `test_baseline.py` |
| Full suite | 1,271 passed, 1 failed (11 min 47 s) | 1,294 passed, the same 1 failed (11 min 34 s) |
| `ruff check` | clean | clean |
| `git diff --check` | clean | clean |
| `baseline.py` twice | - | identical files |
| 30 sentences | - | 30 pass; six deliberately wrong expectations all fail |

**Failed before this phase, and left alone:** `tests/test_group_b.py::test_opt_in_budget_and_reset`. It
expects effort `"low"` when the model goes back to Haiku. Commit `64d4b15` stopped sending effort for
Haiku on purpose and did not update the test.

## Limits

- The routing check can't show which tool Claude picks or whether an answer is right. It checks that
  no instant command takes the sentence and that the expected tool exists and is "safe".
- Commands are fake, so a real one that hands the sentence back to Claude is imitated only for
  "open ..." (it knows two apps). M04 depends on that.
- The `protocols` plugin is left out: its commands are the ones the user saved. Typed input is
  simulated, so the microphone, speech recognition and wake word are not covered.
- The talk log can't tell a cancelled reply from a lost one, and has no voice, build or tool time per
  turn. The report therefore has one group, "no reply (cancelled or lost)". This is for phase 04.
- A reply that was interrupted halfway counts as a normal reply.

## Not done: measured latency on this PC

It needs the user's own talk log. To get it, use Jarvis for at least 20 spoken questions with one
build and one voice, then run:

```powershell
.\.venv\Scripts\python.exe -B scripts/baseline.py --db "$env:LOCALAPPDATA\Jarvis\data\jarvis.db" --last 100
```

That path is for the built app; started from source, the log is `data\jarvis.db`. Write down the build
and the voice, because the log doesn't have them.

## Rollback

Revert this phase's commit. No database, setting or saved data changed. To undo only the changed
reports, restore `turn_report` and keep the corpus and the `percentile` fix.

## Next

Phase 02 (approval) can start. It should first run the command above and expect 30 of 30. L06 ("Cancel
the timer") is the only sentence that covers a yes, so phase 02 needs its own approval tests.
