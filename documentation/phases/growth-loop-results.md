# Growth: one real improvement end to end (version 0.13.0, 2026-12-27)

Baseline: `main` at 9339c25 (0.12.0). This is what the handoff's 01–04 asked for, what was built, how it was
proven, and what is still not there. Nothing here uses a provider, and Jarvis still never applies a candidate.

## 01 · Changed files start honest unattended reviews

Reproduced first: `GrowthPlugin.pc_facts` combined Git's short commit with one "dirty" mark and ignored
untracked files, so two edits and a new file gave the same value and the wait never started again.

- `plugins/growth/source_watch.py`: a fingerprint of every file the code check would read (same policy, sizes and
  private names), path and content hash, sorted. Untracked, removed and renamed files, stylesheets and Kotlin count.
  A file whose size and time did not change keeps its hash; before a review is started everything is hashed again.
- Observed and reviewed fingerprints are kept apart. An unfinished look is "unknown" and changes nothing known.
  Only the minute timer moves them; the schedule preview and the overview only read.
- A change is one stretch of the source staying the same (the planner job's period), so going back to an earlier
  state that was not the reviewed one is looked at again. A review that could not finish starts the wait again.
- `center.tick` became `plan` (with the lock), `carry_out` (without it: GitHub is read outside the lock, and Stop,
  private chat and a changed decision are asked between two requests) and `finished`. A job queued before a crash,
  or whose lease ran out, is claimed like any other. The watchlist job is no longer queued while the watchlist is off.
- `pc_facts`: `online` (is an adapter up; nothing is sent), `locked` (asked of Windows; unknown counts as locked),
  `active_ms_today` (from the receipts) and `new_evidence` (a finding newer than the last request to a model)
  replace the four constants.
- Overview shows the timer's last sign of life, the watched source, the next real dispatch and why it waits.

Proof: `tests/test_growth_source_change.py` drives the real `GrowthPlugin.tick` on a pretend clock over a real
folder: three different fingerprints at t=60, 500, 550; nothing at 1149; the job at 1150; exactly one review at
the next tick; none afterwards; an edit after the review without a commit; back to an earlier state; a restart in
the middle of the wait; private files; battery, speech, private chat; an unfinished look; a job left queued by a
crash and one with an expired lease; a preview that moves nothing.

## 02 · Growth has eyes

- `plugins/growth/screens.py` runs `scripts/review_journeys.py --offline` in a process of its own, on a copy of
  the source (what a build would carry plus the two page folders), with its own empty settings and temp folders,
  no key in its environment, and a browser whose requests end at a dead proxy. What comes back is JSON, checked
  field by field. It is a separate process with an empty profile, not a sandbox: what runs is the owner's own
  source. On Windows the real `USERPROFILE` name has to stay, or Microsoft Edge does not start.
- Overview always says "N code checks · K of 4 screens tested", with the reason when K is less than four, and
  whether it was this PC or the build that walked them.
- A walk that broke or ran out of time is "failed": no pass, and nothing found before is cleared. The same source
  is walked once per area and reused until a file changes or the owner asks for a recheck.
- The installed app has no browser driver: it says so and uses the build's evidence when that matches.

Measured on this PC (source, Edge driven by Playwright; `scripts/growth_live_check.py`, receipts in
`growth-packet/live-check-receipts.json`): one review of this checkout on an empty profile inspected 703 files, ran
5 code rules, walked 4 of 4 screens and asked no model, in 57 s of work (the walk alone is about 31 s when the PC
is quiet). The same review eight days later with nothing changed: 9 checks reused, no change, 1.8 s. These are
calls of `Watcher.review` on a throwaway profile, not continuous operation of the app.

First proof (`tests/test_growth_screens.py`, a real browser): a throwaway checkout whose phone stylesheet pushes
"End call" off the screen. The journey sees it at 320×568 and 390×844 before; with the candidate's stylesheet
laid over the copy it is gone and nothing new appeared; pictures of both sides are kept. The same journey on the
clean source finds nothing: no issue is made up.

Not done: fixtures for the phone's and the speech settings beyond the four journeys that exist; a daily pick of
one screen test by coverage age (the idle review picks an area by the matrix, not a single screen); the GitHub
watchlist still only records releases, it does not connect a release note to a gap in Jarvis.

## 03 · One worker

- The cancel test that failed on Linux CI is fixed with two fixtures: "stuck" ignores the request to end and a
  closed stdin and says it is ready only after that is set up; "polite" ends itself and its child. Both check
  that the tool and its child are gone, the time bounds, and clean up in `finally`. Run on Windows and in WSL.
- The one worker is the reviewer the owner chose in Models & API keys, and only when it runs on this PC
  (`coordinator.worker`). It goes through the existing `reviewer.transmit`: one permit and one receipt per
  request, requested and answered model, tokens as reported or "not reported", and a late answer is dropped while
  its cost stays true. `REMOTE_ENABLED` is unchanged.
- A worker counts only after that exact model answered a request from Growth on this PC (read from the receipts).
- OpenCode, Claude Code, Codex and Antigravity stay hand-off only. OpenCode is not installed on this PC and no
  run was authorised, so its event reader is still unverified and nothing starts it. That is the precise blocker.

Not done: an OpenCode adapter proven against a real, authorised run; proof that a CLI worker cannot reach other
projects, credentials or plug-ins (there is no confinement for a CLI on Windows here, so none is started).

## 04 · Proposals connected to evidence and history

- `plugins/growth/coordinator.py` is started by the planner job "candidate" and by nothing else, from the mode
  Prepare on. It picks one verified finding that was not prepared before, hands the worker its one door, and
  writes the receipt: queued, claimed, inspecting, proposed, preparing, evaluating, waiting for your decision.
- `plugins/growth/prepare.py`: the experiment is frozen before the worker is asked; the patch is text, checked
  against a one-use permit and rebuilt by Jarvis against a clean copy of the commit; the user's checkout is never
  written. A stylesheet candidate (one existing `.css` of the pages, no `url(`, `@import` or address) is judged by
  walking the same journeys before and after; a Python candidate by pytest in Docker with the owner's exact image.
  A candidate that does not help is kept as a failed experiment with its receipt. One finding is prepared once.
- The room's inspector shows the symptom, the diff, who drafted it, the checks and the pictures before and after.
  "Export as a patch" writes it to Documents › Jarvis › Growth patches; "No" means never again. There is no Apply.
- The spacing pack: approval is bound to the exact digest, parent and decisions; `promotion.py` is the only caller
  of `versions.activate`; the page verifies it; the start-up check or the tray undoes it.
- Auto is not unlocked by a constant. `coordinator.facts` works out what each mode needs: a place to try a
  candidate, a worker that has answered here, the start-up check, and for Auto three ready candidates over a week,
  an undo the owner saw and no unknown cost. On this PC today Prepare needs a local model chosen as reviewer.

Proof: `tests/test_growth_loop.py` (real browser, real Git, a stand-in worker): the minute timer finds the seeded
defect, one candidate becomes ready, the worker was asked once and no path of this PC was sent, the receipt has
the seven steps and one settled request at $0, the overview says a candidate is ready, nine more minutes and a
restart make nothing twice, the export writes two files, the checkout is untouched. A second test: a patch that
does not help ends as a failed experiment and is not tried again the next minute.
`tests/test_growth_72_hours.py` drives the real minute timer for 72 simulated hours (3,780 ticks and a nine-hour
sleep) with no chat and no approval: speech and a call hold everything back; a lost network holds only what needs
it; the worker's account going away and a used-up quota make no request and no retry storm; a good candidate ends
ready and a mixed one as a failed experiment; a spacing change that never reported is undone at the second start,
Auto is frozen and the overview says so; Stop holds the very next step; Auto and a promotion "by rule" are refused
every day. It ended with 5 reviews, 4 candidates (2 ready, 2 failed), 3 requests to the worker, 8 jobs, 81 receipt
lines, 1.6 s worked and $0.00; the timeline is in `growth-packet/72-hours-timeline.json`. It found one real defect,
now fixed: after Stop, a review that came due still started.

## Also built (from the list of what 0.12.0 left out)

- The start-up check outside Growth (`core/growth_start.py`), `--no-growth-changes`, the tray's Growth menu
  (status, last run, Pause until tomorrow, Stop now, Undo), one lock with the updater (`core/change_lock.py`).
- The coverage matrix of eleven areas (six have no check yet and say so) and rule-level tracking.
- Opt-in sound cues; a read-only Growth report on the phone with "Pause until tomorrow" behind the PIN.
- Pause until tomorrow now also holds back the reviews.

## Still not built or not proven

- No screen recording: there is no way to record the running window from here. The page tests' screenshots are in
  `documentation/phases/growth-packet/`, and the receipts above are from real runs of the code, not from the
  packaged app.
- One real awake idle session of the running app: not run. The 72 hours are simulated.
- A restore in a disposable Windows profile; the packaged 0.13.0 was not started by hand.
- Refactoring of the four large files; device sleep told apart from "Jarvis closed" in a receipt.
- Review mode adds nothing over Prepare yet except what it waits for: both end at "read it and export it".

## Rollback

Growth changes no code. A spacing change: Growth › Versions › Undo, the tray's "Undo Growth's last change", or
start Jarvis with `--no-growth-changes`. Back to 0.12.0: "go back to the previous version". New tables are only
added.
