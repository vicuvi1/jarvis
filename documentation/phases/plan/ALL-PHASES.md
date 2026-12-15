# Jarvis — 13 implementation prompts

Execute only the phase requested by the user. Each phase is self-contained. Start with 01 if beginning the project.

# Phase 01 of 13 — Establish a trustworthy baseline

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — None. Start here.

**Inspect first** — core/latency.py, core/turns.py, scripts/latency_report.py, scripts/bench_voice.py, scripts/tts_latency.py, tests/conftest.py, jarvis.spec

The historical sample has 47 turns and 32 performance rows. The newest 20 performance rows had median total 2,992 ms and synthesis 1,474.5 ms. No per-row voice identity was established. These values are reference data, not current build measurements.

## Implementation sequence

1. Identify the actual checkout, HEAD, working tree changes, interpreter, Pipecat version and app entry point. Compare the packaged version only if it can be identified without launching it. Record unknowns. Do not merge the workspace snapshots.

2. Read the three existing measurement scripts first. Identify which access real accounts, hardware, databases or paid services. Reuse a pure report function or add one small offline entry point. No live calls in default mode.

3. Create a synthetic SQLite fixture with at least one instant reply, model reply, delayed tool, intentional silence, missing audio, cancelled turn and failed request. Include a second fixture with the previous schema. Build a report that counts outcomes separately and states each denominator.

4. Check the existing percentile implementation against nearest rank ceil(p × n). For [10,20,30,40,50,60] p50 must be 30 by nearest rank, while the conventional median is 35. Label the two methods. Test p90 on ten values, p95 on twenty, empty, one value, duplicates and nulls. Correct rounding if necessary and document any changed reports.

5. Prepare a fixed synthetic benchmark corpus with ten local commands, ten brief model questions and ten read-only tool questions. Include English and Romanian, short and long phrases, dates and near misses. Give each a stable ID, expected route, expected side effects and scoring rule. Use fakes for every action.

6. Save a sanitized baseline report with the command, fixture version, sample sizes, environment and known limitations. Run the full offline suite if supported and record pre-existing failures separately.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_latency_report.py tests/test_turns.py tests/test_mistakes.py tests/test_shared_connection.py --tb=short
& $py -B -m pytest -p no:cacheprovider -q --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Two runs using the same fixture return identical statistics. Missing measurements are excluded and counted. No personal texts, keys, names or raw audio appear in artifacts.

2. Every later phase can reuse one command to rerun this baseline. Distinguish simulated timing from measured device latency.

## Rollback

Keep the corpus and report. Revert only the new reporting path if existing reports change unexpectedly.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-01-results.md

---

# Phase 02 of 13 — Enforce approval across all action paths

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 01 baseline

**Inspect first** — core/plugin.py, core/actions.py, brain/confirm.py, brain/router.py, brain/tool_bridge.py, brain/mcp_servers.py, plugins/system/plugin.py, plugins/undo/plugin.py

Volume and mute intents and tools inherited safe defaults. The stated project policy requires approval for changes to system settings. Existing tests assume immediate volume undo, so identify the conflict before changing behavior.

## Implementation sequence

1. Trace one direct intent, a compound command, one model tool, a background job, a protocol and an undo from input to final side effect. Produce a table of operation, source, read/write, existing risk, required approval and enforcement point. Flag uncertain operations for investigation rather than guessing.

2. Write failing tests with fake speakers for set volume, up, down, mute and unmute. Assert the device stays unchanged while waiting, after refusal and after expiry. Cover both intent and tool entry points. Keep get_volume read-only.

3. Apply explicit confirmation to those mutations in both declarations. Use existing ConfirmGate and action journal semantics. Describe the resulting level and any unmute effect. Preserve direct manual UI gestures as user-initiated controls. Avoid an unrelated global change to every plugin default.

4. Bind the approved action to the exact arguments, source, target device and current request. Reject changed targets, stale approvals and duplicate callbacks. A background request must never consume an interactive yes. Compound requests cannot execute restricted steps through safe-only dispatch.

5. Check all concrete mismatches found in the inventory. Fix equivalent policy gaps with narrow regression tests. If an operation needs a product decision, keep it gated and list the decision. Include a declaration check for newly added system mutations.

