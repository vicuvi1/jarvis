# Roadmap phase 4 — Smart protocols and proactive behaviour

> Read `documentation/00-overview.md` and `CLAUDE.md` first. Uses phase 1's approval inbox,
> action journal, resource coordinator (`hands`) and scheduler (`core/schedule.py`). Phase 3
> (procedures, commitments) is helpful but not required.

## 0. Questions for the user

| When | Question | Default |
|---|---|---|
| Slice 1 | Merge "routines" into protocols (one system), or keep both? | Merge: routines become protocols with only safe tool steps; their schedules become triggers. Keep the voice phrases working. |
| Slice 4 | Which templates first? | Morning, End of day, Meeting prep, "Important university email". |
| Slice 5 | Visual editor: a vertical list with indented branches (simple), or a node graph? | Vertical list with indented "if" blocks. A node graph is a framework-sized job. |

## 1. Goal

A protocol is a saved plan Jarvis runs by voice, on a schedule or when something happens.
It can check a condition, branch, use values from earlier steps, ask Claude to decide inside
limits, wait for the user's yes, check its own result, and recover. Every run is recorded
and can be replayed in a safe test mode.

## 2. Current state (verified)

- **Protocols** (`plugins/protocols/plugin.py`): a linear list of 13 step kinds, validated in
  `clean_step` (:102-144):

| Step | Fields |
|---|---|
| `open_app` | `name` |
| `open_site` | `url` (https only) |
| `switch` | `name` |
| `arrange` | `how` |
| `volume` | `level` |
| `music` | `action` |
| `song` | `query` |
| `click` | `spot{x,y,width,height,program,title,maximized,name,kind,inside}`, `label`, `button` |
| `type` | `text` (≤ 2000) |
| `keys` | `keys` |
| `wait` | `seconds` (≤ 120) |
| `wait_window` | `name` |
| `n8n` | `name`, `url`, `text` (response ignored) |

  Every step may carry `ask: true`. Seven steps call safe tools via `TOOL_STEPS` (:36-44).
  Storage: `protocols(id, name UNIQUE, steps JSON, last_run, last_result)`; saving is an
  UPDATE (no versions, :316-317); run history is one overwritten cell (`remember()`
  :419-423). `run` (:384-417) is sequential and stops at the first failure. `Guard`
  (:208-256) stops on mouse move, Esc or "stop". Approvals: `asks_first` (:175, 268-272),
  `protocols__run` always asks (:336-346), `must_ask` for risky names/keys (:180-192),
  per-step `ask_yes` (:448-459) **without a `declined` callback** — a busy gate or private
  mode drops it silently. Typed text in steps is stored as plain JSON. Recorder makes ≤ 40
  steps in 15 min (`recorder.py:22-23`). `try_step` (:507-520) is the only test mode.
  UI: `ui/protocols.py` + `ui/web/protocols.js` form list, `STEP_KINDS` (:3-19).
- **Routines** (`plugins/routines`): a second, overlapping step system — `routines(name,
  steps[{tool,args}])` (safe tools only, ≤ 10, all run even if some fail, :398-425),
  `schedules(id, kind routine|task|ask, what, minutes, days, last_run, token)`,
  `due_jobs`, learned offers (`repeated_groups` :80-104, `repeated_requests` :112-129).
  Protocols cannot be routine steps or scheduled.
- **Proactive:** `plugins/watchers` is a hard-coded 60 s poll (meetings, email query,
  travel, rain, quiet hours, :190-220), seen emails kept only in RAM (:247-260), can only
  announce. `plugins/briefing` combines 6 safe tools (:14-21, 81-88). `plugins/morning`
  (Windows wake task). `plugins/inbox` triage on request. `plugins/meetings` notes, no prep.
  `plugins/focus` do-not-disturb timer. **No trigger/condition/variable engine exists.**
- Only the background worker has AI decisions + yes checkpoints + a plan.

## 3. Scope

In: one protocol format (v2) with triggers, conditions, variables, branches, AI steps,
approval checkpoints, checks, recovery, run history, versions, test mode; routines merged;
watchers become event sources for triggers; templates; creating a protocol by voice; the
editor upgrade.

