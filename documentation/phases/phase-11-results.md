# Phase 11 of 13: Give the user control over recording and history (results)

Date: 2026-12-15. Done in a Linux cloud session on a git worktree, not on the Windows PC.

## Source revision

- Start: `main` at `829a855` (phase plan for 08-13), clean tree, branch `phase-11`.
- `730a5a5`: regression tests (`tests/test_retention.py`), committed before any change.
- `fd1fe27`: the fix (one small test tweak from the review of the tests is in it: the private-mode
  test now also sets the cut-off rest after the late reply, see below). Then this report.
- No real profile, recording, talk log, history or log was read or touched. Every test builds a
  temporary profile (`tmp_path`), points `ui.app.RECORDINGS_DIR` at it (the test fails if that name
  is missing, so an old build can never delete the real data folder from a test) and uses one
  synthetic marker. No secret is written into test files.

## Reproduced behaviour (before)

- **Switching recordings off deleted them.** `JarvisApp.set_keep_recordings(False)` called
  `delete_recordings()` on the real data folder, every `*.wav` in it, with no count and no undo.
  Not run against real data: read from the code, and the new test fails on the old code at the
  temporary-profile guard before it could reach that call.
- **New installs recorded by default.** `keep_recordings` defaulted to `True`; a new profile saved
  the last 50 clips without being asked.
- **No text history choice.** History and the talk log always kept every word.
- **Private-mode leak found:** the cut-off rest (`VoiceEngine.rest`, what "go on" speaks) was not
  cleared when private mode ended. A private reply cut off while it played was still there after
  the switch: "go on" in the next normal conversation would speak it and log it in the talk log
  and history. Shown by the new test with the one-line fix removed:
  `AssertionError: assert ('Late zqxmarker7731.' == ''`.
- Already right (proved, not changed): private events are marked private at the time they are
  made and the switch happens only after the old pipeline stopped, so a late reply is still marked
  private; the replay phrase and reply text were cleared; logs are silent in private mode; the
  speech cache only takes fixed phrases; untrusted text is wrapped and can't approve, redirect or
  run an action.

New tests on the old code: 12 failed, 2 passed (the two "already right" proofs: external text and
the speech cache) of 14.

## Fix

- `core/retention.py` (new): `settle_recordings` runs once at each start, before anything
  records. An explicit `keep_recordings` stays as it is (and counts as asked); a profile used
  before (any setting, talk log row, message or kept clip) without the setting goes on recording as
  before and is asked; a genuinely new profile keeps nothing until the user says yes.
  `plan(scope)` says what, how many and what stays, with a token; `delete(scope, token)` deletes
  only if the plan is unchanged, only in that scope, only Jarvis's own `<turn id>.wav` files.
  Scopes: `recordings` (clips only, text stays) and `talk_log_text` (the words of the talk log and
  the mistake notes; rows, timings and clips stay so a clip keeps its turn). Text is removed with
  `secure_delete` and a WAL checkpoint, so it is gone from the database files too.
- `core/settings.py`: `keep_recordings` default `False`, new `recordings_asked` and
  `keep_history` (default `True`).