6. Exercise the transition with the existing undo plugin. If a safe tool becomes restricted, route undo through the existing approval path. Do not mark it safe again to satisfy an old test. Preserve the old test’s one-shot and expiry assertions.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_actions.py tests/test_approvals.py tests/test_confirm_events.py tests/test_security_performance.py tests/test_system_close.py tests/test_undo.py tests/test_brain.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. No mock setter executes before explicit approval. One valid approval executes once, including two simultaneous callbacks. A changed device or amount requires a new prompt.

2. Read-only commands work without a prompt. Declines, background requests, quoted yes inside external content and expired approvals produce zero actions. List any unreviewed surfaces.

## Rollback

On failure disable the affected mutation path and retain read-only access. Never restore unconfirmed execution as a workaround.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-02-results.md

---

# Phase 03 of 13 — Restore the exact prior audio state

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 02 approval policy

**Inspect first** — plugins/system/plugin.py lines 66–79 and 399–439, plugins/undo/plugin.py, core/actions.py, tests/test_undo.py

change_mute publishes the opposite value even for a no-op. change_volume records level alone, while set_volume also unmutes. The previous mock demonstrated mute always offered unmute.

## Implementation sequence

1. Use a fake device with identity, scalar level, mute flag and ordered call log. Reproduce muted → mute again → undo, and muted at 35 → set 60 → undo. Show that the original code cannot recover both fields.

2. Capture the current device and values immediately before a confirmed mutation. Use the same endpoint for the snapshot and write. Avoid rounding away precision if the native API supplies it. Preserve explicit behavior for level zero and muted nonzero levels.

3. Publish an undo record only after a verified state change. A no-op must leave the previous valid undo intact. Keep the snapshot local and inaccessible to arbitrary model-supplied parameters. Reuse existing expiry, approval and journal behavior.

4. Restore both fields in a safe order. When restoring a muted state, mute before changing the level. Avoid any setter that silently unmutes during restoration. If device identity changed, the device vanished or state drifted externally, refuse stale restoration and explain why.

5. Handle partial write failure honestly. Read back the actual state if possible, avoid claiming success and expose a safe recovery path. Never create an endless undo chain. Test refusal of undo, expiration and repeated inputs.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_undo.py tests/test_system_close.py tests/test_actions.py tests/test_approvals.py tests/test_sound_profiles.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Test muted and unmuted initial states against both requested mute values, levels 0, 35 and 100, device replacement and failure of the second write. Assert exact final state and setter order.

2. An accepted undo restores the same device once. Confirm that note, timer and protocol undo behavior is unchanged.

## Rollback

Disable audio undo if restoration cannot be verified. Keep the original action’s approval and truthful status.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-03-results.md

---

# Phase 04 of 13 — Make every latency measurement explainable

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 01 baseline. Use the latest integrated checkout.

**Inspect first** — voice/engine.py _after_turn, _mark, _first_write, _on_audio, core/db.py, core/latency.py, core/turns.py slow_reason, ui/app.py, scripts/latency_report.py

The instant example had 283 ms recognition, no model marker and 1,845 ms audio. slow_reason attributed 1.6 seconds to working out the answer. The performance table already stores separate durations. Extend it carefully.

## Implementation sequence

1. Map every existing timestamp to its clock origin. Distinguish speech end, key release, transcript, routing start/end, model request, first model text, synthesis request, first PCM, output write and cancellation. Preserve first events only. Do not equate output write with sound reaching the listener.

2. Carry a stable turn identifier through asynchronous callbacks. Test two turns interleaved with late audio from the first. Keep the active turn separate from a cancelled one. Avoid joining old data by nearest timestamp.

3. Add an idempotent, additive migration following the current SQLite conventions. Store only missing fields needed for route, build, actual engine, cache hit, fallback category, language and timing. Do not record secrets, text or hardware IDs. Respect private mode and keep older rows readable.

4. Compute durations only when the required markers exist and are in order. Distinguish absent, zero and invalid values. Preserve historical totals and expose their definition. If endpoint is unknown, label the result release-to-write. Do not quietly treat it as complete end-to-end time.

