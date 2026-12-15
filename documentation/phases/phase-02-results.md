# Phase 02 of 13: Enforce approval across all action paths (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `9a95564` (Phase 01 result). Work branch `claude/project-thread-jtwlgw`,
  then fast-forwarded to `main` (head `c24a631`, report commit; code checked at `ecab4c5`).
- No Windows checkout, real speakers, microphone or Victor's data were used. Everything ran
  against fake speakers (pycaw replaced), temporary databases and stand-in services.

## Inventory (volume and mute, the paths the phase names)

| Operation | Source | Read/write | Risk before | Required now | Enforced at |
|---|---|---|---|---|---|
| "volume up/down", "set the volume to N" | voice intent (router) | write | safe | confirm, exact level + device | `ConfirmGate` via `Router.answer`; `still_as_asked` re-check after yes |
| "mute", "unmute" | voice intent | write | safe | confirm, device | same |
| "what's the volume" | voice intent | read | safe | none | n/a |
| "next one and volume down" | compound command | write | ran (quick + safe) | never in a compound | `answer_several` runs safe quick intents only |
| `system__set_volume`, `system__set_mute` | Claude tool (voice) | write | safe | confirm; question names the level and the unmute | `brain/tool_bridge.py` gate + `Tool.target` (speaker device) re-checked after yes |
| `system__get_volume` | Claude tool | read | safe | none | n/a |
| same tools | background job (tasks worker) | write | safe (ran without a yes) | confirm through `ask_yes`, 30 min | `plugins/tasks` `question_for` → `Tool.question` |
| `{"do": "volume"}` / tool step | protocol | write | safe (ran without a yes) | confirm each run; target re-checked | `plugins/protocols/runner.py` (`asks_first`, `tool`, `target_of`) |
| `protocols__save` with set_volume | Claude saving a protocol | write | accepted | refused (only safe tools) | existing `problem_with` |
| undo of volume/mute | `undo__last` | write | ran directly | tells Claude which tool to call; that call asks | existing undo path + bridge |
| `run_safe_tool("system__set_volume")` | plugins calling plugins | write | ran | refused | `PluginManager.run_safe_tool` (confirm tools refused) |
| alarm ramp, wind-down, greeting volume | `plugins/morning` | write | direct pycaw | no spoken yes (product decision, listed) | bus topic `alarm_volume`, only `plugins/morning` may publish (test) |
| window volume slider | direct UI gesture | write | direct | unchanged (a click is the yes) | `system` plugin `volume(level)` |
| "Test the alarm" | voice intent | write (sleeps the PC, Windows wake task) | safe | confirm | router |

Every other plugin tool and intent was scanned (`/tmp/p2/inv2.tsv`, 200+ rows). Tools whose names
sound like a change but stay "safe" are listed by name in `REVIEWED_SAFE` in
`tests/test_approval_paths.py`, so a newly added one fails the test until someone decides.

## Reproduced behaviour (before)

- "Volume up", "set the volume to 30", "mute": the fake speakers changed at once, no question.
- `system__set_volume` from Claude, from a background job and from a protocol step: ran at once.
- "Next one and volume down.": both ran, the volume part with no question.
- A spoken question that expired unanswered, then "yes": the bare yes was taken by an open
  background (job) approval and ran it.
- A protocol "confirm" step did not re-check its target after the yes (the bridge did).
- "Test the alarm" put the PC to sleep and made a Windows wake task without asking.

## Fix

- `plugins/system/plugin.py`: volume and mute intents and tools are `"confirm"`. Intents compute the
  exact level first (`prepare`), ask "Set the volume to N percent?" (plus "and turn the sound on" when
  muted), and after the yes check that the device and (for up/down) the level are still as asked;
  otherwise "The speakers changed since I asked, so I didn't change anything." Nothing to change gets
  a plain answer and no question. Tools bind the speaker device (`Tool.target`).
- `core/plugin.py`: `Tool.confirm_prompt` may be a function of the args (`Tool.question`), used by
  the bridge, the tasks worker and protocols.
- `brain/router.py`: intent approvals carry tool, target and request id.
- `core/approvals.py`, `brain/confirm.py`: for 60 s after a spoken question expired or was cancelled
  unanswered, a bare yes answers no background approval; Jarvis lists what waits instead.
- `plugins/protocols/runner.py`: short steps whose tool is "confirm" (volume) go the tool way
  (question, target check after the yes, action journal); the target check is new for all confirm steps.
- `plugins/morning/plugin.py`: alarm volume through bus topic `alarm_volume` (no yes: nobody is
  awake to answer, the user set the alarm); "Test the alarm" asks.
- `brain/romanian.py`: a Romanian command that changed nothing ("The sound is already off.") is
  answered with the English reason, not the Romanian "done" line.
- `core/plugins_cli.py`: the CLI runs `prepare` before its question.
- `CLAUDE.md`: security rules updated (this reverses the 2026-12-11 "volume is safe" exception,
  as Phase 02 asks).

