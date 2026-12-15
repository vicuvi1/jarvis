# Jarvis improvement plan

15 December 2026 · Windows desktop · CPU only

**Start with the time it takes to hear a complete, correct answer.** The latest 20 performance rows have a median end-of-speech to output-write time of 2.99 seconds. Speech generation alone took at least one second in 17 of them. Meanwhile a broken online stream can silently drop the end of a phrase. A faster voice that loses the date, amount or last instruction would be a poor trade.

## What I reviewed

The ChatGPT workspace contains several snapshots and design demos. The project review notes point to C:\Users\victo\Projects\jarvis. I used that checkout at 413b11f as the engineering baseline. It includes newer voice and execution work than alerts-work. Paths below are relative to that checkout. I did not establish which build the desktop shortcut launches.

I examined routing, confirmation, undo, speech, timing, privacy defaults, selected integrations and the stage UI. I read aggregate local SQLite data in read-only mode. I did not listen to saved recordings, send messages, change audio settings, connect accounts or run a live microphone benchmark. This is a targeted review of a project with 44 plugin folders containing plugin.py. It cannot establish that every action or every packaged build is safe.

Two pytest runs passed 126 and 194 tests respectively. Ruff passed for brain, core, plugins, voice, ui and tests. Both runs reported the same upstream Piper import deprecation. The full suite, packaging, live services, keyboard navigation and device combinations remain to be tested.

## Evidence and interpretation

The talk log has 47 voice turns through 15 December at 00:20 local time. Claude handled 37. One is labelled instant, four quiet, three confirmed, one declined and one unlabelled. The sample is too small to estimate typical instant-command speed. Only 34 turns have audio timing. The other 13 cannot all be called failures because some responses intentionally stay quiet.

| Latest 20 of 32 performance rows | Median | Available | Meaning |
|---|---:|---:|---|
| End detection | 310 ms | 20 | Trailing time before release |
| Recognition | 188 ms | 20 | Release to transcript |
| Model | 567 ms | 17 | Request marker to first model text |
| Speech synthesis | 1,475 ms | 20 | Synthesis request to first audio frame |
| Output handoff | 27 ms | 20 | First audio frame to first write |
| Total | 2,992 ms | 20 | End detection plus release to first write |

These medians are independent. Do not sum them. The total excludes any remaining device playback delay. Across the 30 Claude turns with audio, median release to first audio frame was 2,622 ms. That is a different sample and clock. The only instant system turn took 1,884 ms to first write after release. The historical data does not identify the voice engine for each row. It cannot establish whether Edge, local speech or another provider caused the delay, or how the latest commit performs.

**The one-second target needs more than a voice swap.** Subtracting each row’s entire synthesis interval leaves a median of 1,320 ms. Even this impossible zero-cost voice would leave 18 of 20 rows at or above one second. Treat this as arithmetic on historical samples, not a forecast.

The mistakes table has 26 flags on 19 distinct turns. Twelve say slow, five suggest an instant response, three indicate a cut-off, three indicate the request could not be completed, and three other flags appear once each. These are automated labels. The separate audio event log contains nine gaps, seven cuts and one false cut. They lack a reliable one-to-one link to the flags. A cut can be intentional.

## Ten changes in priority order

Effort estimates assume one developer familiar with the app. Small means up to a day, medium about two to four days, large roughly a week or more. Risk describes the cost of getting the change wrong.

### 1. Make permission and undo predictable · Medium · High risk

The project requires approval for system changes. Both Intent and Tool default to safe in core/plugin.py lines 43 and 91. Volume and mute commands in plugins/system/plugin.py lines 216–245 and 302–321 inherit that default. The router and tool bridge check for explicit confirmation at brain/router.py line 104 and brain/tool_bridge.py line 173. Lock and close already request approval. Volume changes also unmute the speakers.

Apply the stated rule to both voice commands and model tools. Keep direct slider gestures distinct. If instant volume control is essential, document a narrow user-selected exception for direct commands. Keep model and background actions gated. Inventory every mutating plugin operation and require an explicit risk choice for new ones. Review undo at the same time because plugins/undo/plugin.py checks the safe tool list.

