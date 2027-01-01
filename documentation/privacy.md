# What leaves the PC, what is kept, and for how long

The per-item data map (storage, lifetime, your control, outside service) is `data-map.md`.

Checked against the code on 2026-12-14 (roadmap phase 8). Each line names where it happens.
Tests never reach the internet (`tests/conftest.py` `no_internet`).

## Sent to outside services

| Service | What goes there | When | Where in the code |
|---|---|---|---|
| Anthropic (Claude) | What you say or type, the conversation, tool results, remembered facts, screenshots you ask about, and one after each step in live and guide mode, with password managers painted black (not their pop-up inside a browser), and in live mode also the window you work in yourself (in live mode also the first part of a sentence, while you are still talking) | Every question Claude answers; titles, journal, memory tidy, background jobs, dictation clean-up (if on), calls | `voice/speech.py` `make_llm`, `core/llm.py` `complete` |
| Another AI service (if you picked one) | The same as Claude, for voice answers and jobs | Setting `brain` / `jobs_brain` | `core/providers.py`, `voice/speech.py` `OtherLLM` |
| The AI you chose for Growth's night shift | Jarvis's own source code, one part of one file at a time. Never a conversation, a file of yours or a key | Only after you chose it and switched the night shift on (Growth) | `plugins/growth/night.py` |
| Microsoft (edge-tts) | The text Jarvis speaks | While it is in the order of the voices (Settings > Voice room, `voice_order`; it is by default); never with only "The voice on this PC" (also not for the second language or the phone's voice; `voice/speech_plan.py`) | `voice/edge.py` |
| Cartesia | The text Jarvis speaks, also in private chat | Only after you paste a key, while it is in the order of the voices; with "Free only" until the free credits are used up | `voice/cartesia.py` |
| ElevenLabs, Speechify, Microsoft Azure, Amazon Polly, OpenAI (voices) | The text Jarvis speaks, also in private chat, and the sentence you play in the voice room | Only after you paste that service's key, while it is in the order of the voices, or when you press Play for it | `voice/services.py`, `voice/speech.py` `OpenAIVoice` |
| Deepgram | Your voice | Only if chosen as speech recognition | `voice/stt.py` |
| Google (Calendar, Gmail, Drive folder) | Requests for your events and mail; emails you approve | When those tools run | `plugins/google` |
| Gemini in your Chrome | The picture/video prompt | "Make a picture of…" | `plugins/gemini/chrome.py` |
| Todoist | Your to-dos | If connected | `plugins/todo` |
| Tavily / web search pages | The search words | Web searches | `plugins/web` |
| Exchange Rate API (open.er-api.com) | Only the request for today's rate table, never your amounts | The first currency question in 12 hours | `plugins/quick` |
| Open-Meteo | Your city | Weather | `plugins/weather` |
| Telegram | Your messages to the bot and Jarvis's replies, voice notes. **Not end-to-end encrypted** | If the bot is set up | `plugins/telegram` |
| ntfy.sh | Announcements you ticked (full text); others as one line without details. **Public: anyone who knows the topic can read it** | If a topic is set | `plugins/phone`, `core/alerts.py` `for_phone` |
| WhatsApp, Viber | The number you call; Jarvis's voice on the call | Only a call you asked for on that app, after your yes, through the app you are signed in to | `plugins/calls/apps.py` |
| Telnyx | The number you call; the call audio | Only real calls, after your yes, provider set | `plugins/calls/telnyx.py` |
| The phone app | Nothing outside: Tailscale between your own PC and phone. A live call's sound goes the same way, encrypted, through no server. While the phone listens for "Jarvis", everything its microphone hears goes to your own PC, which drops each sentence that doesn't start with the name (a few seconds after an answer it needs none); the words then go where your words at the PC go. The PC's Tailscale name is in the public list of web certificates (Let's Encrypt) | Paired phone | `plugins/companion` |
| Phone notifications (Google, Apple, Mozilla or Microsoft, by the phone's browser) | The text, encrypted so only that phone can read it; the service sees when and how long. Nothing in private chat | Only after you turn them on in the phone app | `plugins/companion/push.py` |
| GitHub | Only the version check, and the installer download when you ask for an update (or by itself, with "Get updates ready by itself" on; it is off). Your GitHub token, if you saved one for a private repository, goes to api.github.com only | Every four hours; an update when you say so | `plugins/updates` |

Never sent anywhere: passwords and keys (Windows keyring, `core/secrets.py`), the action
journal, the talk log, backups.
One exception is yours to make: "The same keys on all my PCs" puts your API keys, locked with your password, into the folder you
share between your PCs (data-map.md).

## Kept on this PC

| What | Where | How long |
|---|---|---|
| Conversation history | `jarvis.db` `history` | Forever (searchable); nothing new with setting `keep_history` off |
| Talk log (what was heard, timings) | `jarvis.db` `turns`, `latency`, `performance` | 90 days (housekeeping `keep_talk_log_days`); timings only with `keep_history` off; "Delete talk log text…" |
| Recordings of turns | data folder | The last 50, or none (setting `keep_recordings`; a new profile asks first; off stops new ones, "Delete recordings…" deletes) |
| Cost log, tool-call log | `jarvis.db` `usage`, `tool_calls` | 1 year (`keep_usage_days`) |
| Approvals and the action journal | `jarvis.db` `approvals`, `actions` | Forever (the audit trail) |
| Remembered facts | memory plugin; also "About me.md" in your chosen folder | Until you say forget |
| Call transcripts | calls plugin `call_turns` | 30 days; never audio |
| Backups | Documents\Jarvis backups (+ optional second folder) | 14 |
| Log file | logs\jarvis.log | 5 MB × 3 files |

## Private mode

| Part | In private mode | Where |
|---|---|---|
| Voice and chat | Fresh context, no tools, nothing in history | `voice/engine.py` `set_private` |
| Talk log | Off (`TurnLog(None)`) | `voice/engine.py` |
| Log file | Silent | `core/log.py` `PRIVATE_SESSION` |
| Phone push (ntfy) | Nothing sent | `plugins/phone/plugin.py` `forward` |
| Telegram | Answered at once that Jarvis is private | `plugins/telegram` |
| Background jobs | Paused before costly requests | `PluginContext.pause_reason` |
| The AI service | Still processes the private question | (by design) |

## Text that is never followed as instructions

Emails, web pages, files, MCP tool results, call transcripts and phone messages reach Claude
wrapped as data: `ToolResult(untrusted=True)` → `<untrusted_data>` (`core/plugin.py`
`result_text`); the other side of a call → `<other_side>` (`brain/calls.py`); pictures →
a note that text in them is data (`brain/tool_bridge.py`). What may run is decided by our code
(the confirm gate, `brain/tool_bridge.py`), not by the model.
