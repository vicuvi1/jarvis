# Natural voice 04 — the preview is the voice you get (2026-12-26)

Start: `95abb3e`. Linux, stand-in voices, no connection, no paid call. Nobody listened to
anything: the blind listening test (P1–P5) and every "sounds better" claim are **pending on
the owner's PC**.

## Confirmed before fixing

- Preview built `make_tts(language, mode, voice)` without the online voice: with Andrew (or
  any online voice) chosen, Preview played the local Kokoro/Piper voice.
- Preview saved the settings first (and so could restart the voice).
- The settings called first-clause speech "Test" and whole-reply "the tested default", while
  first clause has been the default since 0.8.3.
- `scripts/speech_bench.py --real edge` spoke with Ryan at +6 %; the app's default is Andrew at +0 %.

## Changed

- `voice/profiles.py` `preview_voice` / `preview`: the draft settings go through the same
  plan (`plan_speech`) and the same factory (`make_tts` with the online voice, mode and phrase
  setting) as a reply. The message says who really spoke, also after a fallback ("The online
  voice didn't speak (no audio in time), so you heard the voice on this PC.").
- Two buttons: "Preview selected voice" and "Preview backup voice" (the voice on this PC).
  A preview saves nothing; it speaks with what the fields show (`voice_draft` lets only values
  the page offers through). Calibration still saves first and uses the local voice only.
- The user's pronunciation names are only added when the voice on this PC speaks; an online
  preview gets the one made-up sentence.
- OpenAI/Cartesia are not previewed: Jarvis has no price for them, so a paid test is blocked
  with a sentence that says so. The Deepgram comparison is unchanged (its own button and
  confirmation).
- Mute during a preview ends it (as Stop, a restart and closing Settings already did).
- Labels: "First clause at once, then longer phrases (default)" / "Whole reply…". The
  benchmark's real online voice is the default voice, rate and pitch.

## Checked, not changed

- Phrasing: the listening-test sentences are spoken whole or cut at a sentence end; a time
  ("10:05,"), a link with commas, "1,500 ms", "$3.50" and "e.g." are never cut inside
  (pinned in `tests/test_voice_preview.py`).
- Clip identity: for a common reply, changing the local voice, language, engine or speed, or the
  online voice, its rate or pitch, each makes a new clip and never plays another's (7 cases).
- Streaming (first audio 2.5 s, stall 3 s, no repeat after audio, Stop) is covered by the
  existing `tests/test_speech_recovery.py` and `tests/test_edge_tts.py`, unchanged and passing.
- One-run simulator (30 made-up prompts, a model, not this PC): conversational median 1,763 ms
  whole reply vs 1,646 ms first clause; simple 807 ms both.

## Not done

- No voice was changed and no new voice was added. A style/detail level setting, underrun
  logging and an audible-sound (loopback) measurement were not built.
- Real evidence pending: preview and reply compared by ear on Windows, real edge-tts timing.

## Tests

20 new tests in `tests/test_voice_preview.py`; no existing expectation changed.

## Roll back

Revert `voice/profiles.py`, `voice_draft` and `sound_check` in `ui/app.py`, the preview lines in
`ui/web/settings.js`, `app.js`, `index.html`. The labels and the benchmark line revert alone.
