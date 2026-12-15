# Phase 03 of 13: Restore the exact prior audio state (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `c490d2e` (Phase 02 result), clean working tree.
- Work branch `claude/project-thread-vsfpzq`: `950dd3f` (regression tests only, on the old code),
  `bcdfc82` (fix), then this report; fast-forwarded to `main`.
- No Windows checkout, real speakers, microphone or Victor's data were used. Everything ran against
  pretend speakers (pycaw's `GetSpeakers` replaced), temporary databases and stand-in plugins.

## Reproduced behaviour (before)

The new tests (`tests/test_speaker_undo.py`) were committed first and run in CI on the old code
(run 49591068671 on `950dd3f`): 32 failed, 1393 passed. What they show about the old code:

- Muted, then "mute" again through `system__set_mute`: nothing changed, but an undo step
  `{"muted": false}` was offered and replaced the older one; "undo" then unmuted the speakers.
  Same for unmute on unmuted speakers (12 of the 18 matrix cases).
- Muted at 35, set to 60, undo: the undo step only held `{"level": 35}` and `set_volume` always
  unmutes, so the speakers ended at 35 with the sound on (6 matrix cases, plus the spoken path).
- The old forward change unmuted before changing the level (`[("mute", 0), ("level", 0.6)]`), so
  muted speakers played at the old level for a moment.
- The level was rounded to whole percent: 0.357 came back as 0.36.
- Running the undo through the app (a "confirm" tool) published a new undo step for the undo itself,
  so undo could chain forever.
- A failed write gave "I couldn't tell whether it went through" instead of the real state.
- No check for other speakers or a change made in between (the old step simply set the values).

## Fix

`plugins/system/plugin.py`:
- `open_speakers()` looks the device up once; `read_state()` reads device, exact scalar level and
  mute from that same endpoint (`AudioState`).
- `change_speakers(level, muted)` (used by the voice intents and both tools) takes the snapshot right
  before writing, writes only what differs, in a safe order (`writes_towards`: mute first when
  muting, unmute last when unmuting), reads back, offers an undo only when the read-back differs
  from the snapshot, and says the real state when a write failed or the result isn't what was asked.
  Nothing to change writes nothing and keeps the older undo.
- The snapshot stays inside the plugin. The undo step is the new tool `system__restore_speakers`
  ("confirm", argument: only the snapshot's number). Its question names the state ("Put the speakers
  back to 35 percent and muted?"), the yes card shows from/to, and its target binds the device.
- Restoring refuses, and writes nothing, when: the number is wrong, used up or older than
  `UNDO_WITHIN_SECS` (5 min); another undoable action came after it; other speakers are in use; the
  speakers vanished; or the speakers changed since (slider, alarm, another app). Before the question
  these give the bridge's "couldn't verify, nothing was done"; after the yes they give the reason.
- The snapshot is used up before writing, so it runs once and is never offered as a new undo.
  After a failed write it reads back and says "they're at X, not Y; you can ask me to set the volume
  or to mute" (both still ask). No retry, no new undo.
- Window slider and morning alarm still use the plain `set_volume` (no undo), as before.

Other files: `core/plugin.py` (`UNDO_WITHIN_SECS` shared), `plugins/undo/plugin.py` (uses it;
docstring example), `CLAUDE.md` (one bullet under security rules).

## Files edited

CLAUDE.md, core/plugin.py, plugins/system/plugin.py, plugins/undo/plugin.py; tests: new
tests/test_speaker_undo.py, tests/test_undo.py (volume/mute undo now names
`system__restore_speakers`; same one-shot and expiry assertions), tests/test_approval_paths.py
(declaration list gains `restore_speakers: confirm`).

## Tests and results

New `tests/test_speaker_undo.py` (pretend speakers with device id, exact level, mute flag, ordered
call log, a write that can be made to fail, and a vanishing device):
- Matrix: start muted and unmuted × levels 0, 35, 100 × mute, unmute, set 60 (18 cases): a no-op
  offers nothing; otherwise the undo (through the app's yes) restores the exact level and mute,
  mute is written first when restoring muted and last when restoring sound on, at most two writes,
  then "undo" again finds nothing and the old number is refused with no writes.
- The two audit reproductions (muted → mute again → undo; muted at 35 → 60 → undo) with exact
  setter order. Spoken path. Exact level 0.357.
- Refusals with zero writes: a "no", the safe-only path, other speakers (before asking and between
  question and yes), vanished speakers, a slider change in between (before asking and between
  question and yes), wrong/used/expired numbers, a newer note undo.
- Failure of the second write while restoring (says the real state, not repeated, nothing left to
  undo) and while changing (says so, undo puts back what did change).
- Note, timer, protocol, do-not-disturb and text-replace undo tests in `tests/test_undo.py`
  unchanged and passing.

CI (GitHub Actions, Ubuntu, Python 3.13, `ruff check .` + whole suite): run 49592247340 on
`bcdfc82`: ruff "All checks passed!"; pytest 1425 passed, 37 skipped, 1 deselected, 0 failed
(Phase 02 ended at 1393; +32 from the new file). Before the fix: run 49591068671, 32 failed (all
new tests), 1393 passed. Locally only `py_compile` and `git diff --check` (the project's packages
are not installed in this cloud session).

## Not run (needs the Windows PC)

- The phase's PowerShell commands (`pytest ... tests/test_undo.py tests/test_system_close.py
  tests/test_actions.py tests/test_approvals.py tests/test_sound_profiles.py` and
  `ruff check --no-cache brain core plugins voice ui tests scripts`) on Windows. The same files ran
  in CI on Linux.
- Real speakers through pycaw: whether this PC's driver keeps the mute flag when the level is set,
  what device id Windows reports after a Bluetooth reconnect, and the exact scalar it hands back.
- Updating the app on Victor's desktop: the desktop is not connected to this project.

## Remaining risks

- If a driver unmutes when the level is written, restoring "muted" would still mute first, then the
  read-back shows unmuted and Jarvis says it couldn't fully put it back (honest, not fixed).
- A refusal before the question uses the bridge's general "couldn't verify that item" wording; the
  specific reason is given only after a yes or on a direct call.
- Windows reconnecting the same headphones with a new id counts as other speakers (refused).

## Rollback

Revert `bcdfc82` on `main` (the tests commit can stay; they would then fail, which is the point).
If restoring misbehaves on the PC, remove the `restore_speakers` tool and the `offer_undo` call:
volume and mute still ask and report truthfully, only "undo that" stops offering speaker changes.
Never go back to an undo step that sets only the level or flips the mute.

## Next dependency

Phase 04 (latency measurements) does not depend on this code. Victor's desktop still needs the
pull/update after the phases.
