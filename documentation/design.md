# The look of Jarvis

## Ink: the one main window (0.18.0)

The user's look since December 2026, called "Jarvis" in Settings → Basics → Look. It and Simple chat are
the two looks that stay. Focus, Orbit, Dawn, Classic and Conversation stand under "Older looks" until the
user says they may go: don't build anything new for them.

- The menu has six places: Home, Tasks, Library, History, Growth, Settings. A new page goes inside one of them
  (`MENU_PLACES` in `ui/web/places.js`), never next to them. Behind the three dots stands only what you may
  need in the middle of a talk, and the list must fit a 768 px high window without scrolling.
- The big screen is the window made big: the same ground, menu and Dot, no hologram. The simple chat has the same
  colours and Dot too (`.ink-simple`). It is black and white: the accent the user picks is for Mini Jarvis and the
  older looks. In the light theme everything is light but the morning alarm.
- The foot of the menu (Models & keys, Voice settings, Updates) always stays in view; a long list of projects scrolls
  behind it. At 760 px and less the menu is only icons. Only the Dot shows what Jarvis hears: no wave over the name.
- Ink has its own greys (`scenes.css`): the contrast rule below counts for them too (`tests/test_ui_polish.py`).
- The line at the top of a conversation holds the state on the left and the timers on the right.
- A failure is said once, by Jarvis. The step only says "Failed" and opens with a click; the button to try
  again stands under the answer, without a box.
