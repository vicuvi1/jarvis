# Voice settings 02 — what the voice settings say is what happens (2026-12-26)

Start: `eafdc91` (speed 01 on top of v0.9.8 `a50f7c9`). Linux, stand-ins for the microphone,
speakers and speech models, no connection allowed, no paid call. Nothing here was heard on
the owner's PC or sent to a real service.

## Findings, checked before fixing

| # | Finding | Checked how | Result |
|---|---|---|---|
| 1 | "Local voice only" with English and Romanian together still builds an online voice for the other language | the real engine start with a ledger of online voices (`tests/test_voice_destinations.py`) | confirmed: `ro-RO-EmilNeural` built, probed and prepared (and the English one when Romanian is first) |
| 1b | not in the assignment: a phone or Telegram voice answer went to edge-tts whatever the setting, and OpenAI's failure fell back to it | `voice/phone_tts.py` with stand-ins | confirmed |
| 2 | OpenAI/Cartesia without a key became "auto" (Microsoft's voices); `TTS_ENGINE` overrode any saved choice | `plan_speech` tests | confirmed |
| 3 | the update changed a saved `push_to_talk` to `wake_word` and `current` to `first_clause` | temporary profile | confirmed |
| 4 | Mute while a turn is open sent the recording on | the real pipeline (`tests/test_mute_cancels.py`) | confirmed: the command ran in 4 of 5 cases |

## What changed

- **One plan** (`voice/speech_plan.py`, `plan_speech`): the engine that speaks, the online
  voices for both languages, the places the words may go and what differs from the setting.
  The engine, the phone's voice and the settings page all ask it.
  - Local voice only: no online voice is built, probed or prepared, for either language.
  - A service without its key: the voice on this PC speaks; no other company's voice.
  - `TTS_ENGINE` may only narrow: "kokoro" always, another engine only when it sends the words
    nowhere the setting doesn't allow. Otherwise it is ignored, and the page says so.
  - Phone and Telegram voice answers follow the same plan: with nothing online allowed the
    phone's browser speaks and Telegram gets text.
- **Settings page**: under "Which voice speaks" a line says where the words go and why it
  differs from the choice; the note says the setting is only about the voice.
- **Updates keep saved choices**: a saved `listen_mode` and `speech_chunking` are never changed
  again. `listen_choice` records the way of listening the user picked. A new profile holds the
  key until the guide's new step "How do you want to talk?"; a profile that listens for the name
  without ever having picked it is asked once ("How Jarvis listens", Keep it = stays as it is).
  Mute is never touched by any of this.
- **Mute is not Send**: `cancel()` on the gates throws away an open turn (key, name, follow-up,
  dictation), the sound kept from before it and the time for a follow-up. Dictation whose
  words come back after Mute is not typed. A question whose key was already released goes on
  and is answered once; Stop is still what ends an answer.

## Acceptance

| ID | Before | After |
|---|---|---|
| A01 local only, both languages, network reachable | online voice built, probed, prepared for the second language | none, English-first and Romanian-first; two phrases and a repeated one stay local |
| A02 missing key, forced `TTS_ENGINE` | another company's voice | never; the page explains the effective choice (7 combinations) |
| A03 saved push-to-talk and whole reply, two updates | both changed | both kept, no question asked |
| A04 Mute during held key, name, follow-up, dictation | command ran / words typed | nothing runs, unmuting starts empty |
| A05 Mute after the key was released | — | that question is answered once, nothing new is heard |
| A06 Mute during calibration, engine restart, late cloud answer | — | **partly**: dictation words that come back late are dropped; calibration and restart share the same `cancel` path but have no test of their own |
| A07 both voices unavailable | — | **not newly tested**: the written answer and the "Say it again" path are as before |

## Tests

Fast suite on Linux: 3,555 passed, 40 skipped (Windows-only), 3 deselected. 27 tests are new.
Changed expectations, each with its reason in the test:
`tests/test_bluetooth_wake_voice.py` (saved push-to-talk stays), `tests/test_voice_latency_fixes.py`
(saved whole-reply stays), `tests/test_edge_tts.py` (no key → this PC, not "auto";
`engine_choice` returns the engine and a sentence), `tests/test_settings_page.py` (the guide has
one more step). `tests/test_phone_listens.py` still hangs now and then, as before.

## Not done, and pending

- A local voice for the *other* language: with local only, Romanian sentences are spoken by the
  English voice (and the other way round); the page says so. Nothing is exported.
- Speech models that are missing are still downloaded at first use (Kokoro, Piper, Parakeet).
  "Local voice only" is about where the spoken words go, not about every download.
- The sound check and voice preview (assignment 04) were not touched.
- Deepgram recognition, dictation clean-up and the AI are separate settings, unchanged.
- Real evidence pending: Windows, a real microphone, real edge-tts/OpenAI, a real phone.

## Roll back (each on its own)

- Page lines and the listening question: revert `ui/web/prefs.js`, `ui/web/settings.js`, the two
  lines in `ui/web/index.html`.
- Update policy: put `listen_mode` back into `VOICE_UPGRADES` and the speed block into
  `update_old_defaults` (`core/settings.py`).
- Mute: revert `_apply_mute`/`_cancel_turn` in `voice/engine.py` and `cancel` in the gates.
- Keep `voice/speech_plan.py` and its use in the engine and `voice/phone_tts.py` in any case:
  that is the local-only guard.
