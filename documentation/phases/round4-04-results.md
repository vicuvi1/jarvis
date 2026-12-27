# Round 4 / 04 — Optional AI reviewers, with the owner in control

Base: branch `round-3` (0.10.0) with briefs 01–03 of this round in the working tree. **No real request was
made and nothing was spent**: every request in the tests ends in a stand-in that counts it; the model list
is a saved sample; the money is pretend. The one thing fetched from outside while building was OpenRouter's
public documentation and its public list of models (no key, nothing about this PC), to read the real fields
before writing the parser.

## What it is

Growth's two reviewers (`code_review`, `ui_review`, from brief 01) can now ask a model. Nothing does so by
default. Three things must all be the owner's own doing:

1. a reviewer is chosen for the job (Models and spending: Rules only / On this computer / Free online /
   Paid online with a most per review);
2. something may be sent (its own switch, off by default, shown before it is switched on);
3. for a paid one, the price is the service's own, fetched within a week, and the money is held first.

A saved key alone allows nothing (test). Chat, background jobs, speech recognition and the voice are not
read or written by any of this (test).

## The list of models (`plugins/growth/catalog.py`)

`GET <address>/models`, only on the owner's click ("Refresh … list of models"), without a key. Checked
against OpenRouter's documentation and live list on 2026-12-27: `id`, `context_length`,
`architecture.input_modalities` / `output_modalities`, `supported_parameters`, `top_provider.max_completion_tokens`,
`pricing` (`prompt`, `completion` per token; `request`, `image` per one; `internal_reasoning` per token;
`overrides` = higher steps for long requests), `expiration_date`. A field that is left out is "unknown",
never guessed; a price part that is there and can't be read means no price; where the price rises with
length the highest step counts.

| | advertised | observed | unknown |
|---|---|---|---|
| Text | the list says text in and out | a review with it worked here | the list doesn't say |
| Pictures | the list says image in | a review with a picture worked here | the list doesn't say; **a text answer never proves it** |
| JSON answers | `structured_outputs` or `response_format` supported | a review's JSON answer was readable | the list doesn't say |

Tool calling is not needed and never asked for. A model the owner typed by hand that is not in the list can
be chosen for "On this computer"; online it has no listed price, so no paid review starts on it.

## Model matrix (per reviewer)

| Choice | Where | Needs | Price | State |
|---|---|---|---|---|
| Rules only | this PC | nothing | $0 | the default |
| On this computer | a saved service at a localhost address (Ollama) | nothing may leave; nothing does | $0 | usable now |
| Free online | a saved service's exact model whose listed price is zero in every part | the list fetched within a week + a scope | $0; never falls on to a paid model (`allow_fallbacks: false`, one request, no retry on a rate limit) | usable after the owner's switches |
| Paid online | a saved service's exact model | listed price within a week, a most per review, a scope | held first: 2 × (input × prompt + output × (completion + reasoning)) + request and picture fees | usable after the owner's switches |
| Claude | — | — | — | not built as a reviewer: said so in the list |

## What may be sent (each its own switch, all off)

- **Local only**: everything below off.
- **Send summaries only**: the local checks' own findings (rule, part, where, what was seen, why it matters,
  the proposed change, the test), at most 6 per request.
- **Allow selected source excerpts**: also up to 3 pieces of Jarvis's own code, at most 30 lines each, only
  from files a review may read (`manifest.allowed`), and none that looks like it holds a key, an address,
  a path of this PC or a password.
- **Allow synthetic screen images**: one picture of a made-up screen, only to a model whose pictures are
  advertised or observed. The running app has no such picture to give yet (the queue passes none), so today
  this switch changes nothing: said in "Left open".
- **Only services that keep nothing** (on): for OpenRouter the request carries `data_collection: "deny"`;
  a service that can't be told so is skipped with that reason.

Before a switch goes on, the room shows the destination and a request made from an invented finding
(`scope_preview`); "Allow this from now on" must carry the mark of what was shown. The sample:

```
To: https://openrouter.ai/api/v1 · moonshotai/kimi-k3.2-flash
{"model": "...", "max_tokens": 1200, "temperature": 0.2,
 "messages": [{"role": "system", "content": "<the brief's instruction, word for word>"},
              {"role": "user", "content": "<the answer's shape>\n{\"build\": \"example\", \"goal\": \"Find the smallest changes…\",
                \"evidence\": [{\"id\": \"E1\", \"rule\": \"example.rule.made_up\", \"part\": \"An invented part\", …}]}"}],
 "response_format": {"type": "json_object"},
 "provider": {"allow_fallbacks": false, "data_collection": "deny"}}
```

