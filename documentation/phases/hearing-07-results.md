# Hearing 07 — why a turn ended, and replayable turn sequences (2026-12-26)

Start: `a186db6`. Stand-in VAD, turn model and recogniser; no microphone, no real speech, no
model loaded. **No threshold, pause length or recogniser was changed**: without recordings of
the owner's own speech there is nothing that shows which stage fails first.

## What was traced (as it is)

- **Brief key press.** The key needs 0.3 s of sound after its 0.2 s lead; a shorter press is
  no turn. Stop does not depend on it: the Stop/Mute key (Ctrl+4, `set_stop_hotkey`) and the
  window's Stop button act without any speech.
- **The name.** Checked 0.8 s and 1.8 s into speech or at an earlier pause, on the last
  4 seconds kept in memory (`check_name`).
- **The end of a hands-free turn** (`turn_finished`): a 0.2 s pause asks the turn model; if it
  says "complete" the turn ends at once. Only the fallback after long silence asks whether the
  last words trailed off ("hmm", "let me think") and then waits 1.5 s once. So a complete
  command never pays for the hesitation check (pinned by a test), and an early cut after a
  *short* pause can only come from the turn model's verdict.
- **Recognisers.** The name check uses Parakeet (English) when the sentence recogniser is
  Parakeet and not the multilingual one; with both languages on, the sentence recogniser is
  multilingual Parakeet whatever is selected, except Deepgram, which has its own branch
  (`voice/stt.py` `make_stt`). Unchanged.

## Changed

- Every turn now says how it ended: `gate.ended_by` is `key`, `smart_turn`, `silence`,
  `hesitation_wait`, `no_speech`, `limit`, `not_my_voice` or `cancelled`.
- The engine keeps the last 50 turns' notes in memory (`engine.captures`, `_note_capture`):
  how the turn opened (key, voice, dictation), how it ended, whether sound was sent on, the
  quiet tail in ms and whether the hesitation check ran. Never words, sound, names or a voice
  print; nothing in private chat; nothing on disk.
- Settings > Speed shows the counts: "Turns ended: 12 by letting the key go, 5 after a short
  pause, 1 after waiting for a hesitation…".

## Replayed sequences (`tests/test_turn_endings.py`)

| Sequence | Outcome today |
|---|---|
| name, sentence, short pause, model says done | one turn, ended `smart_turn` |
| name, unfinished sentence, pause, model says not done | goes on; the long silence ends it (`silence`) |
| long silence after "…hmm" | waits once more, then ends (`hesitation_wait`) |
| complete command after a short pause | no recognition run for the hesitation check |
| name, then nothing | no turn (`no_speech`) |
| the key pressed during a turn opened by voice | same sound, once; the key ends it (`key`), one recording sent |
| key released / Mute | `key` / `cancelled` |

## Evidence worksheet

| ID | State |
|---|---|
| C01 wake with and without a pause | sequences replayed with stand-ins; 10+10 real trials **pending** |
| C02 pauses of 250/500/900 ms | reasons recorded; counts and end-wait p50/p90 **pending** (the Speed view now collects them on the PC) |
| C03 fifteen/fifty, "Don't send it", Romanian | not tested here; existing confirm rules unchanged |
| C04 false openings per hour | **pending** |
| C05 Stop, cough, agreement, new question | existing tests (`test_stop_reliability.py`), unchanged and passing |
| C06 late result after mute/restart/takeover | mute: `tests/test_mute_cancels.py` (02); takeover: here; restart: not tested |
| C07 only-my-voice | unchanged; `not_my_voice` is now recorded |

## Not done

- No second endpoint preset: the only candidate (asking the recogniser at every short pause)
  would delay complete commands, which the assignment rules out, and there is no data yet to
  justify it.
- No recogniser comparison (needs consented phrases), no leakage measurement, no override for
  speaker/headset detection.

## Tests

8 new tests; no existing expectation changed.

## Roll back

Revert `ended_by`/`ends` in `voice/wake_word.py` and `voice/push_to_talk.py`, `_note_capture`
in `voice/engine.py`, and the "Turns ended" line in `ui/web/settings.js` / `ui/app.py`.
Nothing is saved, so there is nothing to migrate.
