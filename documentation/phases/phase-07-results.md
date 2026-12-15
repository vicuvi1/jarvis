# Phase 07 of 13: Diagnose Google, weather and app-launch failures (results)

Date: 2026-12-15. Done in a Linux cloud session on the GitHub repository, not on the Windows PC.

## Source revision

- Start: `main` at `f5c3e9d` (Phase 06 result), clean working tree.
- `c7ac2e1`: regression tests (`tests/test_service_failures.py`) plus the shared failure list they
  import (`core/failures.py`, `ToolResult.reason` / `ToolResult.empty`), committed before any plugin
  change. Then the fix and this report, committed straight on `main`.
- No Windows checkout, Google account, browser sign-in, weather service, Start menu or the talk log
  was used. Everything ran on fake Google services, fake Open-Meteo answers, a fake Start menu,
  temporary databases and an empty keyring. Fixture texts are synthetic.
- This time the project's packages were installed in this session (a scratch venv, Python 3.13,
  ruff 0.17.7 as pinned), so tests and ruff ran here, not only in CI.

## Reproduced behaviour (before)

The history's root causes were unknown and the real talk log was not reachable from here, so the
following are reproductions on fakes that fit the reported numbers; none is confirmed against the
real history. Credentials expiring was not assumed.

- **Google errors disabled the whole plugin.** `GooglePlugin.call` caught only `PermissionError`.
  Any `HttpError` (403 missing scope, 429/403 quota, 5xx outage) went to the plugin manager as a
  plugin crash: the reply was `The tool failed: <HttpError 403 when requesting
  https://www.googleapis.com/...?q=<query> returned "<Google's text>">` (raw provider text, and the
  request URL with the Gmail query, which can hold email addresses), and the third one in a row
  disabled the google plugin for the session. Reproduced with a fake 403: calls 1-3 gave the raw
  text, after call 3 the plugin status was `failed`, call 4 answered `Unknown tool
  google__calendar_today`. This fits "3 of 3 Calendar lookups, 2 of 2 Gmail searches failed".
- A pending sign-in returned `is_error=False`: it was logged as `ok` and looked like data.
- A refused token renewal (`RefreshError`) deleted the saved login from the keyring by itself.
- Calendar add/change/delete and Gmail send ignored `"background": true`: a background job could
  open the browser sign-in.
- The briefing silently left out a calendar that couldn't be read, so Claude could describe a free
  day. The dashboard's Google card turned any error into `None` (no card, no reason, no action).
- Weather: a timeout, a 429 and being offline all gave "I can't reach the weather service right
  now"; a forecast with a missing value (`None`) raised `TypeError`, answered "Sorry, that didn't
  work." and counted towards disabling the weather plugin; geocoding asked for one result, so a
  name several places share silently picked the first; no recent forecast was offered when the
  service failed. Which of these caused the 2 of 13 failures is unknown.
- Apps: when Windows refused to start an app (`os.startfile` raised `OSError`), the manager treated
  it as a network error: "I can't reach that service right now" (voice) or "The service didn't
  answer (network problem or it is down)" (tool). A started app whose window never showed was
  logged as `ok`.