Reproduction with a fake audio device — start muted, request mute again, then undo. change_mute at lines 413–418 records the opposite of the request regardless of the previous state. A mock confirmed that mute publishes unmute as its inverse. change_volume at lines 404–411 records only the level. Capture level, mute and device identity together, skip unchanged actions and refuse restoration to a different device. Pass when all four initial/requested mute combinations restore exactly and a declined change makes zero device calls.

### 2. Measure the right moments · Small to medium · Low risk

voice/engine.py lines 638–644, 754–778, 1031 and 1079 and core/latency.py lines 31–45 already collect useful milestones. Link performance to a turn ID. Add build ID, route, actual voice provider, language, cache state, fallback reason, output device class and first audible answer marker. Store durations without transcripts or device names. Preserve missing data as unknown.

core/turns.py lines 214–224 assigns all time after recognition to thinking when llm_ms is missing. Replaying the instant row with 283 ms recognition and 1,845 ms audio produced a claim that 1.6 seconds went to working out the answer. The code cannot know that. For model replies it also charges text buffering to the voice. Use separate request, text, synthesis and write markers. Label unmeasured time explicitly. Replace the single 2,500 ms slow threshold with route-specific targets alongside the historical view.

Pass when a synthetic no-model turn never reports model time, missing markers do not become zeros, and each completed benchmark turn has one matching performance record.

### 3. Recover speech when the connection breaks · Medium · High risk

In voice/edge.py lines 215–240, automatic fallback replays the current text locally only when no audio has started. I simulated one PCM chunk followed by a timeout. The generator yielded only that chunk, then marked the context local. A later chunk can use the local voice. The missing end of the current chunk is lost. WholeReplyAggregator in voice/speech.py can make that chunk an entire short answer.

Track completion by phrase. Before any audio, use local fallback. After partial delivery, keep the full text visible and offer a local replay of the interrupted phrase. Prefer a clearly signalled repeat over guessing which words were heard. Never repeat the underlying action. A deliberate user interruption must cancel recovery. Distinguish a timeout before first audio from a midstream stall in diagnostics.

Test disconnect before audio, after one frame, at a phrase boundary and during Stop. Assert one tool execution, no partial cache entry, no silent success after truncation and no speech after cancellation.

### 4. Reduce speech startup while protecting natural delivery · Large · Medium risk

Use voice/speech.py WholeReplyAggregator, use_first_clause_chunks and make_tts plus voice/edge.py and voice/reply_cache.py. Compare the existing whole-reply behavior with a complete first clause followed by longer phrases. Keep names, dates, numbers and units together. Test a warm CPU voice against the currently selected online option where available. Avoid switching voices mid-answer during normal operation.

Start with common confirmations already allowed in ReplyCache. Prewarm a small set after startup and idle time. Run the action and verify success before playing a cached success reply. Do not warm arbitrary private text. Record time to the first useful word as well as any acknowledgement. Pass when the faster configuration wins on median and p95 without extra gaps or worse listening scores. See the experiment below.

### 5. Restore dependable Calendar and Gmail answers · Medium · High risk

The database has 46 ok and eight error statuses across 54 completed tool rows. Nine other rows describe approval activity. Calendar today recorded three errors in three calls and Gmail search two in two. Weather forecast had two in 13 and app opening one in two. These are historical tool calls, not unique requests. No specific account or network cause is established.

In plugins/google/plugin.py service and call at lines 195–224, distinguish unconfigured, sign-in in progress, expired authorization, missing scope, offline, timed out and service failure. Return a stable reason code and a single recovery action. Keep background checks silent. Never confuse an inaccessible calendar with an empty day. Use the same pattern for weather and app launch. Test with fake services first, then one authorized read-only smoke check per connected service. Acceptance requires the correct result or an actionable reason in every fixture, with no duplicate sign-in prompts.

### 6. Improve the instant path without guessing intent · Medium · Medium risk

Review the five automatically flagged candidates in the local mistakes UI. Keep only commands with an unambiguous action, target and arguments. Add positive and near-miss examples to brain/router.py tests and the owning plugin. A time query, a timer cancellation and a calendar question may share words but need different handling. Keep confirmations intact for compound requests.

The current pipeline already varies thinking by model at brain/pipeline.py lines 358–362. Forty-three of 49 historical voice usage rows show a positive cache read. Neither proves a fast response. Measure request size and first text separately before changing prompts. Compare a stable shared prefix and smaller relevant tool lists against the current route. Reject any change that hides a necessary tool or increases incorrect actions.

