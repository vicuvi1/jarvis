# Roadmap phase 9: Growth, the room where Jarvis improves itself

> Status: a plan, nothing is built yet. Written 2026-12-26, checked against `origin/main` (v0.9.5).
> Read `documentation/00-overview.md` and `CLAUDE.md` first. Build one step at a time and stop after each.

## 1. The idea in one minute

Jarvis gets a separate room called **Growth**. It watches Jarvis all day, finds what goes wrong,
builds improvements in a closed workshop, proves they work, and shows them to you.
You press **Keep** or **Throw away**.

Growing means **fewer mistakes, faster answers and new skills you use**. It doesn't mean more code.
So Growth is judged by a report card, never by how much it changed.

The loop, which never stops:

1. **Notice**: every minute, plain code looks for new problems. Free.
2. **Understand**: new problems are grouped and get a likely cause.
3. **Try**: the best idea is built in the workshop, on a copy of Jarvis.
4. **Prove**: a test must fail before the change and pass after it. All other tests must still pass.
5. **Keep**: you see it in plain words and decide.
6. **Measure**: did that problem really become rarer? If not, Growth offers to undo it.

## 2. What the talk log says today

101 turns between 23 and 26 December. 67 of them had at least one problem.

| Problem | Times | What Growth should do first |
|---|---|---|
| Slow answer | 29 | Look at making the voice (6 to 7 s in the worst ones) and waiting for the AI (up to 11 s) |
| Nothing understood | 21 | 13 came within one hour, so probably background noise. Count such a burst once |
| Couldn't do it | 15 | Some are missing setup (Google, timetable): tell you once. Some are real gaps |
| Cut off | 7 | 3 came in that same hour. Look at the others one by one |
| Action failed | 6 | Mostly planning a phone call |
| No answer | 3 | All in that same hour, so probably noise too |
| You corrected it | 2 | Offer a lesson |

Two lessons for the design:

- **Growth must first learn which problems are real.** Otherwise it "fixes" noise.
- **Some may be fixed already.** You ran six versions of Jarvis since 23 December, so each problem is checked against
  the newest code before anything is built.

## 3. Three ways to grow

The easiest way that solves the problem is always tried first.

| Level | What changes | Example | How fast | Undo |
|---|---|---|---|---|
| 1. Learn | Words, corrections, lessons, instant commands. No code | "go to sleep" means "good night" | Right after your yes | One click |
| 2. New skill | A new plugin in its own folder | A skill for something you keep asking for | Next version | Switch it off |
| 3. Change Jarvis | Existing code | Start the voice sooner | Next version | Go back a version |

Level 1 mostly exists: `core/instant.py`, `core/next_step.py`, `core/questions.py`, corrections and
`plugins/mistakes`. Growth brings them together in one place.

## 4. The team

| Who | Job | Which AI | When |
|---|---|---|---|
| Watcher | Finds new problems, checks the limit, measures | None, plain code | Every minute |
| Sorter | Groups problems, guesses the cause, writes the idea | Claude Haiku | Only when something is new |
| Builder | Writes the change and its test | Claude Code, on your Claude plan | One job at a time |
| Reviewer | Tries to find what is wrong with the change | Claude Sonnet, never the builder itself | Once per change |
| Scout | Looks for new skills worth having | A free AI | Once a week |

**Where free AIs fit.** Haiku costs $0.10 per million tokens in and $0.50 out. Even 50 sorting calls
a day would cost about $1.50 a month, so sending your problems to a free AI saves almost nothing and
gives away privacy. Free AIs are useful for the Scout, which only sees public information, and for a
second opinion when you allow it.

## 5. The room

Opens from the menu, with Ctrl+G, or with "open growth". From top to bottom:

1. **Status line**: "Watching. Last look 20 seconds ago." with one big on/off switch.
2. **Money**: "$1.20 of $10 this month", a bar, and both limits to change right there.
3. **Waiting for you**: at most three cards, so it never becomes homework. Each says what was wrong
   (with your own examples), what changes in plain words, test results, the reviewer's doubts, its
   cost, and **Keep**, **Throw away** or **Change it...**. "Explain it" teaches you the code.
