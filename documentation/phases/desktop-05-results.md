# Desktop 05 — the Conversation look (2026-12-26)

Start: `0cf7b86` (speed 01 … voice 04 on v0.9.8 `a50f7c9`). The
real page in Chromium on Linux with the API stand-in (`tests/desktop_page.py`) and made-up
state. Not seen in the Windows webview, not at 125 %/150 % scaling, not with a real microphone.

## What it is

A third value of Settings > Window > Look: **Conversation**. It is the existing simple chat
window made calmer (`ui/web/conversation.css`, `body.calm`), so nothing is built twice: every
button is the page's own, moved by `simple.js` as before. Full and Simple are unchanged, and
the look is off until chosen. The layout keeps `simple: true` plus `calm: true`, so an older
Jarvis shows the simple window.

- One reading column (at most 740 px), 16 px text, line height 1.5.
- **One microphone button**, in the typing card, labelled "Hold to talk" ("Talk" in a narrow
  window), 44 px high. The ring with its second talk button and the voice-mode button are not
  shown; "Let's talk" is an ordinary line in the list of places. Mute stays at the top.
- The start shows the greeting and one idea; "Today" opens the catch-up, offers and pins.
- No task column: "Tasks" at the top opens it (the count badge is the existing one).
- Under 900 px the chats and places are a menu ("Menu"): Escape or a click in the
  conversation closes it and the keyboard returns to the button.
- 44 px targets for talk, mute, attach, Today; a visible focus ring; reduced motion stops the
  look's animations.

## Where everything lives (no destination removed)

| Destination | Full window | Conversation look |
|---|---|---|
| Chats, find a question | rail / "More" | list on the left (Menu when narrow) |
| My things, protocols, your phone, Growth, activity, What I can do, About you, Talk log, Spending, Settings | "More" menu | list on the left (Menu when narrow) |
| Tasks | column on the right | "Tasks" button at the top, opens the same column |
| Voice mode (F11), full window | buttons | F11; "Full window" at the top |
| Talk freely | rail | "Let's talk" in the list |
| Private chat, alerts, mute | menu / top | list / top |
| Projects (channels), Make, Home, Updates, appearance studio | rail | **only in the Full or Simple look** (as in the simple window today) |

## Counts (visible buttons, fields and links in the window; density, not usability)

| Window | Full | Simple | Conversation |
|---|---|---|---|
| 1280×820, empty start | 25 | 31 | 26 |
| 800×720, empty start | 19 | 30 | 13 |

Screenshots: `desktop-05/full-1280.jpg`, `conversation-1280.jpg`, `full-800.jpg`, `conversation-800.jpg`.

## Acceptance

| ID | Result |
|---|---|
| D01 one obvious mic, typing without Settings, no task column | ✔ at 800×720, 1024×768, 1280×820, 1440×900 |
| D02 keyboard to Tasks and Growth and back, draft kept | ✔ for the text; attachments were not exercised |
| D03 five-line draft: field, talk/stop button, mute in the window, yes card present | ✔ at 800×720 (the card's exact place was not measured) |
| D04 ten changes of look, one listener per action | ✔ one `send_text`, one `toggle_mute`, one of each button |
| D05 idle use and first interaction on the same PC | **not measured** (needs the PC) |

## Not done

- The long list of states to capture (listening, long reply, broken, timer, approval, task) at
  four sizes, both themes and 125 %/150 % scaling: only the empty start was captured.
- "Jump to latest", streaming stability, Copy/Replay/Correct on the keyboard, key release
  outside the window, IME: existing behaviour, not re-tested in this look (assignment 09 covers part).
- Contrast of the new text on its surface is by the existing tokens (`tests/test_design.py`
  checks the names and the token contrasts), not measured again per element.

## Roll back

Settings > Window > Look > Full or Simple; nothing else is reset. To remove the look: delete
`ui/web/conversation.css`, its `<link>`, the third `<option>`, `#brief-button`, `#places-button`
and `chooseLook`/`showBrief`/`showPlaces` in `ui/web/simple.js`.
