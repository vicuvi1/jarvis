# Phase 02 results: approval on every action path

**Status: complete offline, with one deliberate exception chosen by the user. Nothing live was run:
every speaker, device, phone and media player in the tests is a fake.**

## The user's decision (2026-12-15)

The phase text wants a yes for every volume change. The recorded rule of 2026-12-11 wanted none. Asked
which one holds, the user chose: **"Your own words instant, rest asks."**

- Said or typed at this PC ("volume up", "mute"): runs at once.
- Claude, a protocol, the phone, a scheduled question, another plugin: needs a yes.

So the criterion "no setter executes before explicit approval" is **met for everything except the
user's own words at the PC**, on purpose.

## What was examined

Source checkout, branch `feature/my-day`, start revision `59a12ad`, clean. Python 3.13.15, Pipecat
1.18.0, Windows 11. The installed app in `dist\Jarvis` is an older build and was not touched: these
fixes are not in it until it is rebuilt.

## Six paths, from input to effect

| Path | Example | Enforcement point |
|---|---|---|
| Direct intent | "mute" at the PC | `Router.answer(own_words=...)` in `brain/router.py` |
| Compound command | "volume up and mute" | `Router.answer_several`: only "safe" and quick intents, and own words |
| Model tool | `system__set_volume` | `make_handler` in `brain/tool_bridge.py`: gate, target check, journal |
| Background job | any "confirm" tool | `run_after_yes` in `plugins/tasks/plugin.py`; `system__` tools are not offered to jobs |
| Protocol | a volume step | `Run.tool` in `plugins/protocols/runner.py`: gate, target check, journal |
| Undo | "undo that" | `plugins/undo`: a "confirm" step goes to Claude, whose tool asks |

## Inventory