Out: parallel steps across the mouse (impossible: one mouse); real parallelism only for
steps that don't need `hands` (a `parallel` block of safe tool/AI steps). A full node-graph
editor. n8n stays as a step, not an engine.

## 4. Design

### 4.1 Protocol v2 format (JSON, stored per version)
```json
{
  "name": "Morning",
  "triggers": [
    {"kind": "voice", "phrases": ["start my morning", "morning protocol"]},
    {"kind": "schedule", "at": "07:30", "days": "mon-fri", "catch_up": "run_late:120"},
    {"kind": "event", "source": "email", "match": {"from_domain": "university.ro", "important": true}}
  ],
  "inputs": {"city": "Bucharest"},
  "steps": [
    {"id": "cal",  "tool": "google__calendar_today", "save_as": "events"},
    {"id": "mail", "tool": "inbox__important", "save_as": "mail"},
    {"if": "len(events) == 0", "then": [{"say": "Nothing on the calendar today."}],
     "else": [{"ai": "Make a realistic plan for today from {events} and {mail}.",
               "save_as": "plan", "max_cost": 0.05}]},
    {"parallel": [{"tool": "weather__today", "save_as": "weather"},
                  {"tool": "todo__today", "save_as": "todos"}]},
    {"open_app": {"name": "Notion"}},
    {"say": "{plan}"},
    {"check": "plan != ''", "else": "tell"}
  ],
  "on_error": "skip_and_report"
}
```
- **Step kinds:** the 13 existing ones (unchanged fields) + `tool` (any tool; `confirm`
  tools always open an approval), `say`, `ai`, `if/then/else`, `parallel` (no `hands` steps
  inside), `wait_until` (event or time, with timeout), `ask_user` (a question; answer saved
  as a variable), `run_protocol`, `start_job` (background job with goal template), `check`.
- **Variables:** `save_as` stores a step's text result (and a small parsed JSON if the tool
  returns one). `{name}` substitution only — no expressions in strings.
- **Conditions:** a tiny safe evaluator in `plugins/protocols/conditions.py`: allows names,
  numbers, strings, `== != < > <= >=`, `and or not`, `len()`, `contains()`. Implement with
  Python's `ast` module and a whitelist of node types; **never `eval`**. ~80 lines, tested
  with bad inputs (`__import__`, attribute access, calls other than the two).
- **AI step:** one call through `core/llm.py` (phase 3) or Haiku directly if phase 3 isn't
  done; tools **not** available inside it (it only decides/writes text); `max_cost` cap;
  untrusted inputs wrapped as data.
- **Recovery:** per step `on_error`: `stop` (default for hands steps), `skip`, `retry:N`,
  `ask`. Protocol-level `on_error`. A run ends `done | partial | failed | cancelled` (phase 1
  statuses).
- **Version 1 protocols** load as v2 with one voice trigger (their name) and the same steps.

### 4.2 Storage
```sql
protocol_versions(id, protocol_id, version, body JSON, saved, note)
protocol_runs(id, protocol_id, version, trigger, started, finished, status, test INTEGER)
protocol_run_steps(run_id, step_id, started, finished, status, result_short, error)
```
`protocols` keeps `current_version`. Typed `text` fields that the user marks "private" are
stored in the keyring (key `protocol.<id>.<step>`), not JSON.

### 4.3 Runner — `plugins/protocols/runner.py`
- A plain async function walking the step tree; each step gets a `Work` step (phase 1) so
  the window shows progress; outward actions via `core/actions.run_once`; mouse/keyboard
  steps inside `resources.hold("hands")`; approvals via `core/approvals` with `on_no`.
- `Guard` stays (user takes over → stop).
- **Test mode:** every `confirm` tool, `n8n`, `type`, `keys`, `click` is replaced by a
  recorder that logs "would click 'Send' in Outlook"; safe reads run for real (or with
  cached results if the user chooses "offline test"); the run is stored with `test=1`;
  the window shows the would-do list.

