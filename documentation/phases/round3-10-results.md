# Round 3 / 10 — Owner-controlled models and one safe trial

Built on `round-3` (from main `7f1579a`, desktop 0.9.9). Fake services and invented dollars only: no
provider was asked, no money was spent, nothing was published. Parts A and B are done with what main
has. Part C is **blocked** (below).

## Inventory (brief 08 was never handed over, so this is a short read-only one)

The Growth branches are a stack; each contains the ones before it. All are 22 commits behind main and
none is merged. Read with `git show`/`git ls-tree`, never checked out or merged.

| Branch | Adds (in `plugins/growth/` unless said) | On main? |
|---|---|---|
| `feature/growth-phase-1b` | `choices.py` (saved model choices per role, owner-entered prices, history for Revert), `models.py` (draft checks, which connections exist), `policy.py` (may a role run, worst-case cost; `PHASE_LOCK`: simulation only) and a Models card | no |
| `feature/growth-phase-2a` | `learning.py`: keep/undo a correction, word, lesson or instant command; "Waiting for you" and "What changed" cards | no |
| `feature/growth-phase-2b` | `ledger.py` (reserve → sent → settled/uncertain, request ids, copied to `usage` once), `dispatch.py` (one authorized request), `sorter.py`, `clean.py`, `evaluation.py` | no |
| `feature/growth-phase-3` | the Workshop: `workshop.py`, `runner.py` (Docker, `--network none`, `--read-only`, no caps, user 65534, CPU/memory/time limits), `patches.py`, `review.py` | no |
| `feature/growth-phase-4` | `promotion.py`, `publisher.py`, `measurement.py`: keep an exact patch, follow it to a release, measure it | no |
| `feature/growth-phase-5` | `remote.py` and the top-level `workshop_worker/` package: tests of one packaged attempt on a worker of the owner's own, "rehearsed only" | no |
| `feature/growth-phase-6` | `scout.py`, `skills.py`, `skill_match.py`, `skill_spec.py`, `catalog.json`: skill ideas from a public catalog | no |
| `feature/growth-phase-7a` | a hub design document on top of phase 4 (no worker, no skills) | no |

Main's Growth is six files: `ideas.py`, `plugin.py`, `purse.py`, `report.py`, `watcher.py`,
`plugin.json`. It is a local watcher with a daily and a monthly cap and one bounded price check
(`purse.check`). **There is no Workshop on main**, verified or not: no `workshop.py`, no `runner.py`,
no sandbox, no worker.

Nothing was ported from the branches. Their ledger and policy are larger than this brief needs and
were written against an older main; when a branch is rebased, its `ledger.py` should replace the
`holds` table added here (same statuses, plus request ids), not sit beside it.

## A — the owner's decision

New: `plugins/growth/models.py`, a "Models and spending" block at the end of the Growth room
(`ui/web/growth.js` `modelsCard`), three room actions (`model`, `try`, `resolve` in `ui/growth.py`).

One Growth job could use a model: **Group recurring problems** (today done by plain rules). Its bounds
belong to the job: at most 6,000 tokens in, 800 out, 2 tries, text only.

| Choice | Provider and model | Where | Data sent | Price source | Worst case for one job | State on main |
|---|---|---|---|---|---|---|
| Local rules only | none | this PC | nothing | none: no provider is asked | $0 | **in use** (the default) |
| On this computer | a service from Settings › AI whose address is this PC, exact model | this PC, address checked at every run | stays on this PC | none | $0 | can be chosen; no Growth step uses a model in this build |
| Free online | none verified | online | group names, up to 3 sentences each | not verified | unknown | **cannot be chosen**: nothing verifies a zero price; a typed $0 or a trial is not proof |
| Paid online | Claude Haiku 5.5 / Sonnet 5.6 / Opus 5.6, or a service with both prices filled in | online | group names, up to 3 sentences each | Jarvis's price list (an estimate) / the prices you typed | Haiku $0.002, Sonnet $0.04, Opus $0.08; others from their prices | decision can be saved with a per-job maximum; **never runs**: `REMOTE_ENABLED = False` |

Blocked reasons, as the room says them (`models.WHY`): Growth is off · online work is switched off in
this build · no verified free route · the service is no longer in Settings (nothing else is used in its
place) · its address or model changed since you chose (choose again) · its address is not this PC ·
"auto" lets the service pick, also a paid one · no API key · no known price · say the most one job may
cost · offline · the daily spending limit is reached.

- A choice names one provider and one exact model, with a mark of provider, model and local/online.
  When that changes, the job is refused until the owner decides again. There is no fallback.
- Growth's choice lives in Growth's own store (`choices`). It never reads or writes `brain`,
  `jobs_brain` or any voice setting (tested: the settings are identical before and after).
- A key is only ever asked for as yes/no (`has_key`); the room gets no key, address or prompt.
- "Try with an invented example" shows what would be sent, to whom and the most it could cost. It
  sends nothing (tested with the network refusing to connect).
