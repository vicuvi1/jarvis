# Jarvis: what changed in the repair plan (phases 01-13)

Date: 2026-12-15. For the source on `main` after phase 13. Not published, not tagged, not deployed:
nothing here was tried on the Windows PC yet. Read "Before you rely on it" first.

## Before you rely on it

Every phase was built and tested in a Linux cloud container with fake speakers, fake services,
temporary profiles and synthetic text. None of it ran on the Windows PC, with the real microphone,
real voices, real Google account or the real talk log. No Windows installer was built. So this is a
**release candidate that is not yet verified**: the PC checks in `phase-13-results.md` ("Still to do
on the PC") must pass before calling it released.

## What changes for you

**Approvals (things Jarvis now asks about)**
- Volume and mute ask first: "Set the volume to 30 percent?" (also "and turn the sound on" when it
  is muted). Jarvis checks after your yes that the speakers and the level are still the same; if
  something changed it does nothing and says so. Volume is never part of a combined command ("next
  song and volume down" goes to the AI and changes nothing). The window's slider still works at once,
  and the morning alarm still sets its own volume.
- "Undo" after a volume or mute change puts back the exact level, mute and speaker, once, within 5
  minutes, after a yes. It refuses when the speakers changed since.
- Polite forms now reach the question instead of the AI: "Can you stop the timer, please?" or
  "Will you lock the computer?" ask "Lock the computer?" like the plain command does. Nothing runs
  without your yes.
- A "yes" heard by voice **while Jarvis is still speaking** no longer approves anything (it might be
  Jarvis's own voice through the speakers). Jarvis says "I didn't take that as a yes because I was
  still talking." Say yes again when it is quiet, press the talk key, or press Yes in the window.
- A bare "yes" right after a spoken question ran out unanswered no longer approves a waiting
  background job; Jarvis lists what is waiting instead.
- "Stop the timer" while an email (or other) question waits is now the timer command; it no longer
  declines that question. A plain "Stop" still means no.
- "Test the alarm" asks first (it puts the PC to sleep).
- The approval card shows the target ("Target: Speakers ..."), the details, "Answer by HH:MM" and a
  **Cancel** button. When it expires the buttons go grey at once: "Expired. Nothing was done."

**Faster answers that skip the AI** (no new actions): more ways to ask the time and date ("do you
know what time it is", "what day of the week is it"), timers with two units or "and a half"
("1 hour and 30 minutes", "an hour and a half"), "how long until the timer goes off", volume
with spoken numbers ("set the volume to thirty"; it still asks), "a bit louder", "tell me the
volume". Romanian
time, date and "time left on the timer" phrases too.

**Stop, noise and talking over Jarvis**
- After Stop, late pieces of the stopped answer are dropped; a noise that arrives late can no longer
  restart the old answer over your Stop.
- A noise while Claude is still thinking no longer sends a second request to Claude (a second request
  could run a tool twice). The window says "A noise cut off my answer. Please ask again."
- Talking over Jarvis while a step runs shows "May have run" instead of "Not done".

**Speech that breaks off**: if the online voice stops mid-sentence, Jarvis does not repeat anything
by itself; the window offers "Say it again" (local voice, the same words, no new request and no
action repeated). Before any sound, the local voice simply takes over.

**Clearer window**: one plain state label (Mic ready, Listening, Working, Speaking, Waiting for your
approval, Action failed, May have run, Offline...), "Heard: ..." stays while Jarvis answers (not in
private mode), the Stop button says "Stop", failures say one short reason with at most one action
("Ask again", "Open Connect", "Open Activity", "Say it again"), errors never show raw technical text,
and the keyboard moves into and back out of the drawers.

**Google, weather, apps**: a Google error no longer switches the Google plugin off after three
tries; Jarvis says why (sign in again, no permission, too many requests, Google down, offline) and
one step to fix it. The sign-in opens at most once and never from a background job. Your saved Google
login is no longer deleted when a renewal is refused. The briefing says when the calendar couldn't be
read instead of describing a free day. Weather tells offline, timeout and an ambiguous city apart and
can give a forecast from the last 3 hours, labelled as earlier. An app Windows refuses to start says
so; an app whose window never appeared is not called "open".

**Voice cache**: holds at most 64 short phrases in memory and 50 MB on disk, checks clips before
playing them and writes them whole. After the update every cached phrase is made once more (the key
changed); the old files are removed by the size limit later.

**Timing numbers**: the talk log's speed report names what each part measured and never invents
"model time" for an instant reply; p50/p90/p95 with counts. Some medians may read one rank lower than
before (the old percentile was off by one rank for some sizes).

**Optional, off by default**: "Reply pieces" (setting `speech_chunking`, Settings > voice). "Test"
sends the online voice the first clause first and warms six generic replies ("Okay.", "Done."...)
after start. Default "Current" is exactly the old behaviour.

## Privacy defaults

- **New profiles keep no recordings** until you say yes (the card at the top of the talk log).
- **Your existing profile** keeps doing what it did: if you never chose, it goes on recording (the
  last 50 clips, as before) and the talk log asks you once. A choice you already made stays.
- Switching recordings off **no longer deletes** them. Deleting is a separate button that shows how
  many files and what stays, then asks.
- New switch "Keep text history" (default on). Off: new questions and answers are not saved in the
  history or the talk log (timings only); the window still shows the open conversation.
- Private mode now also forgets a cut-off private answer, so "go on" afterwards can't speak or log it.
- Unchanged and still true: the AI service (Claude, or the provider you chose) receives what you ask,
  also in private mode; the online voice sends the spoken words to Microsoft; Deepgram, if chosen,
  gets the audio. Backups (14 days) keep data deleted after they were made. Approval cards and
  background jobs keep their text regardless of the history switch.

## Measured gains (and what is only simulated)

| What | Kind | Result |
|---|---|---|
| Common requests answered without the AI | deterministic, 132 synthetic sentences, fake tools | positives 12/56 → 54/56; unneeded AI calls 44/56 → 2/56; false actions 0/132 before and after; held-out set 4/22 → 20/22 |
| Routing time | this Linux container, fakes | about 0.2 → 0.1 ms median for those positives (irrelevant next to speech) |
| Reply pieces "Test" vs "Current" | **simulated** (assumed voice and model timings) | conversational median 1835 → 1658 ms, p95 3294 → 3209 ms; no gaps, no text problems; both miss the 1 s target in the simulation |
| Startup (making the app object on a fresh profile) | this container, no models, single small sample | about 20 ms either way; real start-up with models not measured |
| Real end-of-speech to first sound | **not measured** | needs the PC: `python scripts\latency_report.py --last 300` and `scripts\speech_bench.py --db data\jarvis.db` |

No speed target is shown to be met. The historical audit numbers (median about 3 s to first sound)
were not re-measured. Targets: instant replies < 500 ms, AI replies < 1 s to the first word: **not
verified, and the simulation says the AI target is still missed**; the largest remaining stage is the
model's first text.

## Unresolved risks

- Nothing was tried on Windows: WebView2 keyboard focus and scaling, real echo cancelling and Stop in
  the room, real voices and their fallback, real Google and weather, the packaged Jarvis.exe.
- Answering a question by voice before Jarvis finished it now needs a second yes.
- A noise while Claude is thinking loses that answer (you ask again) instead of a silent retry.
- Polite wording can open a yes/no question where you only wondered aloud.
- Two timer phrasings still go to the AI ("How much longer does the timer have?").
- The mini window keeps its own older words ("Ready").
- History rows can't be deleted from the window yet (only recordings and talk log text).
- The packaging fixes of phase 13 (matplotlib for charts, the BUILD stamp) are in the recipe but no
  build was made, so they are unverified.

## How to go back to the previous build (without touching your data)

You run Jarvis from the source folder `C:\Users\victo\Projects\jarvis`; your data is in its `data\`
folder (the built Jarvis.exe uses `%LOCALAPPDATA%\Jarvis` instead, a separate profile).

1. **Before updating**, write down the commit you run now: `git rev-parse HEAD` (phase 01 found
   `413b11f` on `feature/my-day`). Optionally copy the `data\` folder somewhere safe, or let
   housekeeping's daily backup (Documents\Jarvis backups) run once. Don't delete anything.
2. To go back: close Jarvis (tray > Quit), then `git checkout <that commit>` in the project folder and
   start Jarvis as before. `data\` is not in git, so it is not touched.
3. The database keeps the new columns. The old build opens it, reads and writes it (checked with the
   code of `413b11f` on a profile made by the new code: settings, history, search, tool log, talk log,
   integrity "ok"). **Never restore an old backup over the newer database to "downgrade" it**, and
   never let anything downgrade it automatically.
4. What the old build does not know: "Keep text history" off is ignored (it saves text again), and
   "Reply pieces" is ignored. Your saved recordings choice is kept, because it is saved as a setting.
5. To come back to the new build: `git checkout main` and start Jarvis; nothing needs migrating again.

For the installer version: keep the previous `JarvisSetup-<version>.exe`. Installing it again
replaces only the program in `%LOCALAPPDATA%\Programs\Jarvis`; `%LOCALAPPDATA%\Jarvis` (settings,
history), the keyring and `ANTHROPIC_API_KEY` stay. Don't run `install_shortcuts.ps1 -Exe` or
`build.ps1` in the folder you use every day while testing: `build.ps1` replaces `dist\Jarvis` (see
the staging steps in `phase-13-results.md`).
