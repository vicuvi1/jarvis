# The look of Jarvis

One dark room with one light in it. The hologram (a thin ring in the simple window) is the only thing that glows. Everything else is quiet graphite, so your eyes go to what Jarvis is doing.

All values live in `ui/web/tokens.css`. The other stylesheets use the names, never their own colours.
Exceptions: the hologram, the round face, the sunrise and the Appearance backdrops. Those are light, not
interface.

## Rules

1. **One accent.** Periwinkle (`--accent`) means "you can press this", "this is chosen" or "the keyboard is
   here". Never use it as decoration.
2. **Colours with a meaning keep it.** Amber: waiting for your approval, or unsure. Coral: went wrong. Green: worked,
   or listening. Nothing else gets them.
3. **One filled button in a view.** The other buttons have a border, or are only text.
4. **No glow on cards.** Depth comes from the surface (`--bg` → `--surface-1` → `--surface-2` → `--surface-3`)
   and a thin line. Only things floating over the page have a shadow (`--shadow-float`).
5. **Normal sentences.** No capitals for headings or labels. The name on the big screen is the exception.
6. **Never the same thing twice.** A job says its state once; a switch needs no "On" next to it.
7. **What is long folds or scrolls.** Plugin settings are folded, lists fade out at the edge.
8. **Movement only with `transform` and `opacity`**, and nothing endless while Jarvis rests (no graphics card).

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
| Text sizes | 12 caption, 13 small, 14 buttons, 15 reading, 18 title, 24 heading, 32 page title, 44 number |
| Corners | 6 key caps, 10 buttons and fields, 14 rows, 20 cards and windows, round for chips |
| Text contrast | at least 4.5 : 1 on every surface (`tests/test_design.py` checks it) |
| Font | Segoe UI Variable, which Windows 11 has; Segoe UI before that |

## Checking a change

```bash
python scripts/ui_tour.py pictures
```

It opens every screen with made-up data at 1440x900 and 1024x768, saves a picture of each and prints page
errors and text that is cut off. `--only home,board` takes just those.

## Decided for the 2026-12 redesign

- The hologram stays the main view. The layout is the user's pick from 39 drafts (numbers 37 to 39), and the simple chat stays beside it.
- Lime, blue and purple were three looks from three phases. They became one accent.
- The menu is in groups with icons: what you open, what Jarvis keeps about you, then private chat and settings.
- The phone page (`plugins/companion/web`) and the offline inbox page (`brief.html`) keep their own look for now.
