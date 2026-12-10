# Build plan

Each phase ends with: tests pass, manual try-it steps, short summary, commit + push to `main`, stop.

## Phase 0 — Pipecat spike (see `spike/README.md`)
- Pipecat 1.18 local pipeline: Silero VAD → STT → Haiku → Piper — works on Windows
- Windows: 1240 ms → 1071 ms after round 1 (clause chunking, voice prompt, caching); live
  ~1.0 s with the webcam mic. Speed goal met.
- Webcam-mic accuracy test done (results in `spike/README.md`): Moonshine too inaccurate with
  this mic; default STT is Whisper small until a better (wired USB) mic

## Phase 1 — Core + plugin system (no Pipecat yet) — done
- `core/bus.py`: async event bus (subscribe / publish, failing handlers isolated)
- `core/paths.py`, `core/settings.py` (app settings in SQLite, API keys from env),
  `core/secrets.py` (keyring)
- `core/db.py`: SQLite setup (settings, history, tool-call log, latency)
- `core/log.py`, `core/latency.py`: logging and per-turn latency timings (the app records both)
- `core/plugin.py`: `BasePlugin`, `Intent`, `IntentMatch`, `Tool`, `ToolResult`, `PluginContext`
- `core/manifest.py` + `core/plugin_manager.py`: discover, validate manifests, load, crash
  isolation (setup failure or 3 handler failures in a row → disabled), enable/disable, settings,
  intent matching, tool calls (logged)
- Example plugin `plugins/clock/` (time + date intents and a `now` tool)
- `core/plugins_cli.py` to try it from a terminal; tests in `tests/test_plugins.py`

## Phase 2 — Integrate Pipecat: brain (text in, text/speech out) — done
- `brain/router.py`: zero-LLM intent matching from plugin intents
- `brain/pipeline.py`: `RouterProcessor` before the user aggregator; on a match it speaks the
  reply directly and Claude is skipped (the exchange is still written to Claude's context);
  `build_brain()` shared by the voice app and the REPL
- `brain/tool_bridge.py`: plugin `tools()` → Pipecat tools schema + `llm.register_function`,
  `<plugin>__<tool>` names, crash isolation and logging via the plugin manager
- `brain/confirm.py`: confirm-risk gate enforced in code: confirm tools/intents are parked,
  the prompt is spoken, and only a spoken "yes" runs them ("no" cancels, anything else cancels
  and is handled as a new request)
- Untrusted tool results wrapped in `<untrusted_data>`; the system prompt says never to follow
  instructions inside
- `brain/repl.py`: text REPL through the same pipeline; also wired into the desktop app
- Measured: instant answers ~200 ms after the transcript; a tool call adds a second Claude
  round trip (~1.3 s)

## Phase 3 — Integrate Pipecat: voice loop
- `voice/pipeline.py`: LocalAudioTransport, Silero VAD, STT, router, LLM, Piper
- `voice/stt.py`: pick STT from settings: Moonshine base (default, English only) /
  Whisper (CPU) / Deepgram; non-English language → Whisper or Deepgram only
- `voice/push_to_talk.py`: global hotkey (pynput) gates mic audio into the pipeline;
  key release ends the user turn immediately (no VAD silence wait)
- Move `FirstClauseAggregator` + voice system prompt from `spike/voice_common.py` into `voice/`
- Spoken yes/no for confirm-risk tools; barge-in (interrupt TTS when user speaks)
- Latency per turn (end of speech → transcript → LLM first token → first audio) to SQLite
- Run on Windows; if local transport misbehaves, switch to RealtimeSTT + RealtimeTTS fallback

## Phase 4 — Desktop UI (early version done: window, push-to-talk, settings, shortcuts)
- pywebview window: chat view, status indicator (idle / listening / thinking / speaking)
- System tray (pystray): show/hide, mute, quit
- Settings page auto-generated from app + plugin settings schemas
- Tool-call log and latency view

## Phase 5 — First real plugins
- Candidates: timers/reminders, weather, system (volume, apps), notes, web search,
  calendar/email (read-only first; anything that sends is `confirm`)

## Phase 6 — Packaging + wake word
- Windows build (PyInstaller), start with Windows option
- CPU wake word (e.g. openWakeWord) as an alternative to push-to-talk
