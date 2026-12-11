# Morning report — overnight work on `feature/desktop-app`

Most of the backlog was already built on this branch by earlier sessions (phases 1–6, tray,
plugin toggles, latency panel, rotating log, packaging). Overnight I filled the gaps and checked
the rest. Everything is on `feature/desktop-app`; nothing was pushed to `main`.

## Done
| Item | Commit |
|---|---|
| Tests now run on Linux too (fakes for Windows-only modules), so every change overnight was tested | d812a65 |
| PLUGINS.md plugin author guide + test that every intent example matches its intent | 795e616 |
| System plugin: "take a screenshot" (saved to Pictures\Screenshots) and "lock the computer" (asks first) | (this commit) |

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
(filled in at the end)

## What I'd do next
(filled in at the end)