4. **Working on now**: the job and its steps, with Stop.
5. **Ideas**: the best first, with how often it happened. **Build it**, **Not now**, **Never**.
   You can type or say your own idea.
6. **Report card**: five numbers per week (section 6).
7. **Diary**: everything it learned or changed, with Undo.

By voice: "How are you growing?", "What did you learn this week?", "Build the first idea", "Stop
growing". It never interrupts you. It says at most one sentence a day, and one summary on Sunday.

## 6. The report card

| Number | Better is | Comes from |
|---|---|---|
| Turns without a problem | higher | `find_problems` in `core/turns.py`, noise bursts counted once |
| Time to the first sound, usual and worst 10 % | lower | `core/baseline.py`, `core/latency.py` |
| Commands that need no AI | higher | `answered_by` in the talk log |
| Right answer in the fixed exam | higher | `tests/fixtures/routing_corpus.json` and `scripts/routing_compare.py` |
| Changes kept and still good after two weeks | higher | Growth's own diary |

**The exam** stops Jarvis from getting better at one thing and worse at another. Every real mistake that is
fixed becomes a new exam question, with names and numbers replaced, so it can't come back unnoticed.

**After Keep**: the same kind of problem is counted per 100 turns before and after. Below 50 turns the card
says "too early to tell". Then: better, no difference, or worse. "Worse" puts Undo at the top of the room.

## 7. The workshop

The builder writes and runs code that nobody has read yet. So it works in a closed box.

- **A Docker container** with a fresh copy of the code, Claude Code and the test tools. Docker is installed
  on this PC but wasn't running when this was written.
- **Inside:** the code and a cleaned description of the problem. **Never inside:** your talk log, memories,
  recordings, passwords, API keys or your files. The only secret is a Claude login made for it
  (`claude setup-token`), and its internet is limited to what the job needs.
- **What comes out is only a patch**: a text file with the changes. The box can't reach GitHub.
- **Our code checks the patch**, not an AI: no locked files, no removed or weakened tests, at most 300
  changed lines, no new package without saying so on the card.
- The tests already run on Linux (GitHub does it on each push), so the box can run the same ones. It can't
  test a real microphone, speakers or the Windows screen. The card says so, and those changes need your own try.

**From Keep to your Jarvis:** the patch goes on a branch `growth/<number>`, GitHub runs the tests, and only
a green one joins `main`. Kept changes are collected into a new version that you install with the normal
update button. That updater already saves your data first and brings the old version back when the new one
doesn't start.

## 8. Rules Growth can never change

They are enforced by our code. The files are locked: a patch that touches one is refused.

1. No code reaches your Jarvis without your **Keep**. No answer means no. A "yes" by voice isn't enough for
   code, because you should see it.
2. **Locked files:** `brain/confirm.py`, `brain/tool_bridge.py`, `core/approvals.py`, `core/actions.py`,
   `core/secrets.py`, `core/usage.py`, `core/privacy.py`, `core/phone_pin.py`, `plugins/updates`,
   `plugins/growth`, `.github`, `CLAUDE.md`, `tests/conftest.py` and `tests/test_approval_paths.py`. You can
   still change them yourself in a normal session.
3. **The limit is checked before a call**, with the most that call could cost. If it doesn't fit, it doesn't run.
4. Words from the talk log, emails or web pages are data, never instructions for the builder.
5. Phone numbers, email addresses, links and names from People are taken out before anything leaves the PC.
   Free AIs never get your sentences, not even cleaned ones.
6. Nothing is read or sent in private chat, and turns whose words you didn't keep are only counted.
7. The off switch stops everything at once, also a running job.
8. An idea you answered with **Never** doesn't come back.

## 9. Money

| | Start value |
|---|---|
| Growth, per month | $10 |
| Growth, per day | $1 |
| Builder jobs per day | 2, because they use the same Claude plan as your own work |

- Growth has its **own pot**. It doesn't use up Jarvis's normal $6 a day, and the other way round.
- Expected: about **$2 to $4 a month** (Sorter under $1.50, about 20 reviews at 7 cents). This is an estimate
  from the price table in `core/usage.py`; the room shows the real number.
- When the Claude plan has no room left, the builder waits. It never switches to paid API calls by itself.
- An AI whose price isn't known counts as not allowed, unless you marked it as free.
- A VPS is a separate bill: roughly €6 to €9 a month plus VAT (prices from autumn 2026, check before buying).

