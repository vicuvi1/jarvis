# Growth packet 01–13: what was built (version 0.12.0, 2026-12-27)

The packet asked for receipts, an honest room, continuous operation, better discovery, a control centre for
models and tools, disposable candidates, evaluation, versions with a way back, and unattended modes. This is
what exists after 0.12.0, what is only prepared, and what was left out. Nothing here launches a coding tool,
sends code to a model or installs code by itself.

## Works in the app today

| Packet | What you can see or rely on |
|---|---|
| 01 P0 accounting, 02 | One hold and one receipt per transmission. A request that was sent and got no bill stays "unknown" whatever the retry says. The usage row carries the attempt's id and is never written twice. A charge above its hold is written whole and freezes paid Growth work. Old Growth usage rows say their tokens were never recorded. |
| 02 | Every review is a run with numbered events, time worked and time waited apart, files and journeys counted, CSV export, totals by today / week / month and by model, provider, role or build. An interrupted run says the gap is unknown, never work. |
| 01 P1 coverage, 02.6 | Each check is checked now, reused, from the build, skipped, not finished or failed. A broken check ends the review "incomplete". Findings a review could not look at again stay, marked stale. A missing module is a failed check, not a silent skip. |
| 01 P1 new ideas | A model reviewer is asked again when the evidence itself changed (file digests, what was seen, what may be sent), never for unchanged evidence. With nothing new, at most one opinion a week about checks that could not run. |
| 01 P1 scope drift | One source policy for the build manifest and the code check; stylesheets and Android code are now indexed, so a change in them counts as a change. |
| 01 follow-up | A PC that can't report its battery has an unknown battery; the minute timer no longer depends on it. |
| 03, 12 | Growth has Overview, Activity, Versions, Connections. Overview: since your last visit (moves only on "Mark as seen"), the mode picker, what the last review covered, the month's bottom line, "Stop now", and the next 24 hours as a dry run. Activity: runs grouped, expandable receipts, filters, CSV. |
| 04 | A durable job queue with fences; the minute timer uses it for the GitHub watchlist and for "the source changed and stayed changed for ten minutes". "Pause until tomorrow". |
| 05 B, C | Folders Growth may read (Windows' picker, read-only, revocable, "may leave this PC" off). A GitHub watchlist that is off until you switch it on (public release notes, ETags, once a day, license noted, link-only when unknown). |
| 06 | Connections lists every saved model with where it runs, whether a key is saved and how fresh its price list is; a $0 starter profile; "Why this route?" explains for each role what would be used and why each other route is skipped, without sending anything. |
| 07 | "Detect" finds OpenCode, Claude Code, Codex and Antigravity by their version and help text only. All four are hand-off only. |
| 10 | "Fine-tune spacing": one spacing value of the Growth room, staged, approved by your click for that exact digest, switched on by pointer swap with a journal, verified only when the page says it shows it, undone by you or at the second start without that. |
| 11 | Modes Off and Observe. Prepare, Review and Auto are shown and say what they wait for. "Review Jarvis automatically" is Observe and nothing more. |
| 13 | `overview`, `runs`, `receipt`, `connections`, `versions`, `schedule` read models; commands accept `operation_id` and `expected_revision`. |

## Prepared and tested, but started by nothing

- `runtimes.py`: probe, plan (exact argument lists), a bounded JSONL decoder for two schema versions, one-use
  permits, cancel of a process tree. `start` refuses without a verified isolated place, and there is no
  default that runs a real tool. The OpenCode event reader is from memory, not from documentation.
- `candidates.py`, `patches.py`, `runner.py` (the last two ported from `feature/growth-phase-7a`): a worker's
  patch is text, rebuilt against a clean copy and checked by our code; 3 files and 120 lines at most; Docker
  without network or nothing at all.
- `evaluate.py`: an experiment frozen before any edit, paired comparison, verdicts Improved / Equivalent /
  Worse / Inconclusive / Incomparable / Insufficient data, append-only records.
- `routes.py`: `decide` is not on any live path; only `simulate` is used by the room.
- `planner.py`: the kinds quick check, coverage, deep, exploration, candidate and visual are queued by nothing.
- `modes.eligible`: the first Auto rule, never reached because Auto can't be chosen.
- `grants.py`: no check reads a granted folder yet.

## Not built

- A confined worker, an independent promotion controller and a start-up launcher outside Growth (06–11). These
  are the three things Prepare, Review and Auto wait for.
- One lock shared with the official updater; a real restore in a disposable Windows profile.
- The coverage matrix of rotating challenges (05 A) and rule-level adoption / false-positive tracking (05 D).
- Editing assignments and limits in Connections (they are shown; the old "Models and spending" card still edits
  the two reviewers), provider test with a sample, "Remove with impact".
- Before/after slider, voice chart, side-by-side version diff; `growth.compare` as a room action.
- Sound cues, the phone's morning report, start with Windows, tray controls.
- The 72-hour simulated session, the performance measurements of packet 12, 320×568 for the desktop room.
- Refactoring of the four large files (01 P2): nothing was extracted.
- Device sleep is not told apart from "Jarvis closed"; `paused_ms`, `human_wait_ms`, `blocked_ms` exist but
  only queued, active, worker and model time are filled in today.

## Rollback

Growth changes no code. To take back a spacing change: Growth › Versions › Undo, or delete the folder
`data/growth/versions` while Jarvis is closed. To go back to 0.11.1: "go back to the previous version".
The new tables are only added; an older Jarvis ignores them and the new `usage.event` column.
