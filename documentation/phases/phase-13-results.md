# Phase 13 of 13: Verify the integrated Windows build and document remaining gaps (results)

Date: 2026-12-15. Done in a Linux cloud container on branch `phase-13`, not on the Windows PC.

## Verdict

- **Release candidate: not verified.** Every offline check that can run here passes, and no
  unintended action, missing approval, data loss, privacy leak, duplicate write or failed startup was
  found. But the essential device and packaging checks (Windows, microphone, speakers, real voices,
  real accounts, the packaged Jarvis.exe) were **not run**, so the candidate stays unverified until
  the PC procedure below passes. Nothing was published, tagged or deployed.
- **Speed targets: not shown to be met.** No real latency was measured. The phase 09 simulation
  (assumed timings) misses the 1 s AI-answer target with both speech variants; instant replies through
  the online voice miss 500 ms unless cached.
- Two packaging defects were found and fixed (tests first): the build recipe excluded matplotlib, so
  the packaged app could not draw charts; and a packaged app had no BUILD stamp, so its timing rows
  said "unknown" and a staged build could not be told from another. Both are unverified on a real
  build.

## Source revision

- Start: `main` at `485f1a6` (phases 01-12 merged), clean tree, branch `phase-13`.
- Commits: `41e72b5` release smoke tests and synthetic old profiles (one test failing on the old
  recipe), `e98b096` recipe no longer excludes matplotlib, `f86b724` build-stamp test (failing),
  `9896f35` the stamp, then this report and `release-notes.md`.
- No real profile, talk log, recording, account, microphone or network service was used. Old
  profiles were made by the older builds' own code from git (`559cf3e`, `829a855`, and `413b11f` for
  the rollback check) in temporary folders, with synthetic rows.
- Interpreter: Python 3.13.18 (shared Linux venv), pipecat-ai 1.18.0, ruff 0.17.7. The venv differs
  from `requirements.lock` (the Windows-tested pins) in 49 lines, e.g. piper-tts 1.9.1 here vs 1.9.0
  locked; Windows-only packages (pycaw, pywin32, pythonnet, comtypes) are stood in by
  `tests/conftest.py`.

## Files edited

- `tests/test_release_smoke.py` (new, 11 tests), `tests/fixtures/old_profiles/core-559.sql` and
  `core-829.sql` (new: synthetic profiles in the schema of phase 01 and of just before phase 08).
