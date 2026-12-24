# Roadmap phase 2 — Premium workspace UI

> Read `documentation/00-overview.md` and `CLAUDE.md` first. Needs phase 1's statuses
> (overview 4.1), approval inbox (4.4) and `initial_state` additions. If phase 1 isn't
> merged, stop and say so.

## 0. Questions for the user (ask before slice 1, with a mockup)

1. **Default view on start.** Today the big screen (hologram) is the main view: this was
   the user's decision on 2026-12-13 (CLAUDE.md "Big screen"). The review proposes a
   workspace as the default. **Do not change the default without the user's yes.**
   Proposal: show both as mockups; offer setting `start_view = "stage" | "workspace"`.
2. **Accent colour.** The current accent is lime (`--accent` in `style.css` `:root`). The
   review proposes indigo. The user's memory says "Mission glowing dark workspace with The
   eclipse as logo" was decided. Keep the eclipse and dark theme; ask about the accent.
3. **Light theme:** wanted or not? (Default: build the variables, ship dark only, light
   behind a setting.)

Produce the mockups as static HTML in `mockups/` (that folder exists) using the real CSS
variables, and show them to the user before building.

## 1. Goal

Within **5 seconds** of opening Jarvis, the user can see what needs them, what is running,
and what is finished, and can do everything without voice. The hologram stays the visual
identity.

## 2. Current state (verified before the redesign of 2026-12-24; for today's window see design.md)

Sizes (lines): `ui/web/app.js` 1825, `style.css` 1789, `ui/app.py` 1367, `orb.js` 823,
`index.html` 784, `activity.js` 341, `settings.js` 303, `protocols.js` 299, `answer.js` 263,
`stage.js` 232, `everything.js` 128, `spending.js` 76; mini window `ui/mini.py` 182.

- **Window:** `create_window("Jarvis", index.html, js_api=Api(self), 1180x800,
  min_size=(760,560), fullscreen=True)` (`ui/app.py:465-469`). `Api` (L127-414) has ~70
  methods.
- **State to page:** push only. `JarvisApp.send(event)` (L750-762) → queue → thread →
  `evaluate_js("jarvis.onEvent(json)")` (L769-777). Dispatcher `jarvis.onEvent` in `app.js`
  L67-116 (event types: status, privacy, user, assistant, assistant_end, confirm, work,
  board, media, stage, conversation, files, project, …). Polling: Activity 5 s (renders only
  when open), player 3 s forever, dashboard 30 s.
- **Missed state:** `initial_state()` (L727-748) has no engine status, approvals or jobs.
  After a reload, `start_engine` returns early (L685-687) so `lastStatus` stays "loading"
  and talk stays disabled. Events sent before the page is ready are dropped (L773-777).
  The rail's "In the background" lists only jobs that sent a `work` event since page load.
- **Layout:** `nav.rail` (index.html L11-33), main column with `.hero` + eclipse, `.start`,
  `#things`, `#protocols`, `#everything`, `main#chat` with a single `#confirm`
  alertdialog (L182-190), ask bar (L209-219). Eight `aside.panel`s opened by `openPanel`
  (`settings.js` L128). Stage `#stage` (L700-742), hologram `#holo` (L745-760), board.
- **Script order:** answer, stage, settings, activity, spending, orb, app, protocols,
  everything (index.html L774-782). CLAUDE.md lists fewer: update it.
- **Theme:** one dark `:root` (L7-47), no light theme. Reduced motion handled globally
  (L1214-1217) and in orb.js.
- **Accessibility gaps:** `#talk` has pointer handlers only (`app.js` L1583-1589) — Enter or
  Space do nothing. Panels are not `role=dialog`, no focus move/trap/return
  (`closePanels`, settings.js L133-137). Confirm card doesn't take focus. Several asides lack
  `aria-labelledby`. Drawers (`openDrawer`, stage.js L62-68) don't move focus.
- **Rule breaks:** `orb.js` keeps an 18 fps rAF loop while the page rests (L752-754).
  `stageSay` splits only on `\n---` (stage.js L51) while `splitReply` also starts the written
  part at tables, headings, lists and code (answer.js L4, L11) → a list can show on the
  big-screen line.