5. Update slow_reason and reports to separate waiting for text, phrase buffering, synthesis and output. Give unmeasured time an unknown label. Show local and model targets independently. Preserve existing p50 and p90 reporting and add p95, sample counts, failure counts and percent meeting target.

6. Add fixtures for a cache hit, no-model reply, acknowledgement before the real answer, timeout, typed input, private turn, interrupted speech, tool delay and missing output. Ensure a filler acknowledgement never completes the useful-answer timer.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_latency_report.py tests/test_turns.py tests/test_mistakes.py tests/test_engine.py tests/test_shared_connection.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. The historical instant example contains no invented model duration. Synthetic markers reconstruct known totals without double counting. Two migrations leave identical schema and existing data intact.

2. No private events persist. A stale callback cannot overwrite a later turn. Reports show units, route, sample size and missing values.

## Rollback

Keep additive schema fields. Revert readers and event producers together if needed. Never drop user tables or rewrite historical rows.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-04-results.md

---

# Phase 05 of 13 — Recover incomplete speech without repeating actions

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 04 timing

**Inspect first** — voice/edge.py EdgeFirst.run_tts and EdgeVoice.stream, voice/speech.py WholeReplyAggregator, voice/reply_cache.py, voice/engine.py, ui/web/app.js

A simulated stream yielded one PCM frame then timed out. Automatic mode marked later phrases local and lost the unfinished current phrase. tests/test_edge_tts.py already requires that audio started mid-sentence must not repeat automatically.

## Implementation sequence

1. Reproduce with an async generator that yields one nonempty PCM frame and raises TimeoutError. Add fixtures for empty stream, metadata only, failure before audio, normal completion, user interruption and forced online mode. Use deterministic events rather than sleeps.

2. Differentiate waiting for first audio, partial playback, completion and user cancellation using existing context IDs. Set a bounded first-audio deadline independent of metadata traffic. Treat an empty completed stream as no audio. Separate a midstream gap timeout from first-audio timeout.

3. In automatic mode before the first frame, synthesize the same text locally once. After partial output, keep the complete written answer visible, identify the interrupted phrase and offer an explicit local replay. Keep later phrases local for that context. Preserve forced-online error behavior.

4. Replay from already generated text only. Never resubmit the original command, tool, model request or confirmation. Do not infer which words were heard from raw byte length. Clear the replay option when a new turn supersedes it or the user stops. Keep transient text in memory only.

5. Propagate cancellation promptly, close streams on every exit and prevent retries after Stop. Ensure a partial phrase cannot be marked complete or cached. Emit one sanitized failure category per affected phrase. Show a small keyboard-accessible recovery control.

6. Test cleanup with a second reply following a failed first reply. Allow a healthy new context to choose online speech again. Check that a failed local fallback produces an honest text-only result without an infinite loop.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_edge_tts.py tests/test_reply_cache.py tests/test_interrupt.py tests/test_local_delivery.py tests/test_whole_engine.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. One simulated action executes exactly once through timeout, replay and retry. No automatic repetition after a partial frame. Replay produces complete local speech only when requested.

2. A Stop wins every race, the incomplete phrase is absent from both caches, and no resource remains open after errors.

## Rollback

Keep written replies visible and disable replay if unreliable. Preserve the pre-audio fallback and no-repeat behavior.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-05-results.md

---

# Phase 06 of 13 — Bound voice caching and prevent stale audio

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 05 speech recovery

**Inspect first** — voice/reply_cache.py ReplyCache.run_tts, _file, _load, _save, voice/speech.py make_tts, tests/test_reply_cache.py

The memory cache limit is 64. A fake disk loader returned clips for 80 distinct allowed volume phrases and all 80 remained in memory. Insertion after a disk hit bypasses eviction.

## Implementation sequence

1. Reproduce with a fresh cache, a fake disk loader, synthetic PCM and Volume 0. through Volume 79. Assert the bound after every insertion. Confirm the test reaches the disk-hit branch and never calls a speech service.

2. Use one small helper for both generated and loaded entries. Refresh recency on read. Evict the least recent until the bound is satisfied. Preserve the current per-reply size cap and filter on explicitly allowed short replies.

