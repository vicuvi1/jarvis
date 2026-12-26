# 03 — simple commands stay local, one meaning of "spent today" (2026-12-26)

Start: `5890473` (speed 01 and voice 02 on top of v0.9.8 `a50f7c9`). Linux, temporary
databases, invented amounts, no paid call. No Growth 1B/2B work was available to reconcile
with (those branches are not in the repository); main's Growth makes no AI call.

## 1. Timer questions (done in speed 01, not repeated)

| | Before 01 | Now |
|---|---|---|
| Unchanged exam, 137 sentences | 135 routes, 65/67 targets, 0 false actions | 137, 67/67, 0 false actions |
| TLE01, TLE04 | AI | instant, `timers.list_intent` |
| 7 new wordings / 9 new near misses (`tests/test_timer_status_route.py`) | — | 7 local / 9 not caught; no timer row changed, 0 model calls |

The exam itself was not edited. There is no second hidden holdout: the 16 new sentences were
written with the patterns in view, so they show the families work, not how well they generalise.

## 2. Who answers

- Order of the choice (`brain/intelligence.py` `choose`), unchanged: instant commands never
  reach it; "think harder"/"maximum" → Opus unless the limit is reached; research → a background
  job; careful reasoning → Sonnet in Automatic with a limit that is on; else Haiku. A provider of
  the user's own answers everything instead (`OtherLLM`); jobs follow `jobs_brain`.
- **Changed:** a saved `brain` or `jobs_brain` that names a provider which isn't in the list
  (a settings file from another PC, a list edited by hand) used to mean Claude, silently.
  Now nobody answers in its place: the window shows "The AI service that was chosen to answer
  isn't set up on this PC. Pick who answers in Settings, AI.", the engine doesn't start, the
  hub answers with that sentence, and a background task fails with it.
- Unchanged on purpose: removing a provider with the window's own button still switches to
  Claude and the list returned says so. Say if that should ask first.
- Not done: a per-answer "what an override would do" line beyond the existing cost line and
  `why`; any benchmark of real providers (needs paid calls and the owner's keys).

## 3. Spending

`core/usage.py` `spent_today(db)` is now the one total that counts for the daily limit:
today's priced calls from local midnight, without Growth's. `budget_reached` (paid jobs pause)
and the model choice (`choose`) both use it. Before, the model choice counted Growth too.

| Case (invented rows) | Before | Now |
|---|---|---|
| R04: only Growth, $6.10, limit $6 | jobs not paused, but "think harder" refused (spent 6.1) | ordinary spend 0: nothing paused or refused |
| Ordinary $6.10 (voice 4.00 + tasks 2.10) | paused | paused, upgrades refused |
| Both together | — | limit sees 6.10; the Spending panel's total shows 12.20 |
| Ordinary spending vs Growth's own limits | separate | separate (`purse.balance` sees 0) |
| A call without a price | counts 0 | counts 0 (shown as unpriced in the panel) |
| Limit 0 | no limit | no limit |
| 8 × $0.10 against a $0.80 limit | not reached (0.7999…) | reached |
| A call one second before local midnight | — | not in today |

`core/health.py` ("how is Jarvis doing?") still adds up every source, Growth included.

## 4. Long model waits (looked at, nothing trimmed)

With every plugin loaded (routing harness, Linux) each AI request carries **143 tool
definitions, about 11,500 tokens** (tasks, protocols, documents, memory and system are the
largest). They are in the cached prefix, so they cost little, but they are the largest fixed
part of a request and a likely part of the wait for the first word. Trimming them per question
would need the paid tool-choice check (`scripts/tool_choice.py`) to prove no answer gets worse;
not run. The synthetic route comparison is the one from speed 01: 1,730 ms with a model and a
tool against 851 ms instant, under the same made-up delays.

## Acceptance

- R01 ✔ (137/137, 0 false actions). R02 ✔ for the new sentences, with the limit above.
- R03: a removed/unknown provider gives a blocked state ✔. "A timed-out request never repeats
  an uncertain external write" is the action journal's existing behaviour
  (`tests/test_actions.py`, unchanged, passing); not re-tested here.
- R04 ✔. R05: synthetic only; real latency and cost per provider **not measured**.

## Tests

Fast suite on Linux: 3,566 passed, 40 skipped (Windows-only), 3 deselected. 11 tests are new
(`tests/test_spend_and_route.py`). No existing expectation changed.

## Roll back

- Spending: revert `spent_today`/`budget_reached` in `core/usage.py` and the import in
  `brain/intelligence.py`.
- Missing provider: revert `missing`, `GONE*` in `core/providers.py` and their five uses
  (`ui/app.py`, `voice/engine.py`, `core/hub.py`, `core/plugin_manager.py`, `plugins/tasks/plugin.py`).
- Timer patterns: see `speed-01-results.md`.