- **Missing pages:** Calendar, Calls (later), a unified Tasks view, Memory page (only
  "About me" panel). Mini Jarvis shows no background jobs.
- **Tests:** no JS/DOM tests. Python tests check pywebview name clashes
  (`tests/test_desktop_app.py:548-558`) and shared top-level names (L561-571).

## 3. Scope

In: new workspace layout (left nav, centre, right rail), state on load, approvals list,
task cards with deliverables, deliverable cards (Preview / Open / Revise), Calendar page
(read-only day/week from the Google plugin), Memory page (list from the memory plugin, with
forget/correct), keyboard and screen-reader basics, theme variables (+ optional light),
compact mode = Mini Jarvis showing jobs and approvals, fixing orb rest and stage split, a
small JS test harness.

Out: Calls page content (Phase 7 fills it; add the nav entry hidden behind a flag), mobile
(Phase 6), memory provenance fields (Phase 3 adds them; the page shows what exists).

## 4. Design

### 4.1 Layout (workspace view)
```
┌──────────────────────────────────────────────────────────────────┐
│ ◉ Jarvis            ● Ready            [Private] [Stage] [⚙]      │
├────────────┬──────────────────────────────────┬──────────────────┤
│ Home       │ Good morning, Victor.            │ NEEDS YOU (2)    │
│ Chat       │ 2 decisions · meeting at 14:00   │  Email to Alex ▸ │
│ Tasks   3  │ ┌ University briefing ─────────┐ │  Move 12 files ▸ │
│ Projects   │ │ Verifying · 4/5 ✔  ████████░ │ │ WORKING (1)      │
│ Calendar   │ └──────────────────────────────┘ │  Laptop research │
│ Protocols  │ Briefing.pdf  [Preview][Open]    │ DONE TODAY (3)   │
│ Memory     │              [Revise]            │  Budget.xlsx     │
│ ───────    │ ┌──────────────────────────────┐ │  Meeting notes   │
│ Recent …   │ │ Ask Jarvis…            + 🎙 │ │                  │
└────────────┴──────────────────────────────────┴──────────────────┘
```
- Build on the existing `nav.rail` and `main#chat`; do not rewrite the page from scratch.
  Each new area is a section in `index.html` and a **new script file** (e.g. `workspace.js`,
  `rail.js`, `calendar.js`, `memory.js`) loaded before `app.js`, following the rule
  "event bindings that use app.js helpers stay in app.js".
- Right rail is driven by two events: `approvals` (phase 1) and `jobs` (new: full job
  list after any job change, from `tasks.overview()`). No polling for these.
- Centre "Home": greeting + one-line summary computed in Python (count of approvals,
  running jobs, next calendar event), task cards (`workCard` already exists, app.js
  L272-305: extend with deliverables ✔/✘ and status colours), deliverables from today,
  the ask bar.
- Chat: the current conversation view (unchanged behaviour).
- Tasks: all jobs grouped by status, filter, Cancel / Change / Retry, report button.
- Projects: existing projects plugin data.
- Calendar: today + 7 days, read-only, from the Google plugin's safe list tool
  (call through a new `Api.calendar(days)` method).
- Memory: list of facts, people, lessons, with Forget / Edit (edit asks yes, as the tools
  do today).
- Protocols: existing page, moved into the nav.

### 4.2 Modes
| Mode | What | Built from |
|---|---|---|
| Stage (voice) | today's big screen with hologram; add a small NEEDS YOU badge | `stage.js` |
| Workspace | section 4.1 | new |
| Compact | Mini Jarvis + one line per open approval / running job | `ui/mini.py`, `mini.js` (add `approvals`, `jobs` to its event list L22) |
| Mobile | Phase 6 | — |
F11 / the Stage button switch Stage ↔ Workspace. Setting `start_view`.