3. Validate disk clips before large reads. Reject unsupported channel counts, inconsistent lengths, empty data and oversized clips. Treat invalid files as misses. Write complete clips atomically in the same directory and never cache interrupted audio or error frames.

4. Review cache identity for engine, voice, language, speed, pitch, delivery settings and format version. Include only settings that change the audio. Prevent a fallback voice from being stored as the requested provider. Keep arbitrary personal replies outside the cache.

5. Define a documented disk budget, estimate normal footprint first and test cleanup only in a temporary directory. Limit pruning to recognized app-owned cache artifacts, exclude unrelated files and recordings, avoid scanning the directory on every spoken frame. Do not perform cleanup on the user’s real data during development.

6. Test disallowed text, same text under two voices, mixed disk and generated results, recency updates, corrupted headers, concurrent writes and cancellation. Confirm cached sound never substitutes for performing and verifying an action.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_reply_cache.py tests/test_edge_tts.py tests/test_local_delivery.py tests/test_voice_choice.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. After 80 distinct disk hits, exactly 64 remain with the expected most recent keys. Mixed inserts stay bounded and a frequently accessed old entry survives.

2. Malformed files cause safe misses. A failed or interrupted generation leaves no reusable clip. Report the new disk budget and why it was chosen.

## Rollback

Bypass disk reads if validation causes regressions. Retain the bounded memory path. Do not delete existing user caches as a rollback.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-06-results.md

---

# Phase 07 of 13 — Diagnose Google, weather and app-launch failures

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 01 baseline and 04 timing

**Inspect first** — plugins/google/plugin.py service, call, calendar_today, gmail_search, plugins/weather/plugin.py, plugins/system/plugin.py, core/db.py, ui/app.py

The history contained errors in three of three Calendar lookups, two of two Gmail searches, two of 13 weather forecasts and one of two app opens. The root causes are unknown. Do not assume credentials expired.

## Implementation sequence

1. Trace plugin result, exception mapping, tool status, spoken response and UI status. Distinguish authorization pending from successful data retrieval. Keep a simple shared list of stable failure codes where multiple integrations benefit.

2. Create fake Google services covering missing configuration, invalid refresh, denied scope, sign-in pending, timeout, rate limiting, service outage, empty result and valid result. Distinguish permission errors from quota errors using structured provider data. Avoid parsing arbitrary user-facing text.

3. Ensure foreground requests can offer sign-in once. Concurrent calls must share one in-progress flow. Background polling never launches interactive sign-in. Suppress repeated prompts after cancellation. Do not change credentials or scopes automatically.

4. Bound requests and retry only transient, idempotent reads within a fixed overall deadline. Respect retry delays and allow cancellation. Never automatically repeat writes, launches, email delivery or calendar creation.

5. For weather, separate missing location, ambiguous location, stale information and service failure. For apps, distinguish unknown name, launch failure and failure to verify the foreground window. Avoid reporting an unverified launch as success.

6. Return one short spoken explanation and one relevant UI action. Keep raw provider errors, email bodies, addresses and tokens out of diagnostics. Preserve untrusted flags on all retrieved external content. Count errors separately from empty successful results.

7. Add focused integration tests using fakes if no suitable module exists. Provide optional read-only smoke checks with an already authorized account and synthetic or privacy-safe queries. Do not start account setup or make real calls without authorization.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_plugins.py tests/test_plugins_more.py tests/test_system_websites.py tests/test_offline_brief.py tests/test_security_performance.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. An inaccessible calendar never says the day is empty. A successful empty result does. Two simultaneous requests cause at most one sign-in flow. Background tests cause zero prompts.

2. Every failure fixture returns a stable reason and recovery step. Report the difference between verified code fixes and account-specific issues still untested.

## Rollback

Retain error classification and disable retries if they worsen latency. Keep previously connected accounts and stored data intact.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-07-results.md

---

# Phase 08 of 13 — Make common requests fast without misrouting them

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 02 approval, 04 timing and 07 integration errors

