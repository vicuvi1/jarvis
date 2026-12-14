# Roadmap phase 1 — Reliable execution and verified outcomes

> Read `documentation/00-overview.md` and `CLAUDE.md` first. This phase **defines** the shared
> contracts in overview section 4; every later phase depends on them. If you have to change a
> contract's shape, write the final shape to `documentation/contracts.md`.

## 0. Questions for the user (ask before the slice that needs the answer)

| When | Question | Default if the user says "you choose" |
|---|---|---|
| Slice 3 | How long should an approval stay open? (today 60 s) | Voice turn: 60 s. Background job / protocol / schedule: 30 min, then `expired` and the job is told. |
| Slice 6 | For missed schedules while the PC slept: run late or skip? | Briefing/routines: run late up to 3 h and say so. Reminders: deliver late with "missed while asleep". Alarms: never ring late (as today). Scheduled `ask`: skip and tell. |
| Slice 7 | Keep two background workers or allow more? | Keep 2; the coordinator makes them actually run in parallel. |

## 1. Goal (one sentence)

When the user delegates something, Jarvis plans it, runs it, **proves** each result exists,
never does an outward action twice, keeps working through restarts and sleep, and tells the
user clearly what is done, what needs them, and what failed.

## 2. Why (verified problems this phase fixes)

All references checked at commit `17a2fbe`.

1. **No proof of completion.** A job that ends without errors gets status `review`
   (`plugins/tasks/plugin.py:841-848`); `done` is never written (`core/work.py:13`), and
   dependent jobs start after an unchecked `review` (`pump`, :521-527).
2. **Receipts are rare.** `ToolResult.receipt` is a plain string (`core/plugin.py:63`) and is
   set only by documents (`plugins/documents/plugin.py:166`) and `set_reminder_tool`
   (`plugins/timers/plugin.py:492-509`). Gmail send discards the API response and returns
   "Sent to …" (`plugins/google/plugin.py:350`); calendar add/update/delete do the same.
   Documents only check `size > 0` (:150-152) and leave an empty file behind on error.
3. **Double actions are possible.** The background worker has a good per-job journal
   (actions recorded before running, `UncertainAction` stops on unknown outcome :878, only
   reads retried, read-only jobs resume :673-680). But:
   - the voice path has no journal at all;
   - `run_tool` (`core/plugin_manager.py:198`) wraps every handler in
     `asyncio.wait_for(..., 25)`. Gmail runs its blocking call in a thread that **keeps
     running** after the timeout; the user hears "Try again in a moment"
     (`OFFLINE_REPLY`, :42), says yes again → second email;
   - nothing protects across jobs or at the provider.
4. **One approval at a time.** `ConfirmGate` holds one pending action
   (`brain/confirm.py:278-280`). A background job's `ask_yes` while one waits is **declined**
   (`voice/engine.py:835-839`) and the job's duplicate check then blocks a retry
   (`tasks/plugin.py:1054-1060`): the action is lost. An expired or context-dropped question
   never calls `declined()` (`confirm.py:82-86, 286-290`; `pipeline.py:162, 258`). The window
   has its own separate 60 s timer (`ui/web/app.js:37, 232-235`). Protocols' `ask_yes` has no
   `declined` at all (`plugins/protocols/plugin.py:456-459`). Approval answers from
   background jobs are not in `tool_calls`.
5. **"Cancel the job" during a pending yes is read as "no"** (`confirm.py:226`,
   `pipeline.py:180-182`) and never reaches Claude; the job runs on. A scheduled `ask` also
   cancels a waiting question (`pipeline.py:180-187`).
6. **One lock blocks everything.** One shared `asyncio.Lock` (`tasks/plugin.py:181`) is taken
   in `reserve()` (:628-638) for every tool not in the 6-tool `READS` list (:49, :866) and is
   released only when the job ends (:624-626), even while waiting for a yes. Protocols and a
   background computer-use job can drive the mouse at the same time (no shared lock).
7. **Schedules die or vanish.**
   - Routines: 30 s loop, 10-min late window (`routines/plugin.py:53-54, 154-158`); missed
     runs are skipped silently; `last_run` is set **before** delivery; failed job starts
     retry every 30 s forever (:221-232).
   - Morning rings up to 1 h late (:63, :468). Watchers silently skip meetings that started
     during sleep. Timers say "Missed while Jarvis was off" past 1 h (good — keep).
   - `morning/plugin.py:411-414`, `timers/plugin.py:165-169` and the tasks queue watcher
     (`tasks/plugin.py:502-506`) have **no try/except**: one exception ends that loop for the
     whole session (no alarms, no timers).
