# Round 3 / 06 — Answer the specific question first (timer status)

Base: main 7f1579a (desktop 0.9.9). Everything here ran in an isolated test profile with a
fixed clock; no model, no provider, no paid call. The timings in the routing exam are synthetic.

## What was wrong

`list_intent` answered every timer and reminder question with `describe()`, which walked all
rows of `alarms()`. With a reminder due before the timers, a timer question spoke the reminder
first ("At friday 10:01: private appointment; the pasta timer…"), and `str.capitalize()`
lowercased names.

## What changed (plugins/timers/plugin.py only)

- The list patterns carry what was asked: `(?P<kind>timer|reminder)` in "what timers/reminders
  do I have", "list my …", "any …". Time-left questions have no group and mean timers (so does
  the Romanian "cât mai are cronometrul", which becomes "how much time is left").
- `list_intent` (same name, the routing corpus refers to it) answers with `timers_left()` or
  `reminders_set()`. `describe()` is gone; `timers__list` (the tool for Claude) still lists
  everything.
- One or two timers: each whole, in due order. Three or more: the nearest, then
  "N more: …" with the rest in short. No new delimiter: an instant reply has no written part.
- A timer whose time is up but which hasn't rung yet "is due now"; nothing claims it rang.
- `first_capital` keeps labels as the user said them; equal due times keep the order they were
  set in (`ORDER BY due, id`).
- No pattern was widened: the nine near misses still go to Claude or their own route.

## Sentences, before → after (reminder 1 min, pasta 4 min, alarm in 2 h, tea 7 min)

| Asked | Before | After |
|---|---|---|
| How much time remains on the timer? | At friday 10:01: private appointment; the pasta timer has 4 minutes left; the tea timer has 7 minutes left; an alarm friday at 12:00. | The pasta timer has 4 minutes left; the tea timer has 7 minutes left. |
| …with no timers | At friday 10:01: private appointment; an alarm friday at 12:00. | You have no running timers. |
| …with only a reminder | At friday 10:01: private appointment. | You have no running timers. |
| What timers do I have? (nothing set) | You have no timers, reminders or alarms. | You have no running timers. |

Words before the useful fact: 5 → 0. Unrelated items read: 2 → 0. Model calls 0, rows written 0
(both before and after).

## Tests

Red on 7f1579a, green now (tests/test_timer_status_route.py):
`test_a_timer_question_reads_only_the_timers`,
`test_one_timer_among_other_things_gets_one_direct_answer`,
`test_no_timer_says_so_even_with_a_reminder_and_an_alarm`,
`test_a_reminder_question_reads_only_the_reminders`,
`test_several_timers_lead_with_the_nearest_and_count_the_rest`,
`test_labels_keep_their_letters_and_equal_times_keep_their_order`;
`test_the_general_tool_still_lists_everything` passed before and after.

Changed expectation, written down in the tests: the empty answer to a timer question was
"You have no timers, reminders or alarms." and is "You have no running timers."
(test_timer_status_route.py, test_first_plugins.py); the call-count and no-write checks are
unchanged.

222 passed over the timer, routing, undo, continuity and tool-choice files.
`python scripts/routing_compare.py --failures`: 137/137 routes, 67/67 targets, 0 false actions,
same corpus.

## Still open

- Phone playback and Read aloud speak the same reply text the router returns; they were not
  exercised on a device here.
- Alarms have no status question of their own ("when is my alarm?" goes to Claude, as before).
- `brain/romanian.py` `reply_for` translates the English "No timers running.", a sentence the
  plugin never said; the Romanian empty answer is therefore the English one, as before.