**Inspect first** — brain/router.py safe_match, answer_several, answer, brain/confirm.py, brain/pipeline.py, core/mistakes.py, core/turns.py, owning plugins

Five historical flags suggest possible instant replies. They are heuristic suggestions. Only one historical instant system turn had output timing. The project already has a deterministic router and model-dependent thinking.

## Implementation sequence

1. Inventory existing command patterns and their precedence. Identify actual gaps using synthetic examples and approved sanitized summaries. Do not export raw talk logs. Reject a new shortcut that merely duplicates a plugin pattern.

2. Select up to five frequent, high-confidence intents. For each write at least five positives, five near misses and two ambiguous examples. Include punctuation, politeness, Romanian equivalents where supported, numbers, negation and follow-ups. Reserve unseen cases for final evaluation.

3. Extend the owning plugin or a focused normalization function. Keep ambiguous requests in clarification or the existing model path. Preserve entities, numbers, negation and quoted text. Avoid broad fuzzy replacements or expanding Stop aliases outside interruption context.

4. Check compound commands before actions run. Test stop talking versus stop the timer, tell me the volume versus turn it up, and a quoted command inside a question. Use mock call counters to prove which route executed. Model fallback must not repeat an action already applied.

5. Compare old and new results on the same corpus. Report correct route, correct target, false action, clarification, unnecessary model call and total time by category. Separate routing CPU time from tool delay and speech startup.

6. Inspect actual model settings and prompt caching before proposing changes. If testing a smaller tool list, retain a reliable fallback for missing capabilities and preserve confirmation rules. Keep this experiment separate from deterministic routing.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_brain.py tests/test_natural_talk.py tests/test_follow_up.py tests/test_corrections.py tests/test_romanian.py tests/test_approvals.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Every newly supported positive routes correctly and executes once. No negative or ambiguous example triggers a mutation. Existing multilingual and compound-command tests remain green.

2. Publish before/after counts with denominators. A higher instant percentage alone cannot justify a routing change.

## Rollback

Remove only the added rules that cause false matches. Retain the corpus, safeguards and existing fallback.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-08-results.md

---

# Phase 09 of 13 — Benchmark faster speech and preserve natural delivery

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 04–06 and 08

**Inspect first** — voice/speech.py WholeReplyAggregator, use_first_clause_chunks, make_tts and warm_up, voice/edge.py, voice/delivery.py, scripts/bench_voice.py, scripts/tts_latency.py

Synthesis exceeded one second in 17 of 20 recent rows. Even removing the whole synthesis interval would leave 18 of 20 at or above one second. Do not assume a particular provider caused the delays.

## Implementation sequence

1. Extend the phase 01 harness. Measure the current configuration before changes. Separate cold start, warm service, cache hit and miss. Capture actual provider, first complete clause, first PCM, useful output, last frame, gaps, CPU and peak memory. Use existing supported engines and no new subscriptions.

2. Compare current whole-reply aggregation with a complete first clause followed by longer phrases. Test punctuation split across tokens, dates, times, prices, initials, URLs, Romanian diacritics and English names. Never speak a half number or mix written-only markup into audio. Flush short replies exactly once.

3. Compare warmed local CPU speech with the existing selected online option only if authorized. Keep voice and rate fixed when evaluating chunking. Test limited background warming of approved generic phrases after startup. Avoid competing with recognition or pre-generating private content.

4. Screen ten prompts per variant. For viable candidates run the same 30 prompts five times each, alternating configurations. Keep hardware, volume, model and corpus constant. Use offline fixtures by default and clearly distinguish test doubles from real performance. Record missing samples and cancellations.

5. Create ten paired listening examples using synthetic text. Randomize A/B labels, include short and long responses, and score clarity, natural pauses, pronunciation and consistency on a 1–5 scale. Do not invent listener scores. Leave a score sheet when listening is unavailable.

6. Use the project targets of 500 ms for simple commands and 1,000 ms for conversational first useful speech. Report median, p95, target hit rate and failures per route. Never count filler as the answer. If the target is missed, identify the largest remaining measured stage and recommend one next experiment.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_edge_tts.py tests/test_local_delivery.py tests/test_reply_cache.py tests/test_natural_talk.py tests/test_voice_choice.py tests/test_colour.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Only make a candidate the default with comparable real evidence of improvement, no increased error or gap rate, no critical pronunciation loss and acceptable listening evaluation. Otherwise retain the existing default and make the candidate opt-in.

