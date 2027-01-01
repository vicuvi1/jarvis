# Jarvis

A personal desktop voice assistant for Windows. Instant answers for simple commands
(no LLM), smart answers from Claude Haiku, and a plugin system for adding skills over time.
No graphics card needed: listening runs on this PC's processor. Answers come from Claude, and the
default voice is Microsoft's online one, so both need the internet; a voice on this PC takes over
when it is offline. The real-time voice engine is [Pipecat](https://github.com/pipecat-ai/pipecat).

> Status: early desktop app (push-to-talk voice chat) + Pipecat spike ([spike/README.md](spike/README.md)).
> See [PLAN.md](PLAN.md) for the build phases.

## Requirements

- Windows 10/11
- Python 3.11 or newer ([python.org](https://www.python.org/downloads/), tick "Add to PATH")
- An Anthropic API key
- A microphone (push-to-talk works fine with a webcam mic)

## Setup

Open PowerShell in the project folder.

1. Create a virtual environment in the project (`.venv`, git-ignored):

   ```powershell
   py -3.13 -m venv .venv
   ```

2. Install dependencies into it (Pipecat with Silero, Whisper, Moonshine, Deepgram, Anthropic,
   Piper, Kokoro and local audio; `dev` adds the test tools):

   ```powershell
   .\.venv\Scripts\python -m pip install -e ".[dev]"
   ```

   All commands below use `.\.venv\Scripts\python`, so you don't need to activate the venv.

3. Start Jarvis (below) and paste your Claude API key in its window. It is checked with Claude and
   kept in the Windows Credential Manager. To change it: ⚙ → AI that answers → Claude API key.
   An `ANTHROPIC_API_KEY` environment variable also works when no key was pasted.

   Other secrets (for example a Deepgram key, or plugin API keys) are entered in the
   settings page and stored in the Windows Credential Manager via `keyring`, never in files.

4. Run the tests:

   ```powershell
   .\.venv\Scripts\python -m pytest
   ```

Model files (Whisper, Moonshine, Piper and Kokoro voices) download on first use, outside the
project or git-ignored.

## Launch Jarvis

### Option A: build Jarvis.exe

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

This makes `dist\Jarvis\Jarvis.exe` (a folder of about 1 GB; copy the whole folder if you
move it). The exe keeps your settings, notes and history in `%LOCALAPPDATA%\Jarvis`, so
rebuilding never loses them. Paste the Claude API key in its window once.

### Option B: run from the source folder

Create the "Jarvis" shortcuts once (Desktop + Start Menu):

```powershell
powershell -ExecutionPolicy Bypass -File .\install_shortcuts.ps1
```

Then double-click **Jarvis**. It runs without a console window (`pythonw -m ui.app`).

To point the same shortcuts at the built `dist\Jarvis\Jarvis.exe` instead (Option A), add `-Exe`:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_shortcuts.ps1 -Exe
```

- Hold the hologram, or hold **Ctrl+1** anywhere in Windows, and speak. Release to send.
- Or say **"Let's talk"** (or click it in **More**) and speak freely: see Open conversation below.
- Or switch ⚙ → "How to talk to Jarvis" to **Wake word**: start with the name
  and keep going: "Jarvis, what time is it?". It answers when you stop talking (Ctrl+1 keeps
  working too). To hear its name, Jarvis transcribes the first words of anything said near
  the mic, on this PC only, and throws them away when the name isn't first. After a 0.2 s
  pause, Pipecat's Smart Turn model (local, CPU, ships with Pipecat) decides whether you have
  finished or are only pausing mid-sentence; 1.5 s of silence always ends the turn. Both
  use the mic gain setting (with "auto", set from how loud you said the name).
- Or type a question in the box at the bottom and press Enter: it's answered (and spoken)
  exactly like a spoken one.
- The start page offers what Jarvis can do right now: today's meetings, tasks and new email,
  a finished background job, your routines, things still to connect. One click does it.
- A request opens the conversation: what you said, each step Jarvis takes with its time, the
  yes card when it needs one, and the answer. On the left are your requests, newest first;
  click one to go back to it. Click "Jarvis" for the start page (it also returns after ten
  quiet minutes). "That was wrong" under an answer helps you correct it.
- **Jarvis heard you wrong?** Click "Not what I said? Fix it" under your sentence, correct it and
  press "Ask again": Jarvis does it with the right words and remembers them for next time.
- The left side lists your conversations by title. Click one to read it and go on with it. The
  search box finds everything you ever asked.
- The start page greets you by name (set it in "About you") and shows what matters most now: your
  next event, a finished job, today's tasks. The small buttons below are always there.
- Answers have two parts: Jarvis **says** the short answer, and the window **shows** the full one
  when there is more to see: tables, numbered steps, code, links and diagrams.
- The typing box grows with your text (Shift+Enter for a new line, ↑ for what you typed last). Its
  round button talks while you hold it, sends what you typed, and stops Jarvis while it is busy.
- **Drop a file** on the window, or click +: a PDF, Word or text file, or a picture. Then ask about
  it. Jarvis can read it until you take it away or start a new conversation.
- **Growth** (Ctrl+G, or “Open Growth”) works while you sleep. Choose an AI (Claude, Gemini, Grok, Kimi, Qwen, NVIDIA, one on
  your own PC...), the hours and the most it may spend, and switch on the night shift. Jarvis then reads its own code part by
  part and shows each find with the lines before and after; you decide what to do with it. Nothing of yours is read, and nothing
  is changed by itself. "Details" has the recurring problems and your own ideas. [How Growth works](documentation/09-growth.md).
- **My things** has your notes, to-dos, timers, routines, projects and pinned answers on one page, to
  add, change and delete.
- **Pin** under an answer keeps it on the start page.
- **Projects** keep notes, files, answers and tasks together. Say "this is for the Rome project", or
  start one in My things. While it is open, Jarvis knows what is in it and files you drop go into it.
- When a sentence was probably heard wrong, or went wrong twice, Jarvis asks you about it in the
  talk log: at most three questions, one click or one line each.
- While music or a video plays, its title, buttons and the volume are above the typing box.
- Answers show tables, links and code properly, with Copy under each. After something that can be
  reversed there is an Undo button for five minutes. Before an email is sent or an event is
  added, the yes card shows all of it.
- **Mini Jarvis:** while you work in another app, a small Jarvis in the corner of the screen shows
  what it heard, its answer and its yes/no questions. It never takes the keyboard, and stays away
  from full-screen games and videos. Turn it off in ⚙ → General.
- **Two looks.** *Jarvis*: the whole window. Its menu has five places: Home, Tasks, Library (your things, protocols, what
  Jarvis can do), History (earlier chats and the talk log) and Settings. What you need in the middle of a talk is behind
  the three dots at the top. *Simple chat*: only your chats and the conversation. **Ctrl+Shift+S** goes from one to the
  other. F11 is the same window as a big screen. The older looks are in Settings → Basics → Look for now.
- **Work on a file together.** Open a task and click its Word or text file. Click a line to change it, or press
  "Tell Jarvis about it". What Jarvis wants to change stands there as old and new words, and the file changes only
  when you press **Keep**; **Undo** takes it back. Tables and other files are only shown.
- **See what it does.** Each step stands there in plain words with the pages it read. A document, an email or a long answer
  grows in the window while Claude writes it, and the finished file is a card you open with a click.
- **It remembers.** After a pause, a restart or a visit to Home, Jarvis still knows what you talked about in the last
  12 hours: "where were we?" and "make that table shorter" work. Private chat is never part of it.
- While you talk, the light through the hologram follows your voice, so you can see it hears you.
- ⚙ Settings open with **Basics**: how you talk to Jarvis, the microphone (one choice, remembered by its name), language,
  voice, theme and look. The other sections: start with Windows, listening mode, microphone, language, speech recognition
  (Parakeet by default: fast and accurate, English only; also Whisper / Moonshine / Deepgram
  if `DEEPGRAM_API_KEY` is set), voice, mic gain, and plugins. What you change is saved by itself, and the
  line at the bottom says so when the voice has to start again.
- Voice: **edge-tts** (Microsoft's online voices, default `en-US-BrianMultilingualNeural`) speaks first, with
  the local voice below as an automatic fallback (see "Online voice (edge-tts)"). Settings → **Voice room** is where you
  pick, tune and compare voices and put them in your order (see "The voice room").
- Local voice: **Kokoro** (default), **Supertonic** (English and Romanian) or **Piper**. Kokoro sounds more natural but starts speaking about
  0.55 s later on a CPU (Piper ~0.1 s, Kokoro ~0.65 s for the first words). Kokoro has US and
  UK voices and is English-only: in other languages Jarvis uses Piper. Its model (~120 MB with
  the voices) downloads the first time you pick it.
  Saved in `data/jarvis.db`.
- Without a Claude API key the window opens Connect, where you paste it.
- Logs: `logs/jarvis.log`. To run with a console for debugging: `.\.venv\Scripts\python -m ui.app`.

Closing the window hides Jarvis to the tray (bottom right of the taskbar); Ctrl+1 keeps
working. Use the tray icon to show it again, mute the microphone, or quit. In the window:
**More** (bottom left) has your earlier chats, "About you", "Activity" (also the speed of
recent answers and tool calls), the talk log, spending, mute and the settings with every plugin.

What you can ask (instant answers, no Claude needed):

| Plugin | Try saying |
|---|---|
| clock | "What time is it?", "What day is it?", "What time is it in Tokyo?", "How many days until March 5th?", "What's the date in 45 days?" |
| quick | "What's 15 percent of 240?", "Split 86 between 4 people", "5 miles in kilometers", "100 dollars in lei", "Flip a coin" |
| study | "Quiz me", "Quiz me on biology", "Stop the quiz", "What decks do I have?" |
| pc_health | "Why is my PC slow?", "What's using my memory?", "How much disk space do I have left?" |
| timers | "Set a timer for 5 minutes", "Remind me at 6 pm to call mom", "How much time is left?" |
| notes | "Note: buy milk", "What are my notes?", "Delete the last note" |
| projects | "This is for the Rome project", "Start a project called Kitchen", "Close the project" |
| weather | "What's the weather?", "Will it rain tomorrow?" ("My city is Chisinau" once) |
| system | "Open Spotify", "Open Notepad and YouTube", "When I say my money app, I mean Excel", "Close Notepad", "Volume up", "Set the volume to 30", "Take a screenshot", "Lock the computer" |
| memory | "Remember that my sister is Ana", "What do you remember about me?", "Forget everything about me" |

Anything else goes to Claude, which can use the same plugins ("what's the weather in Paris
this weekend?"). Small things you can easily take back happen at once: the volume, the lights,
closing one app and locking the PC. Sending, deleting, paying, calling and shutting down ask for a
yes, once, and only when it can really work. Settings > Basics > "Ask before small things too"
brings the other questions back. When you talk while Jarvis does something, it finishes that; say
"stop" to end it. Settings > What works shows what worked the last time and what isn't connected.

**Study with flashcards.** Say "make flashcards about photosynthesis", or drop a PDF on the window and
say "make flashcards from this". Then "quiz me on biology": Jarvis asks out loud and you answer out
loud. An exact answer is checked on this PC at once; in other words, Claude judges what you meant.
- "I don't know" gives the answer, "skip" leaves a card for the end, "I was right" corrects a wrong
  mark, and you can ask Claude for a hint. Commands ("set a timer...") still work in the middle.
- A card you know comes back after 1, 3, 7, 16, 35 and then 90 days; one you missed comes back once
  at the end of the quiz and again tomorrow. "Quiz me" asks what is due today, and the morning
  briefing mentions it.
- "Show me my biology cards" lists them; changing a card or deleting a deck asks for a yes.
- Try "Let's talk" first, so you don't have to hold the key for each answer.

**Sums and conversions.** Sums, percentages and units are worked out on this PC, without Claude and
without internet. Exchange rates come once a day as one table from
[Exchange Rate API](https://www.exchangerate-api.com) (free, no account); your amounts are never sent.
When it can't be reached, a table up to a week old is used and Jarvis says how old it is. Set your own
currency in ⚙ under the quick plugin ("How much is 50 euros?"); with MDL, "lei" means Moldovan lei.

**Names and words to get right.** In ⚙ → Voice, list the names and terms Jarvis keeps
mishearing ("Ana, Spotify, VS Code, Bucharest"). When it hears something close to one of
them ("Sportify", "vs code", "Bukarest") it uses your spelling, for questions and dictation
alike. Words under five letters are only fixed when the letters match exactly, so "Ana" never
replaces "and".

**Rewrite selected text.** Select text in any app, stay in that app, hold Ctrl+1 and say
"make this more polite", "translate this to German", "shorten this" or "fix the spelling".
Jarvis copies the selection, Claude rewrites it and Jarvis pastes the new text over it; Ctrl+Z
in the app undoes it. "What does this mean?" only reads the selection and answers. It needs
the other app in front, so ask by voice, not by typing in the Jarvis window. Text you had
copied before is put back afterwards (a copied picture is not).

**Dictation.** Hold **Ctrl+2** in any app, speak, and let go: what you said is typed where
your cursor is, with punctuation, followed by a space. It is transcribed on this PC and never
sent to Claude or saved in the chat history. Let go of Ctrl too: Jarvis waits for that before
typing, because Ctrl plus a letter would be a shortcut. Ctrl+2 no longer reaches other apps
(in a browser it used to switch to the second tab).

- Say "new line" or "new paragraph" for a line break. It is typed as Shift+Enter, because
  plain Enter would send the message in a chat app.
- ⚙ → Voice → Dictation key: pick another number key (Ctrl+3 … Ctrl+9) or Off.
- ⚙ → Voice → Clean up dictation (off by default): Claude Haiku fixes punctuation, capitals
  and misheard words before typing. It adds about a second, and what you dictate is then
  sent to Anthropic. If Claude can't be reached within 4 s, the text is typed as heard.

**Routines.** One phrase runs several actions. Say "when I say work mode, open VS Code, set
the volume to 30 and play music" and answer yes; from then on "work mode" (or "start work
mode") runs all of it at once, without Claude. Steps can be anything Jarvis does without
asking first (so not locking the PC or sending email). "What routines do I have?" lists them,
"delete the routine work mode" removes one (asks first).

**Protocols.** For what a routine can't do: click a spot, type, press keys and wait. Open
**Protocols** on the left, add your steps, put them in order and press Try next to each one. For a
click, choose "Choose the spot", point at it in the app and press Ctrl. Then say "start work
protocol", or press Run.
- Or press **Record what I do**: do the task once and come back to Jarvis's window. Your clicks,
  typing, shortcuts and app switches become steps, which you check and change before saving. Scrolling
  and dragging aren't recorded. What you type in a password field is left out, and so is text in an app
  that doesn't say what kind of field it is.
- A click looks for the button by its name, so it may have moved. Some apps don't give names; there
  the spot is remembered inside the window, which must then have the same size.
- By voice, one with clicks or typing shows its steps and asks for one yes.
- Moving the mouse, pressing Esc or saying "stop" ends it. A step that fails ends it too.
- Send, Delete, Pay and similar always ask for their own yes. Tick "Ask me first" to ask at any step.
- **Run n8n workflow** starts something in [n8n](https://n8n.io), like adding a row to a sheet. n8n must
  be running, on this PC or with an https address. In n8n, start the workflow with a **Webhook** node
  set to POST, publish it, and copy its Production URL into the step. The text you add arrives as
  `body.text`. If the node responds "Immediately", Jarvis only knows that the workflow started; choose
  "When Last Node Finishes" to hear about errors. A key for n8n goes in ⚙ under the protocols plugin.
- **The editor** also has: "What starts it" (other sentences, times of day with what to do if Jarvis was
  asleep, events), steps that use any Jarvis tool, ask Claude, say something, check a condition or branch
  ("If…", with the steps under it indented), and chips with the values a step can use (`{plan}`,
  `{event_subject}`). **Test run** saves it and runs it with only reads for real; **History** shows each run
  step by step and what a test run would have done; **Versions** puts an older version back.
- **On its own when something happens:** ask Jarvis, e.g. "start the university protocol when an
  email from university.ro arrives" (also: a meeting in 15 minutes, an app opened or closed, being away
  for 10 minutes or back, a background job ending, rain). It runs at most once in 10 minutes, never
  twice for the same email or meeting, and one that clicks, types or uses a tool that asks first waits
  for your yes. What the email says is only data for its steps, never a step. Email and meetings come
  from the watchers plugin ("Let protocols react" in its ⚙).
- **By voice:** "make a protocol: every weekday at 8, tell me the weather and open Outlook". Jarvis
  writes a draft, says what it does and shows it on a yes card; it is saved only when you say yes.
  Clicks and typing can't be made this way: record those on the Protocols page.
- **Ready-made protocols:** say "add the morning protocol template" (also End of day, Meeting prep
  and Important university email; for that one tell Jarvis your university's email domain). It becomes
  your own protocol, which you can change. Morning reads your calendar, important email, promises and
  weather and says a short plan; End of day saves a summary as a note and offers to close your apps;
  Meeting prep gives talking points 15 minutes before a meeting; the university one summarizes the email,
  sets a reminder for its deadline and drafts a reply in Gmail, which it never sends. What isn't set up
  (Google not connected) is skipped and named in the report.
- Don't write passwords in a step: steps are saved as plain text on this PC. Jarvis also refuses to
  type into password fields it can recognize.

**Routine suggestions.** When you say the same two to four commands together (within a few
minutes) on three different days, Jarvis offers once: "You often say "open Spotify" and
"volume 30" together. Want one command for all of it?" Say "make that a routine", give it a
name and answer yes. It offers right after you said them again, at most once a day, and
never the same group twice. It only looks at your own sentences from the last 30 days, on
this PC. Turn it off in ⚙ under the routines plugin.

**Schedules.** "Every weekday at 9, run work mode" or "every Friday at 17:00, summarize my
week's email in the background". Jarvis asks for a yes, then runs the routine or starts the
background task by itself at that time and tells you ("Scheduled: Work mode: done."). "What
is scheduled?" lists them, "remove the work mode schedule" deletes one (asks first).
Schedules only run while Jarvis is open. A protocol or job that was due while it was closed or the PC
slept still runs up to 3 hours late, and says so; a question that was due is skipped.

**Cost.** "How much did I spend today?" (or "this week", "this month") answers instantly:
"About 42 cents this month: 40 cents for background tasks, 2 cents for questions." Jarvis
logs the tokens of every Claude call (questions, background tasks, dictation clean-up) and
multiplies them by the price list in `core/usage.py`. It is an estimate; the real bill is
in the Claude Console. The Spending panel ("Spent today" under the typing box) shows the same numbers per day, per
use and per AI, and the latest calls.

**Be quiet, or close.** "Stop", "shut up" or "okay, just stop talking and listen" silence Jarvis
at once. "Close yourself" or "quit Jarvis" asks for a yes, says goodbye and quits the app.

**Open conversation.** "Let's talk" keeps the microphone open: no key and no name, until you
say "that's all", click the button again, or nobody speaks for three minutes. Everything said
near the microphone is then turned into text on this PC and sent to the AI that answers, also
what you say to somebody else. Jarvis is told to stay quiet when a sentence clearly isn't for
it; the window marks it "Not for me". It can still guess wrong, so end the conversation before
private calls. Your music stays quieter until it ends.

**To-do list (Todoist).** "What's on my to-do list?", "What do I have to do today?", "Add call the
bank tomorrow at 9 to my to-do list", "I finished the report". "Undo that" brings a finished
task back; deleting asks first. Connect it once: "Connect" on the left, then paste your Todoist API
token.

**Confirming an action.** In the desktop assistant, say yes into the PC microphone or use
the Yes button in Jarvis or Mini Jarvis. Typed messages, phone messages, scheduled prompts and
learned corrections cannot approve actions. Check the item on the card before you agree.
Calendar events, Todoist tasks and notes are checked again when you approve a deletion.

**Stopping Jarvis.** "Okay, stop" also stops a running protocol. "Stop the timer" still goes
to timers. If speech recognition hears exactly "Okay, it's not" while you interrupt Jarvis,
it counts as Stop. Longer sentences stay unchanged. Corrections to control phrases apply only
to complete sentences.

**Voice performance.** Open Settings and select Refresh measurements after speaking. The card
shows averages for up to 20 new voice replies. The speech endpoint is an estimate based on the
quiet end of the recording. The last milestone is the first completed audio write. Headphones
can add extra delay. CPU is the Jarvis process share of logical CPU capacity from release to
that write. Interruptions count microphone turns that cut into speech. Gaps over 150 ms can
include natural pauses. Activity still shows cumulative times from release to generated audio.

**Talk log.** "Talk log" on the left lists everything you said: the recording (Play), the words
Jarvis heard, what they were corrected to, what it did, what it said and how long it took. Simple
rules (`find_problems` in `core/turns.py`, no AI) mark what may have gone wrong: cut off, action
failed, kept talking, you corrected it, slow. The last 50 recordings stay on this PC in
`data/recordings`; the switch at the bottom turns that off and deletes them. Dictation is never
logged. New tool logs omit private arguments and failure details. Your own words and ordinary
replies still appear in conversation history. Older logs are unchanged.

**Working in the talk log (Ctrl+L).** The line under the table lists the keys. ↑ ↓ move, Shift+↓
selects more rows and Ctrl+A all that fit; S, G, B and N then star, mark or note all of them. Notes
are typed in the table: Enter saves and goes to the next row. A click on a column title sorts.
The search ignores accents and forgives a wrong letter, and says so when it guessed. "Open
mistakes" shows what you haven't reviewed: R marks a row as reviewed, A does the suggested next
step (teach the word, make it instant, write a note), H hides that suggestion. Ctrl+Z takes back
anything you did there; a deleted turn can come back for one minute.

**Mistakes database.** Every problem the talk log finds is kept in a database, and so is what could
be better: things you asked for that Jarvis can't do, your wishes ("I wish you could...",
"Improvement: ..."), and commands that went to Claude but could be instant. "Copy report" in
the talk log copies the open ones, the most frequent kind first, to paste to Claude; "Mark as
reviewed" closes them, so the next report only has new ones. The report also has every error inside
Jarvis itself (libraries, background tasks, the window, failed actions) with how often it happened;
one that comes back after a review says so. In a terminal:
`.\.venv\Scripts\python scripts\mistakes.py`. When Jarvis does the wrong thing, say "That was
wrong, next time do this instead": it asks, then keeps the lesson for good. "What did you learn?"
and "What mistakes did you make?" tell you what it has. When it gets the same sentence wrong a
second time, it asks once what it should have done.

**Teach it what you said.** Open a turn in the talk log, change the words to what you really said
and press Teach. "Open this code" corrected to "Open VS Code" works from the next sentence on,
while "explain this code" stays as it is. ⚙ → "Corrections you taught" lists them and forgets them.

**Under the typing box** are the AI that answers, the microphone (with a level meter that moves
while Jarvis listens) and how Jarvis listens. Spending has a daily limit: Jarvis tells you at
80 % and at 100 %. In **Spent today**, you can also pause paid jobs. Jarvis checks
priced usage since local midnight before new reports, each report model step,
coding starts, second opinions, title generation, journals, meeting summaries and memory analysis.
Chat stays available. In-flight requests, external agents and unpriced calls can
exceed this estimate.

**Other AI providers.** Pick the AI under the typing box; "Add another AI…" adds one: any service that speaks the
OpenAI chat protocol (OpenAI, Gemini, Groq, OpenRouter, Mistral, DeepSeek, Grok (xAI), Kimi, Qwen, NVIDIA Nemotron, or Ollama on this
PC). Paste its key and the model's name, press Test, then choose it. It then gets everything you
say and what the tools find. Second opinions and dictation clean-up stay on Claude. Settings →
"Who does background jobs" can hand jobs to it too; such a job can't use the screen, mouse and
keyboard (only Claude can). Fill in the two prices to see its cost under Spending.

**Watchers.** Jarvis speaks up on its own, without Claude: "In 10 minutes: Standup" before
a calendar event, "New email from Ana: Lunch tomorrow?" for new email Gmail marked important,
and "Heads up: rain is likely around 16:00" when it is dry now and rain is coming within
three hours. Meetings and email need the google plugin set up; rain needs your city in the
weather plugin. Until then the watchers stay silent. They are also silent from 22:00 to 7:00
(change it in ⚙) and after "do not disturb" or "do not disturb for two hours", until "do not
disturb off". Timers and reminders still ring. Each watcher has its own switch in ⚙.

What they notice during quiet time is not lost: new email and meetings that started are kept
for a day and told once. You hear "While I was quiet: …" when you have been back at the PC
for about three minutes, or right away when you ask "what did I miss?", or as part of the
morning briefing if that reaches you first. Rain warnings are not kept.

**Files.** "Find the PDF about taxes I downloaded last week", "what does my rental contract
say about the notice period?", "open the newest screenshot". Jarvis searches file names in
Documents, Downloads and Desktop (add more folders in ⚙), reads text, PDF and Word files so
Claude can answer from them (the first 8,000 characters are sent to Claude), and opens
documents and media for you. It never changes or deletes a file and never opens programs or
scripts.

It also searches inside files: "which document mentions the notice period?". For that it
keeps an index of the text of your PDF, Word, text and Markdown files (up to 30 MB each) in
`data/plugins/files.db` on this PC. The first build starts a minute after Jarvis starts and
takes several minutes (about 7 for 2,800 documents, about 100 MB on disk); after that it
checks for new and changed files every half hour. Only the passages that match a question
are sent to Claude. Turn it off in ⚙ under the files plugin ("Search inside files").

**In the window.** "Activity" shows the newest background task with a Cancel button while it
runs, and a Do not disturb switch. "My things" has your routines with their steps, a Run button
and × to delete one. To change a routine, say it again with the new
steps; the new version replaces the old one.

**Live mode.** "On my screen, turn on night light in Settings." Jarvis asks once, puts its own
window away and then clicks and types while you watch, usually a few seconds for a small job and
a fraction of a cent. Talk to it while it works and it changes course: "no, the blue one", "and add a
second one". Its hands rest while you speak, but at a pause in your sentence it already looks at the
screen and plans; it acts when you are done, and only if the rest didn't change your mind. Say "stop" or "let me do it", or press
Esc, and it stops. Questions ("what time is it?") and timers are answered as always. It asks again
before send, delete and pay buttons and never types passwords or card numbers. A small bar at the
top shows what it is doing, and Jarvis's own pointer flies to the place it is about to use. When it
needs a yes, the bar grows into a card with Yes and No that you can click, or just say it; no answer
means no. If the button changed while you were deciding, it isn't clicked. Password managers are black
in every screenshot Claude gets (not their little pop-up inside a browser). The idea of the bar and the
pointer comes from [Opensky](https://github.com/saadkamal/opensky) (MIT license).

You keep your mouse meanwhile. Jarvis presses buttons without it where the app allows that; otherwise it
borrows the pointer for less than a tenth of a second and puts it back. So work in another window next to
it or on a second screen: that window is black in the pictures Claude gets, and Jarvis never clicks or
types there. Typing needs your keyboard, so it waits until you pause and gives it back afterwards. When
your window covers Jarvis's, or you do something in Jarvis's window, it waits and then looks again. To
have it stop as soon as you move the mouse, as before, turn off "Keep your mouse in live mode" (settings
of Background tasks). Background jobs that use the screen always stop then.

**Guide mode.** "Show me on my screen how to turn on night light", or the "Show me how" button. Jarvis
points at the right place with a ring around it, says what to do and waits; you click, and it shows the next step. It
can't click or type itself. Say "next step" when it doesn't notice you are done, and press Esc or say
"stop" to end it. It sends a screenshot to Claude after each of your steps (about $0.002 for a small job).

**Background tasks.** "In the background, compare the three best robot vacuums under 400
euros and make a report." Jarvis says it's on it and stays free for other
questions; a more capable Claude model (Opus, or Sonnet if you choose it in ⚙) works alone
with Jarvis's tools and Jarvis announces a short result when it is done. "Tell me the
details" gives the rest, "cancel the background task" stops it. Up to four tasks work at the same
time, and you can ask for several in one sentence; only one can use your screen. Each has at most
40 steps (change it in ⚙). The worker has a limited list of research tools. It can read notes and
create report cards. Ask Jarvis directly to write a note or change a task. Each task costs Claude credit: a few cents for a small one,
more for long research.

**Tasks list.** The Tasks button shows every task: what needs you, what is working, what is ready for
review and what is done. Open one to see its own conversation, change it while it works, go on with it
afterwards ("make it cheaper") or mark it as done. While a task is open, "it" means that task when you
talk. Ask "how's the hotel one going?" or "what are you working on?" at any time. Results wait until you
stop talking, and tasks that finish together are told in one go.

**Check-in.** Every three hours while you are at the PC, Jarvis looks for important email you haven't
answered and promises that are due. It speaks up only when something matters and can put a draft reply in
your Gmail; it never sends one. Ask for it with "is there anything I should know?". Turn it off or change
the hours in ⚙ under watchers.

**Screen.** Ask about what you are looking at: "what's this error?", "summarize this page",
"what does this setting do?". Jarvis takes a picture of the window you are working in (all
screens when you typed the question in the Jarvis window, or ask about "my whole screen") and
sends it to Claude with the question. The picture is not saved to disk. Only the newest picture stays in the conversation: when you ask again, the older one is removed, so many screen questions don't make every later answer cost more. Turn the `screen`
plugin off in ⚙ if you never want this.

**Memory.** Jarvis remembers facts you tell it between days ("remember I like 21 degrees"),
stored only in `data/plugins/memory.db`. Claude sees the saved facts with every question, so
"set the heating the way I like it" or "what's my sister's name?" just work; Claude can also
save a fact itself when you ask in other words, and forgetting one asks for a yes first. "About
you" on the left lists every fact: click one to correct it, × forgets it. Once a day, if there are
new facts, Claude Haiku merges the ones that say the same or contradict each other (the newest
wins); the page shows what changed, with "Put back". When something changes ("I work at Y now"), Claude
offers to update the old fact instead of adding a second one.

Claude can also search your past conversations ("what was that restaurant I mentioned last
week?"). They are stored in `data/jarvis.db`; only the matching messages are sent to Claude.
Forgetting a fact doesn't delete the conversation where you said it.

### More things Jarvis can do

The automatic tests use stand-ins for the microphone, windows, email and phone. Voice, music, closing apps
and questions from the phone have been used for real, and what went wrong there was fixed from Jarvis's own
history (0.13.2). Most of the rest, like Google (email, calendar) and calls to a normal phone number,
hasn't been tried for real yet.

**Follow-up without the key.** After Jarvis answers, the microphone stays open for about ten
seconds, so "and tomorrow?" needs no key and no name. It only opens after an answer
(not after a timer or an error). ⚙ → Voice →
"Listen for a follow-up" turns it off.
While another app plays music, a video or a call, a follow-up does need "Jarvis" or the key, so
that Jarvis doesn't answer a song. When it leaves something alone, a short line above the typing box says why.

**Interrupt.** Just start talking while Jarvis thinks or speaks: it goes quiet and listens (the
talk key does the same). "Stop" only silences it. An echo canceller removes
Jarvis's own voice from the microphone, so this works on speakers; with very loud speakers it
can miss your first words, and headphones always work best. ⚙ → Voice → "Stop when I talk"
turns it off.

**Offline.** Without internet, instant commands (timers, volume, routines…) keep working. A
question that needs Claude is answered with "I'm offline. Timers, volume, routines and other
instant commands still work."

**Self-check.** "Run a check": Jarvis tests the internet, the Claude key, every plugin, Google
sign-in, the weather city, the microphone and the speech model files, and says what is broken.
It costs nothing.

**Undo.** "Undo that" within five minutes. Volume, mute, do not disturb and text Jarvis just
replaced go back at once. Undoing a note, timer or routine means deleting or re-saving
something, so Jarvis asks for a yes first.

**Window control.** "Put this on the left half", "maximize this", "minimize this", "switch to
the browser". "Close this window" asks for a yes. Jarvis never moves or closes its own window.

**Explain this (Ctrl+3).** Press Ctrl+3 in any app. With text selected, Jarvis explains that
text; otherwise it looks at your screen. ⚙ → Voice → Explain key changes it or turns it off.
It presses Ctrl+C to find the selection, so it is skipped in terminals.

**Meeting notes.** "Start meeting notes" records your microphone until "stop meeting notes"
(90 minutes at most). The recording becomes text on this PC and is deleted; only the text goes
to Claude, which writes a summary with decisions and action items into your notes. People on a
call are only heard if they come out of your speakers. Telling them is up to you.

**Email triage.** "Go through my inbox": Jarvis reads your unread important emails (Google must
be set up), says what each one wants and proposes a reply. Before any email goes out it asks
"Send the email to …?" and waits for your yes, one email at a time.

**Memory suggestions.** Once a day Claude Haiku looks at what you said and finds lasting facts
about you. Nothing is saved on its own: Jarvis says "I noticed two things worth remembering",
you say "review memories", then "save all", "save the first" or "skip all". Off switch in the
memory plugin's settings.

**People.** "Ana is my sister, her email is ana at example dot com", then "email Ana" works
(sending still asks). Once a day it also adds people from Gmail, but only senders you have
written to yourself. "When did I last hear from Mihai?" answers right away.

**Daily journal.** "What did I do today?" gives a few lines from what you asked Jarvis, today's
calendar and today's notes, and saves them in your notes. "What did I do on Tuesday?" reads a
day back.

**Clipboard history** (off by default, clipboard plugin settings). Jarvis keeps the last 30
texts you copy for one day, only on this PC: "what did I copy before this?", "put back the link
I copied an hour ago". Text that password managers mark as private is never kept.
My things shows them too: copy one again, pin it (pinned ones stay) or delete it.

**Focus sessions.** "Focus for 45 minutes" turns do not disturb on for that time; at the end
Jarvis tells you what it held back. "Stop focusing" ends it early.

**Quick capture.** Select text and say "capture this as idea for the report": the text, the
window's title and your comment become a note.

**Ask your documents.** "What does the rental contract say about the notice period?" Jarvis
reads the whole file, picks the passages that match your question and names the page. It
matches words, not meaning. (The search over everything you saved can also match meaning, with an OpenAI key.)

**Travel and deliveries** (off by default, watchers settings). "Your package from DHL is out
for delivery", "Check-in is open for your flight to Bucharest". The sender must be a known
carrier, airline or shop and the subject must state a clear status. It doesn't know departure
times.

**Second opinion.** "Think harder about that" sends the question to Claude's strongest model;
Jarvis reads its answer a few seconds to a minute later and says the cost when it is a cent or
more.

**Telegram** (off until you enter a bot token from @BotFather). "Tell Ana I'm ten minutes late"
reads back the recipient and text and sends only after your yes, only to contacts you listed
in settings as name=chat id. "Any Telegram messages?" reads what people wrote to the bot. With
your own chat id set, what you write or say (voice notes) to the bot is a question to Jarvis,
answered in the chat and not out loud at the PC; /tasks and /waiting list jobs and approvals.
Only the answer to your own question goes back, never something asked at the PC meanwhile. A
"yes" is never taken from Telegram. Telegram is not end-to-end encrypted.

**Jarvis on your phone** (iPhone and Android). Open Settings → Your phone at the PC and follow the
steps: install Tailscale on the PC and the phone (free, the same account on both; the panel has a QR
code that opens it on the phone), turn on MagicDNS and HTTPS Certificates in your Tailscale account,
then scan Jarvis's QR code (5 minutes, one use) and choose a PIN. On Android, tap Install on the page
after that. On an iPhone, add it first and
enter the code in the app on your Home Screen (the page says so): it is separate from Safari there. In it:
- **Home:** talk hands-free, today's calendar and timers, what waits for your yes
- **Chat:** type, send a voice note or a photo. The answer shows while it is being written, with what Jarvis is doing
- **Control:** music, volume, mute, lock, sleep, see the PC's screen, send text or a link to the PC,
  modes, your protocols, and lights, plugs and TVs through Home Assistant
- **Tasks and Files:** see and cancel background jobs, open what Jarvis made, send a file to the PC

**Calls both ways.** Tap "Talk" beside the writing box to call Jarvis: you both talk at the same time, as in a real call. Say "call
me", "call me in ten minutes" or "find my phone" and Jarvis calls you: the Android app rings like any call, also while it is closed
and the phone is locked, and the other ways you set up (notifications, Telegram, ntfy) ring too. On a locked phone
the app never shows why it calls; only Telegram writes the reason in your own chat. **When a call doesn't get through**, press "Check the calls" under Your phone at the PC: it tries the address, the
phone and Windows' firewall, and says which one is in the way. "Let my devices in" opens the firewall for your own Tailscale
devices only. The PC must be on and awake.

Turn on notifications in its options (top right): timers, finished tasks and questions then reach
the phone while the app is closed and you are away from the PC. On an iPhone this works only from the
Home Screen. The PC must be on: the phone can put it to sleep but can't wake it. (Another
computer with Jarvis that is always on can, with Wake-on-LAN.)

You answer approvals of background jobs, protocols and schedules with the PIN. Payments, deleting and calls always wait
for the PC. "Unpair my phones" disconnects every phone. In the chat, questions from the phone
show a 📱 and belong to the same conversation as the PC's.

*Threat note.* The companion server listens only on this PC's Tailscale address (never 0.0.0.0
or a public address), only over HTTPS, checks the Host name, limits requests per device and
address, and serves only files directly in Documents\Jarvis (never a path the phone names).
The phone keeps its device token in the browser's storage, so anyone with your unlocked phone
can chat with Jarvis and use the music, volume, lock, modes and lights, and put text or a link on the
PC. Sleep, switches, protocols and the screen need the PIN (one right PIN is enough for 5 minutes), also
when you ask for them in the chat,
approvals need it every time, and 5 wrong PINs lock the phone out until you pair it again. Jarvis
stores only a hash of the token and of the PIN. Files from the phone get a new name in
Documents\Jarvis, never replace one, and are never programs. Notifications pass through Google,
Apple, Mozilla or Microsoft, encrypted so only your phone can read them. The certificate puts the
PC's Tailscale name in a public list, as every web certificate does.

**Browser control** (⚙ → Tool servers → Browser control, needs Node.js). Jarvis gets its own
Edge window, not signed in anywhere. Reading a page is immediate; opening, clicking, typing and
pressing Enter each ask for a yes. It opens https pages only and never types passwords or card
numbers. The tool names were taken from the server's documentation and never run here.

**Installer and updates.** `packaging\build_installer.ps1` builds a setup program (needs Inno
Setup; steps in `packaging/README.md`). Every four hours Jarvis asks GitHub whether a newer release
is out, shows "Update to ..." in the menu and says it at most once a day. "Check for updates" asks at
once. "Update Jarvis" (asks for a yes) or "Update now" downloads the installer (a broken download goes
on where it stopped), checks its size and SHA-256 against what GitHub lists, unpacks the new version
beside the old one and starts it once to see that it works. You go on using Jarvis meanwhile. Then it
saves a copy of your data, waits until no call, protocol or sentence would be cut off, closes, swaps
the two versions and starts again. If the new version doesn't show its window, the old version is put
back by itself. Nothing is downloaded by itself, unless you switch on "Get updates ready by itself"
(Settings → Plugins → updates); it still installs only when you say so. "Go back to the previous version" does that later too, and
"Reinstall Jarvis" / "Install again" installs the newest release even when it isn't newer.
The Updates panel (the button in the menu, or Settings → General → Updates → "Show") lists every
version with what's new (`plugins/updates/notes.py`) and, under "Every change", each commit with the
parts of Jarvis it touched, also for the newer versions you don't have yet; it opens once after an
update. The installed app can update itself; a copy run from the source code can't.
While the repository is private, save a GitHub token that can only read it in Settings →
Plugins → updates.

**Goals, habits and reviews.** "My goal is to finish the thesis by June", "I went to the gym", "how are my habits?". "Do my
evening review" and "do my weekly review" bring jobs, goals, habits, promises and the calendar together; the briefing plugin's
settings can start both by themselves.

**Money by voice.** "I spent 35 lei on coffee", "I got 500 lei for tutoring", "how much can I spend today?". It writes to Finance
Helper after a yes. Paste its quick-capture link in Settings → Plugins → money once.

**Prices.** "Tell me when these headphones get cheaper" with the shop's link: Jarvis looks once a day and tells you when the price
drops. It reads the price shops publish for search engines; a shop that hides it can't be watched, and Jarvis says so.

**Timetable.** Drop a photo or PDF of your timetable on the window and say "save my timetable". Then "what's my next class?",
"when is my algorithms exam?", a reminder before each class if you want one, and all classes into Google Calendar with one yes.

**Interpreter.** "Start interpreting" (needs English and Romanian together, Settings → Voice): what is said in one language is spoken
in the other until "stop interpreting".

**Lights and plugs.** Through Home Assistant (its address and a token in Settings → Plugins → lights): "turn off the kitchen light",
"dim the bedroom to 30 percent". Plugs and other things ask first; doors, locks, gates and alarms are never touched.

**Notion.** "Save this to Notion" makes a page under the page you chose, after a yes (token and page in Settings → Plugins → notion).

**Find my file.** "Find the PDF about taxes", "where is my thesis document?": the files found are buttons under the answer.

**Window layouts.** "Save this window layout as study", "restore my study layout". Windows that aren't open are named, not opened.

**Part of the screen.** Ctrl+6, draw a box, then ask about it. The picture also lands on your clipboard.

**Games and presentations.** While something is full screen, Jarvis keeps its alerts and tells you them afterwards in one go. Timers,
alarms and reminders still come.

**From the phone.** The camera button in the phone app's chat sends a photo into the conversation. On Android, with the page on the home screen,
"Share" in another app fills in the question; nothing is asked until you press send.

**Backups and a second PC.** Settings → General: a folder Google Drive or OneDrive keeps online gets a copy of each daily backup
(it holds your memories, notes and conversations, never your keys). A shared folder also carries settings and protocols to a
second PC, only when you click. Protocols arrive without what starts them by itself.

**The same API keys on all your PCs.** Settings → Backup: choose the shared folder on both PCs, then switch on "The same keys on all
my PCs" with one password (Jarvis can make one). From then on a key you add, change or remove on one PC follows on the others within a minute
or two. In the folder the keys are locked with that password. A Telegram bot, PINs and sign-ins stay on their PC, and your phone needs no keys.

**When the voice stops.** The window says what happened in plain words, tries again by itself and has "Copy for Claude": a report
with the last errors, without keys, email addresses or your Windows name. Look at it first under "What gets copied".

**How fast it starts.** Settings → Speed shows the seconds the last start took and which part took them.

**How fast it answers.** `python scripts/whole_path.py` measures from the end of a sentence to Jarvis's first sound, with a pretend
microphone and speakers, so you hear nothing and don't have to talk. It is free; `--claude` asks real questions, about a cent each.
`python scripts/cartesia_speed.py --real` measures how soon Cartesia's voice starts from your network, with your key (about 900 credits).

**Without internet.** With Ollama on this PC, Settings → AI → "Without internet" lets a small local model answer simple
questions. It has no tools and doesn't see your conversation.

**Tool cost.** `python scripts\tool_cost.py` shows the tokens each plugin's tools cost; the
tools are cached, so their number does not slow answers (448 ms to the first word with all 60,
453 ms with none).

**Right tool?** `python scripts\tool_choice.py` sends about 100 made-up sentences to Claude and checks
which tool it wants to call, without running any. Use it after adding a plugin or changing a tool's
description: `--json before.json` first, then `--against before.json`. It makes about 100 paid calls
(a few cents) and sends nothing of yours.

**Romanian.** Choose Parakeet v3 in the voice settings: it recognises Romanian, also mixed with English,
about as fast as English. The common instant commands and a spoken yes, no or stop work in
Romanian; replies of the rarer plugins are still English. (Whisper small works too, but takes 1.6–3.1 s
for each sentence.)

### Windows control (MCP tool servers)

⚙ Settings → "Tool servers (MCP)" → **Windows control (Windows-MCP)** lets Claude see
what's on your screen, open, switch and resize windows, and click, type, scroll and press
shortcuts in your apps ("open Notepad and type hello", "put Spotify on the left"). It is
off by default. It needs [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`):
Jarvis starts the server with `uvx windows-mcp` (the first start downloads it). Reading the screen, waiting, switching to an open app, scrolling vertically
at the pointer up to five ticks, and Back or Forward (Alt+Left or Alt+Right) can run
directly. Clicks, typing, launches, resizing and all other shortcuts ask first. Each call shows under ≡ activity. If the server can't start, the card in ⚙ says
why and Jarvis carries on without it.

Press the talk key while Jarvis is speaking to cut it off. Saying only "stop" or "never mind"
keeps it quiet. The language setting changes what Jarvis understands, the language it replies
in, and its voice (the first use of a language downloads its voice, about 60 MB).

### Web search, media, briefing

- **Web search** ("Who won the match last night?"): Claude searches with Anthropic's web
  search, about $0.01 per search on your API bill. Answers that need it take ~4–6 s.
- **Media** ("Pause the music", "Next song", "What's playing?"): controls whatever app is
  playing (Spotify, YouTube in the browser, ...) through Windows' media controls.
- **Briefing** ("Good morning"): weather, today's calendar, timers and notes in a few sentences.

### Google Calendar and Gmail (one-time setup, ~10 minutes)

Click **Connect** on the left of the window. It lists the steps with a button that opens the right
Google page for each:

1. Create a project in Google Cloud (any name).
2. Enable the **Google Calendar API** and the **Gmail API**.
3. Set up the consent screen: app name, your email, audience **External**, then **Publish app**:
   otherwise Google signs you out every 7 days. Google will warn that the app isn't verified;
   that's expected for your own app.
4. Create an OAuth client of type **Desktop app** and press **Download JSON**.
5. Press **Sign in to Google**. Jarvis reads the newest `client_secret…json` in your Downloads
   folder, keeps the client in Windows Credential Manager, and opens Google's sign-in. You can
   delete the file afterwards.

Or paste the client ID and secret yourself in ⚙ → Plugins → google. Sending an email or adding
an event always asks for a spoken yes.

### Faster web search (optional)

Without setup, web questions use Anthropic's web search (4–6 s, about $0.01 each). For
answers in about 1–2 s, create a free key at tavily.com (1,000 searches a month, no credit
card) and paste it in ⚙ → Plugins → web → Tavily API key.

### Phone calls

**Jarvis calls for you.** Say "call the dentist at +40 21 123 4567 and find a time next week after
3, not Wednesday — bring me the options". Jarvis shows the whole plan (number, goal, limits, what
it may and may never say) and dials only after your yes. On the call it first says it is an AI
assistant calling for you, agrees to nothing unless you allowed it for that call, and comes back
with the options that fit. Say "hang up" or "pass the call to me" at any time; "tell the call …"
answers its questions. Emergency and premium-rate numbers are never called. No audio is recorded.

**On WhatsApp and Viber, for free.** "Call Ana on WhatsApp at +40 721 000 000 and ask if dinner at 8
is fine." Jarvis opens the chat in the Windows app, checks that the number the app shows is the one in
the plan, presses the call button and speaks to the person itself. If it can't be sure whose chat is
open, it doesn't call. It never presses Viber Out, Viber's paid calls. The next time the name is
enough. You need:

- WhatsApp or Viber for Windows, signed in on this PC
- the free [VB-CABLE](https://vb-audio.com/Cable), which carries Jarvis's voice into the app. Jarvis
  sets it as that one app's microphone for the call and gives the app its own back afterwards

Calls need the PC awake and unlocked, and the chat window comes to the front for a moment. You hear the
other person through your speakers; Jarvis's side is in the task card. Jarvis can call, not answer.

Phone calls cost money (every carrier charges for the normal phone network). Jarvis uses **Telnyx**,
about $1 a month for a number plus about a cent a minute: make an account, buy a number, create a
Call Control connection, then fill in ⚙ → Plugins → calls (provider, key, connection id, number,
your name, your mobile). The call audio reaches this PC through **Tailscale Funnel**: run once
`tailscale funnel --bg --https=8443 http://127.0.0.1:8767` and enter the Funnel name. Limits by
default: 10 minutes a call, 5 calls a day, $10 a month.

**Messages on Viber and WhatsApp.** "Open Viber, find Ana and write hi." After your yes Jarvis does it on
your screen while you watch: it searches for the name, opens the chat, checks the name at the top, types
and asks once more before it sends. When nobody or more than one person fits, it writes nothing and says
so. To see what is on the screen, Claude gets pictures of it, so also of the chats that show.

**You call Jarvis, for free.** In Jarvis on your phone, tap Talk to Jarvis. It is a live call: the
microphone stays open, Jarvis answers in its own voice, and you can talk over it. A cough or "mm-hmm"
only pauses it; "stop" or a tap on the ring ends the answer. If the connection drops, the
phone calls back by itself. In the browser, keep the page open and the screen on during a call; the
Android app goes on with the screen off. When no live line is
possible, the call takes turns: say a sentence, then wait for the answer. The sound is encrypted and goes
straight between your phone and your PC, so the call itself costs nothing and only your paired phone can do it. (Telegram bots can't take voice calls; send a voice
note there instead.)

**Just say "Jarvis".** In Jarvis on your phone, tap "Listen for “Jarvis”" on the start or in the menu and put the phone near you,
best on the charger. Then say "Jarvis, play some jazz" or "Jarvis, what's on tomorrow?" without touching
anything; for ten seconds after an answer you can go on without the name. The screen turns almost black
but stays on, and your PC stays awake meanwhile. It goes on until you switch it off, also after a real phone
call or after you closed the page (open it again). What is said without the name is dropped on your PC. What
needs your yes still needs it at the PC or, for background tasks, with your PIN. On Android, hold the Jarvis
icon for a "Listen for Jarvis" shortcut.

**You call Jarvis from any phone line.** Without internet on the phone, dial your Telnyx number from your
own mobile, type your PIN on the keypad and talk; Jarvis answers in its own voice, and you can talk over it.
It asks what the phone's chat can ask: nothing is approved by a spoken yes, and the screen, protocols and
sleep stay behind the phone app's PIN. It costs the same cent a minute and counts for the monthly limit, not
for the calls a day. Set-up, after the Telnyx steps above:

1. Run once `tailscale funnel --bg --https=443 http://127.0.0.1:8768`.
2. In Telnyx, set the webhook of your Call Control connection to `https://<your Funnel name>/telnyx/inbound`
   (API v2) and assign your number to that connection.
3. In ⚙ → Plugins → calls enter Telnyx's public key (Mission Control → Keys & Credentials → Public Key),
   a PIN of 4 to 8 digits, your mobile with the country code, and switch on "Answer inbound calls from my
   mobile number". The settings say in one sentence what is still missing.

That address is on the public internet, so Jarvis answers only what Telnyx signed, only your mobile number,
and only after the PIN: three wrong PINs end the call, five in a day refuse calls until tomorrow. A caller's
number can be forged, which is why the PIN is asked every time. Not in private chat.

### Alarms and reminders on your phone

"Wake me up at 6:30 every weekday", "Set an alarm for 7 am". An alarm rings with Windows'
alarm sound until you say or type anything; "Snooze" (or "Snooze for 5 minutes") brings it
back.

To also get notifications on your phone when you're away from the PC: install the free
**ntfy** app, subscribe to a long, random topic name (anyone who knows the name can read it),
and enter the same name in ⚙ → Plugins → phone. In ⚙ → Notifications you tick which kinds
arrive with their full text (timers, reminders, alarms, finished jobs and approvals at first);
the others arrive as one line without details ("a new email arrived"). Nothing is sent in
private mode. "Send this to my phone" works too and asks for a yes first.

### Fixing words Jarvis keeps mishearing

```powershell
.\.venv\Scripts\python scripts\mishearings.py
```

It reads what you said to Jarvis.exe and lists sentences that went to Claude although they
sound almost like an instant command ("What chime is it?"), with the words that differ.
Add a pair like `"chime": "time"` to `SOUND_ALIKES` in `brain/router.py` to fix one.
`--db data\jarvis.db` checks the source version's history instead.

### Backups, health and privacy

- **Backups**: every day, while you're away from the PC, Jarvis zips all its databases into
  `Documents\Jarvis backups` (the last 14 are kept; a second folder such as Google Drive can be
  set in the housekeeping plugin's settings). "Back up now" makes one at once. Passwords and keys
  stay in Windows and are never in a backup. The search indexes are left out: Jarvis builds them again.
- **Restore**: close Jarvis, then run
  `.venv\Scripts\python scripts\restore.py "<the backup zip>" --data "%LOCALAPPDATA%\Jarvis\data"`.
  The replaced files are kept in `data\replaced-<time>`.
- **How is Jarvis doing?** One report: background loops, approvals waiting, actions that may not
  have gone through, plugins with problems, speed, spending, disk, last backup, errors in the log.
  "Run a check" now also checks the database, disk space and the loops.
- **What is kept and what leaves the PC**: `documentation/privacy.md`. The talk log is trimmed
  after 90 days, the cost log after a year; the conversation history is kept.
- **Tests**: `pytest -m "not slow"` is the quick set; tests can't reach the internet
  (`tests/conftest.py`). GitHub runs them on every push; a `v*` tag builds the installer from
  `requirements.lock`.

## Project layout

```
core/      event bus, config, logging, plugin manager, latency logger
brain/     intent router (no LLM, Pipecat processor), plugin + MCP tool bridge, confirm gate
voice/     Pipecat pipeline assembly, STT choice, push-to-talk, latency probe
ui/        pywebview window (ui/web/), Ctrl+1 hotkey, icon
plugins/   one folder per plugin (plugin.json + plugin.py)
spike/     Pipecat experiments and latency benchmark
scripts/   small tools, e.g. finding words Jarvis mishears
tests/     pytest tests
```

## Writing a plugin

Each plugin is a folder in `plugins/` with a `plugin.json` manifest and a `plugin.py` containing
one `BasePlugin` subclass. Copy `plugins/clock/` to start. **[PLUGINS.md](PLUGINS.md) is the
step-by-step guide**; the exact interface is in `core/plugin.py`.

- **Intents** answer instantly without the LLM: regex patterns matched against the whole sentence
  (case-insensitive, trailing `.?!` ignored); named groups like `(?P<city>\w+)` reach the handler.
- **Tools** are functions Claude can call, named `<plugin>__<tool>`. Anything that
  sends, deletes, spends money or changes system settings must have `risk="confirm"`.
- A plugin that fails to start, or fails 3 times in a row, is disabled; the app keeps running.

Try plugins without voice or the LLM:

```powershell
.\.venv\Scripts\python -m core.plugins_cli
```

Type "what time is it", `/tool clock__now`, `/disable clock`, or an empty line to quit.

Chat with the full brain by typing (plugin intents answer instantly, everything else goes to
Claude Haiku, which can call plugin tools; risky tools ask for a yes first):

```powershell
.\.venv\Scripts\python -m brain.repl
```

## Voice and hologram settings

### The voice room

Settings → **Voice room**. Pick a voice on the left, turn its knobs on the right, write a sentence and press **Play**. The
last five takes stay to compare ("Play again"), each with the time until its first sound; **Use this one** makes Jarvis
speak like that take. What you change counts from the next answer on, without a restart (only another model on this PC
starts the voice again).

| Voice | What it costs | What you can turn |
|---|---|---|
| The voice on this PC: Kokoro, Supertonic, Piper | free, works without internet | voice, your own mix of two Kokoro voices, speed, pauses, warmth |
| Microsoft's online voice (edge-tts) | free, no key | voice, speed, pitch |
| ElevenLabs | free: about 20,000 letters a month, no card | voice, speed, steadiness, expression |
| Speechify | free: 500,000 letters a month, no card | voice, speed |
| Cartesia | free: 20,000 credits a month | voice, speed, mood |
| Microsoft Azure | free tier F0: 500,000 letters a month; Azure may ask for a card | voice, speed, pitch |
| Amazon Polly | free: 1 million letters a month for 12 months | voice, speed |
| OpenAI | paid by use | voice, how it should speak in your own words |

- **Keys**: paste one, Jarvis checks it (which uses nothing of the free amount) and keeps it in the Windows Credential
  Manager. Paste another one any time, or remove it. Amazon wants two parts: the access key ID and the secret.
- **Free only** (Azure and Amazon could send a bill; on by default): Jarvis counts the letters it sends and stops 5 % early.
  What you use elsewhere isn't counted. The others only stop when their free amount is over.
- **Supertonic** (400 MB, downloaded the first time you use it) speaks English and Romanian with the same voice, on this PC.
- A voice that can't speak (no internet, a refused key, used up, too slow) hands the sentence to the next one in your order.
- Where the free amounts were read, and when: `documentation/voices.md`.

### Cartesia's voice

A natural online voice (model `sonic-3.6`), in Settings → Voice room → Cartesia:

1. Make a free account at [play.cartesia.ai](https://play.cartesia.ai) and stay on the **Free** plan (20,000 credits a
   month, about 27 minutes; one credit per letter; for personal use).
2. Press **Get a free key** (play.cartesia.ai/keys), make a normal API key (not an admin key) and copy it.
3. Paste it under **Cartesia API key** and press **Save key**. Jarvis checks it, which costs no credits, keeps it in the
   Windows Credential Manager and lets Cartesia speak first.

- **Free only** (on by default): Jarvis counts the letters it sends, stops 1,000 credits early and lets your next voice
  speak until the credits renew. Set the day they renew as Cartesia's page shows it; Jarvis starts again a day later.
  Jarvis can't see your balance or your plan with a normal key. What you use elsewhere isn't counted; when Cartesia
  itself says the credits are used up, the next voice speaks too. On the Free plan Cartesia can't charge you at all.
- **When it can't speak** (no internet, a refused key, no sound within 1.2 seconds), the next voice in your order says the
  same sentence and the rest of that answer. The next answer tries Cartesia again.
- The phone, Telegram and calls use the same order and count as well.
- `CARTESIA_API_KEY` as an environment variable still works; a pasted key goes first.

### Online voice (edge-tts)

Jarvis speaks with edge-tts (`pip install edge-tts`, already in the project's dependencies) and
keeps Kokoro/Piper as the fallback. Each reply is cut into a short first piece and whole
sentences; every piece streams from Microsoft and starts playing as its first MP3 bytes arrive,
so you can still talk over Jarvis as before. What Jarvis says is sent to Microsoft.

- **Race**: the local voice makes each piece too, and speaks it when Microsoft's has no sound after
  about half a second. So the voice can change now and then; `edge` below never does that.
- **Fallback**: an error or no internet → the local voice speaks the rest
  of that reply (written to the log as `edge-tts failed (...)`). The next reply tries edge-tts
  again; after two failures in a row it waits two minutes first. A quick check of `speech.platform.bing.com` (≤ 0.5 s, in the background, at most every
  30 s) sends an offline PC straight to the local voice.
- **Settings** (Settings → Voice room, saved in `data/jarvis.db`):

  | Setting | Values | Default |
  |---|---|---|
  | `voice_order` | who speaks first, second, third: `edge`, `elevenlabs`, `speechify`, `cartesia`, `azure`, `polly`, `openai` (each with its key), `local` (nothing comes after it) | empty: what `tts_engine` says |
  | `tts_engine` | counts only while no order is saved: `auto` (edge-tts, local fallback), `edge` (online only, a failure is shown as an error), `kokoro` (local only, as before) | `auto` |
  | `edge_voice` | English voice, e.g. `en-GB-RyanNeural`, `en-US-AndrewNeural` | `en-US-BrianMultilingualNeural` |
  | `edge_voice_ro` | `ro-RO-EmilNeural` or `ro-RO-AlinaNeural`, used when the language is Romanian ("speak Romanian") | `ro-RO-EmilNeural` |
  | `edge_rate` | speed, `+10%`, `-5%` | `+0%` |
  | `edge_pitch` | pitch, `+5Hz`, `-10Hz` | `+0Hz` |

  The environment variable `TTS_ENGINE=edge|kokoro|auto` narrows the order
  (`setx TTS_ENGINE kokoro`, then restart Jarvis). Other languages than English and Romanian
  use the local voice.
- **Kokoro's colour** (mood blend, pauses, room) applies only when Kokoro speaks. Romanian has no
  Kokoro voice, so its fallback is Piper.
- **Cache**: short common replies ("Okay.", "Yes sir.", "Let me check.", greetings, the offline
  message…) are kept per voice as WAV files in `data/tts_cache/` and play without synthesis.
- **Measure**: `.venv\Scripts\python.exe scripts\tts_latency.py` speaks one English and one
  Romanian sentence with each engine and prints the time to first audio (`--quiet` only measures).

In the voice room, compare Fast (Piper), Balanced (Kokoro int8), Natural (full Kokoro) and Supertonic.
Both Kokoro choices are for English. The first use may download a model. Jarvis doesn't listen while a take plays.

Save a microphone selection first. With your usual output selected in Windows,
choose **Calibrate microphone**. Follow the prompts for quiet, speech, short commands,
listening and interrupting. Commands are suspended during this check. Only the
device names, noise thresholds and starting gain are saved. Repeat with headphones
and speakers separately. Jarvis checks for device changes when idle and restores
saved levels for the active pair. **Reset calibration** clears the current pair.

In full screen, the WebGL sphere reacts to your microphone, Jarvis's voice
and the current task. Balanced targets 30 frames per second. Full targets 60.
Both reduce detail when frames fall behind. Minimal and reduced motion keep
a still image with status colors. If WebGL is unavailable the CSS rings return.

## Choosing results and controlling permissions

Enable **Browser control (Playwright MCP)** under **Tool servers (MCP)**.
Try "Search YouTube for relaxing music", then "play the second one",
"no, the one below it", and "back to results". Jarvis checks the destination.
A video opening does not guarantee playback if Edge blocks autoplay.
The list counts distinct recognized video links or English Wikipedia articles
in the browser snapshot, in page order. The browser has its own Edge window.
Sign-in screens, cookie prompts and redirects can prevent verification.

One local yes covers that search and its verified links for five minutes.
To skip this question for future direct searches, check the site in Settings
and save. "End navigation" forgets the current list. Uncheck the site and
save to remove lasting trust. This permission never covers typing or form
submission. Tool calls are logged with search arguments redacted.

With **Windows control** enabled, try "scroll down" or "click the second one"
in a focused window with one vertical list. Check the label on the confirmation
card. Jarvis checks the list again before clicking. If the window changes,
start again. A changed screen alone cannot establish what an app did.

"Next tab" and "previous tab" use the Windows plugin and a focused browser.
Edit the trusted browser list in that plugin's settings to restrict shortcuts.
The opposite shortcut usually returns to the previous tab.

## Follow-ups, private chat and reliability

Try "What's the weather in London?", "And tomorrow?", then "What about here?"
A local weather answer keeps its city and day for up to two minutes, until the
topic changes. "Here" uses your saved city. Other follow-ups use the current
conversation, including the written part of a draft. Starting a new chat clears
the previous context. Editing a draft gives no permission to send it.

Click **Private** or say **Enter private mode**. Wait for the banner and Ready
before saying anything private. The command itself is part of the previous chat.
Private chat starts with a fresh model context and no plugin tools or saved
memories. Jarvis skips chat history, talk-log entries, new voice recordings,
automatic learning and diagnostic logging during this session. It keeps usage
counts and estimated costs. The active chat stays visible until you exit.

**Cloud processing can still apply.** Your chosen chat and speech providers can
receive input. Their retention policies still apply. Private chat does not erase
old history, stop external programs, or cancel ongoing calls. Separate features
such as dictation, meeting capture and explicit actions outside chat have their
own storage. Exit with the banner or Private button to start another fresh chat.
Private mode ends on quit.

Under **Settings > Voice performance**, Reliability compares the last seven days
with the previous seven. Missed speech counts empty voice transcripts. False
interruptions count recoveries after a noise. Tool success uses completed calls.
Missing averages and rates appear as n/a. Earlier builds did not count recoveries.

## Group B (phases 14 through 16)

### Conversation

Try "Open Spotify, actually no, YouTube", "Put something energetic" and
"A little quieter". Music uses the existing YouTube plugin, which can make
a paid search for a new song. "Mai tare", "abre Chrome" and "deschide
Spotify" are examples of short mixed-language commands. Recognition still
depends on the selected speech recognizer. Jarvis answers in the selected
language.

An unfinished "open" can take a common app name within six seconds.
"Weather in" waits up to eight seconds for a location. Use your normal mic
key again if the mic has closed. "Let me think" stays quiet. "Let me finish"
interrupts speech. A pending confirmation is handled before speech repairs.

### Voices

Choose **Personality** under Plugins. Try Friendly, Professional, Cinematic
or Minimal. The local voices adjust their speed to the style and slow down
for numbers. The language model receives the style for new replies.
Existing Cheeky, Calm and Formal choices remain available.

Compare Piper, Balanced Kokoro and Natural Kokoro with **Preview voice**.
In Pronunciation, try "Ana=Ah nah, Chisinau=Kee shee now". Local preview
reads up to three examples. Names affect speech only. Check the original
spelling on the confirmation card.

If DEEPGRAM_API_KEY is configured, **Compare Deepgram** offers a paid,
English-only sample after a separate confirmation. This sends the same
fixed demo text each time. The cloud sample cannot become your live voice.
It is disabled in private mode. The Spending panel records it as unpriced
because Deepgram bills it separately.

### Intelligence

**Automatic** (the default) answers with Haiku and picks a stronger model only when the
question needs it: Sonnet for comparisons, trade-offs and careful reasoning; a background
research job for "research …", "investigate …" or "fact-check …". Upgrades happen only while
today's spending is under the daily limit ($6 by default, in Spending). Each answer shows what
answered it and what it cost, like "Haiku · $0.002". Settings → **Haiku unless I ask** turns
the automatic upgrades off.

Say:
- "Think harder" — the last question again, with Opus. "Think harder about renting or buying"
  works too. "Get a second opinion" still asks Opus on the side.
- "Use maximum intelligence: …" — Opus for that question.
- "Use the cheapest model" — Haiku for the rest of the conversation.
- "Why did you use Opus?" — the reason.
- "… spend up to $2 on this" — a background job for it stops when it has spent that much.

Local commands still run first. Other providers and private sessions keep their selected model.
Implementation requests are directed to the coding tool when available.

At the daily limit, a running background job asks once whether it may go on; new jobs don't
start. An in-flight call can still go over the limit a little.
Regular chat, manual tools and unpriced services can still incur charges.

The window's font is [Urbanist](https://github.com/coreyhu/Urbanist) (SIL Open Font License, `ui/web/fonts/OFL.txt`).