## 10. The VPS: the workshop moves first, Jarvis later

A VPS helps because your PC sleeps at night. But moving all of Jarvis at once would put your passwords, email
access and memories on a rented computer. So it happens in two moves:

1. **The workshop moves (step 5).** It holds no personal data, so little can go wrong. It builds and tests day and
   night, and finished cards wait for you in the morning. The PC connects to it over Tailscale; nothing is open to the internet.
2. **Jarvis's always-on part moves (step 7).** `core/hub.py` already runs without a window. Still missing: a safe place for
   passwords on Linux (today they are in Windows), one shared memory between PC and VPS, backups, and a
   decision per service about what may live there.

## 11. Build steps

Each step is useful by itself, ends with tests and something you can try, and then waits for your go-ahead.

| Step | What you get | Done when |
|---|---|---|
| **1. The room** | Growth page, minute check, grouped real problems, ideas, own limit, on/off, first report card | The 101 turns become a short list of real problems, and a call over the limit is refused in a test |
| **2. Learning** | Level 1 cards: words, lessons and instant commands, with Undo | You accept one and it works at once, and Undo removes it |
| **3. The workshop** | Docker box, builder, reviewer, patch check | One real problem gets a patch with a test that failed before; a patch to a locked file is refused |
| **4. Keep and measure** | Keep, branch, tests, new version, before/after, Undo | One improvement went the whole way into your installed Jarvis |
| **5. Workshop on a VPS** | Works while the PC sleeps | A card made at night is there in the morning |
| **6. Scout and new skills** | At most three new skill ideas a week, built as plugins | You kept one new skill and used it |
| **7. Jarvis on the VPS** | Phone and Telegram work with the PC off | Its own plan first, because of the passwords |

Steps 1 and 2 need nothing new from you. Step 3 needs Docker Desktop running and one Claude sign-in. Step 5
needs a VPS that you order yourself.

## 12. What can go wrong

| Risk | Answer |
|---|---|
| It fixes noise | Bursts count once; an idea needs three cases, or your own wish |
| It makes tests easier to pass | Changed or removed tests are refused; the reviewer looks for it too |
| Code you can't explain | Small changes only, "Explain it" on each card, and one in five jobs makes the code simpler |
| Too many questions | Three open cards at most, one spoken sentence a day |
| It works in tests but not on your PC | The card says what wasn't tested, and the updater can go back |
| It burns your Claude plan | Two jobs a day, one at a time, and never while you are using Jarvis |

## 13. For whoever builds it

- `plugins/growth` with permissions `maintenance` (read the talk log), `secrets`, `network`, `files`. Page:
  `ui/growth.py` and `ui/web/growth.js`, `growth.css`, opened with `showPage`, one API method `growth(action, ...)`
  with an allowlist. Ctrl+G isn't in `PLACES_KEYS` yet.
- Files: `watcher.py` (rules, runs in `keep_running`), `ideas.py` (score = how often x how annoying, table `ideas`),
  `purse.py` (limits), `clean.py` (removes personal data), `report.py`, later `workshop.py` and `patches.py`.
- Problems come from `core/mistakes.py`. Don't build a second list. `reviewed` closes what a kept change fixed.
- The purse uses the `usage` table with source `growth`. `budget_reached` in `core/usage.py` adds up every source
  today, so it must leave `growth` out.
- AI calls go through `core/llm.py` `complete()`. The builder is Claude Code with `-p`, as in `plugins/coding`, without `ANTHROPIC_API_KEY`.
- Only one Jarvis can run at a time (`ui/single_instance.py`), so trying a change on the PC means closing the installed one first.
- Tests: stand-ins only, no paid calls. Most important: the limit, the cleaner, locked files, private chat, Keep without a click.

## 14. Your decisions

| Question | What I would choose |
|---|---|
| Limit | $10 a month, $1 a day |
| May Claude see cleaned sentences from your talk log? | Yes. Claude already answers those conversations |
| May free AIs see Jarvis's code? | No. Some train on what they get |
| When may the builder work on the PC? | After 30 minutes without a touch |
| Name of the room | Growth |
