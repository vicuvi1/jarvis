# Final shapes of the shared contracts (written by roadmap phase 1)

Read this before `00-overview.md` section 4: where they differ, this file is what the code does.

## 4.1 Job status
- As in the overview: `core/work.py` `STATUSES`, `ACTIVE`; `ui/web/activity.js` `TASK_STATUS`
  and `OPEN_STATUSES` mirror them (test `test_the_window_knows_every_status`).
- `Work.status` (the window's work card, also for the conversation's own work) uses the same
  list: `working` while it runs, `needs_you` while a yes is open, `cancelled` when the user
  talked over it. Step statuses are separate and unchanged: `running · asking · ok · error · stopped`.
- Two row states live only in the tasks table and are never shown: `recovering` (a job Jarvis
  was closed in the middle of, resumed 20 s after start) and `cancelling`. The tasks plugin
  shows them as `queued` and `working` (`ROW_ONLY` in `plugins/tasks/plugin.py`).
- Migration in the tasks plugin's `setup()`: `review`, `incomplete` → `partial`; `stopped` →
  `failed`; `running` → `recovering` (or `failed` without a checkpoint).
- Until deliverables exist (slice 5) a job that ends cleanly is `done` only when every outward
  action it ran has a verified receipt; otherwise `partial` ("I couldn't check …").

## 4.2 Receipt
- `core/receipts.py` `receipt(kind, id, detail, verified)`. Kinds as the overview, plus
  `alarm_set`. `ToolResult.receipt` is `dict | str`; a plain string (old plugins) counts as not
  verified (`as_receipt`, `detail`).
