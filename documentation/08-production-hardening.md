# Roadmap phase 8 — Production hardening

> Read `documentation/00-overview.md` and `CLAUDE.md` first. **Slice 1 (CI) can and should be
> built right away, before phase 1** — it protects every other phase. The other slices
> come last, after phases 1–7 (or whichever the user built).

## 0. Questions for the user

| When | Question | Default |
|---|---|---|
| Slice 1 | Is the GitHub repo private? CI minutes on private repos are limited (free tier). | Run on push to `main` and on PRs; ~10 min per run on `windows-latest`. |
| Slice 3 | Code signing certificate for the installer? (costs money) | No; document the SmartScreen warning. |
| Slice 4 | How long to keep history, talk log, usage, recordings? | History forever (it's useful), turns 90 days, usage 1 year, recordings 50 (as now). |
| Slice 4 | Where to put backups? | `%USERPROFILE%\Documents\Jarvis backups`, daily, keep 14; optional second folder (e.g. Google Drive folder). |

## 1. Goal

Jarvis keeps working for weeks without attention, every change is tested automatically,
data is backed up and trimmed, problems are visible in one place, and every outward action
is auditable.

## 2. Current state (verified)

- **Tests:** 903 passed in 9.5 min (741 test functions in 74 files; 2 warnings) with
  `.venv\Scripts\python -m pytest -q`. pytest config in `pyproject.toml` (`asyncio_mode =
  auto`, `testpaths = ["tests"]`, one marker `windows_only`, used once:
  `test_wake_word.py:189`). Env skips: `test_browser_plugin.py:14` (Edge),
  `test_desktop_app.py:399` (Kokoro model). **Nothing blocks network access in tests.**
  Keyring is in-memory in tests (`conftest.py:60-81`). No JS tests.
- **CI:** none (`.github/` absent). No lock file; PyInstaller unpinned.
- **Build:** `build.ps1` → PyInstaller `jarvis.spec` (`collect_all` on ~35 packages, plugin
  imports via an AST scan); `packaging/jarvis.iss` Inno Setup per-user, unsigned.
  `plugins/updates` only announces a new GitHub release (`:18`), never downloads.
- **Data:** `core/paths.py:11-20` — source checkout keeps data in the project folder; the
  built exe uses `%LOCALAPPDATA%\Jarvis`. `data/jarvis.db` (`core/db.py:64`): **no WAL, one
  connection shared across threads, no schema versioning** (columns added ad hoc in
  `setup()`s). 43 plugin DBs in `data/plugins/`. History, turns, usage grow forever.
  `data/realcopy/` holds an extra plain copy of the real DB and log (not in git: `data/` is
  in `.gitignore`; ask the user before deleting it).
- **Logs:** `core/log.py` 5 MB × 3 files, `diagnose=False`, silent during private mode.
- **Selfcheck** (`plugins/selfcheck` :153-168): internet, API key, plugins, Google, weather,
  mic, models. Not: disk space, DB health, MCP servers, background loops alive, scheduler
  lag, approvals stuck.
- **Bus** runs handlers sequentially (phase 6 fixes; if not done, do it here).
- **Known loop deaths** (phase 1 fixes): morning/timers/tasks queue without try/except.
- `GetTickCount` wraps after 49.7 days (`core/idle.py:16`) → use `GetTickCount64`.
- **CLAUDE.md drift** list in overview section 2, bug 12.

## 3. Scope

In: CI; network guard in tests; test markers and a fast suite; lock file; reproducible
build; schema versioning; WAL + per-thread connections; backups + restore + retention;
health dashboard; soak test (a simulated week); release checklist; privacy review; CLAUDE.md
sweep.

Out: auto-update download/installation (big security surface; only if the user asks), code
signing (unless the user buys a cert).

## 4. Design

### 4.1 CI — `.github/workflows/tests.yml` (slice 1)
```yaml
name: tests
on: [push, pull_request]
jobs:
  test:
    runs-on: windows-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: "3.11", cache: pip}
      - run: python -m pip install -e ".[dev]"
      - run: python -m pytest -q -m "not needs_models and not needs_hardware" -p no:cacheprovider
```
- Check `pyproject.toml` for the real extras name (dev deps are listed at :31-33).
- Models (Parakeet, Kokoro, Silero, Smart Turn) are large: mark tests that need them
  `needs_models` and skip in CI; mark mic/speaker tests `needs_hardware`. Add the markers to
  `pyproject.toml`. Make sure the suite still runs locally with all markers.
- Add `ruff check` (ruff is already a dev dependency) as a second step, starting with the
  current config; fix or ignore existing findings in one commit.
- Network guard: `conftest.py` autouse fixture that patches `socket.socket.connect` to
  refuse non-localhost addresses unless a test is marked `network`. Fix tests that break.

### 4.2 Fast suite
9.5 minutes is slow for every slice. Profile with `pytest --durations=30`; mark the slowest
(> 5 s) `slow`; `pytest -m "not slow"` should run < 2 min. CI runs everything.

### 4.3 Reproducible build
- `pip freeze` → `requirements.lock` (or `uv pip compile` if the user uses uv); CI installs
  from it; `build.ps1` checks the venv matches.
- Pin PyInstaller. Build in CI on tags (`v*`) and upload the installer as a release asset.

### 4.4 Database
- `core/db.py`: `PRAGMA journal_mode=WAL`, `busy_timeout=5000`; one connection per thread
  (`threading.local`) or a single writer with `asyncio.to_thread`. Keep it simple; measure.
- Schema versions: table `schema_version(component, version)`; each component (core,
  each plugin) has an ordered list of migration functions; the plugin manager runs them at
  setup. Replace the ad-hoc `ALTER TABLE` in `setup()`s one plugin at a time.
- Retention job (daily, `core/loops.py`): trim per the user's answers; `VACUUM` weekly when
  idle.

### 4.5 Backups — `core/backup.py`
- Daily at idle: SQLite online backup API (`conn.backup(dest)`) for `jarvis.db` and every
  plugin DB into a dated folder, zipped; keep 14. Never includes keyring secrets.
- `scripts/restore.py <zip>`: stops if Jarvis is running, restores, keeps the replaced files
  aside.
- Settings page: "Back up now", last backup time, folder.

### 4.6 Health page (in the Activity panel or workspace, phase 2)
One view, data from one `Api.health()`:
- background loops alive (last tick per `keep_running` loop),
- scheduler lag and missed runs,
- open approvals and their age, `uncertain` actions,
- jobs failed in 7 days with reason,
- plugins disabled and why,
- latency p50/p90 (phase 5 metrics),
- spend today / month,
- disk free, DB sizes, last backup,
- errors in the log in 24 h (count + last 5).
Selfcheck adds: disk space, DB integrity (`PRAGMA quick_check`), MCP servers reachable,
loops alive.

### 4.7 Soak test — `tests/soak/test_week.py` (marked `slow`)
A simulated week with a fake clock (no sleeps): 7 mornings (with 2 sleeps across the alarm
time), 30 reminders, 10 background jobs from scripted Claude (2 crash mid-send, 1 network
outage), 5 protocol runs (1 integration missing), 20 approvals (5 expire), 3 engine
restarts. Assert the release criteria:
- ≥ 95 % of jobs that should succeed are `done`;
- **zero** outward actions without an approval record (cross-check `actions` vs `approvals`);
- **zero** duplicate sends (fake Gmail count == unique keys);
- zero cross-project memory leaks (phase 3 test reused);
- every outward action has a receipt or an `uncertain` row the user was told about;
- every interrupted job is in a clear status (no `working` left at the end).

### 4.8 Privacy review (checklist in `docs/privacy.md`)
What leaves the PC and where: Anthropic (all Claude calls), other providers, Google,
Todoist, Telegram (not E2E), ntfy (public), Gemini via Chrome, call provider, web searches.
What is stored and for how long. Private mode coverage table (voice, phone push, Telegram,
jobs, logs, turns). Untrusted-input paths and their wrappers. Verify each line with a test
or a code reference.

### 4.9 CLAUDE.md and README sweep
Fix every drift item (overview bug 12) and anything earlier phases changed but missed. Keep
CLAUDE.md short: it is loaded into every session.

## 5. Slices

1. **CI + markers + network guard + ruff** (now).
2. Fast suite (durations, `slow` marker).
3. Lock file + pinned build + release on tag.
4. DB: WAL, connections, schema versions, retention, `GetTickCount64`.
5. Backups + restore + settings UI.
6. Health page + selfcheck additions.
7. Soak test + release criteria.
8. Privacy doc + CLAUDE.md/README sweep.

## 6. Acceptance

- CI green on `main`; a deliberately broken test on a branch turns it red.
- `pytest -m "not slow"` < 2 min locally.
- Restore from a backup on a copy of the data folder brings back history and settings.
- Soak test passes all criteria in 4.7.
- Health page shows a killed loop within one tick (test by raising inside a loop).

## 7. Risks

- WAL and the PyInstaller build: test the built exe, not only the source run.
- Network guard may break tests that quietly used the internet — that's the point; fix them
  with fakes, don't mark them `network` to make CI pass.
- Don't add monitoring services or telemetry; everything stays local.
