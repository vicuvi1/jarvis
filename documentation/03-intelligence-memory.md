# Roadmap phase 3 — Adaptive intelligence and deeper memory

> Read `documentation/00-overview.md` and `CLAUDE.md` first. Uses phase 1's action journal,
> receipts and request ids. Keep the code simple: the user must be able to explain it.

## 0. Questions for the user

| When | Question | Default |
|---|---|---|
| Slice 1 | Should Jarvis pick models automatically (Automatic mode on by default)? | Yes, with a daily limit of $1 and a visible line "Used Opus for this ($0.04)". |
| Slice 1 | Daily spending limit and whether paid background jobs stop at it? (today: limit 0 = off, `pause_paid_jobs` off) | $3/day, jobs pause at the limit and ask. |
| Slice 3 | Local model: is Ollama installed, which model? CPU only, so expect 5–20 tokens/s. | Offer `qwen3:4b` or `llama3.2:3b` for "keep this local" only; never default. |
| Slice 5 | May Jarvis save facts on its own, or only after a yes? | Suggest, then save after a yes (today `remember` saves at once). |

## 1. Goal

Jarvis chooses how hard to think and which model to use for each request, explains the
choice and cost, can keep a request local, and remembers the user's life in a structured,
correctable way (people, projects, preferences, decisions, procedures, commitments) with
provenance, so "do the report again" works.

## 2. Current state (verified)

### Routing and models
- `RouterProcessor.handle` (`brain/pipeline.py:150-239`): break reset, written part,
  recalled conversation, private mode, bus `heard`, confirm gate, stop, repair, quiet,
  navigation, zero-LLM `Router.answer` (`brain/router.py:95-127`), then `classify` →
  `choose` → `select_model` (`LLMUpdateSettingsFrame`, :241-246), a maximum refusal (:215),
  research → direct `tasks__start` (:219-231), coding note (:232).
- `brain/intelligence.py`: three modes only — FAST (Haiku, effort low), COMPARE (Sonnet,
  medium), DEEP (Opus, high) (:8-10). Switching happens only when `intelligence ==
  "adaptive"` **and** `daily_limit > 0`; with defaults (`daily_limit` 0,
  `core/settings.py:38-39`) it never upgrades.
- **Bug:** the `deep` pattern (:15-19) matches ordinary phrases like "in detail" → Opus
  at high effort.
- `classify` returns "fast" for "keep this local", "use the cheapest model", "spend up to $2"
  (checked): none of those commands work today. "Think harder" is a `second_opinion` intent
  (`plugins/second_opinion/plugin.py:27-34`), not a mode.
- Providers: `core/providers.py`, setting `providers` `{id, name, base_url, model, price_in,
  price_out}`, keys in keyring `provider.<id>`, https only except localhost (:59-81); an
  "Ollama (this PC)" preset exists (:24) but only the **voice brain** can use it
  (`OtherLLM`, `voice/speech.py:385`, `make_other_llm` :391-398 passes only model + prompt).
  `brain.router.claude = not private and not provider` (`pipeline.py:392`): adaptive is
  Claude-only. Private mode is **not** local: its prompt says cloud processing is active
  (`pipeline.py:364-368`).
- Background worker: `AsyncAnthropic().beta.messages.create(...)` with Claude-only features
  (`fallbacks="default"`, top-level `cache_control`, `output_config` effort, computer
  toolset) (`plugins/tasks/plugin.py:180, 826-831`). Nine more direct Anthropic callers:
  `core/conversations.py:143`, journal :75, media :52, meetings :140, memory :155,
  second_opinion :66, web :33, dictation :49.
- Cost: `core/usage.py` `PRICES` (:9-13), unknown models priced as Opus (:19),
  `budget_reached` needs `pause_paid_jobs` (:93-99); `SOURCE_NAMES` lacks web and media
  (:15-18); providers without prices count $0. `plugins/spend` is one read-only intent.

### Memory
- `plugins/memory`: tables `facts(id, ts, text)`, `suggestions(number, ts, text)`,
  `old_facts(id, ts, text, became, tidied)`, `folder_state`, `suggest_runs`, `tidy_runs`,
  `job_pins` (:139-153). Daily `watch_days` (:162-182), `suggest` (:292), `tidy/merge/
  put_back` (:231-279). `remember` is **safe** and the prompt invites saving unasked
  (:471-481); `update`/`forget` ask first; `search_memories` is substring (:386).
- `folder.py` syncs "About me.md"; `prompt_context` reads/writes that file synchronously on
  every turn (:391-392).
