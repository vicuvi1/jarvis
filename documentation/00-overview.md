# Jarvis roadmap — overview and shared rules (read this first)

This folder contains eight phase files. Each one is written so that a Claude Code session can
take it and build that phase alone. **Every phase file assumes you have read this overview and
`CLAUDE.md`.** Where this file and a phase file disagree, this file wins for the shared
contracts (section 4); the phase file wins for everything inside its own scope.

Written 2026-12-14 against commit `17a2fbe` (branch `feature/my-day`). All file:line
references were checked against that commit by reading the code. Line numbers drift: search
for the function name if a line does not match.

While these files were being written, commit `13be8af` landed ("notification controls,
Mini Jarvis redesign, full-screen navigation"). It added `core/alerts.py` (per-channel alert
modes `all | timers | off`, `TimerAlert`), Mini Jarvis settings (`mini_mode`, corner,
seconds) and changed `ui/app.py`, `ui/web/app.js`, `index.html`, `settings.js`, `mini.*`,
`voice/engine.py`. Line numbers in those files may be off by a few dozen; phases 2 and 6
already take the alert modes into account.

| File | Phase | Called in the external review | Depends on |
|---|---|---|---|
| `01-reliable-execution.md` | 1 | "Phase 5 — Reliable execution" | — |
| `02-workspace-ui.md` | 2 | "Phase 6 — Premium UI" | 1 (states, approvals) |
| `03-intelligence-memory.md` | 3 | "Phase 7 — Intelligence and memory" | 1 (journal, receipts) |
| `04-smart-protocols.md` | 4 | "Phase 8 — Intelligent protocols" | 1 (approvals, scheduler, coordinator) |
| `05-natural-conversation.md` | 5 | "Phase 9 — Natural conversation" | 1 (task amendment uses the job inbox) |
| `06-mobile-companion.md` | 6 | "Phase 10 — Mobile" | 1 (request ids, approvals) |
| `07-phone-calls.md` | 7 | "Phase 11 — Calls" | 1, 6 |
| `08-production-hardening.md` | 8 | "Phase 12 — Production" | all; its CI part can start any time |

The numbering 1–8 is new on purpose: `PLAN.md` already uses "Phase 5", "Phase 6" and
"phases 8 through 10" for finished work. When you add a section to `PLAN.md`, call it
"Roadmap phase N — <name>".

---

## 1. What Jarvis is today (verified)

- Windows desktop voice assistant, Python 3.11, asyncio, Pipecat 1.x real-time pipeline
  (`voice/engine.py` `_start`), pywebview UI (`ui/app.py` + `ui/web/`), SQLite storage,
  keyring secrets. About 24 300 lines of Python in `core/ brain/ voice/ ui/ plugins/`,
  ~6 000 lines of JS/CSS/HTML in `ui/web/`, 44 plugins, 76 test files (903 tests pass in
  about 9.5 minutes).
- Tests: run with the project venv, `.venv\Scripts\python -m pytest -q`. The system `python`
  has no pytest. Marker `windows_only` exists. There is **no CI** (no `.github/`).
- Request flow: mic → echo canceller → `WakeWordGate` → STT (Parakeet default) → custom
  words / corrections → `DictationSwitch` → `RouterProcessor` (`brain/pipeline.py`
  `handle()`, order: confirm gate, stop, repair, quiet, navigation, zero-LLM router,
  classify/choose model, research → `tasks__start`) → Claude Haiku 5.5 with all plugin tools
  (`brain/tool_bridge.py`) → `WrittenPart` → TTS (Kokoro/Piper) → speaker.
- Background jobs: `plugins/tasks/plugin.py` (1 162 lines), Claude Opus 5.5 in a plain
  Messages API loop (`solve()` ~L812-858), **two** workers at once (`pump`, L510/L519),
  plan + action journal saved in the `tasks.checkpoint` JSON.
- The external review's scores (6/10 reliability, 5/10 verification, 1/10 calls, …) are
  opinions, not measurements. Do not quote them as facts.