- In the simple chat, timers stand beside the buttons at the top and push the page down, never over it.
- Something that is fine says nothing (the microphone's label shows only when the sound is worse).
- A section is never just empty (0.19.0): it says "One moment…" while it waits, "… didn't load." with "Try again" when it
  failed, and one plain sentence with what to do when there is nothing yet. What was there before stays while it loads again.
- Everything works with the keyboard: each button has a name, Escape leads back one step, and the focus is never lost.
- What Jarvis does is shown as it happens (0.24.0, `steps.js`, `working.css`): one line per step with an icon, in plain words
  ("Searching the web", then "Searched the web"); the pages it found as chips; the page Claude is writing with its newest lines; and
  a card for the finished file. Once the answer is there the steps fold into one line. Only what is being done moves.
- Before and after stand next to each other, as in a code review: old lines on a red ground, new ones on a green one.
- Text to read is regular (400); only headings, labels and buttons are heavier. Segoe UI already looks bold at 500.
- The small state light on Home has Dot's colour. Numbers stand on plain tiles without a colour.
- When there isn't room for the menu and an open task, the menu shrinks to its icons. It never goes away by itself.
- Settings open with Basics: at most ten rows, the ones most people change. Everything else has its own section.

## Focus

Focus was the default desktop layout before Ink. The center holds the conversation, wave and input.
The Today button opens the daily overview. Tasks opens the existing task panel on demand.
Keep Growth, Models & keys and Settings in the sidebar. In Growth, show ideas before the weekly
report and cost limits. The input offers a shortcut to the active model.

Use Settings → Basics to choose a layout. Focus defaults to light with violet accents and respects
saved theme and accent choices. Classic brings back the dashboard. Simple chat and Conversation
retain their own layouts. In these older looks full-screen voice mode still uses the hologram.

Keep Focus styles in `ui/web/focus.css` under the `focus` body class. The SVG wave in
`ui/web/wave.js` is shared with the phone. On desktop the real microphone level changes its
height while listening, unless reduced motion is on. On the phone it is a static illustration.
The phone loads this asset from the companion server and includes it in the offline shell.

## Orbit and Dawn

The palette button beside the Jarvis logo in Focus opens a visual picker. In Orbit and Dawn,
use the named palette button in the top bar. Settings → Basics also offers all layouts.
Orbit starts with a dark blue palette and a ringed globe. Dawn starts with a light surface
and a mountain sunrise. Explicit theme and accent preferences still apply.

Both layouts share the Focus controls. Projects opens the current projects and protocols.
The drawing in `ui/web/scenes.js` is shared by desktop and phone and does no work while idle.
The phone keeps its choice independently in Settings → Look → Design. Its Theme control
still follows the phone by default. The desktop picker also keeps the active draft and
uses the existing layout settings to save the choice.

## Classic

One sheet of glass in a dim room (the user's design, "Glass dashboard", 2026-12-25). Shafts of light stand in the room,
and the whole window lies on one glass sheet in front of them. The hologram (a thin ring in the simple window) is the only
thing that glows, so your eyes go to what Jarvis is doing.

All values live in `ui/web/tokens.css`, the other accents in `accents.css`. The other stylesheets use the names, never their
own colours. The room, the sheet, the pill and how things arrive are in `glass.css`, the script for it in `glass.js`.
Exceptions: the hologram, the round face, the sunrise and the Appearance backdrops. Those are light, not
interface.

## Rules

1. **One accent.** Mint (`--accent`; the user can pick gold, sky or violet) means "this is chosen", "press this", "the
   keyboard is here", or a good number. Never use it as decoration. The hologram has it too while it rests.
2. **Colours with a meaning keep it.** Amber: waiting for your approval, or unsure. Coral: went wrong. Green: worked,
   or listening. Nothing else gets them.
3. **One filled button in a view.** The other buttons have a border, or are only text.
4. **Glass, not glow.** Cards are darker glass (`--panel`), fields are sunk in (`--well`), and both have a hairline that is
   lit at the top left (`border: 1px solid; border-color: var(--glass-edge)`). Only things floating over the page have a shadow (`--shadow-float`).
5. **Normal sentences.** No capitals for headings or labels. The name on the big screen is the exception.
6. **Never the same thing twice.** A job says its state once; a switch needs no "On" next to it.
7. **What is long folds or scrolls.** Plugin settings are folded, lists fade out at the edge.
8. **Movement only with `transform` and `opacity`**, and nothing endless while Jarvis rests (no graphics card). The pill is
   the exception: it is one small box that moves only when you choose something.
9. **No live blur.** `backdrop-filter` under the moving hologram would cost the processor in every frame. The light behind
   the glass is painted with soft edges instead, once. For the same reason the room has no layer of its own (`absolute`,
   not `fixed`), and outside voice mode only the strip around the hologram is shown of its canvas (`showOnly` in `holo.js`).

**The pill.** A group of choices gets `data-slide` in `index.html`: `row` (next to each other), `line` (tabs) or `list` (below
each other). `glass.js` then lays the accent pill under the chosen button, whoever changes the choice. The edge in front
moves first and the other follows, so it stretches on its way. It doesn't move on the first showing or when the window changes size.

These movements have a meaning, run once and are off with Still, Minimal or reduced motion. A new picture or
video is uncovered while it zooms out (`.reveal`). A new message grows out of its corner. When a task starts, a light flies from
the hologram to it, and back when it is finished; while Jarvis works on the open task a thin beam points at the step (`holo.js`). The preview next to a row in My things
(`previews.js`) glides from row to row; without motion it just appears.

The window has three columns: the menu, the conversation under the hologram, and the tasks (`desk.js`). An open task takes the
place of the list and shows its steps, its thinking and its files. Voice mode keeps only the hologram, the words and up to four
tasks around it. The simple chat (`simple.css`) keeps only the chats and the conversation.

## Values

| What | Values |
| --- | --- |
| Text sizes | 12 caption, 13 small, 14 buttons, 15 reading, 18 title, 24 heading, 36 page title, 45 number |
| Corners | 7 key caps, 12 buttons and fields, 14 rows and the menu, 18 cards, 24 the window, round for chips |
| Text contrast | at least 4.5 : 1 on every surface with every accent (`tests/test_design.py` checks it) |
| Font | Urbanist (`ui/web/fonts`, SIL Open Font License, comes with the app); Segoe UI if it can't load |

## Checking a change

```bash
python scripts/ui_tour.py pictures
```

It opens every screen with made-up data at 1440x900 and 1024x768, saves a picture of each and prints page
errors and text that is cut off. `--only home,board` takes just those.

```bash
python -m pytest tests/test_every_section.py
```

goes through every section with late, missing, no and real data, by keyboard, at three window sizes. A new section gets
a line in `SECTIONS` there.

### The design skills

`.claude/skills` holds Impeccable and seven of Emil Kowalski's skills (since 2026-12-30, the user's choice). They review; this file
decides. When a skill's taste and a rule here disagree, the rule here wins, and nothing is changed before the user said so.

- Impeccable's check after every edit is off (`.impeccable/config.json`), and so is everything it would send. Its program
  is not in Git: run its commands with `IMPECCABLE_OFFLINE=1`, never `audit-storage` or `critique-storage`.
- The page needs its made-up data: open a screen of `scripts/ui_tour.py` in a browser with `--remote-debugging-port`, then
  `impeccable detect --cdp <port> --json`. "Gradient text" on the name and white text on a pill are not mistakes.

## Decided for the 2026-12 redesign

- The hologram stays the main view. The layout is the user's pick from 39 drafts (numbers 37 to 39), and the simple chat stays beside it.
- Lime, blue and purple were three looks from three phases. They became one accent, and the user picks its colour since the glass look.
- The menu is in groups with icons: what you open, what Jarvis keeps about you, then private chat and settings.
- The phone app (`plugins/companion/web`) has its own look since 2026-12-26, the user's wish: calm like the chat apps they
  like on a phone. Warm paper or warm charcoal (it follows the phone; Settings can fix one), one conversation, a greeting in a
  serif on the empty screen, one rounded box at the bottom with plus, voice note and call. What you said is in a soft bubble,
  what Jarvis says is plain serif text with small buttons under it (copy, read aloud, share). Everything else is in the menu
  on the left (New chat, Tasks, Control, Files, Search, earlier chats, Settings); choices come as sheets from the bottom; a
  call has its own screen with one ring that shows listening, thinking and speaking. A phone that lies nearby and waits for
  "Jarvis" uses the same screen, almost black in both themes, with less light and bigger words. Hairlines, not cards: only what waits
  for a yes has a border. `app.css` has the phone's own values under the window's token names (it doesn't load
  `tokens.css`, so the window can change without the phone), text in rem (Settings: three sizes), and Source Serif 4 (SIL
  Open Font License, `web/fonts/OFL.txt`) next to Urbanist. What Jarvis does stands above its answer, step by step, and
  folds into one line when it is done; a finger held on something you said copies it or asks it again with a change. One
  button is filled at a time: when a yes waits, "Talk" gives its place up to it. Every button is at least 44 px; `tests/test_phone_page.py`
  checks that, the contrast of the phone's colours in both themes, and that `sw.js` and the server know every file.
- The offline inbox page (`brief.html`) keeps its own look for now.