- **Bugs:** "remember this procedure"/"remember that" saves the literal words (:417);
  "forget everything" leaves `old_facts` and `suggestions` (:561-563); merging loses pins;
  `update()` overwrites `ts` (:379-384) so there is no provenance; an injected email can make
  Claude call the safe `remember` → lasting fact.
- Other stores: people `people(id, name, relation, email, last_heard, source)` (:76-79);
  projects `projects(id, name, token)`, `items(id, project, ts, kind, title, text, done)`, open
  project only in RAM (resets on restart, :36); mistakes `lessons(id, ts, text)`; history +
  FTS5 `history_index` (porter, insert trigger only, `core/db.py:51-59`);
  `core/continuity.py` (87 lines) passes ≤8 pinned facts + project tokens to jobs.
- Missing: decisions, procedures, commitments, provenance, per-project scoping, expiry.
- `prompt_context` assembly: `PluginManager.prompt_context` (`plugin_manager.py:237-252`,
  `{}` in private), wrapped in `<plugin_data>` (`pipeline.py:58-66`), re-sent only when it
  changes. Contributors: memory, people, projects, mistakes, second_opinion, routines,
  protocols, tasks. Every change breaks the prompt cache (Haiku caches ≥ 512 tokens).

## 3. Scope

In: one model-choice module with modes and explanations; spoken commands for modes and
budgets; a small provider-neutral client used by the background worker and the side
callers; local model for "keep this local"; structured memory with provenance and scoping;
procedures ("remember how I did this"); commitments; memory bug fixes; memory safety.

Out: a generic "planning layer" framework. The review proposes one; **don't build a
framework**. Planning already exists in the worker (`update_plan`, deliverables from phase
1). This phase only adds: retrieve the right memory before planning, and save procedures
after success.

## 4. Design

### 4.1 Modes — `brain/intelligence.py` (rewrite, stays small)
| Mode | Model | Effort | When |
|---|---|---|---|
| instant | none (router) | — | zero-LLM intents (unchanged) |
| everyday | Haiku 5.5 | low | default |
| deep | Sonnet 5.5 or Opus 5.5 | medium/high | "think harder", hard reasoning, long written answers |
| research | background job (Opus) | medium | "research…", "compare…", multi-source |
| agent | background job | medium | multi-step with actions |
| local | Ollama model | — | "keep this local", private + local setting |
| automatic | picks one of the above | — | setting default |
- `choose(text, settings, spend_today) -> Choice(mode, model, effort, reason)`. `reason` is
  one short line shown in the window and spoken only when asked ("Why did you use Opus?").
- Rules in plain code, in this order: explicit command → private+local → budget reached →
  research/agent patterns → deep patterns → everyday. Fix the `deep` regex: require words
  like "think (harder|carefully|deeply)", "reason it through", "be thorough"; **not** "in
  detail". Tests with 40 example sentences (20 each way).
- Commands (router intents, instant): "think harder" (re-asks the last question in deep;
  keep second_opinion's "second opinion" separate), "use the cheapest model" (everyday for
  the rest of the conversation), "keep this local" (local for the conversation; says so if
  no local model is set up), "spend up to $N on this" (per-request budget passed to the
  background job; job stops and reports at the limit).
- Each Claude call's cost is shown on the answer as a small line in the window
  ("Haiku · $0.002"). Uses `core/usage.py`; add web and media to `SOURCE_NAMES`.

### 4.2 Provider-neutral client — `core/llm.py` (new, ~150 lines)
- `async def complete(messages, *, system, tools=None, model, effort=None, max_tokens,
  source) -> Reply(text, tool_calls, usage)` with two backends: Anthropic (keeps caching,
  effort, fallbacks) and OpenAI-compatible (`base_url` from `core/providers.py`).
- Logs usage itself (`log_usage`). Raises one error type `LLMError(kind="offline|limit|refused|
  other")`.
