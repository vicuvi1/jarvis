# Morning report — overnight work on `feature/desktop-app`

Most of the backlog was already built on this branch by earlier sessions (phases 1–6, tray,
plugin toggles, latency panel, rotating log, packaging). Overnight I filled the gaps and checked
the rest. Everything is on `feature/desktop-app`; nothing was pushed to `main`.

## Done
| Item | Commit |
|---|---|
| Tests now run on Linux too (fakes for Windows-only modules), so every change overnight was tested | d812a65 |
| PLUGINS.md plugin author guide + test that every intent example matches its intent | 795e616 |
| System plugin: "take a screenshot" (saved to Pictures\Screenshots) and "lock the computer" (asks first) | 682fb5b |
| Voice engine tests | 954e687 |
| README/PLAN updated (screenshot/lock, volume needs no yes, PLUGINS.md link) | dc16e7f |
| 67 more tests: web, weather, media, Google plugins; STT/TTS choice per language (Moonshine/Parakeet never for non-English). Coverage 67% → 79% | (this commit) |

## UNTESTED ON WINDOWS
- Screenshot (`PIL.ImageGrab`, all screens) and lock (`LockWorkStation`): tested with mocks only.

## Skipped / failed
- Nothing skipped so far. `web` search stays: it uses Anthropic's web search on your existing key (about $0.01 per search), no new service.

## Needs Victor
- **Hotkey:** the backlog says Ctrl+Space, but you switched to **Ctrl+1** earlier (commit 282073e). I kept Ctrl+1.
- **Default STT:** the backlog says keep Moonshine base, but CLAUDE.md records your later decision
  (after the accuracy test) to make **Parakeet** the default. I kept Parakeet; Moonshine,
  Whisper and Deepgram are still in settings.
- **Shortcut script location:** `install_shortcuts.ps1` is at the repo root, not `scripts/`. I left it there
  so the README and build steps stay valid.
- **Example plugin name:** the Phase 1 example plugin is `clock` (time + date), not `time_date`.

## What to run on your PC
In PowerShell, in your `jarvis` folder:

1. Get the branch:
   ```powershell
   git fetch origin
   git checkout feature/desktop-app
   git pull
   ```
2. Update the dependencies:
   ```powershell
   .\.venv\Scripts\python -m pip install -e ".[dev]"
   ```
3. Run the tests (all should pass; none are skipped on Windows):
   ```powershell
   .\.venv\Scripts\python -m pytest -q
   ```
4. Try the plugins in text mode, no mic needed. Type `take a screenshot` (a PNG appears in
   Pictures\Screenshots), then `lock the computer` (it asks first; type `yes` only if you want it locked):
   ```powershell
   .\.venv\Scripts\python -m core.plugins_cli
   ```
5. Start the app from source (no console window):
   ```powershell
   .\.venv\Scripts\pythonw -m ui.app
   ```
   Hold **Ctrl+1**, say "take a screenshot", release. Then say "lock the computer" and answer "no".
6. Optional: build the exe and point the shortcuts at it:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\build.ps1
   powershell -ExecutionPolicy Bypass -File .\install_shortcuts.ps1 -Exe
   ```

## What I'd do next
(filled in at the end)