- `ui/app.py`: switches never delete; `set_keep_history`, `plan_deletion`, `delete_saved`; the
  recordings folder is `self.recordings`; `remember()` saves no words with history off (the
  conversation id still moves on in memory, the window and Claude's context are unchanged).
- `core/turns.py`: `TurnLog(keep_text=...)`; a row made with history off keeps only how, timings
  and route (`text_kept = 0`, no words, no actions, errors as "Error (details not kept)");
  `find_problems` reports only Error and Slow for such rows; `delete_recordings` takes an explicit
  folder and only digit-named clips. `core/db.py` migration `add_text_kept` (only adds a column).
- `voice/engine.py`: both `TurnLog`s pass `keep_history`; a privacy switch clears `rest`.
- Window: a "Keep recordings of what you say?" card at the top of the talk log (text differs for
  an upgrade that is still recording); "What Jarvis keeps" with both switches, "Delete
  recordings…" and "Delete talk log text…" opening a confirmation with the count, what stays,
  "Delete N" and "Cancel" ("Nothing was deleted."), then the result. Settings > Understanding you
  explains what runs on this PC and what goes online (Deepgram, the AI service also in private
  chat, Microsoft for the online voice).
- Docs: `documentation/data-map.md` (raw WAV, heard text, normalized transcript, written reply,
  history, mistake samples, tool arguments, background tasks, diagnostics, speech cache, exports:
  storage, lifetime, control, outside service; no personal content), `privacy.md`, `CLAUDE.md`.
- Superseded test behaviour: `tests/test_whole_engine.py` relied on recordings being on by
  default; its profile now opts in explicitly (stricter: the default is covered by the new tests).
  `core/baseline.py`'s fixture schema gets the new `text_kept` column so its schema check still
  matches the app.

## Commands and results

```
xvfb-run -a /home/user/jvenv/bin/python -B -m pytest -p no:cacheprovider -q -m "not needs_models and not needs_hardware and not network" tests/test_security_performance.py tests/test_phase4_security.py tests/test_turns.py tests/test_conversations.py tests/test_reply_cache.py tests/test_approvals.py tests/test_retention.py --tb=short
```
81 passed.

Full suite (same marker filter): before 1557 passed, 37 skipped, 1 deselected; after 1571 passed,
37 skipped, 1 deselected. `ruff check .`: all checks passed. `git diff --check`: clean.

Acceptance, verified with temporary profiles (fakes, not the live app):

1. Switching off leaves prior data untouched (3 of 3 clips stay); asking to delete and cancelling
   change nothing; a stale token or unknown scope deletes nothing; approved deletion of recordings
   removes only the 3 clips (a foreign `mine.wav` and `notes.txt` stay, talk log text and history
   stay); deleting talk log text keeps the clip, timings and history. Upgrades: explicit true,
   explicit false, absent setting (stays on, asked) and an existing recordings folder all keep the
   files and choice, also after a second start.
2. Private marker: after private on, a private turn, a reply, a log line, playback, a pending
   replay, a late reply during the switch and private off, the marker is in no file of the profile
   (database with its -wal, log, recordings, a restarted app's history), in no engine attribute and
   in no event that isn't marked private; the next normal turn's history holds only its own text.

## Not verified / untested

- Nothing ran on Windows or in pywebview: the talk log card, switches and delete confirmation were
  checked only by `node --check` and the page test that the elements and texts exist. Procedure on
  the PC: open the talk log; on an upgraded profile the card says Jarvis has been keeping
  recordings; switch "Keep my recordings" off and check the clips are still playable; "Delete
  recordings…" shows the count, Cancel says nothing was deleted, Delete removes only the clips.
- What the user's real profile will do: if its database has `keep_recordings` saved, that stays;
  if not, recording stays on and the card asks. Not checked against the real database.
- Live private-mode switches with real audio, a real late Claude reply and Edge playback.
- Companion and Telegram voice notes were not followed through for storage in this phase.

## Remaining risks and data flows (disclosed, not promised away)

- The AI service and, when it speaks, Microsoft's online voice still receive private text.
- Backups made before a deletion keep the deleted data until replaced (up to 14 days); the result
  message says so.
- No delete button for conversation history: its search index (`history_index`, external-content
  FTS5) has no delete trigger, so deleting rows needs an index clean-up first.
- `approvals` keep the yes card summary and preview (can hold a whole email) forever, and
  background jobs keep their goal and log; neither follows `keep_history`.
- Housekeeping trims old talk log rows but not their clips (pre-existing; clips are capped at 50).

## Rollback

Revert `fd1fe27`. That brings back the destructive switch, so instead prefer to disable only the
delete routes (`plan_deletion` / `delete_saved` in `ui/app.py` and the two buttons) if scope
validation is ever wrong. Do not roll back by silently enabling retention: keep the
`keep_recordings` default `False` and `settle_recordings`. The `text_kept` column is additive.

## Next dependency

Phase 12 (desktop state and recovery controls) can use the talk log card and the delete
confirmation pattern; it depends on this phase's `talk_log()` fields (`recordings_asked`,
`recordings_count`, `keep_history`).
