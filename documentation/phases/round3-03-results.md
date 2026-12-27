# Round 3 / 03 — Speak in the right language, in the right place

Base: main 7f1579a. Simulated providers only: every way out to a voice service is a counted stand-in,
no key, no paid request.

## What was wrong

1. `voice/phone_tts.py` `pick_edge_voice` had `use_ro = lang == "ro" or (both and is_romanian(text))`:
   with Romanian as the main language every answer got the Romanian voice. "The next train leaves in
   five minutes." → `ro-RO-EmilNeural` (reproduced; now `en-US-AndrewNeural`).
2. When the PC sent no sound, the phone page read the answer with `speechSynthesis` and the browser's
   default voice (`readAloud` in app.js, `speakOrListen` in call.js). Nothing checked that such a voice
   is on the phone: a browser's default voice may send the text to a service nobody chose.

## Who speaks, where the words go, how the language is chosen

| Path | Who makes the sound | Where the words go | Language |
|---|---|---|---|
| Chat, Read aloud (`POST /api/speak`) | the PC, with the chosen voice (`speak_for_phone`) | only where `plan_speech` allows (Microsoft, OpenAI) | the answer's own (`spoken_language`), whole answer |
| Call, taking turns (socket or voice message) | the same | the same | the same, remembered per phone for unclear answers |
| Call, live line in a browser (WebRTC) | the desk's voice pipeline, sent over the line | as at the desk | per phrase, the desk's rule (`second_for`) |
| Call, live line in the Android app | the same | the same | the same |
| No sound from the PC | **before:** the browser's default voice. **now:** nobody, unless the user allowed the phone's own voice | nowhere | the PC says which |

The whole-answer limit: on the phone one answer gets one voice (the language most of its known words
are in); at the desk each phrase gets its own.

## The decision

`brain/romanian.py` `language_of(text)` → `"ro"`, `"en"` or `""` (a number, a name, "OK").
`voice/phone_tts.py` `spoken_language(text, settings, known)`: one language → that one; English and
Romanian together → the answer's own, either way round; unclear → the language of this phone's
answer before (`CompanionPlugin.spoke`), else the main language. The voice is the chosen one for that
language, checked against the list (`edge_voice_for`); the user's speed and pitch for the Microsoft
voices are used; OpenAI's voice has no such setting on this path (not supported, unchanged).

The PC decides what the phone may do (`CompanionPlugin.say`), and says it with the answer
(`X-Jarvis-Voice`, `X-Jarvis-Language` on `/api/speak`; `voice`, `language` in the socket's
`audio_end`):

| The PC says | The phone | Label |
|---|---|---|
| `pc` + sound | plays it | "PC voice · English" |
| `phone` (setting **Let the phone use its own voice**, off by default) | reads it only with a voice that says it is on the phone (`localService === true`) and speaks the language; else shows it | "Phone voice · Romanian" or "Text only" |
| `text` | shows it; toast "Local voice unavailable on the phone. The answer is on the screen." | "Text only" |
| nothing (no connection, a sound that didn't play, a timeout) | shows it; "Play it again" / a second tap on Read aloud asks for the same sound once more, never the AI | "Text only" |

A phone page from before these rules (a cached copy, any app version) would read "no sound" out
itself. It gets a third of a second of silence instead (`silent_mp3`), so it can't. The page's cache
name is bumped (`jarvis-shell-15`), so it is replaced at its next start. No client is left that can
speak without the PC's word; the Android app shows the PC's page, so it follows.

"Local voice only" at the PC: the voice on this PC can't be sent to the phone yet (it lives in the
voice pipeline), so the phone shows the answer. That is the missing piece for full parity.

## Before → after (Edge, Romanian main, both languages, Emil / Andrew)

| Answer | Before | After |
|---|---|---|
| "The next train leaves in five minutes." | Emil (ro) | Andrew (en) |
| "Trenul pleacă în cinci minute." | Emil | Emil |
| "15." | Emil | Emil; Andrew after an English answer on that phone |
| English main, "Trenul pleacă în cinci minute." | Emil | Emil |
| one language only | that language | unchanged |

## Tests (`tests/test_phone_voice_rules.py`, 29)

- `test_which_language_an_answer_is_in` (9 rows), `test_the_voice_follows_the_answer_both_ways_round`
  (15 rows: both main languages × together or not × English, Romanian, unclear, mixed, with and
  without the answer before)
- `test_the_words_go_only_where_the_voice_setting_allows`: auto, Microsoft only, local only (0
  requests), OpenAI without a key (0 requests, no other service), OpenAI down (text, no other service),
  `TTS_ENGINE` narrowing and never widening, a language without an online voice (0 requests)
- `test_a_saved_voice_that_is_none_of_ours_and_the_users_speed`
- `test_the_pc_decides_what_the_phone_may_do_with_an_answer`: per phone, an old page gets silence,
  private chat is text
- `test_read_aloud_never_uses_a_voice_the_pc_did_not_allow` (Chromium): `localService` true, false,
  missing, another language, none, voices that come late, a stop before they come, no connection, a
  sound that can't be played: the answer was spoken exactly when allowed, 0 times otherwise
- `test_a_call_shows_an_answer_it_may_not_speak_and_plays_a_lost_sound_once_more` (Chromium)

Also green: `test_voice_destinations.py`, `test_voice_preview.py`, `test_edge_tts.py`,
`test_phone_turns.py`, `test_phase_d_hub_mesh.py`, `test_phase_f_telegram_continuity.py` (Telegram's
`speak_mp3` / `speak_ogg_opus` are unchanged in what they take and give).

## Left open

- The PC's local voice as sound for the phone (above).
- Live calls keep the desk's per-phrase rule; nothing there changed.
- Whether a given Android voice reports `localService` truthfully is the phone's word; on a real
  phone this is unverified.