2. Provide a reproducible comparison table and a clear list of measurements still unavailable.

## Rollback

Restore the previous aggregation and engine selection with one setting. Keep benchmark tooling and regression cases.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-09-results.md

---

# Phase 10 of 13 — Make Stop, echo handling and listening reliable

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 02, 04, 05 and 09

**Inspect first** — voice/engine.py _on_nothing_heard and interruption handling, voice/echo.py, voice/wake_word.py, voice/push_to_talk.py, brain/confirm.py interruption_stop

The known short mishearing is already handled during interrupted speech. Six stored interruption times were 165–171 ms. This sample says nothing about missed stops. Do not broaden global recognition rules based on it.

## Implementation sequence

1. Document expected transitions among idle, listening, thinking, speaking, awaiting approval, interrupted and muted. Track who initiated playback. Separate background noise, speaker echo, backchannels, real Stop and a new command.

2. Build deterministic tests with faked timestamps and audio frames. Try Stop, Okay stop, Okay it’s not, still, stove, stop the timer, yes, a cough and no transcript in each relevant state. Include a pending high-impact approval. Echo, incomplete transcripts and quoted yes must not authorize anything.

3. Make a deliberate Stop invalidate pending audio, recovery attempts and stale callbacks. Verify queued PCM, cached replies and late network chunks cannot restart speech. Keep interruption of playback distinct from cancelling underlying work. Do not claim a running action stopped unless verified.

4. Preserve context-only sound-alike handling. A noise-triggered interruption may resume valid generated speech if existing policy allows. It must not issue a second model or tool call. Check repeated false cuts and the reset path on the next turn.

5. Prepare a manual matrix for webcam mic with speakers, Bose headphones and push-to-talk control. With user consent, run 20 valid stops and 20 uninterrupted responses per configuration. Do not change system volume or store private recordings. Capture expected events independently so missed detections count.

6. Tune one threshold at a time only after measuring failures. Compare first speech to silence, missed stops, false cuts, clipped word endings and self-triggered requests. Recheck hands-free activation after sleep and audio device changes.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_barge_in.py tests/test_interrupt.py tests/test_wake_word.py tests/test_follow_up.py tests/test_phase3_audio.py tests/test_corrections_phase5.py tests/test_sound_profiles.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. The proposed pilot threshold is at least 19/20 valid stops and at most 1/20 false cuts in each setup, with zero self-approvals. Record actual results separately from simulations.

2. No delayed speech after explicit Stop, duplicate actions or consent inferred from noise. If hardware is unavailable, provide the unfilled matrix and keep device tuning experimental.

## Rollback

Restore previous thresholds and expose push-to-talk as the fallback. Keep cancellation and approval safeguards intact.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-10-results.md

---

# Phase 11 of 13 — Give the user control over recording and history

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 02 and 04. Include recovery and cache changes from 05–06.

**Inspect first** — core/settings.py, core/privacy.py, core/turns.py, core/log.py, core/db.py, voice/engine.py set_private, ui/app.py set_keep_recordings, ui/web/settings.js

Recording retention defaults to true at the audit revision. ui/app.py set_keep_recordings currently calls delete_recordings when turned off. Changing a default through that setter could erase existing clips. Do not touch real user data.

## Implementation sequence

1. Make a data map covering raw WAV, heard text, normalized transcript, written reply, history, mistake samples, tool arguments, background tasks, diagnostics, speech cache and exports. For each identify storage, lifetime, user control and any outbound service. Do not copy personal content into the map.

2. Use a temporary profile and synthetic markers. Test new installation, upgrade with explicit true, explicit false, absent setting and an existing recordings directory. Preserve existing preferences and files. For a genuinely new profile, offer explicit opt-in before saving raw speech.

3. Separate stop saving future recordings from deleting previous ones. Make ordinary toggles non-destructive. Implement a clearly labelled delete action with informed confirmation, count, scope, cancellation and result. Exercise only in temporary fixtures. Do not delete transcripts when only audio is selected.

