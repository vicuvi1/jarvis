# Microphone 06 — the chosen microphone, and gain that doesn't flatten (2026-12-26)

Start: `dff7080`. Made-up device lists and made-up sound only. No real microphone, earbuds,
Bluetooth or Windows device list was involved: every device result is **pending on the PC**.

## Reproduced first

- **Identity.** `microphone_to_use(8, "Microphone (USB) #2", [7: "Microphone (USB)", 8: "Microphone (USB) #2"])`
  returned 7 (the first name that is a prefix), and the reversed list gave 8.
- **Gain.** The assignment's stress input (a loud first 0.1 s, then quiet): automatic gain is
  +30 dB and the plain clip flattened 1,468 samples of a voice-like tone (1,600 for the
  constant-value version in the assignment).

## Changed

- `voice/audio.py` `resolve_microphone` → (index, why). The favourite is the one device with
  exactly that name, else the one whose name agrees up to where the audio library cut it.
  Several that fit are never guessed between: the chosen index decides if it is one of them,
  else the favourite is not used (`favourite_ambiguous`). A chosen number that no longer exists
  is never used (`chosen_missing`). The engine keeps the reason and sends it with the
  `audio_profile` event (`reason`, also `avoided_handsfree`); nothing shows it yet (assignment 08).
- `apply_gain` has a gentle limiter: where the gain would pass −1 dBFS only that part is turned
  down, one 5 ms block early, easing back over 100 ms. Sound that fits is bit-for-bit what it
  was. One function serves the recording, `so_far`, `at_pause` and the name check, so they
  agree; the VAD's own guard (`_vad_audio`) is untouched. `GAIN_LIMITER = False` in
  `voice/audio.py` is the way back. Off and manual gain keep their meaning.
- `capture_report`: raw peak, speech level, quiet level, gain, output peak, samples the
  microphone already delivered at full scale and samples the gain pushed there. Numbers only.

## The two gain fixes on the same made-up sound

| Sound | newly clipped: before | peak cap | limiter | quiet part after: cap | limiter |
|---|---|---|---|---|---|
| loud start, quiet rest | 1,468 | 4 | 0 | −29 dBFS | −12 dBFS |
| key tap, then quiet speech | 40 | 0 | 0 | −29 dBFS | −8 dBFS |
| quiet start, loud end | 0 | 0 | 0 | −30 | −30 |
| late door slam | 0 | 0 | 0 | −38 | −38 |
| already at full scale (alternating ±) | 0 | 0 | 0 | — | — |
| silence | 0 | 0 | 0 | silent | silent |

The limiter was chosen: it clips nothing and keeps the quiet words' gain, where a cap on the
whole recording leaves them about 17–21 dB lower. Where the percentile already sees the loud
part (rows 3 and 4) the quiet part stays quiet with either fix: that is the level estimate,
not changed here. Whether real quiet endings are *recognised* better needs real speech (B07).

## Test sheet

| ID | Result |
|---|---|
| B01 reversed order, duplicate prefixes, identical names, reused index | ✔ exact one wins or `favourite_ambiguous`; never a silent substitute |
| B02 default, fixed, favourite | ✔ with the reason; "intentional headset" is the existing rule (a hands-free default is only replaced when nothing was chosen), unchanged |
| B03 loud start, quiet start, door slam, silence, key tap, alternating peaks | ✔ no new saturation; silence stays silent |
| B04 unplug mid-calibration, reconnect twice | existing guard only (a changed pair saves nothing, `tests/test_sound_profiles.py`); double reconnect not tested |
| B05 muted restart, missing output | not tested here |
| B06 repeat/cancel calibration, restore profile | existing tests only |
| B07 first and last words on 20 utterances | **pending**: needs recorded speech with consent |

## Not done

- A persistent Windows endpoint ID next to the name; one device snapshot shared by input and
  output; "Computer mic + stereo earbuds" / "Headset mic + call audio" as two named choices.
- One serialised recovery path for device change, resume and missing frames.
- The short input-only test and separate explanations (no frames, too quiet, already
  distorted, leakage, wrong device): the numbers exist (`capture_report`), the screen doesn't.
- Versioned profiles and last-known-good restore beyond the existing Reset.

## Tests

16 new tests in `tests/test_microphone_choice.py`. One existing expectation changed (found by the
full run afterwards): `tests/test_desktop_app.py::test_gain_clips_instead_of_wrapping` expected a
+12 dB gain on a sample of 30,000 to be cut flat at exactly full scale; with the limiter it ends
just under it, and with `GAIN_LIMITER = False` it is the old value. So a manual gain keeps its
dB for everything that fits, but its loudest peaks are now limited instead of clipped.

## Roll back

Gain: `GAIN_LIMITER = False`. Device choice: put the old loop back into `microphone_to_use`.
Each alone; saved settings are not touched by either.
