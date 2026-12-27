# Answers, tasks and approvals 09 — the yes card says what the yes does (2026-12-26)

Start: `25ff51c`. The real page in Chromium with the API stand-in and made-up approvals; the
approval inbox and action journal with temporary databases. No email was sent, no task ran.

## Changed

- **The card names the decision.** The headline already says "Waiting for your approval"; the
  card's heading is now what will happen ("Send this email", "Add this to your calendar",
  "Delete this event", "Make this call", "Let Jarvis use the screen") and its button says it too
  ("Send email", "Add event", …). Other actions keep "Before I do this" / "Yes, do it"
  (`YES_KINDS` in `ui/web/activity.js`). "Not now" is unchanged: it is a no, and its hint says
  "Nothing is done".
- **An email that speaks of an attachment says no file goes with it.** `google__gmail_send`
  sends text only; when the subject or body mentions an attachment (English or Romanian), the
  preview on the yes card ends with "No files attached: this email mentions an attachment, but
  Jarvis sends text only." The word alone is enough to warn.
- **A card that was answered can't answer again.** A second quick yes used to go on to the
  newest approval still waiting; `answerConfirm` now does nothing once the card is gone.

## Stable ids already there (used, not replaced)

Request id (frame metadata, `ctx.current_request()`), approval id (`core/approvals.py`, the
card answers by id), job id (`tasks` rows, `work` snapshots), action journal key (request or
job id, `core/actions.py` `run_once`), receipts (`core/receipts.py`). No second queue was added.

## Acceptance

| ID | Result |
|---|---|
| T01 streaming while reading earlier | not re-tested (existing behaviour) |
| T02 two wait, one expires | ✔ the card keeps its own target and still answers its own id |
| T03 edit recipient, then the old approval | existing rule: a tool with `target` is checked again after the yes (bridge and protocols); there is no Edit on the card, so nothing to invalidate. **Not built** |
| T04 double accept, late phone accept | ✔ window (one answer); inbox ends each once (`tests/test_approvals.py`); a yes from the phone is refused for email (`phone_may_answer`) |
| T05 interrupted write after dispatch | existing: "may have run" and `Tool.check` (`tests/test_actions.py`), unchanged |
| T06 replay, then correct the transcript | not re-tested |
| T07 unavailable file, long or non-ASCII name | not re-tested |
| T08 private chat, then another conversation | existing privacy tests, unchanged |

## Not done

- Edit / Cancel / scoped Send on the card with a new preview after an edit; attaching real
  files to an email; a "Today" panel with decisions first; phase lines such as "Looking up your
  timer"; separate Stop speaking / Stop task / Mute labels beyond what exists.

## Tests

6 new tests in `tests/test_decisions.py`; no existing expectation changed.

## Roll back

Revert `YES_KINDS` and the two lines in `decorateConfirm` (`ui/web/activity.js`), the guard in
`answerConfirm` (`ui/web/app.js`), and `email_preview` in `plugins/google/plugin.py`. The inbox,
journal and receipts are untouched.