- Move the 9 side callers to it (each a small change, each with its test still green).
- The background worker uses it **only for non-computer jobs** when the user picked another
  provider for jobs; computer use stays Claude-only (the toolset is Claude's). Setting
  `jobs_brain` = `claude` (default) | provider id.
- Do **not** route the voice LLM through it — Pipecat's `AnthropicLLMService` stays.

### 4.3 Local model
- If the Ollama preset exists and answers `GET /api/tags`, "keep this local" uses it
  through the existing `OtherLLM` path for the voice turn, with **no tools that send data
  out** (only safe local tools: timers, notes, files read). Say plainly: "This stays on this
  PC. I can't use the web or email in local mode."
- Private mode setting `private_local` (off by default): private chat uses the local model.

### 4.4 Memory model — one table, plugin `memory`
Migrate `facts` into:
```sql
CREATE TABLE memories(
  id INTEGER PRIMARY KEY, kind TEXT,           -- fact|preference|person|project|decision|procedure|commitment|correction
  text TEXT, subject TEXT,                     -- subject: person name / project name / ''
  project TEXT,                                -- NULL = everywhere, else only in that project
  source TEXT,                                 -- 'said' | 'suggested' | 'job:<id>' | 'file' | 'folder'
  source_ref TEXT,                             -- history id / job id / path
  why TEXT,                                    -- one line: why it is kept
  created REAL, updated REAL, last_used REAL, expires REAL NULL,
  pinned INTEGER DEFAULT 0);
```
- Keep `old_facts` as `memories_history(id, memory_id, text, changed, how)` for "put back".
- People and projects plugins keep their own tables (they have UI and tools); the memory
  page in phase 2 shows all three.
- `prompt_context`: send pinned + project-scoped + the ~20 most relevant memories for the
  current question (FTS5 match on the question words, then by `last_used`). Update
  `last_used` for those sent. Keep the output stable when nothing changed (prompt cache).
- Move the "About me.md" folder sync off the turn path: a 60 s loop + on save, using
  `asyncio.to_thread`.

### 4.5 Memory safety
- `remember` becomes: when the source is the user's own words in this turn → save (safe);
  when Claude proposes a fact from tool results or untrusted data → **suggestion** the user
  confirms (`memory__suggest` tool, shown in the approvals list as a low-priority item). A
  test injects "remember that my bank PIN is…" in an email body → nothing saved.
- Never store things that look like passwords, codes, card numbers (reuse folder.py's
  secret check for all saves).
- "Forget everything" deletes memories, history, suggestions, job pins; asks yes first.

### 4.6 Procedures ("remember how I did this")
- After a background job ends `done`, the window shows "Save as a procedure?" and voice
  accepts "remember this procedure" / "remember how you did that". Fix the regex bug first:
  these phrases must **not** save the literal words.
- A procedure is a `memories` row `kind='procedure'`, `subject=<short name>`, `text` =
  a short numbered list Claude writes from the job's plan + deliverables + user corrections
  (one Haiku call), shown to the user before saving.
- When a new request matches a procedure (FTS on subject/text + simple word overlap ≥ 0.5),
  the job's first message includes it: "Last time you did this as: …". "Do the report
  again" → find the last `done` job with similar goal + its procedure; reuse structure.
- Procedures are not protocols: protocols are exact clicks/steps; procedures are guidance
  for Claude. Phase 4 can turn a procedure into a protocol on request.

### 4.7 Commitments
- `kind='commitment'`: "I promised Alex the slides by Friday". Detected by Claude via a
  safe tool `memory__add_commitment(text, who, due)` only from the user's own words.
- The briefing and end-of-day protocol (phase 4) read open commitments; "what am I
  forgetting?" lists them. Done by voice: "I sent Alex the slides".

### 4.8 Decisions
- `kind='decision'`: saved when the user says "let's go with X" / "decided" in a project
  conversation (Claude proposes; user's own words → safe). Shown in project view.

## 5. Slices

1. Modes + `choose()` + regex fix + commands + cost line + budget defaults (after asking).
2. `core/llm.py`; move side callers; `jobs_brain` setting.
3. Local mode via Ollama (skip cleanly if not installed; tests with a fake server).
4. Memory table migration + provenance + relevance selection + folder sync off the turn.
5. Memory safety (suggestions for untrusted, secret check, forget-everything fix).
6. Procedures + "do it again".
7. Commitments + decisions + "what am I forgetting?".

## 6. Acceptance

- `tests/test_choose.py`: 40 sentences classified correctly; "in detail" stays everyday.
- "Keep this local" with a fake Ollama: no request to any non-localhost address (assert in a
  test with a network guard).
- "Spend up to $0.50 on this" → a scripted job stops when `usage` passes $0.50 and reports.
- Injection test (4.5) saves nothing.
- Scenario: week 1, job "weekly business report, concise, with a financial summary" ends
  `done`, saved as procedure; week 2 (fake clock), "do the report again" → the job's first
  message contains the procedure and last week's file path; no unrelated project memory is
  included (project scoping test: a memory scoped to project B never appears in project A).
- Restart keeps the open project (store it in settings).

## 7. Risks

- Prompt cache: memory selection changes per question and breaks the Haiku cache. Keep the
  pinned/static part first in the system prompt and the selected part last; measure with
  `scripts/tool_cost.py` before/after and write the numbers in PLAN.md.
- Don't let Automatic silently spend: the daily limit must be on before upgrades happen.
- Keep `core/llm.py` boring: no plugin system for providers, two `if` branches.
- CLAUDE.md "Stack" and "Background tasks" sections must be updated.
