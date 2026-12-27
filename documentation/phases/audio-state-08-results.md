# Audio state 08 — one truthful state, and the microphone really in use (2026-12-26)

Start: `0c85a62`. The real page in Chromium on Linux with the API stand-in and made-up events.
Whether Windows' own start sends the contradictory sequence was **not checked** (needs the PC).

## Reproduced

With the events `idle → broken → idle` the window showed "Ready when you are" and "Say Jarvis…"
together with "Jarvis can't listen or speak right now"; and any `idle` hid the fault, also one
that was already on its way when the voice stopped.

## Changed

- `ui/web/app.js`: after a `broken` event the headline is "Voice unavailable", the invitation
  to talk is hidden, and the fault stays until a new start finished (`loading`, then `idle`).
  A stale `idle` is ignored; during the new start it says "Starting the voice again…"; a
  second failure keeps the fault. Typing and "Try now" keep working.
- Settings > Voice, under Microphone: "Listening with … , speaking through … . Why this
  microphone: …" from the engine's own `audio_profile` event and the reason added in 06
  (default, picked, favourite, picked one not connected, favourite ambiguous, earbuds' call
  microphone avoided). Before, the list said "System default" whatever was really used.
- "Copy for Claude" on the fault card is "Copy diagnostics"; what gets copied was already
  shown under "What gets copied".

## Acceptance

| ID | Result |
|---|---|
| U01 idle, broken, stale idle, loading, healthy | ✔ one state at each step (1280×820 and 800×720) |
| U02 no input / denied / muted / no output / HFP | lost input ✔ (retry one click away, typing works); HFP ✔ as a persistent line; denied permission and no output have no state of their own yet |
| U03 rapid changes, preview, cancel, one restart on Apply | **not built**: settings still save themselves (preview no longer saves, from 04) |
| U04 cancel calibration, device replacement, mute | existing guards only (06) |
| U05 focus change while holding talk | not tested here |
| U06 neutral copy label with a preview | ✔; 150 % scaling and large text not checked |

## Not done

- The full shared audio view model (revision, generation, capture activity, follow-up time,
  output route, permission state, allowed controls) and its use in the compact window and
  the big screen. This slice fixes the contradiction and shows the real route; the states
  "No output", "Follow-up" with time remaining and "Recovering" as separate labels are not there.
- The settings page reorganised around "Can Jarvis hear me? / How will Jarvis answer? / When
  does Jarvis listen?", the quick "Test microphone", and one draft with Apply and Cancel.
- The talk log's own "Copy for Claude" button keeps its name (it copies turns for Claude).

## Tests

10 new tests in `tests/test_audio_state.py`. One existing expectation changed (found by the full
run afterwards): `tests/test_every_size.py::test_the_broken_page_comes_and_goes` sent `idle`
straight after `broken` and expected the fault to go; it now expects the fault to stay until
`loading` and then `idle`, which is what the engine sends for every restart.

## Roll back

Revert the `voiceBroken` lines in `ui/web/app.js`, `showAudioRoute` in `ui/web/settings.js`,
`#audio-route` and the button text in `ui/web/index.html`, the last rule in `ui/web/style.css`.
