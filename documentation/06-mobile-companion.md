# Roadmap phase 6 — Mobile companion and remote continuity

> Read `documentation/00-overview.md` and `CLAUDE.md` first. Needs phase 1 (request ids and
> channels — overview 4.5 —, approval inbox, job statuses). Fix section 4.1 (privacy leaks)
> **first**, even before the rest of the phase: they are live problems today.

## 0. Questions for the user (ask before slice 2)

1. **Approvals from the phone.** CLAUDE.md rule today: *a "yes" is never taken from the
   phone* (Telegram and remote). The review wants phone approvals. This is the user's call.
   Proposal: allowed **only** in the paired companion app (not Telegram, not ntfy), only for
   approvals with `source` job/protocol/schedule, each needs a fresh tap + device PIN, and
   never for: payments, deleting files, calls (phase 7) unless the user adds them to an
   allow list. Default if the user says "you choose": phone can approve sends of drafts the
   user already saw on the PC; everything else waits for the PC.
2. **How the phone reaches the PC.** Options:
   a. **Tailscale** (free, private network, works from anywhere, HTTPS certificates via
      `tailscale cert`) — recommended.
   b. Same Wi-Fi only (what `plugins/remote` does now, plain HTTP).
   c. A cloud relay (needs a server and an account; not recommended).
3. Keep Telegram as the chat channel? (Default yes, for chat and notifications; companion
   for tasks, approvals, documents.)
4. ntfy: keep (with redaction) or replace by companion/Telegram notifications? (Default:
   keep but only categories the user picks, redacted.)

## 1. Goal

From the phone, the user can talk or type to Jarvis, see running and finished tasks, read
documents Jarvis made, get only the notifications they want, approve allowed actions, and
continue the same conversation on the PC — with nothing leaking between desktop and phone.

## 2. Current state (verified)

Three separate features; no authenticated companion.

- **`plugins/phone`** (ntfy.sh, `SERVER="https://ntfy.sh"`): subscribes to **every**
  `"announce"` (`plugin.py:21`, `forward` :36-43). It does nothing until the user sets a
  topic. There is a coarse filter: `core/alerts.py` `allowed(settings, "alerts_phone",
  text)` with modes `all | timers | off` (default **`all`**, `core/settings.py:39`; `timers`
  passes only `TimerAlert` strings) and an `only_when_away` option. The setting title
  `push_announcements` says "Send timers, reminders and alarms" (`plugin.json:16-19`), but
  with the default `all` it forwards email senders/subjects and calendar titles
  (`watchers/plugin.py:292`), full second-opinion answers (`second_opinion/plugin.py:151`),
  coding output (`coding:225`), report cards (`tasks:322`), task errors — in plain text to a
  public server where anyone who knows the topic can read **and post** (fake "Jarvis"
  notifications; untrusted email subjects forwarded as-is). `raise_for_status()` (:61) puts
  the topic (the only secret) into `jarvis.log` (`core/bus.py:29`) and Claude's context
  (`plugin_manager.py:205, 282`). Private mode does not stop it. Tests only
  `test_first_plugins.py:364-389`.
- **`plugins/telegram`**: one shared waiting future (:116, 284-300); `"reply"` is published
  for every answer with **no request id** (`voice/engine.py:867-875`). Consequences: a desktop
  question during a phone wait interrupts the phone turn (`engine.py:550-564`) and the desktop
  answer goes to the phone chat; a reply arriving after the 120 s timeout answers the next
  phone question; in private mode the phone waits 120 s for "didn't answer"; any Gemini
  picture/video made within 30 min of any phone message is uploaded to Telegram (:308-315);
  same text twice = dropped as double click (`engine.py:546-549`); one message at a time
  (:268-269); voice notes ignored (only `message.text`, :241); bad token → retry every 15 s
  forever (:264-267); phone questions are spoken aloud at the PC and always use the fast
  model (`pipeline.py:202`). Good: owner chat id check; token stripped from errors
  (:165-184); non-yes message cancels a pending action. None of the bad cases is tested.