8. **No timeout on the worker's Claude calls**; fire-and-forget `ensure_future` calls whose
   exceptions vanish (`tasks/plugin.py:943-944`, `voice/engine.py:198, 880`);
   `save_progress` writes the whole board to SQLite on almost every step, on the voice loop;
   the window's Cancel button can block up to 30 s (`engine.run`).
9. **No way to change a running job** — tools are start/list/result/cancel/show_report
   (`tasks/plugin.py:201-248`).

## 3. Scope

In scope: contracts 4.1–4.7 from the overview; receipts and read-back for Gmail, Calendar,
documents, timers/reminders/alarms, todo, notes; global action journal; approval inbox
(engine, bridge, jobs, protocols, schedules) with a minimal window list; job amendment and
cancellation; resource coordinator; scheduler with catch-up; loop hardening; the benchmark
scenario with mock data; CLAUDE.md corrections for what you touch.

Out of scope (later phases): the new workspace layout (Phase 2 — here only a minimal
"Needs you" list in the existing Activity panel and chat), protocol triggers/branching
(Phase 4), phone delivery (Phase 6), calls (Phase 7), model choice (Phase 3).

## 4. Design

### 4.1 Status model — `core/work.py`
- Add `STATUSES = ("queued","working","waiting","needs_you","verifying","done","partial",
  "failed","cancelled","uncertain")` and `ACTIVE = {"queued","working","waiting","needs_you",
  "verifying"}`. Remove `review` and `incomplete`.
- `Outcome.announcement` must not raise `KeyError` on an unknown status (today it does):
  use `.get(status, "Background task finished.")`.
- One-time migration in the tasks plugin's `setup()`: rows with `review` → `partial` (we
  cannot prove them now), `incomplete` → `partial`.
- Mirror the list once in `ui/web/activity.js` `TASK_STATUS` (:19) and `isOpen` in
  `app.js:244`; add a test that parses `activity.js` and compares with `STATUSES`.