4. Provide an independent text-history preference. Define how turning it off affects conversation continuity, mistake detection and exports. Avoid duplicate storage that bypasses the choice. Keep minimal operational state in memory where needed and explain any unavoidable persisted records.

5. Check private-mode transitions during playback, late model completion, pending replay and application restart. Scan synthetic databases, logs, WAV folders, exports and caches for test markers. Ensure private data does not leak into later non-private turns. Never write secrets into test artifacts.

6. Test external email, page and document strings as data. Verify that embedded instructions cannot approve, redirect or execute actions. Preserve exact-target checks and result trust flags. Explain local versus online processing accurately in settings.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_security_performance.py tests/test_phase4_security.py tests/test_turns.py tests/test_conversations.py tests/test_reply_cache.py tests/test_approvals.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Switching off storage leaves prior data untouched. Cancelling deletion changes nothing. Approved deletion in a temporary profile affects only the selected scope. Upgrade tests preserve all prior choices.

2. Synthetic private markers never appear in prohibited storage or subsequent prompts. Disclose any remaining data flows rather than promising total privacy.

## Rollback

Keep all original data and non-destructive controls. Disable newly added deletion routes if scope validation fails. Do not roll back by silently enabling retention.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-11-results.md

---

# Phase 12 of 13 — Make the desktop state and recovery controls clear

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 04, 05, 07, 10 and 11

**Inspect first** — ui/web/stage.js openDrawer, ui/web/app.js, ui/web/orb.js, ui/web/index.html, ui/web/style.css, ui/web/settings.js, ui/app.py

The orb already observes reduced motion and page visibility. Drawer toggles change classes and aria-expanded. Verify actual focus behavior in the running UI before labelling an accessibility issue confirmed.

## Implementation sequence

1. Use the production pywebview interface. Do not replace it with an Axis HTML prototype. Capture the existing state at normal scale using synthetic content. Preserve the current visual identity, preferred language and reduced-motion behavior.

2. Map real engine events to plain-language states. Distinguish microphone ready, listening, working, speaking, waiting for approval, incomplete speech, failed action, offline and muted. Do not imply success based on animation or elapsed time. Ignore stale events from older turns.

3. Show the last recognized phrase when privacy permits. Keep Stop discoverable. Present the verified target and effect for approvals and a visible Cancel. Hold pending approvals, interruptions and errors on screen through Cinema fade. On expiry disable old controls immediately.

4. Add a compact explanation for a failed turn using existing reason codes. Include what failed and one useful recovery option. Distinguish replay audio from retry action. A replay must never call the tool again. Hide private details and avoid exposing tokens or raw exceptions.

5. Check keyboard entry and return focus for chat and menu drawers. Make closed controls unreachable by Tab. Keep Escape behavior predictable with nested controls. Use focus containment only for actual modal dialogs. Announce meaningful state changes without reading every streamed token.

6. Exercise 125% and 150% Windows scale, narrow window, long names, long Romanian text, reduced motion, keyboard-only use, rapid state transitions and hidden window. Check idle CPU and frame activity against baseline. Add tests using existing UI harnesses and a manual checklist for native behavior.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_desktop_app.py tests/test_confirm_events.py tests/test_engine.py tests/test_receipts.py tests/test_everything.py --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. A user can determine what was heard, what is pending and what happened without relying on color or motion. Approvals remain reachable, Cancel is obvious and no hidden control captures focus.

2. Return before/after screenshots only from synthetic sessions when available. Mark native keyboard, scaling and performance checks unverified if not run.

## Rollback

Revert presentation changes independently. Preserve the verified engine state and visible approval controls.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-12-results.md

---

# Phase 13 of 13 — Verify the integrated Windows build and document remaining gaps

Work as the implementation engineer for my Windows Jarvis assistant. Make and test the changes in this phase, then stop at its boundary. Do not just write a plan.

The audited checkout was C:\Users\victo\Projects\jarvis at 413b11f. Use the actual current Jarvis source checkout containing core, brain, voice, plugins, tests and ui. The folder containing these instructions may only contain snapshots. If the source is missing, identify what you need. Do not rebuild the app from the prompts.