### 7. Make Stop reliable in the room · Medium · High risk

The old review mentions “Okay, it’s not” as a mishearing of Stop. brain/confirm.py lines 188–192 and voice/engine.py line 895 already handle it during interruption. Preserve that context. Test “it’s not”, “stop the timer”, “stop talking”, “still” and “stove” during speech, idle listening and a pending approval. A phrase that silences speech must never imply consent.

Use the webcam mic with speakers, then Bose headphones and push-to-talk as a control. Try 20 real interruptions and 20 no-interruption responses per setup. Measure time from user speech to actual silence, false cuts, self-triggered turns and missed stops. Six logged interrupt timings range from 165 to 171 ms. They do not measure missed events. Proposed initial gate is at least 19 of 20 valid stops, zero self-approvals and no more than one false cut per 20 clean responses. Repeat on a larger set before release.

### 8. Limit retention and test trust boundaries · Medium · High risk

core/privacy.py restricts diagnostic tool arguments. Google event text is marked untrusted in plugins/google/plugin.py. Keep both protections. The separate talk log can store heard text, replies and audio. core/settings.py line 50 defaults recording retention on. core/turns.py lines 24 and 117–132 keep up to 50 clips in the normal recording path. This is a default, not proof of the current preference.

Offer an explicit first-run choice, separate audio and text retention controls, and a clear explanation of which speech or model services receive content. Preserve existing data until the user chooses deletion. Verify private mode, crash logs, exports and cache behavior using synthetic unique markers. Test that email, document and web text cannot authorize a follow-up action. Bind approval to the exact action and target and invalidate it if either changes. I did not establish a secret leak or audit every plugin.

### 9. Enforce the cache limit and simplify maintenance · Small · Low risk

voice/reply_cache.py lines 66–75 insert disk hits into the in-memory dictionary and return early. Eviction only runs on generation at lines 91–96. With a fake disk loader and 80 different allowed volume phrases, the cache held 80 entries despite MAX_REPLIES being 64. This demonstrates a missing bound, not measured memory pressure.

Use one insertion helper for generated and loaded clips. Evict until the bound holds, preserve recent use and separately set a disk budget. Test 80 disk hits, mixed hits and misses, corrupted WAV files, changed voices and interrupted streams. Keep the project checkout authoritative. Label the workspace snapshots and demo files by build instead of merging or deleting them. Track the Piper dependency warning in a clean packaging test.

### 10. Make the interface reveal what Jarvis is doing · Medium · Medium risk

The orb is useful for glanceable feedback. It cannot tell the user whether Jarvis heard the correct words or finished a task. ui/web/orb.js already accounts for reduced motion and hidden windows. Keep that work. Show the last recognized phrase, a short state label, a persistent Stop control and the outcome. Keep pending approvals visible until resolved or expired. Show the exact target and consequence with Cancel easy to reach.

ui/web/stage.js lines 62–68 changes classes and aria-expanded. ui/web/app.js handles Escape and some input focus. Verify focus entry and restoration for both drawers, closed controls outside the Tab sequence, and no auto-fade while a confirmation needs attention. Use focus containment only for genuinely modal dialogs. Check at 125% and 150% Windows scale, with reduced motion, keyboard only and a long reply. This is a source review, not a visual or screen-reader test.

## Latency experiment and decision rules

1. Freeze the build and device. Use ten fixed local commands, ten short model questions and ten read-only tool requests. Repeat five times per configuration for 150 turns. Mark cold starts separately. Use synthetic requests and record failures as well as successes. Alternate configuration order to reduce time-of-day bias.
2. Run the baseline first. Measure speech end, gate release, final transcript, route, request, first text, first synthesis request, first audio frame, first output write and actual audible onset on a small consented loopback sample. Distinguish a useful answer from “One moment”. Never count an early sound as a completed action.
3. Change one variable at a time. Screen candidates on ten prompts before paying for a larger online run. Record median, p95, missing responses, incorrect actions, gaps, CPU, memory and cost per successful answer. Keep tool queries separate from conversational answers.