- A choice that isn't the rules is asked once more before saving: screenshot
  `round3-10/models-confirmation.png`.

## B — the limits

No second ledger of charges: the `usage` table stays the one record. `purse.py` got a `holds` table in
Growth's store for what is promised and not yet known:

`held` → `released` (cancelled before anything was sent) · `settled` (charged, written to `usage`
once) · `unknown` (it may have been charged: counted in full, and no paid job starts until the owner
says what it cost).

`models.permit` is the one door, and looks at everything again instead of trusting the preview:
Growth on → not private / not paused → the saved choice and its route as they are now → key, price,
exact model, online → the ordinary daily limit (`usage.budget_reached`) → the preview's price still
the same and at most 10 minutes old → the job's most ≤ the owner's per-job maximum → Growth's day and
month limits → the hold is written, under one lock.

Ledger in the tests (all invented dollars, `tests/test_growth_models.py`):

| Case | Before | After |
|---|---|---|
| $0.12 left today, two $0.08 jobs at the same moment | today $0.00 | one hold of $0.08, the other refused ("daily Growth limit") |
| That job ends at $0.05 | held $0.08 | usage has one row of $0.05; today $0.05; the unused $0.03 is free once |
| The same end arrives again | — | refused, still one row of $0.05 |
| Exactly $0.07 more, then one millionth | today $0.05 | $0.07 held; the millionth refused |
| Crash: one job had sent nothing, one had sent, one was settled but not written | holds $0.08 / $0.10 / $0.20 | first released, second "unknown" at $0.10, third written once as $0.15; today $0.25; new paid work refused until the owner settles; a second restart changes nothing |
| Owner settles the unknown one at $0.04 | unknown $0.10 | usage $0.15 + $0.04; a second settle is refused |
| Cancel after the request left | held $0.06 | "unknown" at $0.06, not $0 |
| Midnight / first of the month | $0.10 on Apr 30, $0.10 on May 19 | May 20: today $0, month $0.10; a job still running on Jun 1 still counts |
| Price up between preview and run ($10 → $20 per million in) | quote $0.16 | refused: "changed since you looked"; without a quote: $0.28 > the allowed $0.20, refused |
| Zero budget, offline, no key, stale quote, Growth off, private chat, ordinary limit reached | — | each refused, 0 holds, 0 usage rows |
| Service removed while another one is there | choice = Made up | refused ("no longer in Settings"); never Ollama, never the other service |
| Negative, infinite, NaN, text, None, True, 10⁹ as money or token counts | — | refused |

Actual cost of all of the above: $0. Provider requests: 0.

## C — one trial: blocked

There is no Workshop on main, so there is nothing to run a trial in. The one on
`feature/growth-phase-3` and later is unmerged, 22 commits behind main and was never verified against
0.9.9; the brief forbids relaxing the isolation or standing in for it, and porting a sandbox from a
branch was out of scope. Docker itself is installed on this PC (29.5.3), so the blocker is the missing,
unverified Workshop code, not the machine. What a trial still needs before it may be recommended:
phase 3 rebased on main, its isolation tests green there, then failing baseline → passing candidate →
unchanged safety tests → exact diff → stop during work → late result refused → cleanup → Keep and
Withdraw in a throwaway copy.

## Tests

`tests/test_growth_models.py`, 26 passed:

- `test_the_room_shows_every_choice_with_where_it_runs_what_it_sends_and_its_most`
- `test_nothing_unknown_free_or_automatic_becomes_paid` (8 rows)
- `test_amounts_that_are_no_money_are_refused` (7 rows)
- `test_of_two_jobs_racing_for_the_last_twelve_cents_one_starts`
- `test_a_crash_keeps_what_may_have_been_charged`
- `test_a_cancel_that_came_too_late_is_not_a_bill_of_zero`
- `test_midnight_and_the_first_of_the_month`
- `test_a_paid_job_passes_every_door_or_starts_nothing`
- `test_on_this_pc_and_the_rules_need_no_money_and_a_moved_address_is_refused`
- `test_growth_off_stops_new_work_and_keeps_the_decisions`
- `test_growths_choice_never_changes_who_answers_or_speaks`
- `test_trying_a_choice_sends_nothing`
- `test_the_room_asks_before_saving_a_choice_that_is_not_the_rules` (Chromium, takes the screenshot)

Also green: `tests/test_growth.py`, `tests/test_spend_and_route.py`, `tests/test_design.py`,
`tests/test_pages.py`, ruff on the changed files.

## Rolling back

The block in the room is one function (`modelsCard`) and its CSS; removing it leaves `choices`,
`holds` and every `usage` row as they are. Never delete the Growth store to roll back.

## Left open

- The "On this computer" check is the address only (localhost). A program on this PC that relays to a
  cloud is not detected; the room says the address is what is checked.
- Claude's prices are Jarvis's own list, without a date. A provider's prices are what the owner typed.
- `holds` has no request id from a provider, because nothing is sent yet. The branch ledger has one.
