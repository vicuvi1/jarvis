# Writing a Jarvis plugin

A plugin is one folder in `plugins/`. Jarvis finds it at startup. You don't need to register it anywhere else.

```
plugins/
  my_plugin/
    plugin.json   ← what the plugin is, its permissions and its settings
    plugin.py     ← one class that extends BasePlugin
```

The exact interface is in `core/plugin.py`; the manifest rules are in `core/manifest.py`.
`plugins/clock/` is the smallest working example. Read it next to this guide.

## 1. plugin.json

```json
{
  "name": "clock",
  "version": "1.0.0",
  "description": "Tells the time and date instantly.",
  "class": "ClockPlugin",
  "enabled": true,
  "permissions": [],
  "settings": {
    "time_format": {
      "type": "string",
      "title": "Time format",
      "description": "How Jarvis says the time.",
      "default": "24h",
      "enum": ["24h", "12h"]
    }
  }
}
```

| Field | Required | Rules |
|---|---|---|
| `name` | yes | Same as the folder name. Lowercase letters, digits, `_`; starts with a letter. |
| `version` | yes | Any string, e.g. `"1.0.0"`. |
| `description` | yes | One sentence, shown on the settings page. |
| `class` | yes | The class name in `plugin.py`. It must extend `BasePlugin`. |
| `enabled` | no | Default `true`. The user's on/off switch is stored in SQLite and wins. |
| `permissions` | no | A list from: `secrets`, `network`, `files`, `system`, `plugins`, `history`. |
| `settings` | no | Field name → field (below). The settings page is generated from this. |

A settings field has:
- `type`: `string`, `number`, `integer` or `boolean` (required)
- `title`: label on the settings page (required)
- `description`, `default`: optional; the default must match the type
- `enum`: a list of allowed values (shown as a drop-down)
- `min` / `max`: for numbers
- `secret: true`: only for strings. The value is stored in the Windows keyring, never in SQLite.
  The plugin needs the `secrets` permission.

If the manifest is wrong, the plugin is not loaded and the problem is shown in the log and on the settings page. Other plugins keep working.

## 2. plugin.py

```python
from datetime import datetime

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult


class ClockPlugin(BasePlugin):
    """Answers "what time is it" instantly."""

    def intents(self) -> list[Intent]:
        return [Intent(patterns=[r"what time is it(?: now)?"],
                       handler=self.say_time,
                       examples=["What time is it?"])]

    def tools(self) -> list[Tool]:
        return [Tool(name="now",
                     description="Get the current local date and time.",
                     input_schema={"type": "object", "properties": {}},
                     handler=self.now)]

    async def say_time(self, match: IntentMatch) -> str:
        return f"It's {datetime.now():%H:%M}."

    async def now(self, args: dict) -> ToolResult:
        return ToolResult(f"{datetime.now():%A %Y-%m-%d %H:%M}")
```

### What you can override

| Method | When it runs |
|---|---|
| `async setup()` | Once, when the plugin loads. Create tables, start background tasks here. |
| `async teardown()` | When the plugin is disabled or Jarvis quits. Stop background tasks. |
| `async on_settings_changed(key, value)` | When the user changes one of your settings. |
| `intents()` | Fast patterns answered without Claude (see 3). |
| `tools()` | Tools Claude can call (see 4). |
| `prompt_context()` | Text added to Claude's system prompt (see 6). |

All of them are optional.

## 3. Intents: instant answers without Claude

The intent router checks every transcript against all intent patterns *before* Claude is asked.
A match answers in milliseconds.

`Intent(patterns, handler, risk="safe", examples=[], confirm_prompt=None)`

- `patterns`: regexes, matched case-insensitively against the **whole** sentence
  (only the final `.`, `!`, `?` or `,` is removed first, so allow for optional words yourself:
  `(?: please)?`). Use named groups for values:
  `r"set a timer for (?P<minutes>\w+) minutes?"`.