| Experiment | What might be saved | Rejection condition |
|---|---|---|
| Cached verified short reply | If a 1,475 ms synthesis step becomes 100 ms, about 1,375 ms on that matching turn. This is a scenario, not a measured cache speed. | Wrong or stale reply, or an action skipped |
| Warm local vs online speech | A 500 ms first-frame target would save about 975 ms against the historical median synthesis step. | Slower p95, clipping or unacceptable voice |
| Earlier complete first clause | Measure first text to synthesis request first. No defensible estimate yet. | Broken names, unnatural pauses or duplicated words |
| Deterministic local command | Avoids model work on eligible turns. Historical model median was 567 ms in 17 measured rows. | Any new wrong action or skipped approval |
| End detection experiment | Going from 310 to 220 ms saves 90 ms if recognition stays correct. | Lost final words or more accidental cut-offs |

These estimates overlap. Do not add them. A warm local command budget of 150 ms endpoint, 180 ms recognition, 40 ms routing/action, 80 ms cached audio and 30 ms output gives 480 ms. This is aggressive. Start with push-to-talk and report hands-free separately. A one-second conversational budget might allow 150 ms endpoint, 150 ms recognition, 30 ms routing, 400 ms first text, 80 ms phrase buffering, 150 ms synthesis and 30 ms output. That totals 990 ms with almost no margin. Keep the target visible even if it proves impractical on this hardware. Publish the fraction of turns meeting each target.

For voice quality, compare ten paired clips without engine labels. Include short acknowledgements, longer explanations, numbers, names and mixed punctuation. Rate naturalness, intelligibility and pauses from one to five. Reject any candidate that changes a critical name, time or amount. Review gap events against the actual phrases before adjusting speaking rate.

## Delivery sequence

| Stage | Work | Exit condition |
|---|---|---|
| First two days | Add failing tests for undo, partial speech, cache and timing. Establish build and measurement identity. | Each defect reproduced independently and baseline recorded |
| First week | Fix permission and undo behavior, partial speech, cache eviction and timing labels. | Regression tests pass, no duplicate actions, confirmed targets unchanged |
| Second week | Run speech comparisons, Google failure fixtures and instant routing evaluation. | Publish results by route and device with a rollback choice |
| Third week | Interruption trials, retention controls, drawer behavior and packaged build check. | Full test suite, clean install, offline start, restart, sleep/resume and keyboard checks pass |

This is a suggested sequence. Larger speech changes may extend it. Keep the previous voice option available through rollout. If a change increases missed stops, wrong actions or partial replies, restore the prior option and retain the regression test. Defer new providers, phone control, additional visual effects and more plugins until these checks pass. A useful next feature would be a single “Why didn’t that work?” view showing the recognized command, chosen route, failed stage and one recovery step.

## Reproduction and research

From the reviewed checkout, use the project virtual environment. The following are the two selected test groups and lint scope I used.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -B -m pytest -p no:cacheprovider -q tests/test_alerts.py tests/test_confirm_events.py tests/test_security_performance.py tests/test_barge_in.py tests/test_interrupt.py tests/test_wake_word.py tests/test_local_delivery.py tests/test_reply_cache.py tests/test_natural_talk.py --tb=line
& $py -B -m pytest -p no:cacheprovider -q tests/test_actions.py tests/test_brain.py tests/test_turns.py tests/test_mistakes.py tests/test_mcp.py tests/test_offline_brief.py tests/test_system_close.py tests/test_protocols.py tests/test_providers.py --tb=line
.\.venv\Scripts\ruff.exe check --no-cache brain core plugins voice ui tests
```

For a repeatable timing check, open data/jarvis.db read-only. Take the median of each non-null column separately. New sessions will change the latest 20.

```sql
SELECT endpoint_ms, stt_ms, model_ms, tts_ms, output_ms, total_ms,
       total_ms - tts_ms AS remaining_ms
FROM performance ORDER BY id DESC LIMIT 20;

SELECT plugin, tool, count(*) AS completed, sum(status='error') AS errors
FROM tool_calls WHERE status IN ('ok','error')
GROUP BY plugin, tool ORDER BY errors DESC;
```

External guidance informed the recommendations. All performance numbers above come from local data or explicitly labelled scenarios.

- [Anthropic’s latency guidance](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-latency) informs the streaming and first-response experiments. [Prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) explains why stable prompt prefixes matter.
- [OWASP on excessive agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) supports restricting tool permissions and enforcing approval for consequential actions.
- [W3C’s modal dialog pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/) provides the keyboard and focus checks for modal approvals.