Never in it: a key, settings, the talk log, the user's screens, the environment, a file outside Jarvis's
code. No tools, nothing to fetch, nothing to run.

## The answer

Checked before anything is shown (`reviewer.validate`): one JSON object, at most three suggestions (more:
only the first three are read), every part there and short, evidence ids only from those sent, no file name
that was not in what was sent, nothing unsafe (shell commands, switching off confirmations, limits or
private chat, sending keys) and no web address, the whole answer at most 8,000 characters. What doesn't fit
is left out and the reason is listed under "What was checked". A suggestion becomes a finding with rule
`ai.<job>.suggestion`, the place of its evidence (never the model's own), "needs verification" — or an
opinion when it is about design — and is drawn as plain text like every other finding.

## Money

| Case (pretend money) | Result |
|---|---|
| One paid review, kimi flash, 900 in / 300 out | held 10,080 millionths (2 × (12,000 × 0.3 + 1,200 × 1.2)), settled once at $0.00063 |
| The same week again, a recheck, and after "Never" on its idea | 0 more requests, 0 more charges |
| Something new for it to see | 1 more request, only with the new evidence |
| 401, 429, model gone, no pictures | 1 request, settled at $0, each with its own sentence |
| Timeout or service down | 2 requests at the most, then the money stays held as unknown and paid work waits for the owner |
| Two reviews racing for the last cent | one starts, one is refused |
| A price that is missing, a week old, or other than the typed one | refused, 0 requests; never counted as zero |
| $2.64 at the most against $1 a day, or against $0.50 per review | refused, 0 requests |
| Private chat in the middle | the answer is dropped; the charge is written once |

Both the product's daily limit (`usage.budget_reached`) and Growth's day, month and per-review limits are
asked in `models.permit` → `purse.reserve`, as before.

## The most that can be spent, and how to stop it

- Nothing, until a reviewer is chosen and a scope is on.
- Then at most the "most per review" for each reviewer per review, inside Growth's day and month limits
  ($1 and $10 unless changed) and Jarvis's daily limit. One request and at most one retry per reviewer per
  review; a reviewer is only asked when there is evidence it has not seen.
- To stop: "Local only" (nothing leaves), or choose "Local rules only" for the reviewer, or Growth off, or
  private chat. Removing the account pauses both reviewers; nothing else is used in its place.

## Tests (`tests/test_growth_reviewer.py`, 27)

`test_the_services_list_is_read_as_it_is_and_what_it_leaves_out_stays_unknown`,
`test_a_saved_key_and_a_chosen_model_send_nothing_until_something_is_allowed`,
`test_one_paid_review_is_held_sent_once_settled_once_and_never_asked_again_for_the_same`,
`test_what_a_model_answers_is_checked_before_it_is_shown` (9 rows), `test_more_than_three_and_design_ideas`,
`test_each_way_a_request_fails_is_told_apart_and_never_tried_for_ever` (6 rows),
`test_a_free_route_is_verified_stays_free_and_never_falls_on_to_a_paid_one`,
`test_a_price_that_is_missing_old_or_too_high_starts_nothing`,
`test_two_reviews_at_once_cannot_both_take_the_last_cents`,
`test_two_models_share_one_key_and_removing_the_account_pauses_both_reviewers`,
`test_a_reviewer_on_this_pc_asks_nobody_outside`,
`test_private_chat_in_the_middle_drops_the_answer_and_keeps_the_bill_true`,
`test_a_service_that_cant_promise_to_keep_nothing_is_skipped_and_excerpts_leave_private_lines_out`,
`test_the_room_shows_what_would_be_sent_before_it_can_be_allowed` (Chromium; picture:
`round4-04/what-would-be-sent.png`).

## Left open

- No real request has ever been made with this: the first real one is the owner's.
- Pictures: the switch and the request shape are there, but the running app hands the reviewer no made-up
  screen picture, so no picture is sent yet.
- Only OpenAI-compatible services with a model list that has prices can be paid reviewers (OpenRouter).
  Another service's models have no listed price here and are refused for paid work.
- Claude can't be a reviewer yet (its API is not the compatible one the broker speaks).
- `core.providers.send` has no test against a real HTTP server; its error kinds are covered through the
  stand-in only.
- The reviewer sees the findings of the same review's local checks; with build evidence only (an installed
  app without source) it gets no excerpts.
