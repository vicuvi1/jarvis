# The look of Jarvis

One dark room with one light in it. The hologram (and the round face in the normal window) is the only
thing that glows. Everything else is quiet graphite, so your eyes go to what Jarvis is doing.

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
video is uncovered while it zooms out (`.reveal` in `motion.css`). One ring runs through the hologram when
Jarvis starts listening, also when you interrupt, and when you press yes in the window (`ripple` in `orb.js`). The name settles out of random letters when Jarvis starts
and when the big screen first opens; no other text does, because it would be slower to read. The preview next to a row in My things
(`previews.js`) glides from row to row; without motion it just appears.

The Tasks list (`desk.js`) stands on the right, the conversation on the left or in the middle. On the big
screen the hologram stays between them: it is Jarvis's face. Its groups say the state, so its rows don't.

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

- The hologram stays the main view, and the layout, names and keys stay where they were.
- Lime, blue and purple were three looks from three phases. They became one accent.
- The menu is in groups with icons: what you open, what Jarvis keeps about you, then private chat and settings.
- The phone page (`plugins/companion/web`) and the offline inbox page (`brief.html`) keep their own look for now.