- `jarvis.spec` (matplotlib no longer excluded; BUILD stamp added to the app's files),
  `core/build.py` (`stamp`, `git_output`), `CLAUDE.md` (one sentence in the upkeep bullet).
- `documentation/phases/phase-13-results.md` (this), `documentation/phases/release-notes.md`.

## 1. Phase matrix (checked against the tree, not the reports)

For each phase I looked for the named code in the current tree (the symbols, settings, migrations
and UI hooks each report names, all present), ran its own tests on the merged tree, and replayed its
benchmark where one exists. "Result" is what ran here.

| Phase | Original finding | Code change (commits) | Regression tests | Result here | Remaining limitation | Rollback |
|---|---|---|---|---|---|---|
| 01 baseline | audited `413b11f` not on main; percentile off by one rank | merge of feature/my-day, `core/latency.percentile/median`, `core/baseline.py`, `scripts/baseline.py` (`aeb7b68`, `559cf3e`) | test_baseline (26), test_baseline_corpus (2), test_latency_report (5) | 33 passed; `scripts/baseline.py` fixture report identical to the documented one | real talk log never read; CLAUDE.md effort note | `git revert 559cf3e`; merge: `git revert -m 1 aeb7b68` |
| 02 approvals | volume/mute and their tool/job/protocol paths ran without a yes; late bare yes ran a job | system plugin confirm + `prepare`/`still_as_asked`, `Tool.question`, `voice_unanswered_at` (`f5a7543`, `f821cee`, `ecab4c5`) | test_approval_paths (44) | 44 passed; routing corpus: 0 speaker writes without a yes | real pycaw; one extra step for every volume change | revert phase commits; never partially re-enable unconfirmed volume |
| 03 undo | undo flipped mute, lost level, chained | `change_speakers`, `restore_speakers` (`950dd3f`, `bcdfc82`) | test_speaker_undo (32), test_undo (8) | 40 passed | real driver mute behaviour; Bluetooth id changes | revert `bcdfc82` |
| 04 latency | model time invented for instant turns; ack ended the timer | turn-bound markers, `breakdown`, `add_timing_details` (`fa75967`, `8861feb`, `f7c62df`) | test_latency_markers (18) | 18 passed; migration step 5 repeatable on both old profiles | real Pipecat event order; build id was "unknown" in exe (fixed here, unverified) | revert `f7c62df`, `8861feb`; columns stay |
| 05 speech recovery | a stalled online stream lost the phrase silently | `FirstAudioTimeout`/`StallTimeout`, replay frame, "Say it again" (`28a3c23`…`9de2bcb`) | test_speech_recovery (24) | 24 passed | real edge-tts network; 4.5 s deadlines untuned | revert `9de2bcb`, `b7df3bc`, `c9d8b54` |
| 06 cache | memory cache unbounded on disk hits; unchecked disk clips | `_remember`, checked `_load`, atomic `_save`, key v2, 50 MB budget (`175e58e`, `8c9050b`) | test_reply_cache (28) | 28 passed | real cache folder; `os.replace` with a reader on Windows | `_load` → None, or revert `8c9050b` |
| 07 failures | Google errors disabled the plugin, raw provider text, login deleted | `core/failures.py`, Google/weather/app reasons (`c7ac2e1`, `4ca0002`) | test_service_failures (64) | 64 passed | live Google/Open-Meteo/app launch; `smoke_services.py` not run | revert fix commit; `READ_TRIES = 1` |
| 08 routing | polite/near phrasings went to the AI | `without_courtesy`, clock/timer/volume patterns (`685c834`, `ce72369`, merge `56886ee`) | test_routing_phase08 (26) + corpus | 26 passed; replay below identical to the report | user's own phrasings; 2 eval misses | revert `ce72369` or one pattern line |
| 09 speech | first chunk split initials/dates; no benchmark | `keeps_going`, opt-in `PhraseAggregator` + warming, `speech_bench` (`4398e0c`, `4f7968a`, `4b36b7f`, merge `ebf008d`) | test_speech_chunking (376), test_speech_bench (13) | 389 passed; simulated bench identical to the report | all timings simulated; no listening scores | setting `speech_chunking` = current (default) |
| 10 stop | stale recovery over Stop; noise re-asked; echo yes approved; "stop the timer" declined | `waiting_for_words`, `stopped_contexts`, `over_speech`, `STOP_SOMETHING` (`d0c6cd0`, `0304f24`, merge `567cc51`) | test_stop_reliability (60) | 60 passed | room matrix blank; real echo canceller | push-to-talk; revert `0304f24` |
| 11 retention | turning recordings off deleted them; recording by default; private rest leak | `core/retention.py`, `keep_history`, `text_kept` (`730a5a5`, `fd1fe27`, merge `6a1b4ea`) | test_retention (14) | 14 passed; old profiles keep recording and are asked (smoke) | window not seen in pywebview; no history delete | disable delete routes; keep default False |
| 12 desktop | vague states, late events overwrote, approvals unclear, raw errors, focus lost | `stateLabel`, `watchExpiry`, `plain_error`, `code_of` (`45f9bcf`, `0c524fb`, merge `485f1a6`) | test_desktop_states (53) | 53 passed (Chromium headless) | WebView2, scaling, Narrator | revert `ui/web/*` of `0c524fb` |
| 13 integration | full suite, packaging, profiles never checked | smoke tests, recipe fixes (this phase) | test_release_smoke (11) | 11 passed | no build; no PC | revert `9896f35`, `e98b096` |

The per-file counts above come from one run of those files together: 841 passed, 0 failed.
Earlier phases' "before" failure counts were not re-run here (their reports name the CI runs).

Integration checks across phases (things no single phase could see):
- Core migrations from phases 04, 07, 09 and 11 are merged in this order: `add_timing_details`,
  `add_tool_call_reasons`, `add_text_kept`, `add_speech_chunking` (steps 5-8). Every step only adds a
  column when it is missing, so a database that ran them in another order would still end equal.
- A profile from phase 01's schema (version 4) and one from just before phase 08 (version 6) both
  migrate to version 8, keep every row, search the history index, pass `integrity_check`, and a
  second start changes nothing (schema and row counts equal). Their tables and columns equal a fresh
  profile's.
- Phase 09's warming runs only with `speech_chunking` "first_clause", never in private mode
  (`_idle_for_warming`); phase 10 ignores failures of the warm-up contexts.
- The "never awaited" RuntimeWarnings in the suite (`EventBus.publish`, `VoiceEngine._publish_reply`)
  are the same on `829a855` (checked: 114 passed with the same two warnings on both), so not new.

## 2. Full offline suite and Ruff

Commands (Linux equivalents of the phase's PowerShell commands):

```
xvfb-run -a python -B -m pytest -p no:cacheprovider -q tests/test_selfcheck.py tests/test_offline.py tests/test_offline_brief.py tests/test_whole_engine.py tests/test_shared_connection.py tests/test_final_phases.py --tb=short
xvfb-run -a python -B -m pytest -q -p no:cacheprovider -m "not needs_models and not needs_hardware and not network" --durations=20 -rs --tb=short
ruff check --no-cache brain core plugins voice ui tests scripts      (and ruff check .)
git diff --check
```

| Run | Result |
|---|---|
| phase command 1 (six files) | 38 passed |
| full suite on `485f1a6` (start) | **2099 passed, 37 skipped, 1 deselected, 0 failed**, 33 warnings, 350.6 s |
| full suite on `phase-13` (end, `9896f35` + docs) | **2110 passed, 37 skipped, 1 deselected, 0 failed**, 34 warnings (one more Piper warning from the new import test), 288.3 s |
| phase 01 (CI on `559cf3e`) | 1349 passed, 37 skipped, 1 deselected, 0 failed |
| ruff, both scopes | All checks passed! |
| `git diff --check` | clean |

- Growth since phase 01: +750 tests (02 +44, 03 +32, 04 +18, 05 +24, 06 +26, 07 +64, 08 +26,
  09 +389, 10 +60, 11 +14, 12 +53 by the reports), no failures, no test removed or weakened that I
  found; superseded assertions are listed in each report with their stricter replacements.
- Skips (37, same count as phase 01): 34 "uses the Windows API" (gemini 16, receipts 6,
  benchmark_briefing 4, natural_talk 3, protocols 2, desktop_app, documents, wake_word incl. the
  second-instance mutex test) and 3 "needs Microsoft Edge" (browser plugin). Deselected 1: marker
  filter. These are exactly the Windows-only checks still to run on the PC.
- Slowest: test_desktop_states fade test 18.1 s (fake clock in Chromium), first_plugins routine
  13.3 s, protocol_triggers 13.3 s, call_audio 13.2 s and 10.3 s; everything else under 5 s.
- Warnings (33): Pipecat's Piper import (below); `websockets.legacy`/`WebSocketServerProtocol`
  deprecations from Pipecat's websocket transport (vendor, used by phone calls); aiohttp
  `NotAppKeyWarning` in `plugins/companion/server.py:74` (cosmetic); PyAV `AudioStream.layout`
  deprecation in `tests/test_voice_note.py`; "coroutine ... was never awaited" from engine test fixtures
  (pre-existing, see above). None is a failure; none is new in phases 08-12.

### Piper deprecation warning

`pipecat/services/piper/tts.py:30` does `from piper import PiperVoice, SynthesisConfig`. Since
piper-tts 1.9.0 the `piper` package is only an alias of `piper_tts` that warns "'import piper' will
stop working in piper 2.0". Checked here without touching the venv:
- piper-tts 1.9.0 (locked) and 1.9.1 (this venv) both carry the warning; 1.8.0 does not (wheel
  inspected).
- With 1.8.0 placed first on the path, `import pipecat.services.piper.tts` works and gives
  `PiperTTSService` with no warning (smoke test, `-W error` for that module). Pipecat 1.18.0 is the
  newest release and still imports `piper`.
- Pipecat itself requires `piper-tts>=1.3.0,<2`, so the alias cannot disappear under it.
- Decision: **no constraint change.** Pinning `piper-tts<1.9` would only silence a harmless warning
  and would change the Windows-tested `requirements.lock` without a Windows run. The real risk (piper
  2.0) is already excluded by Pipecat; `test_pipecats_piper_import_works_and_piper_stays_below_2`
  now fails if that ever changes. Vendor files were not touched.

## 3. Packaging and build scripts (inspected; no build made)

Building the Windows installer is not possible here (no Windows, no Inno Setup, Windows-only
packages). **No artifact was created, so no artifact path or hash is given.**

| File | Deletes | Installs / writes | Downloads | Sign-in |
|---|---|---|---|---|
| `build.ps1` | PyInstaller `--clean` replaces `build\` and **`dist\Jarvis`** | `pip install pyinstaller==6.22.3` into `.venv` | PyInstaller from PyPI | none |
| `packaging/build_installer.ps1` | through build.ps1 | `pip install --no-deps -e .` into `.venv`; `dist\JarvisSetup-<ver>.exe` | none | none |
| `packaging/jarvis.iss` | `{app}\_internal` only (old program files) | per user, `%LOCALAPPDATA%\Programs\Jarvis`, Start menu, optional desktop icon; never `%LOCALAPPDATA%\Jarvis` | none | none |
| `install_shortcuts.ps1` | overwrites `Jarvis.lnk` on Desktop and in Programs | shortcuts to `.venv\Scripts\pythonw.exe -m ui.app`, or `dist\Jarvis\Jarvis.exe` with `-Exe` | none | none |
| `.github/workflows/release.yml` | none | **creates/updates a GitHub release on any `v*` tag** (`--clobber`) | locked packages, Inno via choco | GitHub token (CI) |
| app at runtime | none | data in `data\` (source) or `%LOCALAPPDATA%\Jarvis` (exe) | speech models on first start; update check reads GitHub tags, never downloads | Google only when the user presses Connect / a foreground request |

Findings:
- **Fixed:** `jarvis.spec` had `matplotlib` in `excludes` while also collecting it. I checked with
  PyInstaller 6.22.3 (installed in a scratch folder, not the venv) that an excluded module listed as
  a hidden import is left out (the toy app failed with `ModuleNotFoundError`). So Jarvis.exe would
  fail on every chart (`plugins/documents/makers.py` `write_chart`). Now not excluded; a test keeps
  collected and excluded packages apart. Unverified on a real build (size grows by matplotlib).
- **Fixed:** a packaged app had no `BUILD` file, so `core/build.py` gave "unknown" and every timing
  row of the exe said "unknown". `jarvis.spec` now writes `BUILD` with the commit and `+dirty` when
  the checkout had uncommitted changes (`+unchecked` without git). Tested with a temporary git repo;
  not with a real build.
- Risk, not changed: running `build.ps1` in the everyday checkout replaces `dist\Jarvis`, which is
  what `install_shortcuts.ps1 -Exe` shortcuts start, and changes the `.venv`. Use the staging steps.
- Risk, not changed: the release workflow publishes on any `v*` tag. Do not tag until the PC checks
  pass. `pyproject.toml` still says version 0.0.1.
- Data is safe across install/uninstall: the installer and uninstaller never touch
  `%LOCALAPPDATA%\Jarvis`, Credential Manager or environment variables.

### Staging procedure for the PC (not run)

```powershell
# a separate clone, so the everyday checkout, its .venv, data\ and dist\ stay untouched
git clone C:\Users\victo\Projects\jarvis C:\Users\victo\Projects\jarvis-stage
cd C:\Users\victo\Projects\jarvis-stage
git checkout main ; git status --porcelain        # must be empty
py -3.13 -m venv .venv ; .venv\Scripts\python -m pip install -r requirements.lock ; .venv\Scripts\python -m pip install --no-deps -e .
.venv\Scripts\python -B -m pytest -p no:cacheprovider -q --tb=short
.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
powershell -ExecutionPolicy Bypass -File .\build.ps1
Get-Content dist\Jarvis\_internal\BUILD               # commit, no "+dirty"
Get-FileHash dist\Jarvis\Jarvis.exe                  # record next to the commit
# Run the staged exe directly (it uses %LOCALAPPDATA%\Jarvis: copy that folder first, or test
# with a fresh Windows user). Never run install_shortcuts.ps1 or the installer over the daily app.
```

## 4. Smoke tests: fresh and old profiles

`tests/test_release_smoke.py` (fakes, temporary profiles). The two old profiles were made once by
checking out `559cf3e` and `829a855` in temporary worktrees and running their own `connect()` plus
`add_history` and one synthetic row per log table, then `iterdump` (the history search index is
stored as its CREATE statement and rebuilt on load). Each file's first line names its source.


| Check | How | Result |
|---|---|---|
| First launch, fresh profile | `JarvisApp()` on an empty folder | Pass: schema version 8, no recordings kept, nothing written to the recordings folder |
| Old profile (phase 01 schema, v4) | SQL made by `559cf3e`'s own `core/db.py`, migrated by today's code | Pass: all rows, settings, history, search kept; new columns; integrity ok |
| Old profile (pre-phase-08 schema, v6) | same with `829a855` | Pass |
| Migrations repeatable | second `connect` | Pass: schema text and row counts identical |
| Fresh vs migrated schema | tables and columns compared | Pass: equal |
| Upgraded profile starts | app on the v6 profile with 2 clips | Pass: language kept, keeps recording as before, card asks, clips kept, `speech_chunking` current, `keep_history` on |
| Restart | second app on the same profile | Pass: settings and history kept, clips kept |
| Missing provider | no `ANTHROPIC_API_KEY`, no provider | Pass: `start_engine` makes no engine (window still works) |
| Second instance | `main()` with the mutex already taken | Pass: shows the running window, builds no app (the real mutex test is Windows-only, skipped) |
| Graceful shutdown | close hides to tray; Quit closes for real | Pass: database integrity ok |
| Piper import | Pipecat's Piper service imports | Pass (warning documented) |
| Rollback to `413b11f` | profile made by today's code, opened by the audited build's code | Pass (script, not a test): reads the saved `keep_recordings` false, writes history/tool log/turn, integrity ok; reopened by today's code: still version 8, ok |

Covered by existing tests (run in the full suite): offline (`test_offline.py`, 4: offline said,
timeouts vs server errors, instant commands still work), no microphone reported and retried
(`test_engine.py::test_no_microphone_is_reported_and_retried`), engine restarts serialised and slowed
(`test_engine.py`), speech service failing (`test_speech_recovery.py`, `test_edge_tts.py`: local
voice takes over, text-only when that fails too), private mode (`test_retention.py` marker test,
`test_final_phases.py`), engine shutdown cancels the transcript timeout (`test_final_phases.py`).

**Not run** (need the PC): a real disabled/unplugged microphone, sleep and resume, an audio device
change mid-turn, the packaged exe's first launch, model downloads, the single-instance mutex itself.

## 5. Benchmarks and negative cases replayed (simulated and deterministic only)

| Benchmark | Kind | Command | Result |
|---|---|---|---|
| Phase 01 baseline fixture | synthetic fixture | `python scripts/baseline.py` | same report as `phase-01-baseline.md` |
| Phase 08 routing corpus (132) | deterministic, fakes | `scripts/routing_compare.py --split all --against old.json`, old.json made on `685c834` | positives 12/56 → 54/56, unneeded AI 44/56 → 2/56, false actions 0/132 → 0/132, clarifications 0 → 0; misses TLE01, TLE04 (as reported); routing median 0.20 → 0.10 ms for positives (container) |
| Phase 09 speech (30 prompts x 5) | **simulated** | `python scripts/speech_bench.py` | identical to the report: conversational median 1835 → 1658, p95 3294 → 3209 ms, 0 gaps, 0 text problems, 0 missing; hit rate 0 % at 1 s for both |
| Phase 10 stop/echo matrix | deterministic | `test_stop_reliability.py` (60) | pass: 0 runs from an echo yes, 0 model requests from noise, late audio dropped |
| Approval paths | deterministic | `test_approval_paths.py` (44), `test_speaker_undo.py` (32) | pass: 0 speaker writes without a yes; one write per yes |
| Startup | this container, no models, 5 samples each, another test run in parallel | app object on a fresh profile | 15-23 ms wall today vs 15-21 ms on `413b11f`; `import ui.app` 1.5-2.1 s, too noisy to compare |

Live outcomes: **none.** p50/p95 of real turns, false cuts, missed stops, gaps and startup CPU with
models all need the PC (commands below). No packaged behaviour was inferred from these source tests.

## 6. Final table

| Phase | Offline (Linux, fakes) | Windows / live | Evidence |
|---|---|---|---|
| 01 Baseline | Pass | Not run | 33 tests; baseline report reproduced |
| 02 Approvals | Pass | Not run | 44 tests; corpus 0 writes without yes |
| 03 Exact undo | Pass | Not run | 40 tests |
| 04 Latency markers | Pass | Not run | 18 tests; migrations on old profiles |
| 05 Speech recovery | Pass | Not run | 24 tests |
| 06 Voice cache | Pass | Not run | 28 tests |
| 07 Failure reasons | Pass | Not run | 64 tests; `smoke_services.py` not run |
| 08 Routing | Pass | Not run | 26 tests; corpus replay identical |
| 09 Speech benchmark | Pass (simulated) | Not run | 389 tests; bench replay identical |
| 10 Stop and echo | Pass | Not run | 60 tests; room matrix blank |
| 11 Recording and history | Pass | Not run | 14 tests + upgrade smoke |
| 12 Desktop state | Pass (Chromium) | Not run | 53 tests |
| 13 Integration | Pass (suite, ruff, smoke, rollback script) | Not run (no build, no PC) | 11 tests; packaging fixes untested on a build |

Release blockers found: **none** in the offline checks. Release status: **unverified** (the Windows
column is empty).

## 7. Still to do on the PC (in this order)

1. Staging clone and build as in section 3; record commit, BUILD content and `Get-FileHash`.
2. In the staging clone: the full suite and ruff (expect the 37 Windows/Edge tests to run there too),
   then the phase command lists of each report.
3. Staged exe: first launch on a fresh Windows user, a second start (shows the running window),
   offline start, no key, mic unplugged and plugged back, sleep and resume, switching speakers
   mid-reply, private mode on/off, Quit from the tray. A chart from the documents plugin (checks the
   matplotlib fix).
4. Source checkout on the daily profile (after `git rev-parse HEAD` is written down): start, check the
   talk log card asks about recordings and nothing was deleted, `python scripts\smoke_services.py
   --google` and `--weather Reykjavik`, phase 12's manual checklist, phase 10's room matrix.
5. Real speed: `python scripts\latency_report.py --last 300`, `scripts\speech_bench.py --real natural
   --runs 5`, and (with consent) `--real edge --allow-online`; a week with "Reply pieces" Current then
   Test, then `scripts\speech_bench.py --db data\jarvis.db`.
6. Only then tag a `v*` release (it publishes through CI).

## Remaining risks

- Everything Windows-specific is untested here (WebView2, pycaw, echo cancelling, Edge, Google).
- The venv used here is not the lock: a Windows-only package difference could fail there.
- The packaged app grows by matplotlib; build time and installer size not measured.
- `stamp` needs `git` on the build PC to know about uncommitted changes (else "+unchecked").
- Rolling back to `413b11f` ignores "Keep text history" off (text is saved again).

## Rollback

- This phase: revert `9896f35` (stamp) and `e98b096` (matplotlib); the tests and fixtures can stay
  (two would then fail, which is their point).
- Whole plan: see `release-notes.md` "How to go back": `git checkout <previous commit>` keeps
  `data\`; the newer database works with the old code; never downgrade or restore a database
  automatically. Keep the previous `dist\Jarvis` / `JarvisSetup-<ver>.exe` intact by building only in
  the staging clone.

## Next dependency

None in the plan. The next agent (review) should start from `main` after this merge; nothing may be
called released before section 7 passes on the PC.
