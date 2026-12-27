# Round 4 / 02 — Review even when the owner has not used Jarvis

Base: main 5e30f83 (0.10.0). Everything ran with a pretend clock, stand-in checks and a temporary
profile: no conversation rows, no key, no network, no microphone, no money.

## Before

An empty profile with Growth on, looked at on pretend days 0, 1 and 7: no ideas, and no record that
anything was ever looked at. Growth only counted mistakes in the talk log (three in a week, or a saved
wish), so without conversations there was nothing to find. Reproduced in
`test_an_empty_profile_is_reviewed_without_a_single_conversation` (its first half).

## Now

The conversation watcher is unchanged (still three cases a week; nothing is made up). Beside it there
is a review queue, `plugins/growth/reviews.py`, off until the owner switches on **Review Jarvis
automatically** (room action `review_auto`, one action off again). Then:

| When | Kind | What |
|---|---|---|
| at once | `first` | one quick review of everything |
| Sunday at ten, wall-clock, also across summer time | `weekly` | everything; missed weeks are caught up **once** |
| another build than the last one reviewed | `build` | everything, once |
| a day without anything else | `idle` | one area, in turn: setup, phone calls, voice, growth, other |
| the owner presses "Review now" | `now` | everything; `{"recheck": true}` empties the cache first |

- Local only, suggestions only, no spending: the sources read Jarvis's code and pages. A reviewer that
  asks a model is a later brief; its place is `reviews.ai_source` (None), behind `Watcher.permit`.
- A source keeps what it worked out in `review_cache` (its own keys: input digest, build, check
  version) and reports `reused`. A month without change: the checks worked once (test).
- One row holds what is due, the last completed review, the stage, the scan's id, the input's identity
  (build, source revision, manifest digest), the next retry and why a review was cut.
- One lease per installation (`claim`, 15 minutes): two windows, a restart, a clock set back or forward
  never do a review twice. A review cut by a crash is marked "Jarvis was closed during the review." when
  its lease ran out and is done once more.
- What comes first (asked before reading, between the sources, and again before anything is kept):
  private chat, Growth off, Stop, speech (the engine's state), a phone's live line, and what a restart
  would cut off (bus topic "may_close": a phone call, a protocol, a job on the screen). Reviews Jarvis
  starts itself also wait for the plugin's quiet hours (settings `review_quiet_from` / `_until`, none by
  default), heavy work (CPU over 80 %) and a low battery. A cut review keeps nothing and is tried again
  after 5 minutes; one the owner stopped not before the next week.
- The microphone is never opened and no chat turn is written (asserted: `turns`, `history`, `usage`
  stay empty).
- While the PC is off nothing is inspected, and nothing claims otherwise: the next start does one review.

## What a review can see (`plugins/growth/manifest.py`)

| State | Words | When |
|---|---|---|
| `running_build` | Checked against the source of the running build | a Jarvis checkout at exactly the running build, no uncommitted changes (a run from source is its own checkout) |
| `source_ahead` | Source version differs | the checkout is at another revision, has changes, or git can't say |
| `build_only` | Build evidence only | no source, and the manifest that came with the app is this build's |
| `limited` | Limited coverage: … | no source and no usable manifest (none, another build, changed, newer kind); what the running app can check itself is still checked |

- The owner may name a source folder (`review_source`). It must be a Jarvis checkout
  (`pyproject.toml` name, `core/build.py`, `.git`); the room shows only the folder's name. Nothing is
  cloned, downloaded or searched for.
- A checkout is read through one list (`manifest.allowed`): the code folders and file kinds; never
  dot-folders, `data`, `logs`, `build`, `phone`, files that look like keys, links, or files over 400 KB.
- The manifest (`REVIEW.json`, next to `BUILD`): build, whether the checkout was clean, per file a path
  and a 16-character hash, public names of Python files, rule ids, counts, the checks and their findings,
  and a digest over all of it. No source text, no path of the PC, no key, no user data (test). Its
  findings are stored with `evidence_kind: "build"`; they are never shown as a fresh look at the source.

Make it: `python scripts/review_manifest.py` (prints build, files, checks, findings), or the build does
(`jarvis.spec`). On this checkout: 670 files, 9 checks, 214 KB. A manifest that can't be made never
fails the build: the app then says "Limited coverage".

## Tests (`tests/test_growth_reviews.py`, 26 passed; with the other Growth, retention, release and update files: 172 passed)

Clean database and first enable; a clean build ("No new issues" and what was checked); an idle week and
an unchanged month (1 first + 5 weekly + idle rounds, the checks worked once); seven missed weeks (one
catch-up); the clock change of 29 March 2026 and midnight; a clock set back; a new build; two windows;
a crash; six reasons to wait (call, speech, dictation, quiet hours, heavy work, low battery); speech in
the middle; private halfway; Stop; Growth off and the one switch; "Review now" with reuse and recheck; a
finding that is gone, Later/Never; findings that don't fit (4 of 5 rejected, a broken check noted); the
manifest's content; the four coverage states; a chosen checkout; the real plugin's reasons.

## Left open

- A clock that was far ahead when a review ran, then set right: the next weekly one waits for the date
  that was written then, until the owner presses "Review now". Never doing the work twice was put first.
- Dictation has no state of its own on the bus; it counts through the engine's "listening".
- The quiet hours are Growth's own two settings, not the watchers plugin's.
- "Which checks would be reused" (`would`) is said from the last review and whether the input changed
  since; the checks themselves are not asked before a run.
- A CI report as evidence while the desktop is closed is not built.
- The room's page (ui/web/growth.js) is not part of this change.
