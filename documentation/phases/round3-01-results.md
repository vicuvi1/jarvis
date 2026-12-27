# Round 3 / 01 — A call owns its own sound

Base: main 7f1579a (desktop 0.9.9), branch `round-3`. The phone page in a real browser (Microsoft Edge
through Playwright on Windows 11) against the real companion server; the PC's answers, the live line and
the phone's parts are played by the test, so each can be held back. No real device, no paid service.

## The two ways a call goes, and its fallback

```
tap "Talk to Jarvis"
  └─ startCall ── new call.id, call.abort ── openMic
       └─ goLive (call.attempt) ───────────────► LIVE: WebRTC line (live.js; inside the Android app the
            │   fails                               app's own line, in-app.js). Words come as "heard" with a
            │                                       request id; the voice comes over the line itself.
            ├─ listening for the name ─► callBack (call.calling): tries again for ever, never takes turns
            └─ an ordinary call ───────► TAKING TURNS: records a sentence, then
                 ├─ socket open (call.socketTry, /api/call/ticket → /api/call/ws): the sentence goes up, then
                 │    transcript → asked(request id) → reply_text → sound → audio_end
                 └─ no socket: SENDING A VOICE MESSAGE: POST /api/voice → request id; the answer comes on
                      the event stream (app.js onEvent) and is read out with POST /api/speak
every answer also comes on the event stream: `shown` (request ids) makes each one appear once
```

## What was wrong

Reproduced as the brief describes: A takes turns and its ticket is slow; A ends; B is live; A's ticket
arrives and `openCallSocket` (which only asked `call.on` and `call.ws`) opened a socket inside B. The
same kind of hole existed in six more places:

| Late thing | Before | Now |
|---|---|---|
| A's ticket | opened a socket in B (1 stale) | 0: checked against `call.id` and `call.socketTry` |
| An older try for the socket in the same call | whichever answered last won | only the newest try |
| A live line that joins late | kept if the call id matched, also after the call took turns | closed unless it is the newest `call.attempt` |
| A's recorder stopping | its sentence was sent in B | dropped: the recorder knows its call |
| A's voice message upload | went on; its answer was read out in B | aborted with the call; an answer the PC already made is shown in the chat only |
| A's answer on the event stream | spoken in B (`callSpeak`) | shown, never spoken: `pending.call` is asked in `showReply` |
| The phone's own voice ending / a 300 ms timer | started a recording in B | `later()` runs only for the call that set it |
| A's screen lock | was given to B, or leaked | released when it comes after its call |
| The Android app's answer to A's "open" | taken for B's | each "open" has a number `n`; an answer with another number is dropped (an older app sends none and works as before) |

Ending a call now takes the id away first (`call.id = call.attempt = call.calling = null`), aborts what
is on its way (`call.abort`: ticket, upload, the live line's offer), then closes only what it owns. An
upload the PC may already have is never sent again and nothing is promised undone.

## What you see

Beside the call's state and on the bar above the chat: **Live**, **Reconnecting**, **Taking turns** or
**Sending a voice message**, as text (`#call-path`, `#bar-path`, `role="status"`, changed only when the
way changes). Nothing before it is connected. The explaining toast comes once per call. "Try live
again" is offered only between two sentences. End call is there while it connects.
Pictures: `round3-01/live.png`, `round3-01/taking-turns.png`.

## Tests (`tests/test_call_ownership.py`, 10, all red on 7f1579a, green now)

- `test_a_ticket_that_comes_after_its_call_opens_nothing` (B live, then B taking turns: 0 stray sockets)
- `test_of_two_tickets_for_one_call_only_the_newest_counts` (also a newest try that fails)
- `test_a_line_that_comes_after_its_try_is_closed`
- `test_a_sentence_recorded_in_one_call_is_never_sent_in_the_next`
- `test_an_upload_and_its_answer_stay_out_of_the_next_call` (one request id, one message)
- `test_a_voice_that_loads_or_plays_when_the_call_ends_is_never_heard_in_the_next`
- `test_a_screen_lock_that_comes_late_is_let_go`
- `test_fifty_calls_leave_nothing_behind` (ended while the phone asks for the microphone, while it
  connects, live, taking turns, with a sentence on its way: sockets, tracks, audio contexts, object
  URLs, locks, lines and `sending` are back at 0 after each of the 50)
- `test_a_refused_microphone_or_a_forgotten_phone_ends_the_call_and_sends_nothing`
- `test_the_apps_answer_to_an_earlier_call_is_not_taken_for_the_newest`

Stale effects counted by these tests: before, at least one in each case above (the first test fails
on the old page at the first late ticket); after, 0.

## Not shown

- A real phone, a real second device at the same time (the server's per-device tests are unchanged
  and pass), and iPhone's rules for sound after a tap.
- No data was seen to leak on a real device before this change either: these were holes, not a
  recorded incident.