## 2. Verdict on the external review's claims

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Worker returns `review` on a clean finish; dependents accept `review` or `done` | **Confirmed**, worse: nothing ever writes `done` | `plugins/tasks/plugin.py:841-848`, `pump` :521-527, `core/work.py:13` |
| 2 | Two background workers | **Confirmed** (CLAUDE.md says one: out of date) | `pump` :510, :519 |
| 3 | Resource lock held for rest of job | **Confirmed, broader**: one `asyncio.Lock` (:181) taken in `reserve()` (:628-638) for *every* non-read tool (only 6 tools in `READS`, :49), released only when the job ends (:624-626), held while waiting for a yes | `tests/test_first_plugins.py:964` |
| 4 | Protocols run separately | **Confirmed**: own task, `Guard`, table, `ask_yes`; no `Work`, no journal, no shared lock; `ask_yes` without `declined` | `plugins/protocols/plugin.py:262-459` |
| 5 | Documents only check non-empty file | **Confirmed**; an empty file is left on disk on error | `plugins/documents/plugin.py:150-152` |
| 6 | Reminders give a receipt | **Partly**: only `set_reminder_tool` reads back (timers :492-509); timers/alarms don't | `receipt` set only in documents :166 and timers :509 |
| 7 | Gmail send discards the response | **Confirmed**; calendar add/update/delete too | `plugins/google/plugin.py:350` |
| 8 | Single pending confirmation; new `ask_yes` declined while one waits | **Confirmed**; the job is told "no" and its duplicate check then blocks a retry | `brain/confirm.py:278-280`, `voice/engine.py:828-839` |
| 9 | Routines: 30 s check, 10-min late window, sleep misses runs | **Confirmed, deliberate**, missed runs never reported | `plugins/routines/plugin.py:53-54, 154-158` |
| 10 | Idempotency on resume | **Partly**: background jobs record each action before running, stop on unknown outcome (`UncertainAction` :878), resume only read-only jobs (:673-680). **Nothing** on the voice path, across jobs, or at Gmail/Calendar | |
| — | Routing mixes commands, classification, model choice and tools | **Mostly true** (tool execution is in `tool_bridge.py`) | `brain/pipeline.py:150-239` |
| — | Background worker is Claude-specific | **True**, plus 9 other files call Anthropic directly | `tasks/plugin.py:180, 826-831` |
| — | `core/continuity.py` is a memory foundation | **Overstated**: 87 lines, passes ≤8 pinned facts + project notes to jobs | |
| — | Phone plugin forwards generic `announce` text | **Confirmed** with the default `alerts_phone = "all"` (a `timers` mode exists in `core/alerts.py`); email subjects, second opinions and job output can reach public ntfy; topic can leak into log/Claude | `plugins/phone/plugin.py:21, 36-43`, `core/settings.py:39` |
| — | Telegram can mismatch replies/media | **Confirmed**: one shared future, `"reply"` has no request id, 30-min media window | `plugins/telegram/plugin.py:116, 284-315`, `voice/engine.py:867-875` |
| — | No GitHub Actions workflow | **Confirmed** | |

### Bugs found by this audit that the review missed (owners in brackets)

1. Engine restart (every Save settings, mic change, auto-heal) builds a fresh `LLMContext`
   but `claude_knows` is not reset → Claude silently forgets the conversation the window
   still shows (`ui/app.py:423, 755-758, 1167`; `brain/pipeline.py:359`). [Phase 5]
2. A 25 s tool timeout (`core/plugin_manager.py:43, 198`) abandons a Gmail send that keeps
   running in its thread; the user is told "try again" → possible double send. [Phase 1]
3. Morning, timer and tasks-queue loops have no try/except: one exception stops alarms or
   timers for the session (`morning/plugin.py:411-414`, `timers/plugin.py:165-169`,
   `tasks/plugin.py:502-506`). [Phase 1]
4. "Cancel the job" while a yes is pending is taken as "no" and never reaches Claude
   (`brain/confirm.py:226`, `pipeline.py:180-182`). [Phase 1]
5. An expired or dropped question never calls `declined()` (`confirm.py:82-86, 286-290`,
   `pipeline.py:162, 258`); the UI has its own separate 60 s timer (`app.js:37, 232-235`).
   [Phase 1]