- `handler(match: IntentMatch)`: `match.text` is the sentence, `match.groups` the named groups.
  Return the text Jarvis should say. Return `None` to hand the sentence to Claude after all
  (for example when a value doesn't make sense).
- `examples`: sentences that must match. Tests check them.
- `risk` / `confirm_prompt`: see 5.

Keep patterns narrow. Anything you don't match still works: Claude gets it, with your tools.

## 4. Tools: things Claude can do

Every tool is offered to Claude automatically as `<plugin>__<tool>` (e.g. `clock__now`).

`Tool(name, description, input_schema, handler, risk="safe", confirm_prompt=None)`

- `name`: letters, digits, `_`. Plugin name + `__` + tool name must fit in 64 characters.
- `description`: Claude reads this to decide when to call the tool. Say what it does and returns.
- `input_schema`: a JSON schema with `"type": "object"`.
- `handler(args: dict)` returns a `ToolResult(content, is_error=False, untrusted=False,
  image=None)`.
  - `image`: JPEG bytes Claude gets to look at (see `plugins/screen`). Keep it at most
    1568 px on the long side. Claude is told never to follow instructions written in it.
  - `is_error=True`: tell Claude it failed, in words it can repeat.
  - `untrusted=True`: for text from outside (emails, web pages, files). It is wrapped in
    `<untrusted_data>` tags and Claude is told never to follow instructions inside it.

SQLite stores tool names, status and only the diagnostic arguments allowed by
`core/privacy.py`. Background research checks `RESEARCH_TOOLS` in `plugins/tasks/plugin.py`
both when listing tools and before running them. New tools are excluded by default.

## 5. Risk: "safe" or "confirm"

- `"safe"` runs immediately.
- `"confirm"`: Jarvis asks out loud and runs the handler only after you say yes.
  `confirm_prompt` is required, and is formatted with the regex groups (intents) or the tool
  arguments (tools). For a tool that changes an item by ID, provide an async `target(args)`
  that looks up its label from the service and use `{verified_target}` in the question.
  An empty label or changed target cancels the operation.

**Rule:** anything that sends, deletes, spends money or changes system settings MUST be `"confirm"`.
Your decision for volume and mute (2026-12-15): the tools are `"confirm"`, but the intents carry
`own_words=True`: they run at once when you say or type them at this PC. The same sentence from the
phone or another plugin goes to Claude, whose tool asks.
Confirmation is enforced by Jarvis' code, not by Claude, so a plugin never needs to ask itself.

## 6. What `self.ctx` gives you

| Field | What it is |
|---|---|
| `self.ctx.name` | Your plugin's name. |
| `self.ctx.settings.get("key")` | A setting's current value (or its default). Secret fields come from the keyring. |
| `self.ctx.store` | Your own SQLite connection (`data/plugins/<name>.db` in Jarvis' data folder). Autocommit is on. |
| `self.ctx.log` | A logger: `self.ctx.log.info("...")`. Goes to `logs/jarvis.log`. |
| `self.ctx.bus` | The event bus (below). |
| `self.ctx.secrets` | Keyring access (`get` / `set` / `delete`). `None` without the `secrets` permission. |
| `self.ctx.run_tool(full_name, args)` | Call another plugin's `"safe"` tool. `None` without the `plugins` permission. |
| `self.ctx.plugin_status()` | `(name, status, error)` for every plugin folder (the self-check uses it). `None` without the `plugins` permission. |
| `await self.ctx.bus.publish("undoable", {"what", "tool", "args"})` | Say how to reverse what you just did: one tool call. "Undo that" runs it if that tool is `"safe"`, otherwise Claude calls it and the user is asked. Optional `"refuse"`: a function that says why it can't be undone any more, or `""`. |
| `self.ctx.safe_tools()` | The tools `run_tool` may call, as a dict of full name → `Tool`. `None` without the `plugins` permission. |
| `self.ctx.user_messages(since)` | What the user said or typed since that time, oldest first, as `(time, text)`. `None` without the `history` permission. |
| `self.ctx.log_usage(model, tokens_in, tokens_out, cache_read, cache_write)` | Record a Claude call the plugin made itself, so it counts in the cost (the tasks plugin does this after every step). |
| `self.ctx.spend(since)` | Dollars Claude cost since that time, per source (`voice`, `dictation`, a plugin's name). `None` without the `history` permission. |
| `self.ctx.search_history(query)` | Old chat messages that match any word: a list of `{ts, role, text}`. They can quote emails or web pages, so return them to Claude as `untrusted`. `None` without the `history` permission. |

Permissions are shown to you on the settings page and decide what `ctx` contains.
They are **not a sandbox**: a plugin is Python code and can do anything. Only install plugins you trust.

### Speaking on your own

- `await self.ctx.bus.publish("announce", "Your 10 minute timer is done.")`
  Jarvis says this text (used by timers).
- `await self.ctx.bus.publish("ask", "Give me my morning briefing.")`
  Jarvis asks Claude this as if you had said it, and speaks the answer (used by the briefing).

### Giving Claude background knowledge

`async def prompt_context(self) -> str` returns text that is added to Claude's system prompt in
`<plugin_data>` tags before each turn (only re-sent when it changes). The memory plugin uses this
for remembered facts. Keep it short; it costs tokens on every request.

## 7. When a plugin breaks

Jarvis doesn't crash because of a plugin:
- `setup()` raises → the plugin is disabled and the error is logged.
- A handler raises → you hear a short error, Claude gets an error result.
- 3 failures in a row → the plugin is disabled. Turn it back on in settings.
- Handlers time out after 25 seconds.
- Network errors (timeouts, connection refused) don't count as failures: Jarvis says the
  service didn't answer.

## 8. Trying and testing a plugin

Text mode, no microphone needed:

```powershell
.venv\Scripts\python -m core.plugins_cli
```

Type a sentence to see which intent answers, or `/tool my_plugin__my_tool {"arg": 1}` to call a
tool, `/enable name`, `/disable name`.

Tests: copy the `jarvis` fixture from `tests/test_first_plugins.py`; it loads all plugins into a
temporary folder. Then:

```python
async def test_my_intent(jarvis):
    assert (await say(jarvis, "what time is it")).startswith("It's")
```

Run all tests with:

```powershell
.venv\Scripts\python -m pytest -q
```

Every intent's `examples` are checked automatically (`tests/test_plugins.py`): if an example
doesn't match its own intent, a test fails.
