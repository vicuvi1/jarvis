# Jarvis offline briefing

Use the development checkout as the source of truth. The baseline was da41a76.
The earlier local-speech release and Stage design folders are snapshots. Rebuild
from the checkout with the normal packaging process when ready to ship.

## Run

Double-click **Offline briefing.cmd** in the checkout or run
`.venv\Scripts\python.exe -m ui.offline_brief`. This window creates no voice
engine, plugin manager, provider client, email connection or system reminder.
The main app also exposes **Menu → Inbox briefing · Sample**. Use the standalone
launcher for isolated work, since the main app retains its usual integrations.

Start the briefing. Use the scope button during review, ask “What time is it?”,
then type “Include university messages”. Select **Simulate a reminder failure**
before starting to try **Retry reminder**. Stop cancels the remaining work.
The sample request and supported questions are deliberately limited.

18 synthetic messages include one revised thread. The most recent message in each
thread wins. Priority actions are fixture annotations. Jarvis reopens the Word file
in data/offline-briefs and compares every paragraph with its expected contents.
The reminder represents the next 16:00 in the PC's local time at job creation.
It is a SQLite record in data/offline-briefs/briefs.sqlite and never rings.
Opening the document uses the default desktop application.

## Recovery

Close the sample while it reads messages, then reopen it. It continues the last
saved batch. A reminder failure remains available for retry after a restart.
Each job has a stable file name and one reminder slot. A document found after a
crash must match the intended contents before the workflow can continue.

The general background worker records actions in the tasks database. Its
checkpoints include approval state, hashes of proposed actions, attempts, plan,
report cards and available receipts. Activity shows the latest document and
reminder receipts. Stop requests target the displayed job. Cancellation cannot
undo an operation already dispatched to another application.

Only clock, note listing, Gmail search/read, timer listing and web search
may automatically retry a transient failure, up to two retries per call.
Jobs with possible writes or without a checkpoint stop for review on restart.
Inspect the destination before issuing another request. Duplicate protection
matches identical arguments within one job. A changed request or a new job
can still produce a second result.

## Completion semantics

The general worker now calls a clean generated answer ready for review.
Any reported tool error or unchecked plan item conservatively yields partial,
even if a later step may have recovered. A refusal or empty reply fails and
generation limits yield incomplete. The sample workflow only reports verified
after document and reminder readback. Existing historical rows are unchanged.

## Background queue in the main app

Open Menu → Activity for running, queued and recent work. The standalone
briefing stays isolated from the main queue. In the general worker, two
jobs can research concurrently. Each keeps its own plan, results, report
and approvals. The first job to need a tool outside the explicit read list
holds exclusive access to shared tools for the remainder of that job.
This lock coordinates background workers only.

Use Prioritize to promote queued work. Equal priorities run in submission
order. Cancel and Open report use the job ID. The optional after argument
on tasks__start waits for the named job to return an answer (review or done).
It does not transfer its data or certify a side effect. Other terminal
outcomes stop dependent work. Foreground conversation can use tasks__list,
tasks__result and tasks__cancel with matching IDs.

When Jarvis observes a due scheduled job, it persists a unique occurrence
before attempting delivery to the queue. Failed handoffs retry on scheduler
ticks with the same key. Unscheduling clears undelivered occurrences.
The existing ten-minute window for detecting a due schedule still applies.
Cancel jobs already handed off through Activity.

## Context in the main app

In **What I know about you**, choose **Use in jobs** for preferences that
apply across projects. In a project, select individual notes the same way.
Jobs take up to eight of each, newest by creation, at most 300 characters per
fact and 600 per note. A job keeps its original project even if you switch.
Queued jobs look up the selected text when they start. Unpinning prevents
future use and cannot withdraw text already sent or erase earlier outputs.
Scheduled jobs skip these selections. Ordinary chat still uses saved facts.

Ask for a background Word brief “in the same format as last week's briefing”.
Jarvis looks for saved headings in the current project, or the current chat
outside projects, from the previous Monday through Sunday. It asks when
there are multiple matches. Specify “same format as task-2” to select one.
This reuses Markdown headings only (levels 1–4, up to 12 short headings).
The new document must match them in order. Two matching briefs can prompt
a suggestion that fills the composer and waits for you to submit.

Activity remains a global view. An explicit job ID can open a report or
cancel a job across projects. Context selection does not restrict access
to other tools or previously allowed folders.

For “Move that reminder to tomorrow”, Jarvis lists choices if needed.
Say “Move reminder 2 to tomorrow” and review the proposed date and time.
A changed, deleted or expired target stops the move.

## Checks

Run `.venv\Scripts\python.exe -m pytest tests/test_offline_brief.py` and
`.venv\Scripts\python.exe check_brief.py` from the checkout. The latter needs
installed Edge and Playwright and uses an offline browser context. It captures
simulated desktop states and briefing screenshots in data/offline-checks.

The baseline focused selection covered background tasks, work, confirmation
events, documents and inbox. 35 tests passed before changes. 43 passed after
including the new outcome and workflow cases. The native standalone window
also completed using its real bridge. Browser checks measured acknowledgment
under 1 ms and the first batch at 262 ms on one run. These measure DOM changes,
not rendering or live provider latency. Full-suite, live services, Windows Word
pagination, the packaged build and production voice performance remain untested.
