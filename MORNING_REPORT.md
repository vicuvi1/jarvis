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
| 67 more tests: web, weather, media, Google plugins; STT/TTS choice per language (Moonshine/Parakeet never for non-English). Coverage 67% → 79% | ae3906b |
| **Fix (safety):** "Okay, never mind, don't send it" counted as yes to a risky action. Now only a plain yes ("yes", "okay, do it") runs it | 02b1fc0 |
| **Fix:** no microphone → clear message and a retry every 30 s (was: silent restart loop forever) | 9061002 |
| **Fix:** two restarts at once (saving settings while loading) left two pipelines listening; now one at a time | 9061002 |
| **Fix:** rejected API key / no credit get their own message; status no longer sticks on "thinking" after a Claude error; quit always removes the tray icon | 9061002 |
| **Fix:** an expired Google sign-in disabled the plugin after 3 tries; now it starts a new sign-in. Google offline counts as temporary | 6af1bce |
| **Fix:** two risky tools in one Claude reply: the second replaced the first; now refused. Asked-for and refused risky tool calls are logged too | c126fbf |
| **Fix:** window updates (each word, mic level) no longer block the audio loop; timer announcements during an engine restart are spoken once it's back | 557703a |
| **Fix (safety):** text mode (`core.plugins_cli`) ran risky intents and tools without asking; now asks yes/no | 3ae3153 |

## UNTESTED ON WINDOWS
Everything overnight was tested on Linux with fakes for Windows, audio and Claude. Not tried for real:
- Screenshot (`PIL.ImageGrab`, all screens) and lock (`LockWorkStation`).
- No-microphone message: unplug the mic (or disable it in Sound settings) and start Jarvis; it
  should say "No microphone found" and recover within 30 s of plugging it back in.
- Rejected-key message: depends on Pipecat tagging a 401 as an authentication error (it does in
  its source; not seen live).
- Window updates from a separate thread (`evaluate_js` in `send_to_page`): check that the chat
  still streams word by word and the mic level still moves.
- The built exe: `PIL.ImageGrab` was added to the hidden imports; rebuild to check.

## Skipped / failed
- Nothing failed.
- Startup speed: measured, not changed (yet). On the cloud CPU (4 cores, models cached):

  | Step | Time |
  |---|---:|
  | Imports before the window can open | 1.7 s |
  | App setup | 0.01 s |
  | Load plugins | 0.13 s |
  | Parakeet speech-to-text model | 1.8 s |
  | Piper voice + warm-up | 0.3 s |
  | **Ready to talk** | **~4.1 s** |

  The window itself needs only ~0.1 s of imports. ~1.5 s is the Anthropic and MCP libraries
  and Pipecat, which only the voice engine needs. Lazy imports would open the window ~1.5 s
  sooner but would not make Jarvis ready to talk any sooner; the biggest piece there is the
  Parakeet model. The app now logs both times (`Startup: window ready … s after launch`,
  `Startup: voice engine ready in … s` in `logs\jarvis.log`; for the built exe, `%LOCALAPPDATA%\Jarvis\logs\jarvis.log`), so measure on your PC first.
- `web` search stays: it uses Anthropic's web search on your existing key (about $0.01 per search), no new service.

## Needs Victor
- **Hotkey:** the backlog says Ctrl+Space, but you switched to **Ctrl+1** earlier (commit 282073e). I kept Ctrl+1.
- **Default STT:** the backlog says keep Moonshine base, but CLAUDE.md records your later decision
  (after the accuracy test) to make **Parakeet** the default. I kept Parakeet; Moonshine,
  Whisper and Deepgram are still in settings.
- **Shortcut script location:** `install_shortcuts.ps1` is at the repo root, not `scripts/`. I left it there
  so the README and build steps stay valid.
- **Another session was pushing to this branch overnight** (auto gain, mishearings script,
  clipboard plugin, more Google tools). I merged its work each time (no force-push); all tests pass together.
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
   Pictures\Screenshots), then `lock the computer`: it now asks first. Type `no` (or `yes` to really lock):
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
1. Your accuracy test results → confirm Parakeet vs Moonshine and the gain default.
2. Try the robustness fixes live (unplug mic; wrong key with `setx ANTHROPIC_API_KEY "bad"` then restart).
3. Start Jarvis on your PC and read the two `Startup:` lines in `logs\jarvis.log`. If the window
   is slow to appear, lazy imports are worth it; if talking is slow to start, the speech model is the cost.
