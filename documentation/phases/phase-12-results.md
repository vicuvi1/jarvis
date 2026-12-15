# Phase 12 of 13: Make the desktop state and recovery controls clear (results)

Date: 2026-12-15. Done in a Linux cloud container on branch `phase-12`, not on the Windows PC.

## Source revision

- Start: `main` at `567cc51` (phases 08-11 merged), clean working tree, branch `phase-12`.
- `45f9bcf`: tests first (`tests/test_desktop_states.py`, the page harness `tests/desktop_page.py`,
  six stricter existing assertions, `scripts/desktop_screens.py` and the before screenshots).
- `0c524fb`: the fix, the CLAUDE.md note and the after screenshots. Then this report.
- Not pushed. Only the production pywebview page (`ui/web/*`) and the engine events it reads were
  changed; `ui/app.py` needed no change.
- No Windows PC, pywebview window, microphone, screen reader or real account was used. The page was
  rendered in headless Chromium (Playwright, the container's Chromium build) with a stubbed
  pywebview API and synthetic events. No talk log or private content was read.

## Reproduced behaviour (before, on 567cc51)

All of these were reproduced by the new tests and the screenshots on synthetic events.

- **State words were vague or wrong.** "Ready", "I'm listening", "Thinking", headline "I need your
  yes". A failed action showed "Failed" for 2.2 s and then "Ready", so the outcome vanished on a
  timer. With the offline banner up the label still said "Ready".
- **Late events overwrote the turn.** A late snapshot of an older request's work replaced the
  current turn's work card and state.
- **What was heard disappeared** on the big screen as soon as Jarvis began to reply.
- **Stop was an icon only** while a request ran.
- **Approvals:** no target line (the bridge's checked window/device was not shown), the second
  button read "No", no deadline. An expired approval's buttons stayed clickable in the card and in
  Activity until the next refresh.
- **The Cinema fade hid pending things:** 8 s after the last event the HUD dropped to opacity 0.16
  even while an approval, error banner or failed outcome waited.
- **Failures:** the error banner showed the engine's text as is (a raw exception could carry a
  traceback or a key); no recovery step; replaying audio and re-asking were not told apart.
- **Keyboard:** the chat/menu buttons on the big screen did not move focus into the drawer, and
  closing it lost focus to `body`; the settings panel did not take focus; the closed rail was
  reachable by Tab for about 0.35 s after entering the big screen (visibility transition delay).
  Escape inside the command palette and result dialog already behaved (kept as a test).
- **Screen reader:** `#stage-said` and the hero text were `aria-live`, so every streamed word of a
  reply was announced.

Measured: the final 53 new tests plus the six updated test files on the old code gave
**54 failed, 152 passed, 3 skipped**; `tests/test_desktop_states.py` alone **48 failed, 5 passed**
(the 5 are checks that already held, such as Escape in dialogs and pure helper round-trips).

## Fix

- **One label** (`stateLabel()` in `ui/web/app.js`): Mic ready, Listening, Working, Speaking,
  Waiting for your approval, Approval expired, Speech incomplete, Didn't catch that, Action failed,
  May have run, Offline, Something went wrong, Needs attention, Microphone muted. Used by the big screen, the headline and
  one hidden `#state-announcer` (role=status), which speaks a state only after it settled for
  450 ms, never streamed words. Colour and motion are no longer the only signal.
- **Turns:** entering listening or a new user message starts a turn and clears the last outcome.
  Work ids only grow; an older `now` snapshot updates only its own card. Nothing is called done
  from time: an outcome stays until the next turn.
- **Heard phrase:** "Heard: ..." / "You typed: ..." stays on the big screen during the reply, not in
  private mode (cleared when private mode starts).
- **Stop** shows the word "Stop" next to its icon while a request runs.
- **Approvals:** `PendingAction.view()` adds `target`; the card shows "Target: ...", the preview,
  "Answer by HH:MM", and the button "Cancel" (calls `answer_approval(id, False)`). At `expires`
  (`watchExpiry` in `activity.js`) Yes/Cancel are disabled at once, in the card and in Activity,
  with "Expired. Nothing was done."
- **Attention:** `body.attention` (approval, banner, failed/incomplete outcome) keeps the HUD out
  of the Cinema fade; the waiting card stays visible with the drawers closed.
- **Failed turn:** `Work.end_step` records `reason` from `core.failures.code_of` (matches the
  REASONS sentences the tool already said) and the engine's error events carry `outcome`
  (`incomplete`, `not_heard`) or `reason` (`offline`). The window shows one short explanation and
  at most one action: "Ask again" only for temporary reasons (`RETRY_REASONS`, kept equal to
  REASONS action "retry" by a test) and only when no step ran, succeeded, asked for a yes or may
  have run; "Open Connect" for sign-in/setup reasons; "Open Activity" for "May have run";
  "Say it again" for incomplete speech, which calls only `replay_speech` (never a tool, never a
  new request). `voice/errors.plain_error` drops tracebacks, hides key-like strings and caps the
  text at 160 characters. Private mode shows generic wording.
- **Keyboard:** drawers opened by a button take focus (ask box or first rail button) and give it
  back on close; the closed rail is `inert` on the big screen; settings panels focus their first
  control and return focus; Escape inside an open `<dialog>` is left to the dialog, then drawer,
  then big screen. No focus trap (none of these is a real modal).
- Kept: visual identity, hologram, reduced motion, the page rests (no new endless animation; no
  filter/opacity on `.holo-drift`/`.holo-turn`; no pywebview global names).

## Files edited

- Engine/core: `core/failures.py` (`code_of`), `core/work.py` (`reason`, `asked`),
  `core/approvals.py` (`target` in view), `voice/engine.py` (reason/outcome on events,
  `NOT_HEARD`), `voice/errors.py` (`plain_error`).
- Page: `ui/web/app.js`, `ui/web/stage.js`, `ui/web/settings.js`, `ui/web/activity.js`,
  `ui/web/index.html`, `ui/web/style.css`, `ui/web/signal.css`.
- Docs: `CLAUDE.md` (one "Window state (Phase 12)" bullet), this report,
  `documentation/phases/phase-12-screens/` (15 before + 15 after JPEGs).
- Tests: new `tests/test_desktop_states.py`, `tests/desktop_page.py`; stricter
  `tests/test_engine.py`, `test_natural_talk.py`, `test_replies.py`, `test_stop_reliability.py`,
  `test_offline.py`; the manual smoke `tests/check_signal.py` expects the new labels.
- Script: `scripts/desktop_screens.py <folder> <prefix>` renders the 15 shots.

## Tests and results

| Command (all with `-m "not needs_models and not needs_hardware and not network"`, under `xvfb-run`) | Result |
|---|---|
| new + 6 updated test files on `567cc51` | 54 failed, 152 passed, 3 skipped |
| same files on `phase-12` | 206 passed, 3 skipped |
| phase command: `test_desktop_app test_confirm_events test_engine test_receipts test_everything` + `test_desktop_states` | 127 passed, 7 skipped (Windows API only) |
| full suite on `567cc51` | 2046 passed, 37 skipped, 1 deselected |
| full suite on `phase-12` | 2099 passed, 37 skipped, 1 deselected, 0 failed (+53 new) |
| `ruff check .` | All checks passed! |
| `git diff --check` | clean |
| `tests/check_signal.py` (manual smoke) | passes on `phase-12` |

The browser tests cover: labels; incomplete, failed and may-have-run told apart; no success from
time; stale work ignored; next turn clears the outcome; heard phrase and private mode; Stop label
and action; approval target/preview/Cancel; expiry disables card and Activity rows; attention
survives the fade (fake clock); one recovery action per reason (4 reasons); replay calls only
`replay_speech`; no raw errors or private details; focus entry/return for drawers and panels;
closed drawers out of Tab order while the waiting yes stays reachable; Escape order; announcer
count while streaming (at most 4 for a streamed reply) and once for rapid changes; long Romanian
text at 1.25x, 1.5x and 780x600 with buttons inside the viewport; reduced motion with 0 endless
animations once the page rests.

Screenshots (`documentation/phases/phase-12-screens/`, before-* from `567cc51`, after-* from
`phase-12`, 15 per set, one synthetic session each, Chromium headless, JPEG): window idle, big
screen idle, heard + speaking, approval, approval after the fade with drawers closed, failed
action (window and big screen), incomplete speech, offline, Romanian at 125 %, approval at 150 %,
Romanian in a narrow window, narrow approval, reduced motion + failure, keyboard focus on Cancel.

## Verified, failed and untested

- Verified here (Chromium + stubs, synthetic events only): everything in the test list above.
- Failed: nothing known.
- Not run (needs the Windows PC; none is claimed as passed):
  - Native pywebview (Edge WebView2) keyboard and focus: Tab order, `inert` support, focus return.
  - Windows display scaling at 125 % and 150 % (only browser `deviceScaleFactor` was used).
  - Idle CPU and frame activity with the real hologram (the rest rule was only checked by counting
    running animations).
  - The hidden/minimised window, the mini window (`ui/mini.py` keeps its own labels), a real
    screen reader (Narrator/NVDA), and a live engine turn with a real approval.

Manual checklist for the PC:

1. Start Jarvis; the big screen says "Mic ready". Hold Ctrl+1: "Listening", then "Working",
   "Speaking"; "Heard: ..." stays while it speaks. Turn on private mode: no heard phrase.
2. Ask for something that needs a yes (e.g. "set the volume to 30"): the card names the speaker,
   shows "Answer by ...", and Cancel is visible. Wait 60 s: the buttons go grey at once with
   "This request expired. Nothing was done." Leave the mouse for 10 s first: the card stays bright.
3. Disconnect the network and ask a question: "Offline" with one "Ask again" button.
4. With only the keyboard: Tab to the chat button, Enter (focus in the ask box), Escape (focus back
   on the chat button); the same for the menu; Tab never lands on a hidden rail button.
5. Set Windows scaling to 125 % and 150 %: buttons and the approval card fit; repeat in a narrow window.
6. Leave Jarvis idle for a minute and check Task Manager: CPU near zero once the page rests.
7. With Narrator on, ask a long question: the state is read once per change, not every word.

## Remaining risks

- `ui/mini.py`/`mini.js` still use their own words ("Ready", "Offline" for an error).
- The closed chat column on the big screen relies on `visibility:hidden` (no `inert`), which is
  correct in Chromium; WebView2 should behave the same but is unverified.
- "Ask again" sends the request text again as a new turn. It is offered only for temporary
  failures where no step ran or asked; a tool that failed silently before logging a step could
  still be asked twice.
- `code_of` finds the reason by matching the REASONS sentences; a tool that words its failure
  differently gets no code and therefore only the generic "Action failed" with no action.
- The deadline uses the approval's `expires` from the engine clock; a skewed clock would show a
  wrong "Answer by" (the engine still decides expiry).
- No live engine run: event order and timing on the PC may differ from the synthetic sessions.

## Rollback

- Presentation only: revert `ui/web/*` from `0c524fb`; the engine fields (`reason`, `outcome`,
  `target`) are additions and old pages ignore them. Keep the approval controls visible.
- Whole phase: revert `0c524fb` (tests commit `45f9bcf` would then fail until it is reverted too).
- Nothing in this phase changes stored data, settings or the approval logic itself.

## Next dependency

Phase 13 (verify the integrated Windows build). Before it: merge `phase-12`, run the manual
checklist above on the PC, and note any WebView2 differences in keyboard focus or scaling.
