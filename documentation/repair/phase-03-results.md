# Phase 03 results: undo restores the exact sound from before

**Status: complete offline. Every speaker in these tests is a fake. Nothing was run on real
speakers, and the installed app was not rebuilt.**

## Where this was done

Branch `feature/my-day`. The work began on `59a12ad` with phase 2 still uncommitted in the folder.
Phase 2 is now `f22e5de`, and the whole suite was run on that plus phase 3. Python 3.13.15, Windows 11.

## Reproduced on the old code

Five cases on a fake device, each time running the undo that the old code itself offered:

| Before | Command | Undo offered | After the undo | Exact? |
|---|---|---|---|---|
| 35 %, muted | mute | unmute | 35 %, **sound on** | no |
| 35 %, sound on | unmute | mute | 35 %, **muted** | no |
| 35 %, muted | volume 60 | volume 35 | 35 %, **sound on** | no |
| 35.27 %, sound on | volume 60 | volume 35 | **35.00 %** | no |
| 35 %, sound on | mute | unmute | 35 %, sound on | yes |

4 of 5 ended wrong, and all 5 left an undo of the undo behind. The same situations are in the new
tests and all come back exactly.

## The fix

1. `change_sound` in `plugins/system/plugin.py` makes every volume and mute change that can be undone.
   It reads the device id, exact level and mute, writes to that same device, and reads it back. The
   reply comes from that reading.
2. An undo is offered only when the reading changed. A change that did nothing keeps the earlier undo.
3. A new "confirm" tool, `system__restore_sound`, puts the saved sound back. It takes no arguments, so
   Claude can't choose a level or a device. The question names the old sound and the device.
4. Order: a muted sound is muted first, then the level. A sound that was on gets its level first and is
   turned on last. If muting fails, the level is not touched.
5. It refuses, with the reason, when the device id is different, the speakers can't be reached, or the
   level or mute changed since. This is checked on "undo that" and again after the yes.
6. It works once and offers no undo of itself. If it only half works, Jarvis says how the sound is now,
   how it was, and which commands set it by hand.
7. An undo step may have a `"refuse"` function (`plugins/undo/plugin.py`). Only the sound uses it.

The five-minute limit, the approval and the action journal are the existing ones. The saved sound
itself lasts six minutes, so that a question asked in the last moment can still be answered.

## Files

Code: `plugins/system/plugin.py`, `plugins/undo/plugin.py`, `core/work.py` (the step's title).
Tests: new `tests/test_sound_undo.py`; changed `test_undo.py`, `test_approval_paths.py`,
`test_window.py`, `test_first_plugins.py` (the fake has a device id now), `test_protocol_triggers.py`
(one unused import, now part of phase 2's commit).
Text: `README.md`, `PLUGINS.md`, `CLAUDE.md`, this report.

## Old tests that expected the former behavior

- `test_undo.py` and `test_approval_paths.py` expected the undo to be `set_volume` or `set_mute`, the
  fault itself. They expect `restore_sound` now, and one also checks the order of the writes.
- `test_window.py::test_the_undo_button_comes_and_goes` **already failed on phase 2's code** (checked in
  a copy without this phase). The button goes away when Claude takes the undo over, not before. The
  test follows that now, and also checks that the button is still there until then.

## Commands and results

| Command | Before | After |
|---|---|---|
| Phase command's five files, plus `test_approval_paths.py` | 89 passed | - |
| The same, plus `test_sound_undo.py` and `test_window.py` | - | 163 passed |
| `tests/test_sound_undo.py` alone | 61 of 61 failed, mostly because the new tool didn't exist | 61 passed |
| `ruff check --no-cache brain core plugins voice ui tests scripts` | 1 error (phase 2) | clean |
| `git diff --check` | clean | clean |
| Whole suite | phase 2 alone, from its report: 1,345 passed, 2 failed | 1,406 passed, the same 2 failed (12 min 56 s) |

The two failures were there before this phase and were left alone:

- `tests/test_group_b.py::test_opt_in_budget_and_reset` expects Haiku's effort to be "low". Commit
  `64d4b15` leaves it out on purpose.
- `tests/test_first_plugins.py::test_files_are_found_by_name_type_and_date` depends on the PC's time
  zone. Run alone with `TZ=UTC0` on this code, it passes.

An earlier full run was stopped without a result, because two tests could still open real documents
then. Phase 2's commit blocks that.

The new tests cover levels 0, 35, 35.27 and 100, muted and not, with both mute commands and volumes 0
and 60; a replaced device with the same name; a lost device; a failed and an ignored second write; a
no; expiry; and repeated input. Note, timer and protocol undo tests were not changed and pass.

## Not tested

**Real speakers.** After a rebuild, at a low volume:

1. Mute with the keyboard, say "mute", then "undo that": "There is nothing to undo."
2. Set 35 and mute in Windows, say "volume 40", "undo that", "yes": 35 and muted again.
3. Say "volume 40", move the Windows slider, say "undo that": refused, with the reason.
4. Say "volume 40", switch to headphones, say "undo that": refused, and it names the headphones.

## Remaining risks

- A difference under half a percent counts as the same level.
- A device with coarse volume steps may land up to 2 % from the asked level. That counts as done, and
  Jarvis says the real number.
- Setting a volume on muted speakers still turns the sound on before it sets the level (unchanged; a
  phase 2 test fixes that order), so the old level can be heard for a moment.
- The window's slider and the ringing alarm are not actions to undo, as before. They make an older
  undo stale, and it is then refused.

## Rollback

To switch off only the sound undo: remove the `"undoable"` publish in `change_sound`. Changes, approval
and the truthful replies stay. Don't go back to offering `set_volume` or `set_mute` as the undo.

## Next

Phase 04 can start once phase 3 is committed. It was not started.