### 4.2 Deliverables and verification — the job contract
When a job starts, the worker's **first** step is a required tool `tasks__set_deliverables`
(add to the worker's own tools beside `update_plan`):
```json
{"deliverables": [
  {"id": "d1", "kind": "email_sent", "what": "Briefing emailed to Alex", "needs_yes": true},
  {"id": "d2", "kind": "file_written", "what": "One-page briefing PDF"},
  {"id": "d3", "kind": "reminder_set", "what": "Reminder tomorrow 09:00 to follow up"}]}
```
- Kinds: `email_sent, email_drafted, event_created, event_changed, event_deleted,
  file_written, reminder_set, timer_set, todo_added, note_saved, answer` (`answer` = a written
  result with no outward effect; verified by being non-empty and cited).
- Each `receipt` a tool returns can name `deliverable` (the worker passes `deliverable: "d2"`
  in tool args; the bridge strips it before calling the tool and attaches it to the receipt).
- When the model stops, status → `verifying`. Our code (not Claude) checks: every
  deliverable has ≥1 receipt with `verified: True` → `done`; some → `partial`; any action
  `unknown` → `uncertain`; none → `failed`. The final report lists each deliverable with ✔/✘
  and its receipt detail. Dependents start only after `done` (change `pump` :521-527); after
  `partial` they wait and the user is asked ("The briefing is ready but the email wasn't sent.
  Start the reminder job anyway?").
- Jobs started before this change (no deliverables): treat as a single `answer` deliverable.

### 4.3 Receipts — `core/plugin.py` + each plugin
- `ToolResult.receipt: dict | str = ""` → keep `str` accepted for old plugins; new helper
  `core/receipts.py`:
  ```python
  def receipt(kind, id, detail, verified) -> dict  # adds "at"
  ```
- Per tool (each change has a test with a fake API):

| Tool | Read-back that sets `verified=True` |
|---|---|
| `google__gmail_send` | keep `sent = ...send(...).execute()`; then `messages.get(id=sent["id"], format="metadata")` and check `SENT` in `labelIds` and `To` matches. Receipt id = message id, detail = "Email to X, subject Y". |
| `google__gmail_draft` (if present) | `drafts.get(id)` |
| calendar add/update/delete | `events.get(eventId)`: exists with the right start/summary; for delete, 404 or `status == "cancelled"`. |
| `documents__*` | write to `name.tmp`, reopen with the matching reader (pypdf / python-docx / openpyxl / python-pptx / PIL for charts / XML parse for SVG), check page/paragraph/sheet count > 0 and that the title text is inside; then rename to final name. On any error delete the tmp file. |
| timers/alarms/reminders | read the row back (as `set_reminder_tool` already does) and return the stored due time in local time. |
| `todo__add`, `notes__*` | read back by id. |

### 4.4 Global action journal — `core/actions.py` (new) + table `actions`
- Schema in `core/db.py`:
  ```sql
  CREATE TABLE IF NOT EXISTS actions(
    id INTEGER PRIMARY KEY, key TEXT UNIQUE, origin TEXT, request_id TEXT, job_id INTEGER,
    tool TEXT, args_hash TEXT, state TEXT, receipt TEXT, started REAL, finished REAL, error TEXT);
  ```
- `key = sha256(f"{origin}|{job_id or request_id}|{tool}|{canonical_json(args)}")`.
- `async def run_once(key, tool, args, run, check=None) -> ToolResult`:
  1. Row exists and `done` → return the stored receipt, content "Already done earlier: …".
  2. Row `running` or `unknown` → if the tool has `check`, call it (e.g. Gmail: search
     `in:sent to:X subject:"Y" newer_than:1d`); found → mark `done` with that receipt; not
     found → ask the user ("I'm not sure the email to Alex went out. Send it again?").
     Without `check` → `uncertain`, ask the user.
  3. Else insert `running`, run, then `done` with the receipt / `failed` with the error.
- Every `"confirm"` tool goes through `run_once`: the voice bridge
  (`brain/tool_bridge.py:129-190`, after the yes), the tasks worker (replace its private
  journal writes but keep its rules), protocols, schedules. Safe tools do not.
- **Timeouts for outward actions:** in `run_tool`, tools with `risk == "confirm"` get no
  `wait_for` cancellation that leaves a thread running. Instead: wait up to 25 s; if still
  running, mark the action `unknown`, return "Still sending — I'll tell you when it's
  confirmed", and let the thread finish; its completion updates the row and publishes
  `"announce"`. Never say "try again" for an outward action.
- Add `Tool.check: Callable | None` to `core/plugin.py` (optional, used only by step 2).

### 4.5 Approval inbox — `core/approvals.py` (new) + table `approvals`
- Schema exactly as overview 4.4. `Approvals` class with:
  `open(request_id, job_id, source, tool, summary, preview, target, expires_in, on_yes,
  on_no) -> id`, `answer(id, yes, via)`, `cancel_for_job(job_id)`, `expire_due()`,
  `open_list()`, `find(words) -> id | None`.
- `on_no` is called for **no, expired and cancelled**. No path may leave a caller waiting.
- `ConfirmGate` (`brain/confirm.py`) becomes a thin layer over `Approvals` for the voice
  turn: the most recent open approval from **this** conversation is the one a bare "yes" or
  "no" answers. Others stay open.
- Answering by voice: "approve the dentist one", "yes to the email", "no to the file
  cleanup", "what's waiting for me?". `find()` matches words against `summary` (simple word
  overlap, no LLM). Ambiguous → Jarvis lists them ("Two things are waiting: the email to Alex
  and moving 12 files. Which one?").
- Unrelated speech no longer declines a waiting approval (today `pipeline.py:176-185`); it
  passes through to Claude. A bare yes/no still answers the latest one.
- "Cancel the job" / "stop the research" while an approval is open → cancel the job (which
  cancels its approvals). Add a cancel pattern checked **before** the no-pattern.
- Bus topic `"approvals"`: the full open list after every change → `ui/app.py` forwards to
  the page as event `approvals`. Minimal UI in this phase: the existing `#confirm` card
  shows the newest; a "N waiting" chip opens a list in the Activity panel with Yes / No per
  row. The page's own 60 s timer is removed: the server's `expires` is the only truth.
- `initial_state()` (`ui/app.py:727-748`) includes `approvals` and `jobs` so a reload shows
  them.
- Every answer is written to `tool_calls` with status `approved` / `declined` / `expired`.
- Private mode: approvals from background sources stay open (not declined) and are shown
  after private mode ends.

### 4.6 Changing and cancelling a running job
- New worker-facing mechanism: a per-job inbox `tasks.inbox` (JSON list) persisted with
  the checkpoint. In `solve()` before each `messages.append` (~L852-855) drain the inbox
  into a user-role note:
  `<user_update>The user changed the request: "make it Cluj, under €100"</user_update>`.
- New voice tool `tasks__change(job, instruction)` ("safe"): finds the job by number or words,
  appends to its inbox, replies "Changed: hotels in Cluj under €100." The worker's system
  prompt says: apply the change, redo only the affected steps, and update deliverables.
- `tasks__cancel` already exists: make it (a) cancel the job's open approvals, (b) mark
  `running` actions as `unknown` and check them, (c) report what was already done ("I had
  already saved the PDF; I didn't send the email").
- Make the window's Cancel non-blocking (schedule it, return at once).

### 4.7 Resource coordinator — `core/resources.py` (new)
- Plain module, an `asyncio.Lock` per named resource created on demand.
  `hold(name, owner)` async context manager; `holder(name)` for the UI ("waiting for your
  mouse — used by protocol 'Morning'").
- Tasks: replace the shared lock + `reserve()`; map tools → resources:
  `computer__*`, `windows-mcp` Click/Type, `protocols` click/type/keys → `hands`;
  `hidden_browser__*` → `browser:<job_id>`; calendar writes → `calendar`;
  everything else → none. Hold **only around the call**, never across an approval wait.
- A job that waits for a resource shows status `waiting` with the reason.
- Protocols take `hands` for each click/type/keys step.

### 4.8 Scheduler — `core/schedule.py` (new) + tables `schedules` (moved), `missed_runs`
- Pure functions first (easy to test with a fake clock):
  `next_due(schedule, after)`, `missed(schedule, last_run, now) -> list[datetime]`.
- A single loop in the plugin manager or engine (30 s tick **and** on Windows resume —
  listen for `WM_POWERBROADCAST`/`PBT_APMRESUMEAUTOMATIC` in the UI thread, or detect a
  wall-clock jump > 90 s between ticks, which is simpler and enough) calls `missed()`.
- Policies from section 0. `last_run` set **after** successful delivery. Failures retry with
  backoff 30 s, 2 min, 10 min, then `failed` and the user is told once.
- One message per wake-up summarising what was missed and what was done.
- Times are stored as UTC with the IANA zone name; show local.
- Routines and the tasks plugin's scheduled jobs move onto it. Morning and timers keep
  their own Windows wake tasks (they already work) but use `missed()` for the "missed while
  asleep" message.

### 4.9 Loop hardening
- New helper `core/loops.py` `def keep_running(name, coro_fn, every)`: runs forever, catches
  and logs exceptions, backs off, never dies. Use it for morning, timers, tasks queue,
  routines, watchers.
- Replace bare `asyncio.ensure_future(...)` with a helper that logs exceptions
  (`core/loops.py` `spawn(coro, name)`).
- Worker Claude calls: `asyncio.wait_for(..., 180)`; on timeout retry once, then `failed`
  with a clear reason.
- `save_progress`: write the board only when it changed (hash) and run the write with
  `asyncio.to_thread`.

### 4.10 Engine restart keeps the conversation (small, but here because it breaks trust)
Overview bug 1: after `_restart` → `build_brain`, set `claude_knows = None` so the next turn
sends the recall of the open conversation (`ui/app.py:755-758, 817-818`). Also: Save settings
restarts the engine only when a setting that needs it changed (keep a set
`NEEDS_RESTART = {...}` in `ui/app.py`).

## 5. Slices (build and ship in this order)

Each slice: tests first or alongside, full suite green, PLAN.md note, ship.

1. **Contracts + statuses.** `core/work.py` statuses, migration, `Outcome` fix, UI mirror +
   test. `core/receipts.py`. `documentation/contracts.md` if anything changed.
2. **Receipts with read-back** for Gmail, Calendar, documents (tmp-then-rename), timers,
   reminders, alarms, todo, notes. Fake-API tests for each, including "API says OK but
   read-back fails → `verified: False`".
3. **Approval inbox** (`core/approvals.py`, gate on top, engine `_ask_yes` uses it, protocols
   pass `declined`, expiry always reaches the caller, cancel-before-no pattern, voice
   selection by words, bus + minimal UI list, `initial_state`).
4. **Global action journal + safe timeouts** (`core/actions.py`, `Tool.check`, Gmail
   `check`, bridge/tasks/protocols use `run_once`, no "try again" for outward actions).
5. **Deliverables + verifying** in the tasks worker; `pump` waits for `done`; final
   report with ✔/✘; job amendment inbox + `tasks__change`; cancel reports what was done.
6. **Scheduler + catch-up + loop hardening** (`core/schedule.py`, `core/loops.py`, wake
   detection, missed-run summary, retry limits).
7. **Resource coordinator** and removal of the job-long lock; protocols use `hands`.
8. **Engine restart recall** (4.10) and the benchmark (section 6).

## 6. Acceptance benchmark (automated, mock data, must pass)

`tests/test_benchmark_briefing.py`, using scripted Claude replies (`tasks_with()` helper in
`tests/test_first_plugins.py` shows how: replace `plugin.client.beta.messages.create`),
a fake Gmail (messages, send, get, search), fake calendar, real documents in `tmp_path`,
real timers with a fake clock.

Request: *"Review my important emails, prepare a one-page briefing, draft a reply to Alex,
send me the briefing by email and remind me tomorrow at 9 if I haven't replied."*

Must show:
1. Deliverables set first (5 items).
2. PDF written, reopened, contains the title → receipt verified.
3. Draft created and read back.
4. Email send opens an approval; a second approval (from another job) opens at the same
   time; **both** are listed; answering "yes to the email" sends only that one.
5. Restart simulated **between** "send started" and "send finished" (kill the job task,
   start a new plugin instance on the same database): resume finds the action `unknown`,
   calls `check`, finds the sent mail, marks `done` — **exactly one** send in the fake.
6. Reminder stored and read back for tomorrow 09:00 local.
7. Final status `done`; final report lists 5 ✔.
8. Variant: user says "cancel the briefing job" while the email approval is open → job
   cancelled, approval cancelled, report says the PDF and draft exist, nothing sent.
9. Variant: Gmail read-back fails → status `partial`, report says which item is unproven.

Plus these scenario tests (smaller, one each): internet drops during a read (job retries
reads only); two jobs want `hands` (second shows `waiting`, then runs); reminder due during
a 4-hour sleep (fake clock jump → delivered late with "missed while asleep"); morning loop
handler raises once (loop survives, next alarm rings); approval expires (job is told, status
not stuck); scheduled ask arrives while an approval is open (approval stays open).

## 7. Definition of done

- All slices shipped, full test suite green, benchmark passes.
- No `"confirm"` tool can run twice for the same key (grep: every confirm path calls
  `run_once`; a test enumerates all confirm tools and asserts they are routed).
- No path leaves a caller waiting on an approval (test: expire, cancel, private, engine not
  ready, context reset — each calls `on_no`).
- `CLAUDE.md` updated: workers = 2, approval inbox, wait times, action journal, receipts,
  scheduler, statuses. `PLAN.md` has a "Roadmap phase 1" section.
- Manual check the user can do (write it in PLAN.md): start two background jobs that both
  ask for a yes; both appear; approve one by voice by name; restart Jarvis mid-job; the
  Activity panel shows the right states after the restart.

## 8. Risks and traps

- **Do not make a framework.** `core/actions.py`, `core/approvals.py`, `core/resources.py`,
  `core/schedule.py` should each stay under ~200 lines of plain code.
- The worker prompt is cached: changing it changes the cache once; fine.
- Gmail's `messages.get` right after `send` can lag; retry the read-back 3× over ~3 s
  before `verified: False`.
- `pipeline.py` order matters (confirm gate first). Keep the pending-action check first in
  `brain/tool_bridge.py` (CLAUDE.md security rule). Run `tests/test_final_phases.py` after
  every bridge change.
- Windows sleep detection: the wall-clock-jump method is enough; do not add pywin32 message
  loops unless it fails.
- Don't break the Windows-MCP Click/Type `loc` re-check (`brain/window_at.py`).
- Existing tests that assert `review` must be updated, not deleted; keep their intent.