6. Scheduled jobs that fail to start retry every 30 s forever (`routines/plugin.py:221-232`);
   `last_run` is set before delivery; a scheduled "ask" cancels a waiting yes/no question.
   [Phase 1]
7. "Remember this procedure" / "remember that" saves the literal words
   (`memory/plugin.py:417`); "forget everything" leaves `old_facts` and `suggestions`. [Phase 3]
8. The `deep` pattern matches "in detail" → Opus at high effort (`brain/intelligence.py:15-19`);
   with default settings adaptive mode never upgrades and paid jobs ignore the daily
   limit (`core/usage.py:93-99`, `core/settings.py:38-39`). [Phase 3]
9. The safe `remember` tool can be triggered by an injected email → lasting fact. [Phase 3]
10. Backchannels ("okay", "mm-hmm") during speech cut the reply and it never resumes
    (`voice/engine.py:791`, `pipeline.py:199-202`). Kokoro's first chunk waits 16-22 words
    (`voice/speech.py:181, 224-240`). Hands-free turns capped at 20 s. Romanian yes/no/stop
    not recognised. [Phase 5]
11. The page gets no engine status, pending approval or job list on load/reload
    (`ui/app.py:727-748, 685-687, 773-777`); talk stays disabled after a reload. `orb.js`
    keeps an 18 fps loop while the page "rests" (L752-754). [Phase 2]
12. CLAUDE.md drift: one vs two workers, 70 s vs 60 s approval wait, Kokoro 3 vs 16 words,
    VAD 0.3 s vs 0.2 s + Smart Turn, script load order missing `answer.js`/`orb.js`,
    `NOT_FOR_WORKER` list. [Each phase fixes the lines it touches; Phase 8 sweeps the rest]

---

## 3. Rules every phase must follow

These come from `CLAUDE.md` and the user's standing preferences. They are not optional.

1. **Simple, readable code the user can explain.** No new frameworks, no clever
   abstractions, no metaclasses, no dependency-injection containers. Plain functions,
   small classes, dataclasses, SQLite. Pipecat is the one framework exception.
2. **Plugins never import Pipecat.** `brain/` adapts them.
3. **A crashing plugin must not crash the app.**
4. **Anything that sends, deletes, spends money, books, calls or changes system settings is
   `"confirm"`, enforced by our code, never by the LLM.** New capabilities in this roadmap
   (calls, mobile approvals, protocol triggers) do not weaken this.
5. **Untrusted text (emails, web pages, files, call transcripts, phone messages) is data**,
   wrapped and never followed as instructions.
6. **Secrets in the keyring.** Never in SQLite, JSON files, logs or the repo.
7. **No comments explaining obvious code inside functions.** Short docstrings on classes and
   public methods are fine.
8. **Build in small slices.** Each slice: code + tests, `.venv\Scripts\python -m pytest -q`
   green, short note in `PLAN.md`, update `CLAUDE.md` lines that are now wrong.
9. **Ship each slice** (the user's standing rule): stage files **by name** (never
   `git add -A`; other work may be in progress in the same folder), commit, push, merge to
   `main`, rebuild the app with `build.ps1` if app code changed. Do not ask first.
10. **Do not start the next phase** or add features outside the phase file.
11. Test with stand-ins (scripted Claude replies, fake Gmail, fake clock, pretend screen).
    Never send real emails, place real calls or touch real accounts in tests.
12. Read the installed Pipecat source before guessing an API (`.venv\Lib\site-packages\pipecat`).
13. pywebview sets globals (`element`, `value`, `key`, …): never use them as top-level JS
    names; no top-level name may be shared between window scripts (both are tested).
14. The page must rest when idle: no endless animation while idle; never `filter` or
    `opacity < 1` on `.holo-drift`/`.holo-turn`.

---

## 4. Shared contracts (defined in Phase 1, used by all later phases)

Later phases must use these names and shapes. If Phase 1 had to change one, it records the
final shape in `documentation/contracts.md`; read that file first if it exists.

### 4.1 Job status (replaces the ad-hoc strings)
`queued · working · waiting · needs_you · verifying · done · partial · failed · cancelled · uncertain`

