# Jarvis

A personal desktop voice assistant for Windows. Instant answers for simple commands
(no LLM), smart answers from Claude Haiku, and a plugin system for adding skills over time.
Runs entirely on CPU.

> Status: scaffold only. See [PLAN.md](PLAN.md) for the build phases.

## Requirements

- Windows 10/11
- Python 3.11 or newer ([python.org](https://www.python.org/downloads/), tick "Add to PATH")
- An Anthropic API key
- A microphone (push-to-talk works fine with a webcam mic)

## Setup

Open PowerShell in the project folder.

1. Create and activate a virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. Install dependencies. `voice` adds speech-to-text, VAD and TTS; `dev` adds the test tools.

   ```powershell
   pip install -e ".[voice,dev]"
   ```

3. Set your Anthropic API key for your user account (open a new terminal afterwards):

   ```powershell
   setx ANTHROPIC_API_KEY "sk-ant-..."
   ```

   Other secrets (for example a Deepgram key, or plugin API keys) are entered in the
   settings page and stored in the Windows Credential Manager via `keyring`, never in files.

4. Run the tests:

   ```powershell
   pytest
   ```

Model files (Whisper, Piper voices, Silero VAD) go in `models/`, which is git-ignored.
Download steps are added in Phase 3.

## Project layout

```
core/      event bus, config, logging, plugin manager, latency logger
brain/     intent router (no LLM), Haiku client, tool registry, conversation memory
voice/     hotkey, mic capture, VAD, speech-to-text providers, text-to-speech
ui/        pywebview window, chat view, status indicator, settings page
plugins/   one folder per plugin (plugin.json + plugin.py)
tests/     pytest tests
```

## Writing a plugin

See the plugin contract in [CLAUDE.md](CLAUDE.md#plugin-contract). Each plugin is a folder in
`plugins/` with a `plugin.json` manifest and a `plugin.py` containing a `BasePlugin` subclass.