| Operation | Source | Read / write | Risk before | Approval now | Enforced in |
|---|---|---|---|---|---|
| Read the volume | all | read | safe | none | - |
| Volume up, down, to N, mute, unmute | own words at the PC | write | safe | none (user's decision) | `Intent.own_words` |
| The same sentences | phone, scheduled or plugin question | write | **safe, ran at once** | yes | router leaves it to Claude's tool |
| `set_volume`, `set_mute` | Claude | write | **safe, ran at once** | yes, for this level and device | tool bridge |
| Volume step | protocol (voice, window, schedule, event) | write | **safe, ran at once** | yes per step | protocol runner |
| Volume step, test run | protocol page | write | **really changed the volume** | never runs | protocol runner |
| Volume step, Try button | protocol page | write | click | the click itself | `try_step` |
| Volume slider | window | write | click | the click itself | `ui/app.py` |
| Undo of a volume change | own words, button, Claude | write | safe | yes | undo plugin, then tool bridge |
| Volume to 30 % at bedtime | morning plugin | write | **safe, by itself** | yes, for this device | `ask_volume` in the system plugin |
| Volume of the ringing alarm | morning plugin | write | safe | none: **decision 1** | bus topic `alarm_volume` |
| Record a meeting | phone | write (microphone) | **safe intent, "confirm" tool** | yes | `own_words` |
| Wake-up alarm time, on, off, skip | phone | write | **safe intent, "confirm" tool** | yes | `own_words` |
| "When I say X I mean Y" | phone | write | **safe intent, "confirm" tool** | yes | `own_words` |
| Lock, quit, close an app | all | write | confirm | yes | unchanged |
| Send, delete, calendar, phone, coding, downloads | all | write | confirm | yes | unchanged |
| Window switch, short scroll, Alt+Left/Right | Claude | navigation | direct | none (existing exception) | `routine_navigation` |

## Fixed

1. The two volume tools are "confirm". The question names the level, that the sound comes on, and the
   device. Level and device are checked again after the yes. Nonsense levels are refused, not asked.
2. `Intent(own_words=True)` closes the way around a "confirm" tool by sending the same command from
   somewhere else. It is off by default in `Router.answer`, so a caller that forgets it gets less.
3. Protocol steps now check a tool's target before and after the yes (jobs and Claude already did).
4. Each protocol step has its own journal key. With one key per run, volume 20, 60, 20 would have skipped the last step.
5. Bedtime asks. The music still pauses by itself.
6. A test fails when new code changes the PC in a place nobody reviewed, or when a new "safe" tool
   appears in the system plugin.

## The test suite itself touched the real PC

While these tests were being written, the user reported that something opened on their screen. One new
test said "next one and volume up", which reached the real Windows media controls; it was stopped and
changed, and what it did there is unknown. Nine older tests also opened the documents and pictures they
had just made in their real apps. They have fakes now. `tests/conftest.py` now blocks windows, sites, apps, keys,
mouse, sound, clipboard writes, media and speakers for the whole suite, and a test that tries fails.

## Tests

| Check | Before the fix | After |
|---|---|---|
| `tests/test_approval_paths.py` (new, 52 tests) | 37 failed, 15 passed | 52 passed |
| Full suite (includes the seven files this phase names) | 1,294 passed, 1 failed (phase 1) | 1,345 passed, 2 failed |
| Ruff, `git diff --check` | clean | clean |
| `scripts/baseline.py`, fixed sentences | 30 of 30 | 30 of 30 |

The 52 new tests cover both entry points, refusal, expiry, a yes from the phone, a quoted yes, another
device, another amount, two simultaneous yes clicks, reading, protocols, bedtime and undo.

The two failures that are left don't come from this phase, and were left alone:

- `tests/test_group_b.py::test_opt_in_budget_and_reset` failed before phase 1 too. It expects Haiku's
  effort to be "low", which commit `64d4b15` removed on purpose.
- `tests/test_first_plugins.py::test_files_are_found_by_name_type_and_date` depends on the PC's time
  zone, which is Haiti time now. It passes with the time zone set to UTC.

Old tests that expected the former rule:

- `tests/test_undo.py`: undo of volume no longer runs at once. The one-shot and five-minute checks are
  kept, and it now also checks that nothing changes before the yes.
- The protocol tests used the volume as a harmless example step. They use music or a note now, and the
  volume is on their list of steps that can't be saved as a "safe" routine.

## Decisions for the user

1. **The ringing alarm** raises the volume without a yes, because the person is asleep, up to the
   "loudest" they set. With a yes the alarm could stay silent. Only the morning plugin may use this
   path (a test checks it).
2. **The phone.** A yes only counts at the PC, so the volume and the wake-up alarm can't be changed
   from the phone alone any more.
3. **Undo of a volume change** now takes one Claude answer and a yes. Saying "volume 50" stays instant.
4. **Bedtime screen** (dark mode and dimming) still happens by itself, through its own setting.

## Not reviewed, or uncertain

- "Good night", "test the alarm" and "I'm away until Friday" also work from the phone, and the first
  two put the PC to sleep.
- Saving or skipping memory suggestions ("save all") from the phone.
- A bare "yes" answers a background question when it is the only one open. It was spoken out loud
  first, and this is how the approval list was designed.
- Two devices with exactly the same name can't be told apart by the device check.
- `voice/ducking.py` turns down other apps, not the speakers, through its own setting.
- `brain/navigation.py` searches and scrolls without a yes; its clicks ask.

## Not tested

Real speakers, switching headphones during a question, the spoken question, and the phone. To check
on the PC after a rebuild:

1. Say "volume up": it changes at once.
2. Type "my music is too loud for a call, set something sensible": Jarvis asks, and names the device.
3. Ask again, switch the sound output, then say yes: nothing changes.
4. Send "volume 80" from the phone: nothing changes before a yes at the PC.

## Rollback

Revert this phase's commit. If only one path fails, take `set_volume` and `set_mute` out of `tools()`
in `plugins/system/plugin.py`: reading the volume and the user's own commands keep working. Don't set
the tools back to "safe".

Next: phase 03 builds on this revision. Another session was already working on it in the same checkout, so
this phase was finished, tested and committed from a separate worktree without those changes.