### 4.3 State on load (must fix first)
`initial_state()` adds: `status` (engine's current status), `approvals` (open list),
`jobs` (overview), `work` (current conversation's Work snapshot). `start_engine` on a
second `ready()` resends `status` instead of returning silently. The send thread keeps
the last event of each type `status/approvals/jobs` and replays them when the page becomes
ready.

### 4.4 Design language
- Keep: dark background, eclipse/hologram, Segoe UI Variable.
- Spacing scale `--space-1..6` (4, 8, 12, 16, 24, 32 px); radius scale; body text 15 px
  min, line-height 1.5; status colours as variables (`--st-working`, `--st-needs-you`,
  `--st-done`, `--st-failed`, `--st-uncertain`) with contrast ≥ 4.5:1 checked by a test
  that parses `:root`.
- Theme: all colours via variables; `[data-theme="light"]` block overriding them; setting
  `theme`.
- Motion: only on state change (≤ 200 ms). Nothing loops while idle.

### 4.5 Accessibility (must)
- `#talk`: `role="button"`, `tabindex=0`, Enter/Space start/stop like the pointer.
- Panels and drawers: `role="dialog"`, `aria-modal`, `aria-labelledby`, focus first control
  on open, trap Tab, Esc closes, focus returns to the opener. One shared helper in
  `settings.js` (where `openPanel` lives).
- Approvals list: each row is a group with Yes/No buttons that say what they approve
  ("Approve: email to Alex").
- Keyboard shortcuts: `g h` home, `g t` tasks, `g c` chat, `?` help overlay; never
  conflict with typing (ignore when focus is in an input).
- Live regions: one polite region for status, one assertive only for new approvals.

### 4.6 Fixes included
- `orb.js` stops its rAF loop when `body.resting` (and restarts on wake).
- `stageSay` uses `splitReply` from `answer.js` (same rule as `core/replies.py`).
- Stop the forever 3 s player poll when no media session exists (back off to 30 s).

### 4.7 JS tests (new, small)
Add `tests/js/` with plain Node tests (`node --test`, no npm framework) for pure functions:
`splitReply`, status mapping, approval list rendering into a string. Plus a Python test
that `STATUSES` matches `activity.js`. If Node isn't installed, the Python test still runs
and the JS tests are skipped with a clear message. Add a Playwright smoke test only if the
user agrees (it's a bigger dependency) — the hidden_browser plugin already uses Playwright,
so it is installed: a test that loads `index.html` with a stub `pywebview.api` and checks
the rail renders 2 approvals is cheap. Mark it `windows_only`.

## 5. Slices

1. Mockups in `mockups/` (workspace, compact, stage badge) → user picks.
2. State on load + replay + `jobs` event + `start_view` setting.
3. Workspace layout skeleton (nav, centre, rail) with Home + Chat + Tasks.
4. Approvals rail + task cards with deliverables + deliverable cards (Preview opens the file
   with the existing `open_media`/`open_link` safety rules; Revise sends "Revise <file>:"
   into the ask box).
5. Calendar and Memory pages.
6. Accessibility pass (4.5) + theme variables (+ light if wanted).
7. Compact mode jobs/approvals; orb rest fix; stage split fix; player poll back-off.
8. JS tests; CLAUDE.md UI section updated (script order, views).

## 6. Acceptance

- Open the app with one job working, one finished, two approvals open: a person who has
  never seen it names all three groups within 5 s (ask the user to try; record the result in
  PLAN.md).
- Reload the page (F5 in dev) mid-job: status, approvals and jobs reappear within 1 s;
  the talk button works.
- Every action in the workspace is reachable by keyboard only (manual checklist in PLAN.md).
- Page rests after 8 s idle: CPU of the WebView process near idle (check Task Manager;
  write the number).
- Tests green, including the name-clash tests.

## 7. Risks

- `app.js` is already 1 825 lines: put new code in new files, don't grow it.
- pywebview globals: test catches clashes; run it.
- Don't touch `.holo-drift`/`.holo-turn` filters/opacity.
- Keep the private-mode rule: `showWork` hides background work in private; the rail must too.
- The big screen is the user's chosen default: never silently replace it.
