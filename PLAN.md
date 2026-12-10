# Build plan

Each phase ends with: tests pass, manual try-it steps, short summary, commit + push to `main`, stop.

## Phase 1 — Core + plugin system
- `core/bus.py`: async event bus (subscribe / publish)
- `core/config.py`: paths, app settings in SQLite, secrets via keyring
- `core/db.py`: SQLite setup (settings, history, tool-call log)
- `core/log.py`, `core/latency.py`: logging and per-stage latency timings
- `core/plugin.py`: `BasePlugin`, `Intent`, `Tool`, `ToolResult`, `PluginContext`
- `core/plugin_manager.py`: discover, validate manifests, load, crash isolation, enable/disable
- Example plugin `plugins/clock/` (time + date intents)
- Tests for manifest validation, loading, crash isolation

## Phase 2 — Brain (text mode)
- `brain/router.py`: zero-LLM intent matching from plugin intents
- `brain/haiku.py`: streaming client for `claude-haiku-5-5` with tool use
- `brain/tools.py`: tool registry built from plugins, confirm-risk gate, tool-call logging
- `brain/memory.py`: short rolling conversation memory
- Untrusted-data wrapping for tool results
- Terminal chat REPL to try it without voice

## Phase 3 — Voice loop
- `voice/hotkey.py`: global push-to-talk key
- `voice/mic.py`: microphone capture (16 kHz mono)
- `voice/vad.py`: Silero VAD (ONNX) to trim silence / detect end of speech
- `voice/stt/`: `STTProvider` interface, faster-whisper (CPU int8) and Deepgram streaming
- `voice/tts.py`: Piper, speaks sentence by sentence while the LLM streams; interruptible
- Spoken yes/no for confirm-risk tools
- Latency report per turn (STT, router/LLM first token, first audio)

## Phase 4 — Desktop UI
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