The new tests on the old plugins (with only the shared list added): 35 failed, 25 errors (the
fixture patches names the old plugin didn't have), 3 passed.

## Fix

- `core/failures.py` (new): the shared list `REASONS`: code → one short sentence, one recovery
  step, one window action (`connect`, `retry` or none), and whether it is temporary. `failure()`
  makes the tool result, `explain()` the spoken text, `log_status()` the tool-log status (ok, empty,
  unverified, error). `ACCOUNT_REASONS` are said with "Google", not "Gmail"/"Google Calendar".
- `core/plugin.py`: `ToolResult.reason` (the code) and `ToolResult.empty` (successful, nothing in it).
- `core/db.py`: migration step `add_tool_call_reasons` (only adds `tool_calls.reason`);
  `log_tool_call(..., reason)`; `recent_tool_calls` returns it. `core/plugin_manager.py` logs
  `log_status(result)` and the code. `core/latency.py`: the weekly success rate counts empty and
  unverified results as successes and errors apart. `ui/web/activity.js` shows "error: rate limited".
- `plugins/google/plugin.py`:
  - `google_reason(error)` classifies only from structured data: HTTP status, Google's JSON
    `errors[].reason`, `status` and `details[].reason`, `RefreshError`'s `error` field and
    `retryable`, and the exception type for timeouts and network errors. 403 with
    `rateLimitExceeded`/`userRateLimitExceeded`/`dailyLimitExceeded`/`quotaExceeded` is
    `rate_limited`, 403 with `accessNotConfigured` is `not_set_up`, other 403 is
    `permission_denied`. Message text is never read.
  - Sign-in: a foreground request offers it once (`start_sign_in`); concurrent requests share the
    one in progress (`sign_in_pending`); background calls never open it (`sign_in_needed`); after a
    sign-in that didn't finish, requests say `sign_in_cancelled` and only the Connect button starts
    another. A refused renewal keeps the saved login and marks `needs_sign_in` (`not_ready()` and
    `problem()` say "sign in again"; the next foreground request offers the sign-in). Credentials
    and scopes are never changed or deleted by Jarvis.
  - Reads (calendar today/events, Gmail search/read) are retried only for temporary codes, at most
    `READ_TRIES` = 3, within `READ_DEADLINE` = 12 s overall (below the 25 s tool timeout), waiting
    Google's `Retry-After` when it gives one (never past the deadline) and 0.5 s / 1.5 s otherwise.
    The wait is a plain `asyncio.sleep`, so cancelling the request stops it.
  - Writes (`write()`: event insert/patch/delete, send, draft) run once: a 4xx answer means nothing
    was made (`permission_denied`, `rate_limited`... not temporary); anything else is
    `unknown_outcome` (transient, so the action journal keeps it as "may have run" and never
    repeats it). An error while reading the result back after a successful write gives the existing
    "couldn't check it" receipt, not an error. Every write now honours `"background": true`.
  - Empty answers ("No events.", "No emails found.") have `empty=True`; retrieved content stays
    `untrusted`.
- `plugins/briefing/plugin.py`: a part that failed (other than not set up) is listed as
  "couldn't be read right now (reason) Don't say it is empty."
- `ui/app.py` `google_card`: events and emails, or one short reason and one action; the start page
  (`ui/web/app.js`) offers "Connect" (opens the Google part of Connect) or "Try again". The setup
  list shows "Sign in to Google again" when the saved login was refused.
- `plugins/weather/plugin.py`: `no_location`, `unknown_place`, `ambiguous_location` (geocoding asks
  for 5; same-named places in different regions, unless the first is 5 times bigger, e.g. Paris;
  never for the user's saved city or a name with a comma), and service failures `offline`,
  `timeout`, `rate_limited`, `service_down`, `bad_answer` (`check_forecast` checks the numbers
  read). When the service fails, a forecast from the last 3 hours is given with "this is from
  earlier (N minutes ago)" (`reason="stale"`). No retries for weather (the instant reply's latency).
- `plugins/system/plugin.py`: `LaunchFailed` when `os.startfile` raises: "Windows couldn't start X.
  Check that it is still installed, then try again." (voice and tool). Unknown names carry
  `unknown_app`. A window that never showed is `not_verified` ("was started, but no window showed
  up yet"; logged `unverified`, never "is open"). The voice command still answers "Opening X."
  at once (it does not claim the app is open; the window check runs after it).
- `scripts/smoke_services.py` (new): optional read-only check, see below.
- `CLAUDE.md`: one bullet on the failure codes.

## Files edited

CLAUDE.md, core/failures.py (new), core/plugin.py, core/db.py, core/plugin_manager.py,
core/latency.py, plugins/google/plugin.py, plugins/weather/plugin.py, plugins/system/plugin.py,
plugins/briefing/plugin.py, ui/app.py, ui/web/app.js, ui/web/activity.js,
scripts/smoke_services.py (new); tests: tests/test_service_failures.py (new),
tests/test_plugins_more.py, tests/test_desktop_app.py.

Superseded assertions in `tests/test_plugins_more.py`, replaced by stricter ones:
- `test_first_use_opens_google_sign_in_once` asserted a pending sign-in was not an error; it now
  asserts it is an error with `sign_in_pending` and not empty (still one sign-in).
- `test_expired_google_sign_in_is_forgotten_so_the_next_use_signs_in_again` asserted the saved
  login was deleted on a refused renewal; renamed `..._is_kept_and_the_next_use_signs_in_again`,
  it asserts the login is kept and the next foreground request offers the sign-in once.
- `test_weather_command_with_wrong_city_or_offline` expected "I can't reach the weather service
  right now." for a timeout; it now expects the timeout sentence and also checks the offline one.
All other existing assertions are unchanged.

## Tests and results

New `tests/test_service_failures.py` (64 tests): every code has a sentence and a recovery step;
20 Google error shapes classified from structured data (403 quota vs permission told apart by the
reason, with misleading message text); for 401, 403, 429, 503 and network errors the calendar
never says "No events", carries the code and the fix, and contains no address, token, query or
provider text; a successful empty day says so and is logged `empty`, an error `error` with its
code; four errors in a row leave the plugin loaded; missing configuration starts no sign-in;
pending sign-in is not data; two simultaneous requests → one sign-in; six background calls (reads
and writes) → zero prompts; a cancelled sign-in is not offered again until Connect; a refused
renewal keeps the saved login, offers sign-in once in the foreground, none in the background;
Retry-After honoured, a delay past the deadline not waited, an outage tried exactly 3 times,
permission errors once, a hanging read stopped at the deadline, cancellation during the retry wait;
writes never repeated (503, network error, 403); a write that can't be read back is not an error;
the briefing names the unreadable calendar; the window card gives one reason and one action;
weather: missing location, four service failures, broken forecast (plugin stays loaded),
ambiguous and clearly-bigger namesakes, unknown place, stale forecast within and past 3 hours;
apps: unknown name, launch refused by Windows (plugin stays loaded), window never seen (logged
`unverified`), window in front; the smoke check never signs in and prints no content.

The first full run after the fix had 5 failures outside the phase's files, all fixed in code or
superseded: `tests/test_receipts.py` (3) used a fake HttpError without `content`, so
`error_reasons` now reads it with `getattr`; `tests/test_mistakes.py` expects "no window showed up
yet", now the `not_verified` sentence; `tests/test_desktop_app.py` expected the card to vanish on
a Gmail error (`None`), superseded: it now keeps the events it could read plus
`{"error": "Gmail couldn't be read.", "action": "retry"}`, and adds no keys when all is well.

Commands (Linux equivalents of the phase's Windows commands, run here):

| Command | Result |
|---|---|
| `pytest tests/test_service_failures.py` on the old plugins | 35 failed, 25 errors, 3 passed |
| `pytest tests/test_plugins.py tests/test_plugins_more.py tests/test_system_websites.py tests/test_offline_brief.py tests/test_security_performance.py` before the change | 74 passed |
| same five files + `tests/test_service_failures.py` + `tests/test_first_plugins.py`, after | 222 passed |
| full suite `pytest -m "not needs_models and not needs_hardware and not network"` before (on `f5c3e9d`) | 1493 passed, 37 skipped, 1 deselected |
| full suite after | 1557 passed, 37 skipped, 1 deselected, 0 failed (+64 new) |
| `ruff check .` (covers brain core plugins voice ui tests scripts) | All checks passed! |
| `git diff --check` | clean |

## Verified, untested, and account-specific

- Verified here (fakes only): classification, sign-in sharing and suppression, background never
  prompting, the saved login kept, bounded reads, writes once, empty vs error, plugin no longer
  disabled by provider errors, weather and app reasons, tool-log statuses.
- Not run (needs the Windows PC or a live account; none is claimed as passed):
  - The phase's PowerShell commands in the app's venv on Windows.
  - Real Google: whether the user's saved login is valid, which scopes it has (the compose scope
    for drafts), whether the Calendar/Gmail APIs are enabled in their Cloud project, real quota
    responses, and the browser sign-in itself. Run on the PC, with Google already connected:
    `python scripts/smoke_services.py --google` (read only: today's calendar and one recent email
    are counted, nothing is printed but the outcome and its code; no sign-in is started, a renewed
    login is not saved).
  - Real Open-Meteo: `python scripts/smoke_services.py --weather Reykjavik` (public city, no account).
  - Real app launches: `os.startfile` errors and window detection on Windows.
  - Checking the real talk log / tool log for which of the reproduced causes produced the
    historical failures. After this phase, `tool_calls.reason` records the code for new failures.
- Account-specific issues that code cannot fix: a revoked or expired Google login, a missing scope,
  APIs not enabled, a quota exhausted. These now show as `sign_in_needed`, `permission_denied`,
  `not_set_up` or `rate_limited` with "Press Connect..." or "Try again in a minute".

## Remaining risks

- Users who never signed in to Google but keep the plugin on now hear "Calendar today: couldn't be
  read right now (Google needs you to sign in...)" in the briefing instead of nothing.
- A read that times out keeps its worker thread until Google's client gives up (the caller is
  answered at the deadline). The tasks worker's own read retries add up to 2 more rounds.
- The ambiguity rule depends on Open-Meteo's `population`; a place without it next to a namesake
  is asked about.
- The voice "Open X." still answers before the window check (latency target); only the tool and
  the log say whether the window really showed.

## Rollback

- Whole phase: revert the fix commit on `main`; the tests commit can stay (it would then fail).
  The `tool_calls.reason` column is only added, so old code keeps working with it.
- If retries worsen latency: set `READ_TRIES = 1` in `plugins/google/plugin.py` (keeps the
  classification, the sign-in rules and the deadline). If the stale weather answer misleads, set
  `STALE_AFTER_SECS = 0`.
- Connected accounts and stored data are untouched: nothing in this phase deletes or rewrites the
  saved Google login, settings or history.

## Next dependency

Phase 08 is not started. Victor's desktop still needs the pull/update; then run the two smoke
checks above and look at `tool_calls.reason` for the next real failures.