## Files edited

CLAUDE.md, brain/confirm.py, brain/romanian.py, brain/router.py, brain/tool_bridge.py,
core/approvals.py, core/plugin.py, core/plugins_cli.py, plugins/morning/plugin.py,
plugins/protocols/plugin.py (schema example only), plugins/protocols/runner.py,
plugins/system/plugin.py, plugins/tasks/plugin.py; tests: new tests/test_approval_paths.py, and
test_baseline_corpus, test_first_plugins, test_mistakes, test_morning, test_protocol_events,
test_protocol_triggers, test_protocols, test_undo, test_window.

## Tests and results

- New `tests/test_approval_paths.py` (fake speakers): for set, up, down, mute, unmute (6 commands,
  intent and tool paths) the device is unchanged while waiting, after "no" and after expiry; a yes
  changes it exactly once to the stated level; two simultaneous answers run once; a changed device
  or a moved level needs a new question; read-only commands ask nothing; a yes from the phone or
  typed off-PC does nothing; a late yes after an expired spoken question runs no job approval;
  compound commands run no restricted step; `run_safe_tool` refuses; background job question;
  protocol step asks, a decline and a changed device do nothing; alarm volume path; Test the alarm
  asks; declaration checks (every system tool/intent risk, reviewed "safe" list, only morning
  publishes `alarm_volume`).
- Old one-shot and expiry assertions kept (test_undo: undo runs once and expires after 5 minutes;
  approvals tests untouched).
- CI (GitHub Actions, Ubuntu, Python 3.13, `ruff check .` + full pytest): run 49588515650 on `ecab4c5`: ruff "All checks
  passed!"; pytest 1393 passed, 37 skipped, 1 deselected, 0 failed (Phase 01 ended at 1349 passed;
  +44 here, most from the new file). Earlier runs on this branch: 49585661508 (4 failed: two old
  tests still expected no question, the morning test reused a name, protocol volume steps used the
  safe-only path, which was a real gap now fixed) and 49587429455 (1 failed: a test touched the
  Windows window API on Linux).
- Before the fix the first CI run of the new tests on the branch is not a "before" measure; the
  "before" behaviour above was read from the code and the old tests, which asserted it
  (e.g. `test_volume_and_mute_are_undone_at_once_and_only_once`, volume set without a question).
- Local: `ruff check` on the changed files (local ruff 0.16.9; the pinned 0.17.7 ran in CI),
  `python -m py_compile` on every changed file, `git diff --check`: all clean.

## Not run (needs the Windows PC)

- `& $py -B -m pytest -p no:cacheprovider -q tests/test_actions.py tests/test_approvals.py
  tests/test_confirm_events.py tests/test_security_performance.py tests/test_system_close.py
  tests/test_undo.py tests/test_brain.py --tb=short` on Windows (the same files ran in CI on Linux).
- `ruff check --no-cache brain core plugins voice ui tests scripts` on Windows.
- Real speakers through pycaw, a real Windows wake task, Victor's real protocols and talk log.
- Updating the app on Victor's desktop: the desktop is not connected to this project, so it was not
  updated. He gets the change with the next pull/update.

## Product decisions (gated or listed, not changed silently)

- Volume/mute now ask every time (Phase 02 over the 2026-12-11 decision). It makes the most common
  command one step slower; Victor can reverse it later.
- Alarm, wind-down and greeting volume change without a yes (alarm the user set; nobody awake).
- Left "safe" and listed: morning alarm on/off, alarm time by voice (the matching tool
  `morning__set_wake_up` is confirm), skip tomorrow, away mode, "good night" sleep (opt-in), window
  arrange/switch, watchers do-not-disturb, selection replace/undo (existing exceptions), teach intent,
  app ducking (opt-in setting), and the `REVIEWED_SAFE` tools (calls hang up/tell/transfer during a
  call the user approved, clipboard put back, coding/meetings/tasks stop or change, send to own
  phone, play song, sleep log, timers/reminders/alarms, set weather city).
- Existing saved protocols with a volume step will now ask at each run.

## Unreviewed surfaces

- MCP server tools (`brain/mcp_servers.py`, own allowlist) and Windows-MCP Click/Type (own guards).
- Real Windows audio behaviour (device ids, mute on a device change).
- Spoken Romanian question for volume is in English (as other confirmations are).

## Risks

- A user who says "yes" right after an unanswered question expired now hears the list of waiting
  approvals instead of a job running (intended).
- Protocols that rely on a volume step running unattended (event triggers) now stop at the question
  and expire after 30 minutes.

## Rollback

Revert the Phase 02 commits on `main`. Do not bring back unconfirmed volume changes partially: if the
volume path misbehaves, disable the system plugin's set tools/intents and keep `get_volume`.

## Next dependency

Phase 03 builds on these approval rules (single-run approvals bound to a target and request).