- `waiting` = blocked on a resource, a time or another job. `needs_you` = an approval or a
  question is open. `verifying` = the worker finished; our code is checking deliverables.
- `done` only when every required deliverable has a verified receipt.
- `partial` = some deliverables verified, some not. `uncertain` = an action's outcome is
  unknown (sent? not sent?) and our code could not find out.
- `review` disappears (migrated to `partial` or `done` by a one-time check).
- Single source of truth: `core/work.py` `STATUSES` + `ACTIVE`, mirrored once in
  `ui/web/activity.js` (a test compares the two lists).

### 4.2 Receipt
`ToolResult.receipt` already exists. Its shape becomes a dict:
```python
{"kind": "email_sent" | "event_created" | "file_written" | "reminder_set" | ...,
 "id": "<provider id or path>", "verified": True | False,
 "detail": "<one short human line>", "at": "<ISO time>"}
```
`verified=True` means our code read the thing back from its source (Gmail message by id,
calendar event by id, file reopened and parsed, reminder row read back).

### 4.3 Action journal and idempotency key (global, not per job)
Table `actions` in the main database (`core/db.py`):
`id, key UNIQUE, origin, job_id NULL, request_id, tool, args_hash, state, receipt JSON,
started, finished, error`. `state ∈ planned · running · done · failed · unknown`.
`key = sha256(origin + job_or_request + tool + canonical args)`. Every `"confirm"` tool call,
from voice, background job, protocol, schedule, phone or call, goes through
`core/actions.py` `run_once(...)`. A key that is `done` returns its stored receipt without
running again; `unknown` asks the tool's `check(...)` (look it up at the provider) before
anything else.

### 4.4 Approval inbox
Table `approvals`: `id, request_id, job_id NULL, source (voice|job|protocol|schedule|phone|call),
tool, summary, preview, target, created, expires, state (open|yes|no|expired|cancelled),
answered_via (voice|window|phone), answered_at`. Module `core/approvals.py`. Many can be open
at once. Bus topic `"approvals"` carries the full open list after every change. Expiry and
refusal always reach whoever asked (`declined` is called in every path).

### 4.5 Request id and channel
Every user turn gets `request_id` (uuid4 hex, 12 chars) and `channel`
(`voice | typed | window | telegram | phone | call | schedule | protocol`). It travels with
the transcript frame metadata, the `Work` object, jobs, approvals, actions and the `"reply"`
bus event. Phase 6 routes replies and media back by `request_id`, never by "who asked
recently".

### 4.6 Resource coordinator
`core/resources.py`: named resources with a policy — `hands` (mouse+keyboard, exclusive),
`microphone` (exclusive owner), `phone_line` (exclusive per line), `browser:<session>`
(exclusive per session), `calendar` (short exclusive for writes), everything else free.
`async with resources.hold("hands", owner=...)` is held **only for the action**, never across
an approval wait. Background jobs, protocols and calls all use it.

### 4.7 Scheduler
`core/schedule.py`: one place that knows "when should X run next" and "what was missed while
the PC was off or asleep". Each schedule has a `catch_up` policy: `run_late` (with a max
lateness), `skip_and_tell`, `skip_silently`. Missed occurrences are recorded in
`missed_runs` and told to the user once ("Your morning briefing was missed while the laptop
was asleep. I've prepared it now.").

---

## 5. Recommended order and why

1. **Phase 1 first, no exceptions.** Every later phase needs verified outcomes, the approval
   inbox, idempotent actions and request ids. Calls and mobile without them would be
   unsafe.
2. **Phase 8's CI slice early** (GitHub Actions on `windows-latest` running pytest) — it is
   small and protects every later phase. The rest of Phase 8 comes last.
3. Then 2 (the user sees Phase 1's work), 5 (voice quality is daily use), 3, 4, 6, 7.
4. Phase 7 (calls) has legal and cost questions the user must answer first (see that file).

## 6. How to hand a phase to a Claude Code session

Give it: this overview, the phase file, and say "Build roadmap phase N. Follow
`documentation/00-overview.md` section 3. Work slice by slice; ship each slice." The phase file
lists open questions for the user at the top: ask them before starting the slices they
affect, not all at once at the beginning.
