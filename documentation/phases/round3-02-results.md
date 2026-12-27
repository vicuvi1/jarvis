# Round 3 / 02 — One-handed calls and screen-off reliability

Base: main 7f1579a. Desktop 0.9.9 at the start; the Android app offered there was 0.9.8. Web: the
phone page in Microsoft Edge through Playwright; Android: debug build, unit tests and lint with the
tools in `android-tools` (JDK, Gradle 9.9.4, SDK 36). **No phone and no emulator run were part of
this**: everything about a real device is marked unverified below.

## Found on the way

`android/app/src/main/kotlin/app/jarvis/phone/AppUpdate.kt` was never in git: `.gitignore` had
`phone/` (meant for the finished app in the top folder), which also hid any new file in the source
folder `…/jarvis/phone/`. A clean checkout of 0.9.9 could not build the app (`Unresolved reference
'AppUpdate'`). The rule is now `/phone/` and the file is in the repository.

## The call's screen

Three questions, answered at a glance:

- **Is the microphone on?** "Microphone on" with a small level bar, "Microphone not in use yet",
  "Microphone off". It follows what really records: the page's own track, or the app's joined line.
  There is no mute button: no path here can stop capture and keep the call, and a button that only
  silenced the speaker would look like a muted microphone.
- **Can my PC hear me?** Top row: "Your PC hears you" (Live), "Your PC gets each sentence" (Taking
  turns), "Reaching your PC…", "PC unavailable" (no answer at all; not the same as a refused
  microphone, which says "Jarvis needs the microphone…" and, in the app from 0.10.0, has
  "Open settings").
- **How do I stop it?** Bottom row, always on the screen above the phone's own bar: **End call**
  (or **Stop listening**), and apart from it **Interrupt answer** while Jarvis speaks. Interrupting
  leaves the call ready; End call lets go of the microphone.

The middle (state, microphone, the last words of both sides in large text) scrolls when the text is
large or the phone lies on its side, so the buttons are never pushed off. "Back to the chat" keeps
the call, with the bar above the box. Motion follows the phone's setting (no ring animation, no
level bar movement with reduced motion). Buttons of the call are at least 48 px; state changes are
`role="status"` text, never colour alone.

Pictures (`round3-02/`): idle, listening, thinking, speaking, speaking with 200 % text, taking turns,
PC unavailable, permission denied.

## One owner of the session

- `Session.after` (Kotlin, no Android in it): what ended stays ended whatever comes late; a phone call
  comes before a line that joins or drops; the order is written at the function.
- The page asks the service where it is when it comes back (`agreeWithApp` → "session"). "Stop" in the
  notification while the page slept ends it on the page too; the service's state replaces what the
  page remembered. Nothing starts the microphone again by itself.
- Each "open" has a number; the answer carries it (brief 01).
- The wait before calling again is spread by up to a fifth (`waitBeforeTry(tries, chance)`), with the
  same ends as before; a network that comes back still calls at once. Speech is never kept to send
  later: while the PC is away the page sends nothing (test).
- After a restart of the phone: a notification to tap, never a microphone by itself (unchanged).
  Swiping away: a call ends, listening for the name goes on (unchanged).

## Tests

- Kotlin (`gradle testDebugUnitTest lintDebug assembleDebug`): 26 unit tests pass (Backoff 3,
  Messages 9, PcAddress 4, Session 10; 8 of them new), lint 0 errors / 7 warnings (as before),
  `app-debug.apk` builds.
- `tests/test_call_screen.py` (Chromium, 3): every state at 320×568, 390×844, 844×390 and with 200 %
  text: every shown button is on the screen, named, 48 px or more, and the words never cover the
  buttons; interrupt leaves the call ready, End call leaves 0 live tracks; a PC that is away shows
  "PC unavailable", sends nothing, and comes back by itself; the page agrees with the app's service,
  an older app is never asked what it doesn't know, an unknown message changes nothing.
- `tests/test_phone_in_app.py`, `tests/test_phone_listens.py`, `tests/test_phone_app.py` pass.

## Web and app, old and new

The table is in `android/README.md` ("The page and the app, old and new"). A web-only change needs
no new app: 0.9.6–0.9.8 keep working with this page (tested with the stand-in app that knows neither
"session" nor "settings").

## Unverified (needs the phone)

- TalkBack reading order and the labels as spoken; Android's own microphone indicator against
  "Microphone on".
- Five lock/unlock, Bluetooth detach, incoming call, network switch and notification Stop cycles.
- 30 minutes of screen-off standby against 30 minutes of listening for the name: battery, reconnects,
  a dropped first word, time until ready.
- That the service leaves the foreground when a call ends (the code path is `end()` →
  `stopForeground`; not run on a device).
- Battery restrictions: the app already asks once whether it may run without limits; nothing new
  was added and nothing is required.

## Rolling back

The layout (index.html, app.css, the `showTop`/`callHeard` lines in call.js) can be reverted without
the lifecycle changes (in-app.js `appSession`, call.js `agreeWithApp`, the Kotlin files).
