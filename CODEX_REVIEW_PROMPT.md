# Review Jarvis and tell me what to improve

You are reviewing **Jarvis**, my personal voice assistant for my Windows PC. I want your honest,
independent opinion: what is weak, what is missing, and what would make it clearly better.
**This is a review only: do not change, create, delete or commit any file, and do not push.**
You may read everything and run the tests.

## Where things are

- Repository: this folder (`C:\Users\victo\Projects\jarvis`), branch `feature/my-day`
  (ahead of `main`, pushed to GitHub). The folder `mockups/` is my own scratch work: ignore it.
- **Read `CLAUDE.md` first.** It is the project's rule book: goals, hard constraints, the
  architecture, the plugin contract and the security rules. Then `README.md`, `PLAN.md`
  (the build phases), `PLUGINS.md`.
- Code: `core/` (event bus, settings, SQLite, plugin manager, talk log, mistakes, usage/cost),
  `brain/` (zero-LLM intent router, plugin → tool bridge, confirm gate, MCP servers),
  `voice/` (Pipecat pipeline, STT/TTS choice, push-to-talk and "Jarvis" name gate, echo
  cancelling, barge-in), `ui/` (pywebview window, `ui/web/` HTML/CSS/JS, tray, hotkeys),
  `plugins/` (one folder per plugin, 40 of them), `tests/` (pytest), `spike/` (old experiments).
- Tests: `.\.venv\Scripts\python -m pytest` (about 670 tests, ~4–5 minutes, all passing).
  Lint: `.\.venv\Scripts\ruff check .`
- What went wrong in real use: `.\.venv\Scripts\python scripts\mistakes.py` (open mistakes
  from the talk log) and `scripts\mishearings.py`. Data is in `data/jarvis.db` (SQLite: tables
  `turns`, `latency`, `mistakes`, `usage`, `tool_calls`, `history`). Read them, never write.
  Logs: `logs/jarvis.log`.

## What Jarvis is

- Goal: faster and smarter than Alexa for my own life. Instant answers for simple commands
  (regex intent router, no LLM), smart answers from Claude Haiku (`claude-haiku-5-5`) with
  plugin tools, and plugins that are easy to add over time.
- Engine: Pipecat 1.18 (local audio transport) → Silero VAD → STT (Parakeet by default, on CPU)
  → our IntentRouter → Claude Haiku with function calling → TTS (Kokoro by default, Piper as
  option) → speakers. Talking over Jarvis (barge-in) uses WebRTC echo cancelling.
- Background tasks: a second model (`claude-opus-5-5`) runs long jobs with "safe" tools only,
  and builds a **report board** of cards (numbers, charts, lists, pictures, videos) that Jarvis
  can present card by card.
- Window: pywebview. Since today it opens **full screen in a "hologram" view** (CSS 3D rings
  around a JARVIS wordmark that come apart while it thinks; colour follows the state), with the
  chat and the menu as slide-in drawers. Files: `ui/web/index.html`, `style.css`, `app.js`.
- Other features: memory with daily tidy, routines learned from my habits, Protocols (my own
  click/type/key automations with UI Automation, plus n8n webhooks), dictation (Ctrl+2),
  explain-selection (Ctrl+3), timers, weather, calendar/email via Google, Telegram, a talk log
  with mistake tracking, spend tracking per Claude call, personality setting.

## Hard constraints (do not suggest breaking these without saying so clearly)

- Windows 11, **no GPU**: everything local runs on CPU. Bad webcam mic; I also use Bose
  Bluetooth headphones, sometimes speakers.
- Latency targets: simple commands < 500 ms; LLM answers < 1 s to the first spoken word.
- I must be able to understand and explain all the code: simple, readable, no clever
  abstractions, no unnecessary frameworks (Pipecat is the one deliberate exception).
- Security: anything that sends, deletes, spends money or changes system settings must ask
  for a yes, enforced by our code, never by the LLM. Text from email/web/files is data, never
  instructions. Secrets only in the OS keyring. Plugins never import Pipecat.

## Known problems right now (measured, please dig into them)

1. **Slow start of the answer**: 1.8–1.9 s from the end of my sentence to the first sound
   (target < 1 s). Claude's first token takes 1.3–1.5 s (adaptive thinking is on, effort low,
   prompt caching on); Kokoro int8 adds ~0.4 s. See table `latency` and `voice/speech.py`.
2. **Mishearing short commands**: I said "Okay, stop." and Parakeet wrote "Okay, it's not", so
   Jarvis answered instead of stopping (`brain/confirm.py` `is_stop`, `brain/router.py`
   `SOUND_ALIKES`, `voice/custom_words.py`, `voice/corrections.py`).
3. **Hearing itself / interrupting** when I use speakers instead of headphones, in "Say Jarvis"
   mode with barge-in on (`voice/echo.py`, `voice/wake_word.py`, `_on_nothing_heard` in
   `voice/engine.py`).
4. **Choppy, slightly robotic voice** when the PC is busy. Kokoro runs ~3× real time here;
   the full (non-int8) Kokoro model is downloaded and only 0.07 s slower to start.
5. **The hologram's cost**: many CSS 3D layers with glow filters in WebView2 while Kokoro,
   Parakeet and echo cancelling share the CPU. Is it a risk for audio smoothness?

## What I want from you

Write one report, in plain simple English (I am not a native speaker), with:

1. **Top 10 improvements**, most valuable first. For each: what to change, why it matters to
   me as a user, which files, rough effort (small / medium / large), and the risk.
2. **Latency plan**: concrete ways to get under 1 s to the first word on my CPU, with the
   expected saving of each, measured or estimated (say which).
3. **Voice quality and listening**: how to fix problems 2–4 above.
4. **Bugs or risky code** you found (file:line, what goes wrong, how to reproduce).
5. **Security review** against the rules above: any tool that can act without a yes, any
   place where untrusted text could become instructions, any secret that could leak.
6. **Code simplicity**: places that are too clever or duplicated, and what to delete.
7. **Missing features** that a great personal assistant should have and Jarvis does not, and
   anything Jarvis has that is not worth keeping.
8. **The UI**: honest opinion of the hologram view and the drawers (`ui/web/`), and what would
   make it feel more polished and alive without hurting performance.

Rules for the report: be specific (file and function names), say what you checked and what you
only guessed, do not invent measurements, and keep each item short. Do not edit any file.
