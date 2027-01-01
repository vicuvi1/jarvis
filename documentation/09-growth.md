# Roadmap phase 9 — Growth

This page was written for step 1 and keeps its reasoning. What the room does today is in the "Growth" parts of
`CLAUDE.md`; the first part below is the short version for its owner.

## The night shift

The first page of the room. An AI you choose reads Jarvis's own code while you sleep and looks for bugs and things
to improve.

- **Set it up:** tap a service (Claude, Gemini, OpenAI, Grok, Kimi, Qwen, NVIDIA Nemotron and others, or Ollama on
  this PC), paste its key, Connect. Jarvis checks the key and picks a good model; both can be changed any time.
- **When:** switch on **Work while I sleep** and choose the hours, or press **Start now**. The PC has to be on. "Good
  night, Jarvis" lets it work first and puts the PC to sleep after. It rests while somebody uses the PC.
- **How much:** at most the dollars or parts you set for one night. This is apart from the daily limit.
- **What it finds:** each find shows the file, why, and the code before and after. A second request tries to prove
  each one wrong first. **Copy for Claude** gives it to Claude Code, **Done** and **Not a problem** put it away.
- **What it changes:** nothing in the running Jarvis. When Jarvis runs from its source folder, each fix is also a
  commit on a branch of its own, `growth/night`, which is never merged or pushed.
- **What the AI gets:** parts of Jarvis's code and the kinds of errors it had; never conversations, files or keys.

Everything below stands behind **Details**.

## The room today

- **Overview** leads with the open suggestions. “N checks need attention” appears only when a check broke or did
  not finish; what this PC can't check (an installed app has no source folder) is listed under “What couldn’t be
  checked here”.
- **Review now** is never lost: when speech, a call, private chat or a restart cuts it, it runs again as soon as it
  is quiet. A review you stopped is not repeated, and one that broke is not tried again every minute.
- **Next** names only work that really runs: the review queue's next one, changed files, or the GitHub watchlist
  while that is on.
- **Small changes you can try** offers names, the Edge speed and the earlier start of spoken replies. “Never
  suggest” keeps it away for good. A voice change is compared over 20 matching replies of the same version of
  Jarvis, and undone when it made them at least 30 % and 200 ms slower; it is then not offered again for 30 days.
  An update of Jarvis ends the comparison, the change stays on, and the room says so.
- The daily **voice check** counts only replies since it last told you something.
- Modes above Observe can't be chosen, and Growth never applies a code change.

## What to try

Open **More → Growth**, press **Ctrl+G**, or say “Open Growth”. Save a wish such as
“Give me a one-minute briefing before my next meeting.” It should appear immediately,
even if it has never come up in conversation. The existing “I wish you could …” voice
command also feeds this list when the Mistakes plugin is enabled.

Use **Options** to hide an idea for seven days or permanently. Permanent dismissal
requires a second click. It applies to that group, including future matches. The
underlying talk log remains available for review. Say “Stop growing” or turn the switch
off to stop checking. Private chat pauses Growth and clears the visible examples.

Step 1 could suggest an investigation. It could not change your assistant, send data
to an AI, run a builder or charge you.

## What the numbers mean

- The watcher runs once a minute when Jarvis is running. Opening Growth also checks
  if needed. The newest two minutes are excluded so a correction can still arrive.
  The existing mistakes ledger supplies the evidence. The page groups it on demand.
- Each week covers seven rolling days. Jarvis-initiated turns are excluded. Turns
  without saved text get a separate count and do not affect the score or ideas.
- Three or more empty microphone turns within an hour of the first count as one
  incident. Each extra one leaves both the numerator calculation and the denominator.
  A separate action failure, cut-off or missing reply still counts. The grouping is a
  working assumption about noise. Check the original turns before changing the mic.
- A turn with several problems counts once against the problem-free rate. It can
  support more than one idea. Reviewing or dismissing an issue leaves past performance
  unchanged. Instant opportunities and saved wishes are improvements, not failures.
- First sound uses the device write when available, otherwise the first generated audio.
  It includes the measured wait for the end of speech. Only measured voice turns enter
  the median and 90th percentile. Instant counts turns marked instant by the router.
- From a development checkout, run `python scripts/routing_compare.py --growth --failures`
  to save the full offline exam score in `data/growth-exam.json`. It stores only the
  build ID and totals. The UI ignores an older build's score. The installed application
  does not run the test harness. A future release build should package its verified score.

## How ideas get to the top

Open problems need three separate cases in a week. Saved ideas bypass the threshold.
Cases on the current build and saved ideas come first. Within each group, frequency
is multiplied by severity. A failed action carries five points, a slow reply two.
A high count tells us where to look. It does not prove what caused the problem.

For a slow reply, Growth uses the longest measured stage when the data supports it.
A large gap with missing markers leads to a request for better measurement.
Failed actions are grouped by tool, setup gaps by service. Two local examples can be
expanded to check the grouping. Examples come from the original rows. The plugin
database stores only controls and dismissal keys, never a second transcript.

Growth uses the maintenance permission. The watcher starts enabled. Its separate
limits default to $1 per local day and $10 per local calendar month. Zero blocks
paid work. The preflight check rejects unknown prices and costs above either
limit. It is tested with stand-ins. Before adding paid work, reserve the worst-case
cost atomically across concurrent jobs, account for retries and release unused funds
after logging actual usage. No model calls are enabled in Step 1.

## Decisions before the next steps

| Step | First useful result | Evidence required to move on |
| --- | --- | --- |
| 2. Learning | One reversible correction or instant command | Replay a saved example and a similar counterexample with fake tools. Show what would change. Require a click, test after restart, then verify Undo restores the prior rule. |
| 3. Workshop | A small patch with a reproducer | Run the same new test on the base and candidate in clean environments. Run the original suite from a trusted copy. Check locked paths, dependencies, review and the line limit outside the builder. |
| 4. Keep and measure | A reviewed release with a working rollback | Bind Keep to the exact patch and base revision. Require fresh tests after any change. Start measuring on installation, using the installed build ID. |
| 5. Remote workshop | A result available after the PC slept | The remote worker receives a sanitized, bounded job. Test cancellation, lost connectivity and a duplicate delivery before unattended work. |
| 6. Scout | One useful new plugin | Use public inputs only. Check existing skills first and measure repeat use after two weeks. |
| 7. Always-on hub | Phone access with the PC off | First decide service placement, credentials, encrypted backups, restore tests and how conflicting edits are resolved. |

Two safeguards are worth adding before automatic work begins.

1. Keep the model login outside the untrusted test runner. Pass synthetic reproductions
   through a narrow broker. The test runner needs neither credentials nor network access.
   Review the patch and collect test evidence independently of the builder.
2. Measure the failure rate per relevant opportunity as well as per 100 turns. A timer fix
   needs timer requests on both sides. Fewer timer requests alone should never earn a win.
   Below 50 turns on either side show “Too early to tell”. Keep sparse categories undecided
   until there are enough relevant examples. Separate improvement from proof of causation.

A useful first exercise is the existing timer exam. On v0.9.5, TLE01 and TLE04 both
used the AI route. Try “How much time remains on the timer?” and compare it with a
request to change the timer. A good fix routes the former locally and leaves the
latter's behavior and confirmation rules intact. Keep these held-out questions out
of any rule generator. Use independently written examples for development.
