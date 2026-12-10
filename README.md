# Jarvis

A personal desktop voice assistant for Windows. Instant answers for simple commands
(no LLM), smart answers from Claude Haiku, and a plugin system for adding skills over time.
Runs entirely on CPU. The real-time voice engine is [Pipecat](https://github.com/pipecat-ai/pipecat).

> Status: scaffold + Pipecat spike ([spike/README.md](spike/README.md)).
> See [PLAN.md](PLAN.md) for the build phases.

## Requirements

- Windows 10/11
- Python 3.11 or newer ([python.org](https://www.python.org/downloads/), tick "Add to PATH")
- An Anthropic API key
- A microphone (push-to-talk works fine with a webcam mic)

## Setup

Open PowerShell in the project folder.

1. Create a virtual environment in the project (`.venv`, git-ignored):

   ```powershell
   py -3.13 -m venv .venv
   ```

2. Install dependencies into it (Pipecat with Silero, Whisper, Moonshine, Deepgram, Anthropic,
   Piper and local audio; `dev` adds the test tools):

   ```powershell
   .\.venv\Scripts\python -m pip install -e ".[dev]"
   ```

   All commands below use `.\.venv\Scripts\python`, so you don't need to activate the venv.

3. Set your Anthropic API key for your user account (open a new terminal afterwards):

   ```powershell
   setx ANTHROPIC_API_KEY "sk-ant-..."
   ```

   Other secrets (for example a Deepgram key, or plugin API keys) are entered in the
   settings page and stored in the Windows Credential Manager via `keyring`, never in files.

4. Run the tests:

   ```powershell
   .\.venv\Scripts\python -m pytest
   ```

Model files (Whisper, Moonshine, Piper voices) download on first run and are git-ignored.

## Project layout

```
core/      event bus, config, logging, plugin manager, latency logger
brain/     intent router (no LLM, Pipecat processor), plugin tool bridge, confirm gate
voice/     Pipecat pipeline assembly, STT choice, push-to-talk, latency probe
ui/        pywebview window, chat view, status indicator, settings page
plugins/   one folder per plugin (plugin.json + plugin.py)
spike/     Pipecat experiments and latency benchmark
tests/     pytest tests
```

## Writing a plugin

See the plugin contract in [CLAUDE.md](CLAUDE.md#plugin-contract). Each plugin is a folder in
`plugins/` with a `plugin.json` manifest and a `plugin.py` containing a `BasePlugin` subclass.
