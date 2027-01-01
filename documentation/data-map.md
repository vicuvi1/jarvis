# Data map: what Jarvis keeps of what you say, and who else gets it

Checked against the code on 2026-12-15 (Phase 11). No personal content: only where things are,
how long they stay, what you control and which outside service receives them. The wider list of
outside services is in `privacy.md`.

"Data folder" is `data\` next to the source checkout, or `%LOCALAPPDATA%\Jarvis\data` in the built
app (`core/paths.py`). "Main database" is `jarvis.db` there.

| Data | Where it is stored | How long | Your control | Outside service |
|---|---|---|---|---|
| Raw recording (WAV of a turn) | Data folder `recordings\<turn id>.wav` (`core/turns.py` `save_recording`) | Newest 50 and the starred ones; older ones are deleted as new ones arrive | Setting `keep_recordings`. A new profile keeps none until you say yes (talk log card). Switching it off only stops new ones. "Delete recordings…" deletes Jarvis's own clips, after showing how many; the talk log text stays | None. The file is never sent. (Live audio goes to Deepgram only if you chose Deepgram; dictation is never recorded) |
| Heard text (what speech recognition wrote) | Main database `turns.heard` | 90 days (housekeeping `keep_talk_log_days`) | Setting `keep_history`: off saves no words. "Delete talk log text…" empties it | Deepgram makes it, if chosen; otherwise made on this PC |
| Normalized transcript (after custom words and corrections) | `turns.text`; `history` (role user) | Talk log 90 days; history forever | `keep_history`; "Delete talk log text…" (talk log only) | The AI service you chose (Claude by default), also in private chat |
| Written reply (spoken and written parts) | `turns.reply`; `history` (role assistant) | As above | As above | Made by the AI service; the spoken part goes to the online voice that speaks (Microsoft, Cartesia or OpenAI, in your order) |
| Conversation history | `history`, its search index `history_index`, `conversations` (titles) | Forever | `keep_history` (off: nothing new is saved). A right click on a conversation deletes it, with its search index entries and its words in the talk log | Claude gets old messages when you open a conversation, after a restart, and for titles (one Haiku call, only while Claude is the brain) |
| Mistake samples | `mistakes` (sentence, reply, tool names with logged arguments), copied from the talk log after 2 minutes | Until deleted (reviewing only marks them) | Only words that were kept are copied. "Delete talk log text…" deletes them too | Only when you copy the report and paste it somewhere |
| Your marks on a turn (star, 👍/👎, note, reviewed, hidden suggestion), its conversation, cost, microphone name and recogniser | `turns` (same row) | As the talk log, 90 days | Deleted with the turn's words ("Delete this turn", "Delete talk log text…"). "Delete this turn" can be undone for one minute, from memory only; the disk is clean at once. A star keeps that recording past the newest 50 | Notes and 👎 only when you copy the report |
| Talk log saved as a file | Documents\Jarvis, only when you press "Save as file" | Until you delete it | You | None |
| Tool arguments | `tool_calls.args` and `turns.actions` keep only `core/privacy.py` `logged_args` (an app name, a volume level); `approvals.summary/preview` keep the yes card text; `actions` keeps a hash of the arguments | Tool log 1 year; approvals and action journal forever (audit trail) | The tool log is required by the security rules. Results are kept only as "failed" | The tool's own service (Google, Todoist…) gets the arguments when it runs |
| Check-in | Watchers plugin database: ids of emails and promises already looked at, no words | Kept | Setting `checkin` | Claude gets sender, subject and preview of unanswered important emails, promises due and today's calendar; for a draft, that one email |
| Background tasks | Tasks plugin database (goal, plan, short log, board, inbox, and each task's thread: what you said and its results) | Kept; there is no delete in the app yet | Cancel a job; private mode pauses costly requests. Not governed by `keep_history`: a job needs its goal and log to run and resume | The job's AI service (Claude or your `jobs_brain`) and the tools it uses |
| Your voice print (only after "Learn my voice") | Data folder `my_voice.npy`: a few hundred numbers, no sound | Until you press "Forget my voice" | Settings > Voice | None |
| Dictated text ("Dictated lately") | Memory only | Until Jarvis closes | Nothing is saved | As dictation: Claude only with "Clean up dictation" |
| Pasted pictures | Data folder `pasted\` | One day | Close the conversation: Jarvis stops using them | The AI service, when you ask about one |
| Flashcards | Study plugin database: questions, answers, when each is due | Until you delete the deck | "Delete the biology deck" (asks first). Not governed by `keep_history` | Claude writes them, and gets the card on the table during a quiz |
| Updates | Updates plugin database: when it last checked, the releases it found, each version installed on this PC and when. The downloaded installer waits in `data\plugins\update` and the unpacked new version in the folder `next` beside the app; both are deleted after the update. Before each update a copy of the databases (without the search indexes) goes to `data\before updates` | Kept (a few lines); the newest 3 copies | Turn the updates plugin off | GitHub gets the request, nothing about you |
| Goals and habits | Goals and habits plugin databases: your words, days ticked, sessions | Until you delete one | My things, or say it. Not governed by `keep_history` | Claude, when you ask about them or for a review |
| When you start modes and protocols | Modes plugin database, table `starts`: name and time | Trimmed to the newest | Turn the modes plugin off | None |
| Timetable | Timetable plugin database: classes, places, exams | Until you save a new one | Turn the timetable plugin off | Claude reads the photo or PDF you give it; Google Calendar only with a yes |
| Money said by voice | Not kept by Jarvis (the tool log keeps the call) | In Finance Helper | Clear the link in Settings | Finance Helper gets the line you agreed to |
| Watched prices | Prices plugin database: the page's address, name and price | Until "stop watching" | Say it | The shop sees one visit a day |
| Interpreter | Memory only | Until you stop it | "Stop interpreting" | Claude gets each sentence to translate |
| Lights, Notion | Address and page in the settings, tokens in Windows Credential Manager | Until you clear them | Settings | Your Home Assistant; Notion gets the page after a yes |
| Cartesia's voice | The key in Windows Credential Manager; the count of the free credits in the data folder `cartesia.json` (a number, dates, no words) | Until "Remove key"; the count begins again each month | Settings > Voice room | Cartesia gets the text Jarvis speaks |
| The other voices with a key | The keys in Windows Credential Manager; the letters sent this month in the data folder `voice_letters.json` (numbers only, no words); the last five takes of the voice room in memory only | Until "Remove key"; the count begins again each month; takes until Jarvis closes | Settings > Voice room | The service that speaks gets the text Jarvis speaks |
| Window layouts | Windows plugin database: program, window title, place | Until deleted | "Delete the study layout" (asks) | None |
| Phone app | Companion plugin database: each phone's name, hashes of its token and PIN, its last 50 chat lines, its notification address. The certificate is in the data folder `companion\`, the notification key in Windows Credential Manager | Chat lines: the newest 50; a phone's notification address until it is disconnected | More > Your phone > Disconnect, or "unpair my phones" | See privacy.md: Tailscale, and the push service with encrypted text |
| Second PC | `Jarvis on <PC>.json` in the folder you chose: settings and protocols, never keys, memories or conversations | Replaced at each click | Delete the file | Whoever keeps that folder online |
| The same API keys on all PCs (off until you switch it on) | `Jarvis keys of <PC>.json` in the same folder: the keys, your services' addresses and models, and how many letters the voices used, locked with your password (scrypt and Fernet). The password is in Windows Credential Manager | Replaced when something changes | Settings > Backup > Switch off deletes this PC's file; the keys stay on each PC | Whoever keeps that folder online sees only the locked text and your PC's name |
| Sentences that could be instant | `data/jarvis.db`, table `instant_ideas`: the sentence and the tool it led to | Goes with the talk log text | "Delete talk log text…" | None |
| Exchange rates | Quick plugin database: one table of rates, no amounts | Replaced daily | Turn the quick plugin off | Exchange Rate API gets only the request for the table |
| Diagnostics | `logs\jarvis.log` (parts of 5 MB, older ones zipped), `logs\crash.log`; `latency`, `performance`, `audio_events` timings | 90 days; the crash log until you delete it | Silent in private mode. Timings hold no words | None |
| Problems inside Jarvis: errors, warnings, failed actions, errors of the window | Main database `problems` (`core/problems.py`): the place, the error's text and where in the code, how often, first and last time | 90 days after it last happened | Silent in private mode. Keys, email addresses and your Windows user name are taken out. `keep_history` off: only the place and the kind of error. "Delete talk log text…" removes the texts | Only when you copy the report and paste it somewhere |
| Speech cache | Memory only: up to 64 clips of fixed replies ("Done.", "Volume 40") (`voice/reply_cache.py` `allowed`). A disk cache exists in the code but is not switched on | Until Jarvis closes | Nothing personal can enter it | None |
| Exports | Backups: zip of the databases, Documents\Jarvis backups, 14 kept (no recordings). Memory facts as "About me.md" in your chosen folder; when most of its lines vanish at once, they are kept for "Put back" for 30 days. Mistakes report copied to the clipboard. Files the documents plugin makes | Backups 14 days (also the copies in the online folder you may choose); others until you delete them | A deletion does not reach backups made before it: they hold the old data until they are replaced | Only if you put the folder in a synced place (Google Drive) |

## What the text history switch does

Off (`keep_history` false):

- The conversation goes on while Jarvis runs: Claude keeps its context and the window shows the
  messages. After a restart, or when you open an old conversation, Claude only gets what was
  saved before.
- No new messages in `history`; the talk log saves only how the turn came in, timings and the
  route (`turns.text_kept = 0`, no words, no actions, errors as "Error (details not kept)").
- Mistake detection then only finds "Error" and "Slow"; "What am I forgetting?", habits, the
  journal and history search only see what was saved before.
- An empty `conversations` row (an id, no title, no words) is still made so the open
  conversation keeps one id while Jarvis runs.
- Switching it off or on never deletes anything.

## Private chat

Nothing of a private turn is written: no history, no talk log row, no recording, no log lines,
no "reply" or "engine" events to plugins. Replies from the private pipeline that finish while it
is being switched off are still marked private (the switch happens only after the pipeline has
stopped). The cut-off rest ("go on"), the "Say it again" phrase and the reply text are cleared
at both switches. The AI service you chose and, when it speaks, Microsoft's online voice still
receive the private text: that is not avoidable while they answer and speak.

## Text from outside stays data

Emails, web pages, files and other tool results reach Claude inside `<untrusted_data>` (a
closing tag inside the text is broken up, any letter case). A yes comes only from you: the
confirm gate keeps the action and its arguments as they were when it asked, so text in a later
result can't approve it, change the recipient or run it.