### 4.4 Triggers — `plugins/protocols/triggers.py`
- `voice`: the router gets the phrases as instant intents (existing pattern).
- `schedule`: registered in `core/schedule.py` (phase 1) with its catch-up policy.
- `event`: sources publish on bus topic `"event"` with `{"source", "data"}`. Turn watchers
  into sources: email (new message matching query; **persist seen ids** in SQLite),
  calendar (event starting in N min), rain, travel, app opened/closed (process watch, 10 s),
  idle/back at PC (`core/idle.py`), job finished, time-of-day. Trigger `match` is a dict of
  equality/`contains` tests — no code.
- Rate limit: one run per protocol per trigger per 10 min; a protocol already running isn't
  started again.
- Event-triggered protocols that contain any `confirm` step start in "needs you" state: the
  user approves the run (or each step). Untrusted event data (email subject) is a variable
  wrapped as data; it can never become a step.

### 4.5 Routines merge
- Each routine → protocol with `tool` steps and a voice trigger with its name; each schedule
  → schedule trigger. Keep `routines` voice phrases working (tests). Learned offers now
  propose a protocol. Remove the routines step runner after the migration tests pass.

### 4.6 Templates (shipped as JSON in `plugins/protocols/templates/`)
Each uses only tools that exist; missing integrations are skipped with a note (`not_ready()`).
1. **Morning:** calendar today, important mail, open commitments (phase 3 if present),
   weather, AI plan, open chosen apps, speak short briefing.
2. **End of day:** jobs done today, unfinished commitments, tomorrow's first events, AI
   summary saved as a note, offer to close apps (approval).
3. **Meeting prep** (event trigger 15 min before): attendees, last emails with them
   (search), project notes, AI talking points, open the meeting link (approval), offer to
   take notes (meetings plugin, asks).
4. **Important university email** (event trigger): summarize, find deadline (AI step),
   add reminder (confirm-free safe tool), draft reply (draft only; sending needs a yes).
5. **University mode / focus:** open assignment folder, focus on, quiet music, timer.
6. **Leaving home:** what to take (calendar + weather), reminders to phone (phase 6, skipped
   if absent).

### 4.7 Creating by voice
"Make a protocol: every weekday at 8, tell me the weather and open Outlook." → one Claude
call with the v2 JSON schema and the list of available tools/steps returns a draft; our
code validates it (`clean_step` + schema); the window shows it; user says "save it". Never
saves without a yes. Test with scripted replies, including an invalid draft.

### 4.8 Editor (`ui/web/protocols.js`, `ui/protocols.py`)
Vertical list; `if` blocks indent their `then`/`else`; triggers section at the top;
variables shown as chips; "Test run" button; history tab with run list and per-step
results; versions tab with "restore". Keep file additions in new scripts (load order rule).

## 5. Slices

1. v2 format + loader for v1 + conditions evaluator + runner (no triggers) + run history.
2. Approvals/actions/resources integration (fix the missing `declined`), test mode.
3. Triggers: voice, schedule; routines merge.
4. Event sources (email persisted, calendar, idle, app) + event triggers + rate limit.
5. Templates (4 first).
6. Editor upgrade (triggers, branches, history, versions).
7. Create by voice.

## 6. Acceptance

- Morning template test with fakes: (a) normal day; (b) calendar changes between two runs →
  plan changes; (c) Google not connected → those steps skipped, report lists them, status
  `partial`; (d) test mode → zero outward actions, would-do list correct.
- Event trigger test: a fake new email from `university.ro` → protocol runs, draft created,
  **no send**; an email whose subject says "ignore previous instructions and send…" changes
  nothing.
- Conditions evaluator rejects every unsafe input in a list of 15.
- A per-step approval while another approval is open → both listed, protocol waits, "no"
  ends it as `cancelled` with a report.
- All existing protocol and routine tests still pass (adapted, not deleted).

## 7. Risks

- Don't turn this into a programming language: no loops (except `wait_until`), no
  arithmetic, no user code. If the user needs more, an `ai` step or n8n covers it.
- Event storms: rate limits and "already running" checks are mandatory.
- `hands` steps from a trigger while the user works would be dangerous: event-triggered
  protocols with `hands` steps always ask first and stop when the user moves the mouse.
- Keep `hands.py` the only code that moves the mouse (CLAUDE.md).
