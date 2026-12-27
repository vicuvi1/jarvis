# Round 4 / 01 — Models and API keys

Base: main 5e30f83 (0.10.0). Everything ran with a memory keyring, a temporary database and, for the one
"real" Test, a stand-in service on 127.0.0.1. No real key, no real request, nothing paid.

## Reproduced first (0.10.0, the old page in a browser, 800 × 720 and 1440 × 900)

| Search | Found before | Found now |
|---|---|---|
| OpenRouter | "No setting has these words." | Connect OpenRouter |
| add a provider | "No setting has these words." | Add a provider |
| API key | three plugins, not the AI form | Models & API keys, Add a provider, the plugins |
| mic gain (control) | Mic gain | Mic gain |

And in `core/providers.py`: `remove()` set `brain` and `jobs_brain` to Claude without a word
(`test_removing_a_model_that_is_in_use_needs_the_owners_word` failed on the old code with the model gone
and both roles on Claude).

## What there is now

- **Settings › Models & API keys** (a tab of its own; "Keys" is now called **Keyboard shortcuts**, same
  tab id). Three cards: *Who does what*, *Accounts and models*, *Everything Jarvis has an account for*.
  The AI tab keeps Intelligence and the rest, with a button to this place. "Add another AI…" in the
  box under the chat opens it too.
- **One function opens it from anywhere:** `openModels(service = "", form = false)` in `ui/web/models.js`.
  `openModels()` → the place; `openModels("OpenRouter")` → the form with that service chosen and the
  keyboard in Model. From Growth that is one click, or two selections by hand.
- **Search** (`ui/web/prefs.js` `settingTargets`) also lists things to do: "Models & API keys", "Add a
  provider" and "Connect <service>" for each preset, found by OpenRouter, API key, provider, LLM, Ollama…
  while the form is closed. Enter opens the form, scrolls it into view and puts the keyboard in Model;
  **Back** closes it and returns the keyboard to where it was (the search box). Only names and fixed
  words are searched, never what is typed in a field. (Found on the way: the Enter that chose a result
  also submitted the form it opened; it no longer does.)
- **Accounts apart from models** (`core/providers.py`). An entry of `providers` is one exact model.
  Entries with the same `"account"` share one key, kept once as `provider.<account id>`. An entry from
  before has no `"account"` and is its own: ids and keyring names are unchanged, nothing is migrated on
  disk. Two entries are one account only by that saved link, never by name or address. Add model (the
  account's own address: another address is refused as "another account"), Test with a real request,
  Replace key (once, for every model of the account), Remove a model, Disconnect the account.
- **Nothing changes who answers without the owner's word.** `remove` / `disconnect` raise `InUse` and
  change nothing unless each role the model has gets "claude", another model or "pause". The page first
  shows what would change and keeps Remove disabled until every role has a choice. Pause leaves the
  role pointing at the removed model, which is the existing "nobody answers in its place" state
  (`providers.missing`). A Growth job that used the model always waits (`models.current` → "gone");
  nothing of Growth's goes to another service.
- **Growth's reviewers** (`plugins/growth/models.py`): two more jobs beside `group`: `code_review` and
  `ui_review`, each with its own row in table `choices` (kind, provider, model, the most per job). They
  are chosen in *Who does what* and in the Growth room, through Growth's own `model` action, with the
  same question before anything that isn't the rules. They never read or write `brain`, `jobs_brain` or
  the speech settings (tested). "Saved" and "Used for Growth" come from data: `models.used_for(store)`
  → `{provider id: [job titles]}`, shown on every model ("Used: …" or "Saved, not used for anything").
  The screens job says in its own words that a text model gets the controls and labels of a made-up
  screen, and a picture only with a model that takes pictures and a separate yes.
- **The list of services** (`ui/settings_tools.py` `services`, `prefs("services")`): chat models, speech
  recognition, speech output, integrations; each row with what it is used for, set up or missing, where
  the credential really is, and the last test. Claude: the Windows Credential Manager or the
  environment variable, whichever is true. Deepgram, OpenAI speech and Cartesia are read from Windows'
  variables: the row says so and says that Jarvis can't keep that key yet; nothing is copied into the
  keyring. Google says "Sign-in with Google (OAuth)" and links to the plugin; other plugins link to
  their own settings.
- **Keys.** A key goes to Python once. `provider_list()` returns `has_key`, never the key; the field is a
  password field, emptied on save, on Back, when the tab or Settings is left (`forgetTypedKeys`). What
  a service answers to a Test is shown without the key or anything that looks like one
  (`providers.redact`). `provider_tests` keeps only whether and when a test worked.

## Tests

`tests/test_providers.py` (6 new, all red before): `test_removing_a_model_that_is_in_use_needs_the_owners_word`,
`test_one_account_backs_several_models_and_its_key_is_changed_once`, `test_another_address_is_another_account`,
`test_models_saved_before_accounts_keep_their_ids_and_keys`, `test_what_a_service_answers_is_shown_without_the_key`,
`test_the_real_test_asks_the_service_once_and_only_it` (saving sends nothing; the Test is the only
request, to the account's own address).

`tests/test_settings_page.py` (4 new): `test_the_dummy_key_is_in_the_keyring_and_nowhere_else` (what the
page gets, the settings, the settings file, the services list, the log, the database file, a backup zip,
the report for Claude), `test_removing_a_model_first_says_what_it_changes`,
`test_a_growth_job_that_used_a_removed_model_waits_and_is_never_handed_on`,
`test_the_list_of_services_says_where_each_key_really_is`.

`tests/test_models_page.py` (6, the real page in a browser): search at 800 × 720 and 1440 × 900 with
Enter, focus and Back; two selections from `openModels()`; one key for two models, changed once, typed
keys gone after leaving, no dummy key in the page's HTML, fields or recorded calls; removal that waits
for a choice, one model removed without breaking the other, the last account disconnected; the Growth
reviewer rows and the services list.

Three older tests said "removing gives it to Claude" and now say "with the owner's word":
`test_providers.py::test_the_key_goes_to_the_keyring…`, `test_llm.py::test_removing_a_provider_gives_its_jobs_back_to_claude`,
`test_spend_and_route.py::test_removing_a_service_in_the_window_still_says_who_answers_now`.

Pictures: `round4-01/` (the form and the accounts at both sizes, the removal question, who does what).

## Left open

- Deepgram, OpenAI speech and Cartesia keys still live in Windows' variables; they are listed truthfully
  but can't be saved, replaced or tested from here.
- Whether a model takes pictures is not known here (brief 04's catalogue): the screens job only says
  what a picture would need.
- A paid choice for a Growth job can be saved and never runs (`REMOTE_ENABLED = False`), as before.
- The Ctrl+K list of places doesn't have this place yet; Settings search does.
- Not run on the installed app or with pywebview's own window; Edge through Playwright only.