Read applicable repository instructions, CLAUDE.md, the relevant tests and previous phase results. Check git status and HEAD. Preserve unrelated work. Line references are historical hints. If a fix already exists, prove it with a test and fill only the remaining gap. Do not revert later improvements.

Keep Windows CPU support, Pipecat, English and Romanian behavior and the existing plugin boundaries. Prefer small readable changes using existing dependencies. Use temporary profiles, fake devices, fake services and synthetic content. Do not send messages, spend money, change real system settings, access personal recordings, run live account actions, publish, install over the active app or delete user data. For unavailable live checks, finish independent work and give the exact remaining procedure.

Add regression tests before changing behavior where applicable. Run them before and after. Do not remove assertions to make failures disappear. If a prior test enforces superseded behavior, explain the conflict and replace it with stricter coverage of the new contract.

## Starting point

**Dependencies** — 01–12. Do not assume a prior agent completed its phase.

**Inspect first** — README.md, CLAUDE.md, pyproject.toml, jarvis.spec, build.ps1, packaging, scripts, tests, earlier phase reports

The audit passed 320 selected tests and Ruff. This was not the full suite. Both test groups showed a Piper import deprecation in Pipecat. The packaged app version was not verified.

## Implementation sequence

1. Read every phase report against the current tree. Create a matrix of original finding, code change, regression test, result, remaining limitation and rollback. Verify actual files and behavior instead of trusting earlier completion claims.

2. Run the complete offline pytest suite with the project interpreter and Ruff on the full maintained source scope. Capture counts, skips, durations and warnings. Compare failures with phase 01. Resolve new regressions without weakening tests. Investigate the Piper warning through compatible dependency constraints and smoke tests. Do not patch installed vendor files.

3. Inspect packaging and build scripts for deletion, installed paths, downloads or sign-in. Use isolated staging output and synthetic user data. Build only when supported and authorized. Avoid overwriting the installed app, shortcuts, profiles or existing releases. Record source HEAD, dirty state and artifact hash.

4. Smoke-test a fresh profile and a copy of a synthetic old profile. Cover first launch, second instance, offline mode, missing provider, disabled microphone, unavailable speech service, private mode, restart, sleep/resume, device change and graceful shutdown. Confirm migrations are repeatable.

5. Replay the fixed benchmark and negative action cases. Separate simulated and live outcomes. Compare p50, p95, hit rates, gaps, false cuts, unintended actions, missing results and startup CPU. Check that the executable under test is the staged build. Never infer packaged behavior from source tests.

6. Write release notes in plain English. Include exactly what changed, any new approval behavior, privacy defaults, measured gains, unresolved risks and how to restore the previous build without restoring or deleting personal data. Do not publish or deploy.

## Verification

Run from the source checkout in PowerShell. Include any new test modules you create. If a file was renamed, locate its current equivalent.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_selfcheck.py tests/test_offline.py tests/test_offline_brief.py tests/test_whole_engine.py tests/test_shared_connection.py tests/test_final_phases.py --tb=short
& $py -B -m pytest -p no:cacheprovider -q --tb=short
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests scripts
git diff --check
```

## Acceptance criteria

1. Block release for unintended actions, missing approvals, data loss, privacy leaks, duplicate writes or failed startup. Report speed-target misses explicitly. Leave the release candidate unverified if essential device or packaging checks are missing.

2. Deliver a final table with Pass, Fail or Not run and supporting evidence for every phase. Provide the staged artifact path only if created and verified.

## Rollback

Keep the previous executable intact. Describe switching back with compatible data. Never downgrade a real database automatically.

## Handoff to the next AI

Return a concise report and save a copy under the project’s existing documentation area if writable. Include phase number, source revision and working tree changes, exact files edited, reproduced behavior, fix, commands and results, before/after measurements with sample sizes, skipped checks and reasons, remaining risks, rollback steps and the next dependency. Never include private content. Distinguish verified, failed and untested. Do not claim a live result from a mock. If unresolved, state exactly what the next agent should do before moving forward.

Suggested report name — phase-13-results.md