- **`plugins/remote`**: off by default, binds to the private LAN IP only (`lan_address`
  :64-73; fails on Tailscale/CGNAT addresses), plain HTTP, permanent 32-byte token in the
  URL path (hmac compare), 20 req/min per IP, no Host check, no expiry, no per-device
  revoke, token shown once in a message box, a POST becomes a full `"ask"` (every safe
  tool), nothing comes back to the phone. "yes" blocked twice (`remote:211`,
  `pipeline.py:177`); the plugin checks miss "yes, send it" (only the router rule catches it).
- **Bus:** handlers run one after another (`core/bus.py:24-29`); ntfy (up to 10 s) and a
  Telegram upload (up to 180 s) block whoever published.
- Topics: `ask`, `reply`, `announce`, `phone`, `phone_reply`, `show_media` (table in
  overview's source audit).
- Installed: `aiohttp` (used by remote), `uvicorn` 0.56, `websockets` 17.4; **no** `fastapi`.

## 3. Scope

In: privacy fixes for ntfy/Telegram/remote; request-id routing of replies and media; a
"phone session" that doesn't hijack the desktop; notification categories with redaction;
the companion web app (PWA) served by the PC (tasks, approvals, documents, chat, voice
notes); pairing and device management; Telegram voice notes; continuity (one conversation
across devices).

Out: native iOS/Android apps; calls (phase 7); a cloud relay.

## 4. Design

### 4.1 Fix the leaks (slice 1 — do first)
- **Bus:** `publish` runs each handler as its own task (`spawn` from phase 1's
  `core/loops.py`) so slow network handlers never block. Keep order only where a test needs
  it (document which).
- **Notification categories:** extend the existing `core/alerts.py` (don't build a second
  mechanism). Today it marks timer texts with the `TimerAlert` str subclass; add one subclass
  per category the same way — `Alert(text, category)` with categories
  `"timer"|"reminder"|"alarm"|"job_done"|"approval"|"email"|"calendar"|"error"|"other"`;
  plain strings count as `other`. Channel settings become a set of categories instead of
  `all | timers | off`, and the `alerts_phone` default becomes timer+reminder+alarm, matching
  what the setting's title promises. Phone (ntfy) forwards
  only the categories ticked in its settings (default: timer, reminder, alarm, job_done,
  approval) and sends a **redacted** text for anything else ("Jarvis: a new email arrived")
  unless `full_text` is ticked per category. Private mode stops all forwarding.
- **ntfy topic secrecy:** catch the HTTP error and log `ntfy failed (status N)` without the
  URL; never return the URL to Claude. Text from emails is never forwarded raw (strip
  instructions-looking text? no — just redact by default).
- **Telegram routing:** every phone message gets a `request_id`, `channel="telegram"`; the
  `"reply"` event carries `request_id`; Telegram sends **only** replies whose `request_id`
  it created. Late replies (after timeout) are sent with "(late answer to: <first words>)".
  Media goes to the phone only if its `request_id` came from the phone. Private mode answers
  "Jarvis is in private mode on the PC" at once.
- **Phone turns don't hijack the desktop:** a phone turn runs as a text turn but **not
  spoken aloud** unless the setting `speak_phone_questions` is on, and a desktop question
  during a phone turn doesn't cancel it: queue the phone turn after the current desktop
  reply (a small `asyncio.Queue` in the engine for remote channels). Tests for every bad
  case listed in section 2.
- **Remote:** require HTTPS (see 4.3) before re-enabling; meanwhile add Host check and token
  rotation.

### 4.2 Request continuity
- A conversation (`core/conversations.py`) can be continued from any channel: phone turns
  join the current conversation if it is < 10 min old; the PC shows them with a phone icon.
- "Continue on the phone" / "send this to my phone": sends the last answer + any file to
  the companion (or Telegram).

### 4.3 Companion app — `plugins/companion` (replaces `plugins/remote`)
- **Server:** `aiohttp.web` (already a dependency; no FastAPI) in the plugin, bound to the
  Tailscale IP (100.64.0.0/10) or LAN IP per setting. HTTPS using the cert from
  `tailscale cert <machine>.ts.net` (files paths in settings; key file read from disk, not
  stored in SQLite). Refuse to start on 0.0.0.0 or a public IP.
- **Pairing:** "Pair my phone" on the PC shows a QR code (one-time code valid 5 min). The
  phone opens the URL, enters the code + chooses a 4–6 digit PIN; the server issues a
  device token (random 32 bytes, stored **hashed** in table `devices(id, name, token_hash,
  created, last_seen, can_approve, revoked)`); the phone keeps it in `localStorage`
  (acceptable inside the Tailscale network; document the trade-off). Settings page lists
  devices with Revoke.
- **API (JSON, all need `Authorization: Bearer <device token>`):**
  `GET /api/state` (approvals, jobs, recent conversation, today's deliverables),
  `POST /api/ask {text}` → `{request_id}`, `GET /api/events` (Server-Sent Events: replies
  for this device's request ids, job/approval changes), `POST /api/voice` (webm/ogg audio →
  transcribed on the PC with the current STT → ask), `GET /api/files/<deliverable id>`
  (only files that are receipts of jobs, never arbitrary paths), `POST
  /api/approvals/<id> {yes, pin}` (only if the device `can_approve` and the user's rules
  from question 1 allow it; PIN checked; logged with `answered_via="phone"`),
  `POST /api/jobs/<id>/cancel`.
- Rate limits per device; all inputs are untrusted text; same router and confirm rules as
  typed text (`channel="phone"`).
- **Page:** `plugins/companion/web/` — one HTML file, one CSS, one JS (no build step, no
  framework): tabs Chat · Tasks · Needs you · Files. Add to home screen (manifest +
  service worker for the shell only; no offline data). Uses the same Markdown renderer
  rules as `ui/web/answer.js` (copy the pure function or serve the same file).
- **Notifications:** Web Push needs VAPID keys and a push service; simpler: keep ntfy /
  Telegram as the push channel with a deep link into the companion. Decide with the user.

### 4.4 Telegram improvements
- Voice notes: download the OGG/Opus file, decode with `av` or `soundfile` (check what is
  installed; Pipecat uses `av`), run the current STT, treat as text. Reply text (and
  optionally a TTS voice note).
- Bad token: stop after 3 failures and show it in selfcheck.
- `/tasks`, `/waiting` commands list jobs and approvals (read-only; approvals only via the
  companion per question 1).

## 5. Slices

1. Leak fixes (4.1) + tests for each bad case. Ship immediately.
2. Continuity (4.2).
3. Companion server + pairing + devices + state/ask/events API (no approvals yet).
4. Companion page (chat, tasks, files) + voice upload.
5. Phone approvals per the user's answer (or skip).
6. Telegram voice notes + commands + token handling.
7. Remove `plugins/remote` (migration note), update CLAUDE.md and README.

## 6. Acceptance

- Tests: desktop question during phone wait → phone gets only its own answer; late reply
  labelled; Gemini picture made at the PC never goes to Telegram; private mode → immediate
  phone answer, no ntfy; ntfy HTTP error → topic not in log or tool result; `announce` with
  category `email` → redacted on ntfy.
- Companion: unpaired request → 401; revoked device → 401; path traversal on
  `/api/files/../` → 404; approval from a device without `can_approve` → 403; approval with
  wrong PIN → 403, counted, 5 wrong → device locked.
- Manual (write in PLAN.md): start a background job on the PC, watch it on the phone via
  Tailscale, open the PDF on the phone, ask a follow-up from the phone, continue on the PC
  — same conversation.

## 7. Risks

- Exposing a server: bind only to Tailscale/LAN, HTTPS, hashed tokens, rate limits, no
  arbitrary file access. Write a short threat note in README.
- Telegram is not end-to-end encrypted: say so in settings text.
- Keep the companion page tiny; it is not the desktop UI.
