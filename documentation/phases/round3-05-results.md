# Round 3 / 05 — keep the right microphone and hear the whole sentence (2026-12-27)

Start: `7f1579a` (0.9.9). Made-up devices and made-up sound only. No real microphone, USB
device, Bluetooth headset or Windows device list was involved: every hardware line below is
**unverified on the PC**.

## A. "Check my microphone"

Settings > Voice, under the microphone list (`1-checking.png`, `2-result.png` in
`documentation/phases/round3-05/`):

- **Preferred** (favourite, else the one picked, else Windows' default) and **Using now** (the
  engine's own `audio_profile` event) are two lines, so a favourite that is unplugged shows.
- **Check** runs only after the tap: two quiet seconds, five of speech. A level bar with a word
  beside it ("almost silent", "quiet", "good", "very loud"), **Cancel**, afterwards **Try again**
  and **Pick another microphone** (goes to the list above).
- `voice/profiles.py` `check_microphone`: the command gate is closed for the seven seconds and the
  gate hands its sound to the check (`WakeWordGate.tap`). Nothing is played, transcribed, sent,
  written to a file or saved; no setting changes; Mute, Cancel, a new engine or an answer stop it.
- `voice/audio.py` `judge_microphone` gives one result and one next step from the numbers
  `capture_report` already made, plus the room level (median of the quiet part) and the voice
  level (only the 10 ms pieces of the second part that stand 10 dB over the room):

| Result | When | Says |
|---|---|---|
| `no_signal` | under 0.5 s of sound arrived | plug in / pick another input |
| `silent` | everything under −80 dBFS | mute switch, Windows' microphone privacy setting |
| `overloaded` | ≥ 20 samples at full scale from the microphone itself | lower the input level, move back |
| `too_little_speech` | under 1 s of speech, quiet room | repeat and keep talking |
| `noisy` | under 1 s of speech in a loud room, or voice under 12 dB over the room | move closer / less noise |
| `too_quiet` | the level is past what +30 dB can lift | move closer / raise the input level |
| `clipping` | the microphone was fine, the gain pushed samples to full scale | gain to Automatic or lower |
| `ok` | none of the above | "The level is good. This checks loudness, not whether words are understood." |

A fan alone ends as `noisy`, never `ok`. The thresholds are constants at the top of the check in
`voice/audio.py` and are validated against made-up sound only.

In speaker mode the gate's sound has passed the echo canceller, so "overloaded at the
microphone" is what Jarvis receives, not the raw driver samples. With headphones it is raw.

## B. Remembering the device

- `microphone_by_endpoint(id, endpoints, devices)` maps a Windows endpoint id (from
  `voice/profiles.py` `microphone_endpoints`, pycaw) to the audio library's device **by the one
  name both sides have**. Two endpoints or two devices of that name → `endpoint_ambiguous`, never
  a guess; unplugged → `endpoint_missing`, and the saved value is left alone.
- It is **off** (`ENDPOINT_IDENTITY = False`). The audio library opens streams through MME, which
  gives no endpoint id for the stream it opened, so "this id is the open stream" can only be
  inferred from the name. That is not proven on the PC, and nothing writes `favourite_mic_id`.
  Off, `resolve_microphone` (exact name, never between twins, `favourite_ambiguous` asks) decides
  exactly as before.
- Not changed: the setting `input_device` is still the audio library's number. It is never used
  when that number is gone (`chosen_missing`), and the favourite's name is what survives a
  re-plug. Replacing the number needs the endpoint path proven first.
- Ids are never logged and are in no event; the support report was not touched.

## C. One recovery

`voice/audio.py` `MicRecovery` decides, `VoiceEngine._recover(why)` is the only caller that opens
the microphone again by itself (`_watch_mic` calls it for a changed device and for a silent one).

```
device changed / silent
        │
   _recover ──► stopped │ muted │ private switching │ phone on the line │ busy   → wait, no try used
        │
        ├─► within 3 s of the last try                                       → dropped (debounced)
        ├─► 4th try within 60 s → event mic_recovery "gave_up" (once)        → only the user, or a
        │                                                                      device that came or
        │                                                                      went, starts again
        └─► go → changed: _restart(recovery=True)   silent: _heal() (3 s, slows down as before)
```

- Stop first: `_restart(..., recovery=True)` does nothing when Jarvis was stopped while it waited
  for the restart lock (before, such a restart could bring the engine back after Stop).
- Mute: nothing is reopened while muted; the watcher tries again within 4 s of unmuting.
- A phone on the live line (`live_calls`): the desktop waits, so the phone's answer is not cut
  and no second capture opens.
- Busy = a sound check, the microphone check, or an answer being worked on or spoken. A silent
  microphone during "listening" is still recovered (a turn opened by the name would never end).
- Restarts stay serialised by the existing `restart_lock`; `_stop` closes the old pipeline and
  `_close_audio` ends PortAudio before the next one starts (unchanged).
- Manual way back: "Start voice again" / saving settings (`VoiceEngine.start` resets the tries),
  and the settings line says "The audio devices kept changing…".
- Bluetooth: the "Using now" line adds "The headset is in call mode (hands-free), as far as its
  name tells" when the name says so. It is inferred from the name, nothing is switched, and the
  existing "leave the call microphone alone" rule and echo protection are untouched.

## D. Where a sentence would be cut (stand-in VAD and turn model, 80 ms frames)

"Set a timer for … fifteen minutes" and "Pune un temporizator de … cincisprezece minute" behave
the same: the stand-ins don't know words.

| Opened by | Pause | Turn model at the pause | Ending cut | Ended by | After the last word |
|---|---|---|---|---|---|
| name | 250 ms | not asked (shorter than the VAD's 0.2 s + a frame) | no | smart_turn | 320 ms |
| name | 500 ms | "unfinished" | no | smart_turn | 320 ms |
| name | 900 ms | "unfinished" | no | smart_turn | 320 ms |
| name | 250 ms | would say "finished" | no (never asked) | smart_turn | 320 ms |
| name | 500 ms | **"finished" (wrong)** | **yes** | smart_turn | — |
| name | 900 ms | **"finished" (wrong)** | **yes** | smart_turn | — |
| name | soft last word the VAD misses | "unfinished" | no (its sound is in the turn) | silence | 1.5 s after the last loud word |
| key | 250 / 500 / 900 ms | — | no | key | at release |
| fan, cough, "the fan is loud" | — | — | no turn, no action | — | — |

So with the rules as they are, a pause up to 0.9 s loses words only when the turn model calls
the first half finished. Whether Smart Turn v3 does that on the user's own voice needs recorded
speech (with consent); nothing was tuned, and no silence was shortened. Missed onset and false
wake on real quiet/loud/clipped speech are not measurable with stand-ins: **unverified**.

## Matched 04 timing

Nothing in this change touches the turn's timing: no VAD, pause or turn-model constant changed,
and the check and the recovery run outside turns. Endpoint delay per ending, from the table:
smart_turn 320 ms (0.24 s VAD lag + one frame in the stand-in; `SHORT_PAUSE_SECS` 0.2 s on the
PC), silence 1.5 s, key 0. Real `endpoint_ms` per reason comes from brief 04's benchmark.

## Tests

- New: `tests/test_round3_microphone.py` (55). Changed: `tests/test_sound_profiles.py` (the watcher
  test now also shows that a repeated notification is not a second restart),
  `tests/test_audio_state.py` (+1: the settings page).
- 20 fake reconnects (`test_twenty_reconnects_leave_one_capture_one_answer_and_none_after_stop`,
  the whole engine with stand-in devices, two notifications racing each time): 20 pipelines
  opened, **at most 1 open at any moment**, one command → **1 answer, 0 duplicates**, then 40
  recovery calls and one restart that was already queued after Stop → **0 restarts**.
- 20 notifications in one second → 1 try. Stop / Mute / Private / phone line / busy: 0 opened.

## Unverified on real hardware

Cold start, sleep/wake, USB re-order, two real microphones of one name, Bluetooth A2DP ↔
hands-free switching, the Windows privacy switch producing silence (assumed for `silent`), the
check's thresholds on a real voice, and the endpoint id path (off).

## Roll back

- Check: remove the "Check my microphone" row (`index.html`, `settings.js`, two lines in
  `app.js`), `Api.microphone_check`, `check_microphone`, `judge_microphone`, `WakeWordGate.tap`.
- Recovery: in `_watch_mic` call `_restart` / `_heal` directly again. Nothing is saved by either,
  so no setting or profile is lost.
- Endpoint id: already off.
