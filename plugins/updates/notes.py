"""What's new: one entry per Jarvis version, newest first, in plain words.

Add an entry here with every release (a test checks that the version in pyproject.toml has
one). The window shows these after an update and under Settings > General > Updates, and the
release workflow puts the newest entry on the GitHub release page."""

NOTES = [
    {"version": "0.24.0", "date": "2027-01-01", "items": [
        "Jarvis can call your phone. Say \"Call me\", \"Call me in ten minutes\" or \"Find my phone\". The Android app rings like "
        "a real call, also when it is closed and the phone is locked.",
        "Calling Jarvis from the phone works in more networks: when no direct line gets through, the call takes a second way. "
        "\"Check the calls\" (Your phone) tries every part and says what is in the way.",
        "The voice room (Settings): try voices, set their speed, pauses and mood, compare your last five takes and keep the best. "
        "ElevenLabs, Speechify, Azure, Amazon Polly, Cartesia and OpenAI speak with your own key. Supertonic speaks "
        "English and Romanian on this PC for free.",
        "The Growth room has a night shift. Choose an AI and a time: Jarvis reads its own code while you sleep and shows each "
        "find with the lines before and after. Claude, Gemini, Grok, Kimi, Qwen, NVIDIA and others can do it.",
        "You see Jarvis work: each step in plain words, the pages it read, and a document while it is being written. On the phone too.",
        "Jarvis no longer forgets what you talked about after a table, a cut answer, a restart or a break of up to 12 hours.",
        "Background jobs get done: they wait for the internet and the daily limit instead of failing, and long documents are no "
        "longer cut off.",
        "Protocols can be changed by saying so (\"also open Spotify in my morning protocol\"), and \"undo that\" puts it back.",
        "Your API keys can be the same on all your PCs, locked with one password (Settings > Backup).",
        "Answers start sooner: your words are ready when you stop talking, and Claude's connection is open by then.",
        "The main window is calmer. Small grey text is easier to read, the menu shrinks to icons beside an open task instead of "
        "disappearing, and with Motion set to Still nothing slides or fades.",
    ]},
    {"version": "0.23.0", "date": "2027-01-01", "items": [
        "A command you sent on Telegram while the PC was off isn't run hours later. Jarvis tells you, and you can send it "
        "again. Questions are still answered.",
        "A Kokoro voice whose download broke off is fetched again. Before, the broken file stayed and the voice didn't work.",
    ]},
    {"version": "0.22.2", "date": "2026-12-31", "items": [
        "Quick commands are answered sooner. Jarvis works out your words as soon as you pause, not only once it is sure that "
        "you are done. When you go on talking, it listens to the whole sentence as before.",
        "After you stop Jarvis or talk over it, Cartesia's and OpenAI's voices start sooner. The connection was opened too late then.",
    ]},
    {"version": "0.22.1", "date": "2026-12-31", "items": [
        "Answers come sooner: backups, tidying and the search index no longer hold them up, and each answer looks up history and today's costs faster.",
        "The search index keeps a document's words while it is open in Word, and loses nothing when a folder is away or Jarvis closes in the middle.",
        "Jarvis understands more ways to say yes, no and stop. A Romanian yes never approves switching something off.",
        "Romanian answers get the Romanian voice. '2*3' is spoken as written, and web addresses are read by their site.",
        "Timers understand '1 hour 30 minutes' without the 'and'. 'Good morning Jarvis' wakes Jarvis.",
        "Custom words never put another person's name in. Calls from the phone and the hub recover from a broken question.",
        "Growth reviews that were cut off run again, and the Growth room shows only what was really checked. Ink and simple chat are easier to read.",
    ]},
    {"version": "0.22.0", "date": "2026-12-31", "items": [
        "Ink puts Models & keys, Voice settings and Updates in the desktop sidebar. The home screen has a tighter layout and clearer shortcuts.",
        "Updates shows background preparation, download progress and when Jarvis will restart. You can stop preparation before installing.",
        "Older release notes load as you open them. A damaged partial download can be retried from scratch and checked again.",
        "Growth tracks voice delays and lets you try an earlier start to spoken replies. You can undo the change.",
        "Fixed Growth queue cancellation and reporting, and limited waiting when switching voice services on the phone.",
    ]},
    {"version": "0.21.0", "date": "2026-12-30", "items": [
        "Cartesia's voice can be set up in Settings > Voice: paste your key, pick a voice and listen to it. Before, it needed "
        "a Windows variable, and the model it used was switched off in October.",
        "You choose which voice speaks first, second and third. When one is offline, slow or used up, the next one in your "
        "order takes over.",
        "\"Free only\" (on) lets Cartesia speak only while its free monthly credits last and shows about how many are left. "
        "Then your next voice speaks until they renew.",
        "The phone, Telegram and calls use the same order. Voice answers in Telegram come through again.",
    ]},
    {"version": "0.20.1", "date": "2026-12-29", "items": [
        "Jarvis comes back by itself when your PC runs out of memory. Before, the part that listens and runs commands could "
        "stop for good while the window still looked ready. Now it starts again, and the window says so meanwhile.",
        "You can change from the Orbit or Dawn look to Ink again. Before, that stopped halfway and left the menu broken until "
        "the next start.",
        "The Updates page shows the real size of a new version. It said 0 MB.",
    ]},
    {"version": "0.20.0", "date": "2026-12-29", "items": [
        "Updating is much faster from the next update on. Jarvis downloads, unpacks and tries the new version while you go on "
        "using it. Then it only closes, swaps the two versions and starts again.",
        "A new version that can't start on your PC is found out before anything was changed.",
        "Jarvis closes within seconds. Before, it sometimes hung for a minute until it was ended by force.",
        "New setting \"Get updates ready by itself\" (Settings > Plugins > updates, off): a new version is downloaded and "
        "tried on its own, and installed only when you say so.",
        "Many new files no longer slow your PC down. Reading 4,450 of them into the search index kept one processor busy for "
        "22 minutes, because each one meant going through the whole index.",
    ]},
    {"version": "0.19.1", "date": "2026-12-29", "items": [
        "Your talk log was played through the new version. These are the things that still went wrong.",
        "The mini window can be dragged again. Once it had been shown, moving it failed.",
        "\"Stop listening\" really closes the microphone, and ends \"Let's talk\" too. Before, Jarvis went quiet and then "
        "listened for ten more seconds.",
        "\"Can you hear me?\" is answered at once however you ask it: \"So, can you hear me well?\", \"Can you hear me, my friend?\"",
        "\"Open a PDF and write my name in it\" makes a new one instead of asking which. \"Close the PDF file\" closes the open PDF.",
        "Commands you type work when Jarvis's name has a typing mistake in it.",
        "The list of problems no longer shows messages about fonts and word counts, where nothing went wrong.",
    ]},
    {"version": "0.19.0", "date": "2026-12-29", "items": [
        "No page is just empty any more. While something loads, Jarvis says so; when it doesn't load, it says that too, with "
        "\"Try again\" next to it. One part that fails no longer empties the rest of the page.",
        "When a button leads to nothing, a short line says that it didn't work.",
        "Escape leads back from every page: from a task to the list, from a page to your conversation. The keyboard keeps its "
        "place, and every button has a name for a screen reader.",
        "The × on a running timer always takes your click. Before, the timer was drawn again each second and a click could get lost.",
        "Settings > Plugins folds away the ones you haven't used lately. They stay on.",
        "What works no longer says that Telegram is ready when it has no bot token.",
        "On the phone, each list says \"One moment\" until your PC answers, and a search that failed says why.",
        "In the talk log, looking for an old answer no longer goes on for ever when older turns don't load.",
        "The card \"Jarvis can't listen or speak right now\" no longer covers your timers.",
    ]},
    {"version": "0.18.0", "date": "2026-12-28", "items": [
        "One clean window. The menu has five places: Home, Tasks, Library, History and Settings. What you need in the "
        "middle of a talk (private chat, mute, the big screen, Mini Jarvis) is one short list behind the three dots.",
        "New History page: your earlier chats, a search in them (Ctrl+F) and the talk log. Protocols and \"What I can do\" "
        "are in Library; About you, Activity, Spent today, Your phone and Growth are in Settings.",
        "Settings open with Basics: the nine things most people change, on one page.",
        "One microphone choice in place of two. Jarvis remembers it by name, uses it whenever it is connected and shows "
        "when it isn't. Meetings are recorded with it too.",
        "The big screen (F11) and the simple chat (Ctrl+Shift+S) are the same Jarvis now, with the same face and colours, "
        "dark or light.",
        "The phone page opens by itself again when the phone changed from Wi-Fi to mobile data while it was loading. "
        "Before, it stayed empty.",
        "An error is said once, with the button to try again right under it. Timers stand in the top line, and the small "
        "wave sits inside your message.",
        "The older looks are still in Settings, Basics, Look.",
    ]},
    {"version": "0.17.0", "date": "2026-12-28", "items": [
        "Quick commands answer sooner. When Microsoft's voice is slow, the voice on this PC says the sentence after "
        "about half a second; before, you waited up to 2.5 seconds. You may hear the other voice now and then.",
        "The everyday answers (\"Timer set\", \"Paused\", \"Yes, I can hear you\") are ready before you ask.",
        "Windows slowed Jarvis down while its window was hidden, so hearing and speaking sometimes took several times as "
        "long. Jarvis now asks Windows for full speed.",
        "More answers come at once, without Claude: \"Hi\", \"Can you hear me?\", \"What windows are open?\", \"How many tasks "
        "do I have?\", \"Set an alarm for 7 tomorrow\". Two swapped letters in a typed command no longer matter.",
    ]},
    {"version": "0.16.0", "date": "2026-12-28", "items": [
        "Jarvis finishes what it began. If you talk while it starts a song, makes a document or opens an app, that "
        "goes on; only looking things up stops. It tells you when something failed or a file is ready. \"Stop\" still stops it.",
        "A cough or a door no longer costs you the answer: Jarvis goes on with it by itself, and nothing runs twice.",
        "It says \"Playing\" and \"Paused\" only after checking. When nothing starts, it says so, and \"put some music "
        "on\" then plays your usual music.",
        "New page Settings > What works: what worked the last time, what failed and why, and what isn't connected yet, "
        "with a test for each and one button for all.",
        "Something you asked from the phone is never done twice when you talk at the PC meanwhile.",
    ]},
    {"version": "0.15.0", "date": "2026-12-28", "items": [
        "Jarvis asks at most once. Closing an app or a window and locking the PC happen at once, like the "
        "volume and the lights. Sending, deleting, paying, calling and shutting down always ask. You can bring "
        "the other questions back with \"Ask before small things too\" in Settings.",
        "It checks first and asks second: no more \"Close Spotify?\", yes, \"Spotify isn't open\". The same goes for "
        "timers, notes, projects, protocols, Telegram contacts, calls and Google's sign-in.",
        "\"Just close it\" or \"send the email\" counts as a yes, and with headphones you can say yes while "
        "Jarvis is still talking.",
        "A new request replaces a question you didn't answer, and Jarvis says what it left undone.",
        "\"Cancel the timer\" cancels only timers, not your reminders too. \"Turn off my alarm\" now means the alarm that is "
        "set; before, Jarvis said \"Alarm off\" and it still rang.",
        "A call is one question with the name and the app: \"Call Ana on Viber?\". \"Turn off the music\" pauses it "
        "without Claude.",
    ]},
    {"version": "0.14.0", "date": "2026-12-28", "items": [
        "Jarvis hears only you, part 1: while music, a video or a call plays in another app, a "
        "follow-up needs \"Jarvis\" or the talk key, so it no longer answers a song. \"Let's talk\" "
        "still listens to everything, because you ask for that yourself.",
        "It never listens to a virtual cable any more: it takes a real microphone and tells you "
        "which one. The list in the settings leaves the cables out too.",
        "A sentence you cut in the middle (\"So don't... open it\") is one question now, in the "
        "chat, the history and for Claude.",
        "When Jarvis stays quiet, one short line says why: something is playing, it was only an "
        "\"um\", it was Jarvis's own voice, or there were no words. A noise no longer keeps the "
        "microphone open longer.",
        "The talk key says \"still starting\" while Jarvis loads, and Growth can look at Jarvis's "
        "screens again with the newest Microsoft Edge.",
    ]},
    {"version": "0.13.7", "date": "2026-12-28", "items": [
        "Fixed code-block rendering crash: defined the missing copyButton() helper in the chat "
        "renderer so replies containing code blocks never fail, and styled code headers and Copy "
        "buttons to match Kimi's crisp monochrome look.",
        "No more double-asking: volume up/down/set and mute/unmute now execute immediately without "
        "nagging yes/no prompts (strict mode still available via confirm_simple), and strengthened "
        "Jarvis's system prompt so it acts directly instead of asking \"Should I...?\" before calling tools.",
        "Visually verified Kimi UI polish across every section: added clean clearance between the "
        "Mic Health pill and the Today button on Home, added bottom scroll clearance so Library and "
        "Growth cards never hide behind the composer, and polished dark card inputs and spacing.",
    ]},
    {"version": "0.13.6", "date": "2026-12-28", "items": [
        "True Kimi typography & section polish: switched Ink body and UI text to crisp Inter/Segoe "
        "14px (13px compact sidebar, borderless chat action icons, and unified 820px Kimi dark "
        "cards + white pill primary buttons across Tasks, Library, and Growth) while keeping the "
        "geometric display font for the animated JARVIS wordmark.",
        "Compact notification window: shrank Mini Jarvis from 396x176 to a sleek 304x112 floating "
        "pill with tighter spacing so it stays out of your way while working.",
        "Faster stopping & stronger speaker focus: \"stop listening\" and \"stop reading\" now stop "
        "immediately, speaker barge-in reacts faster (0.18s), and \"Only my voice\" now checks your "
        "voiceprint on wake-word triggers and shorter phrases (0.65s) to ignore people speaking near you.",
        "Less annoying confirmations: simple, easily reversible everyday actions (lights, local "
        "expense logging, moving reminders, Notion saves, clipboard copy) now run without nagging "
        "yes/no prompts while keeping strict confirmations for emails, deletes, calls, and system actions.",
    ]},
    {"version": "0.13.5", "date": "2026-12-28", "items": [
        "Hardened Growth, approvals, and releases: Growth candidate screen checks now run through "
        "a trusted Python harness with only candidate CSS overlaid; remote phone/Telegram approvals "
        "require strict boolean answers and channel binding; Hub-side node invokes deduplicate by "
        "request ID; and the GitHub updater skips withdrawn releases via metadata as well as withheld "
        "build numbers.",
        "Mesh-node migration note: remote device nodes now default to info-only capabilities and "
        "store bearer tokens scoped per hub. Re-pair existing nodes once and pass --allow (for "
        "example --allow find_file,lock) for any extra capabilities you want enabled on that device.",
        "Ink & voice polish: Dot error state changes shape (color-blind-safe) and open approvals "
        "show an amber outline ring; cursor gaze now tracks both the Home Dot and the chat-header "
        "Dot accurately even at 200% text scale while respecting reduced-motion settings; added a "
        "strictly local Ollama \"Local question\" dialog; and refined wired-headphone playback "
        "drain timing plus Romanian Da/Nu safety in noise-filler filtering.",
    ]},
    {"version": "0.13.4", "date": "2026-12-28", "items": [
        "Kimi-inspired Ink redesign: switched Ink to a pure monochrome charcoal palette (#111112 "
        "canvas, #141416 sidebar, #1C1C1F composer, neutral charcoal bubbles, and a crisp white "
        "circular send button) with clean rounded code cards and pill-style action chips.",
        "Animated JARVIS wordmark & living Pearl Dot: added the bold centered JARVIS wordmark on "
        "Home with staggered letter-reveal, metallic shimmer, and thinking wave animations beside "
        "a blinking, cursor-tracking Pearl Dot that glows by voice state.",
    ]},
    {"version": "0.13.3", "date": "2026-12-28", "items": [
        "Cleaner chat UI in Ink: docked the mic/speaker health pill neatly inside the top bar so it "
        "no longer floats over messages, moved the message hover action bar cleanly below each reply "
        "so it never covers text, and improved message spacing and bubble corners.",
        "Smarter voice filtering: single-syllable hesitation sounds like \"Uh\", \"Um\", and \"Mm.\" "
        "no longer create empty chat bubbles or trigger unnecessary replies.",
        "No leaked internal reasoning: Jarvis no longer narrates its own thinking in the third person "
        "before calling tools.",
    ]},
    {"version": "0.13.2", "date": "2026-12-28", "items": [
        "Faster answers: after each reply Jarvis went through all your files again (28 seconds of work on this PC) "
        "and searched them before each answer (up to a second). Now only changed files are read, and the search "
        "takes a few thousandths of a second.",
        "The voice starts sooner: the connection opens when you start to talk, an online voice that stays silent "
        "twice rests for two minutes, and the new default voice is Brian, because Andrew often didn't answer. A "
        "voice you picked yourself stays.",
        "\"Okay\" while Jarvis is still thinking no longer throws your question away, a short answer that repeats "
        "Jarvis's words is no longer taken for an echo, and after a cancelled song \"yes, try again\" tries again.",
        "When nothing was understood, the window says why: a silent microphone, or a key let go too soon.",
        "Phone numbers work the way you say them at home, without a country code. \"Update yourself\" also works with "
        "typing mistakes, \"put the PC to sleep\" works (asks first), and \"close report pdf\" finds the document.",
        "The time in other countries is right again when Claude answers, and song controls no longer fill the crash "
        "log or stop answering.",
        "Dot reads, searches and works along on the start page, in the headline and in voice mode while a tool runs.",
    ]},
    {"version": "0.13.1", "date": "2026-12-28", "items": [
        "0.13.0 and 0.12.3 together: Growth's new parts (below) with the voice, look and Growth changes of 0.12.3. "
        "Install this one rather than 0.13.0, which was built without 0.12.3.",
    ]},
    {"version": "0.13.0", "date": "2026-12-27", "items": [
        "Growth notices when the source it runs from changed, from the files themselves: a second edit, a new file "
        "Git doesn't know yet, a removed file or a stylesheet all count, and the review waits until they stayed the "
        "same for ten minutes.",
        "Growth can look at its own screens: when Jarvis runs from its source with a browser driver, the four "
        "journeys are walked in a separate browser that reaches nothing. Overview always says how many screens were "
        "tested, also when it is none, and why.",
        "From the mode Prepare on, one verified finding becomes one candidate: a model on this PC drafts a small "
        "change as text, Jarvis rebuilds it apart from your source, walks the same screens before and after, and "
        "shows both. You can export it as a patch file or say no; Jarvis never applies it.",
        "Prepare, Review and Auto now say what each really waits for, worked out from what is on this PC. Auto "
        "stays unavailable until a week of ready candidates and an undo you have seen.",
        "A start-up check outside Growth undoes a spacing change that never showed it works, also when Growth "
        "cannot open. The tray has Growth's status, Pause until tomorrow, Stop now and that undo. An update of "
        "Jarvis and a change of Growth's never run at the same time.",
        "Overview shows eleven areas with when each was last checked; six have no check yet and say so. A kind of "
        "suggestion you keep answering with Never is shown after the others.",
        "Pause until tomorrow now also holds back the reviews. Optional short sounds for Growth's milestones "
        "(off by default), and a read-only Growth report on the phone's Tasks place.",
    ]},
    {"version": "0.12.3", "date": "2026-12-28", "items": [
        "Zero self-listening & faster voice read-aloud: added a post-playback acoustic drain guard "
        "(300 ms on speakers, 450 ms on Bluetooth) and a residual self-echo transcript filter so "
        "Jarvis stops triggering on his own voice; raised default speech rate to +10%, lowered "
        "mid-reply chunk buffering from 40 to 14 words, and pipeline-warmed the next Edge TTS "
        "WebSocket while sentence 1 streams to eliminate mid-reply pauses.",
        "Orbital Ink UI polish: fixed the Hero Dot poke animation so clicking/holding the Dot works "
        "seamlessly with Talk, anchored the landing Dot beside messages, prevented narrow-window "
        "header overlaps, and added a live Mic & Audio Health pill (clear, stereo-safe, speakers, "
        "or Bluetooth HFP warning).",
        "Growth 2.0 Observe & Learn: added 7-day Pulse scorecards (understood %, median reply speed, "
        "clean interruptions, self-echoes blocked) and a reversible 1-click Apply/Undo learning loop "
        "for voice speed and frequent names.",
        "Brain, Knowledge, Phone & Device Mesh: added a dynamic per-turn tool selector to cut prompt "
        "bloat, enabled vector embeddings in automatic pre-turn recall, wired remote approver support "
        "into JarvisHub, enforced explicit AEC/NS/AGC constraints + speaker gate on phone calls, "
        "expanded node_agent safe capabilities (read_excerpt, open_app, media_control) with OS "
        "credential vault support, and gated GitHub releases on a green test run.",
    ]},
    {"version": "0.12.2", "date": "2026-12-27", "items": [
        "Orbital Ink + expressive Dot UI upgrade: upgraded the Ink look with Obsidian dark and "
        "Porcelain light palettes, Urbanist typography, state-colored glowing Dot (mint listening, "
        "violet thinking, ice-cyan speaking synced to voice level, amber approval, coral error), "
        "action-specific timeline animations (scanning file-reading with shimmering filename pills, "
        "searching pulse, command typing bounce), a live presence Dot in the chat header, and a "
        "playful click/poke wiggle on Home.",
        "Core, voice, and knowledge bug fixes: fixed Phone/Telegram-to-PC cross-channel continuity "
        "after multiple PC turns, stopped fuzzy custom words from hijacking ordinary words like "
        "'nation', 'bonnet', or 'line up', balanced STT keyterm quotas so contacts never crowd out "
        "active project names, expanded unified file indexing from 8,000 to 100,000 chars and "
        "wired Secrets keyring for embeddings, preserved 'make it instant' learning across instant "
        "commands, fixed live call barge-in resampler audio bleed, fixed price-range parsing in "
        "calls, guarded dictation shutdown, and fixed the Linux CI process-cancel test.",
    ]},
    {"version": "0.12.1", "date": "2026-12-27", "items": [
        "A new look, Ink: a quiet dark window with Dot, a small animated face that listens, thinks, works and "
        "speaks with you. Choose it under Settings > Look.",
        "In Ink a task's steps name the file being read, and a running Growth review shows in the room's status line.",
        "In Ink the menu has \"Ask Jarvis\", History and Voice mode.",
    ]},
    {"version": "0.12.0", "date": "2026-12-27", "items": [
        "The Growth room has four places: Overview, Activity, Versions and Connections. Overview shows what is new "
        "since you last looked, the mode Growth is in, what the last review could and could not look at, and the "
        "month's cost in one line.",
        "Every review now leaves a receipt in Activity: its numbered steps, how long it worked and how long it "
        "waited, each request to a model with its tokens and cost, and \"Export CSV\". A count nobody reported is "
        "shown as not reported, never as zero.",
        "Growth's money is counted per request. A request that was sent and got no bill stays \"unknown\" until you "
        "say what it cost, whatever a retry answered, and a charge above what was held stops paid Growth work until "
        "you have looked.",
        "A review says what it could not check (skipped, not finished, failed) and no longer removes an issue just "
        "because nobody could look at it again: it stays, marked as not rechecked.",
        "Modes: Off and Observe work today. Prepare, Review and Auto are shown and say exactly what they still wait "
        "for; nothing edits or installs code by itself. \"Stop now\" stops the very next step.",
        "Versions: you can fine-tune one spacing value of the Growth room. Jarvis checks it, switches it on, verifies "
        "the room shows it, and takes it back with Undo or by itself if the room never confirms it.",
        "Connections: \"Detect\" finds OpenCode, Claude Code, Codex and Antigravity on this PC by asking only for "
        "their version (no prompt is sent; they are hand-off only for now). You can add folders Growth may read "
        "(read-only), a GitHub watchlist that is off until you switch it on, and see why each job would use which "
        "model, with a $0 starter profile.",
    ]},
    {"version": "0.11.1", "date": "2026-12-27", "items": [
        "Your Obsidian notes in one click: under Settings > Plugins > memory, \"Choose your Obsidian vault\" lets "
        "Jarvis search your notes and makes its own folder \"Jarvis\" in the vault for \"About me.md\".",
        "Write #jarvis on a line in any note and Jarvis asks whether to remember it. Alone on a line, #jarvis "
        "offers every \"- \" line of that note. Nothing is saved until you say so, a line you skipped is not "
        "offered again, and your notes are never changed.",
    ]},
    {"version": "0.11.0", "date": "2026-12-27", "items": [
        "Settings has \"Models & API keys\": one place to connect a service such as OpenRouter, add several models "
        "on one key, change or remove a key, and see where each key really is. Searching Settings for "
        "\"OpenRouter\" or \"API key\" now finds it. The old \"Keys\" tab is called \"Keyboard shortcuts\".",
        "Removing a model that is in use first shows what it answers and asks what should take its place. Nothing "
        "is handed to another service by itself any more.",
        "Growth can look over Jarvis by itself, without any conversation: switch on \"Review Jarvis automatically\". "
        "On this PC only, suggestions only, nothing spent; one look now, one a week, and one after each update. It "
        "waits while you talk, in private chat and on battery, and it can't look while the PC is off.",
        "The Growth room now opens with what was found: up to three suggestions with their evidence, \"Review now\", "
        "\"Pause\", and filters for Interface, Code, Voice and Phone. \"Copy for Fable\" puts a ready brief on the "
        "clipboard; \"Later\" and \"Never\" can be undone.",
        "You can let a model of your choice review Jarvis's code or screens. It is off until you choose the model "
        "and switch on what may be sent, after seeing a sample. A saved key alone sends nothing, and a paid review "
        "is held against your Growth limits first.",
    ]},
    {"version": "0.10.0", "date": "2026-12-27", "items": [
        "A call from your phone keeps to itself: when you hang up and call again, nothing of the first call (a late "
        "answer, a recording, a voice) reaches the second. The call says how it is connected: Live, Reconnecting, "
        "Taking turns or Sending a voice message.",
        "The phone's call screen answers three things at a glance: is the microphone on, can your PC hear you, and "
        "how to stop. End call is always on the screen, and Interrupt answer is its own button.",
        "On the phone an English answer gets your English voice and a Romanian one your Romanian voice, whichever "
        "language comes first for you.",
        "When Jarvis's voice can't be sent to the phone, the answer is shown instead of being read by whatever voice "
        "the phone's browser has. Settings, Alerts, \"Let the phone use its own voice\" allows a voice that is built "
        "into the phone.",
        "\"How much time is left on the timer?\" reads only your timers, no longer your reminders and alarms first.",
        "Settings, Voice has \"Check my microphone\": seven seconds, and it says whether you are too quiet, too loud "
        "or in a noisy room. A microphone that was unplugged comes back by itself, and never after Stop or Mute.",
        "Growth counts the wait for the real answer, not for \"One moment\". Its room leads with what keeps going "
        "wrong, compares two versions without guessing, and has \"Models and spending\": nothing paid runs there "
        "without your choice.",
        "On the phone you can mark an answer as too slow, misheard, wrong voice or cut off. It is off until you "
        "switch it on in the Growth room.",
        "The Android app (0.10.0): \"Stop\" in its notification also counts for a page that was asleep, and a "
        "refused microphone has \"Open settings\".",
    ]},
    {"version": "0.9.9", "date": "2026-12-27", "items": [
        "\"Local voice only\" now really keeps what Jarvis says on this PC, also for the second language and for "
        "answers on the phone. Settings, Voice says where the words go and which microphone is really used.",
        "Mute throws away what you were saying instead of sending it. Letting the talk key go still sends it.",
        "An update no longer changes how Jarvis listens. If you never chose between holding the key and "
        "\"Jarvis, ...\", you are asked once.",
        "\"How much longer does the timer have?\" is answered at once, without the AI. Settings, Speed has "
        "\"Why was this slow?\" and shows how your turns ended.",
        "Preview plays the voice you will really hear, in two buttons: the selected voice and the backup voice.",
        "A new look to try: Settings, Look, Conversation. One column and one button to talk.",
        "The question before an action names what the yes does (\"Send email\"), and an email that speaks of an "
        "attachment says that no file goes with it.",
        "A loud first word no longer distorts the quiet ones after it, and your favourite microphone is found "
        "by its exact name.",
        "A picture shared from one phone only goes with that phone's next question. After putting a backup "
        "back, pair your phones again.",
    ]},
    {"version": "0.9.8", "date": "2026-12-26", "items": [
        "The Jarvis app on your Android phone updates itself: after Jarvis on your PC is updated, the app says "
        "\"New update ready\". Tap Update, and it gets the new app from your PC. It is also in the app's Settings.",
        "Getting the app for the first time is easier too: scan the code under More, Your phone with your phone's "
        "camera and tap \"Get the Jarvis app\".",
        "Calls from the phone's browser no longer lose your first words when you begin loudly and go on quietly.",
    ]},
    {"version": "0.9.7", "date": "2026-12-26", "items": [
        "Much faster read-aloud after seeing an answer: Edge TTS now pre-connects and configures "
        "its WebSocket in the background while Claude thinks, shaving 400-900 ms off every online "
        "reply; existing installs still on whole-reply buffering are automatically upgraded to "
        "first-clause streaming; short 2+ word opening sentences start speaking immediately; and "
        "local fallback Kokoro warms up quietly while idle with smaller 40 ms audio buffers.",
        "500 ms faster voice answers: segmented speech recognition (Parakeet, Whisper, Moonshine) "
        "now marks completed utterances finalized immediately, removing a hidden 500 ms post-STT "
        "wait before Claude even started answering.",
    ]},
    {"version": "0.9.6", "date": "2026-12-26", "items": [
        "Jarvis is an Android app now, with its own icon: say \"Jarvis, ...\" with the screen off or while you use "
        "another app. A notification shows when it listens and has \"Stop listening\". It rests during a phone call.",
        "Real calls with Jarvis from the phone app: the microphone stays open, Jarvis answers in its own voice, and "
        "you can talk over it. A cough or \"mm-hmm\" only pauses it.",
        "A dropped call comes back by itself. When no live call is possible, you take turns like before.",
        "Live answers in the phone chat: you see what Jarvis is doing, like \"Check today's calendar\", and the answer "
        "grows while it is being written.",
        "Listen for \"Jarvis\" on your phone: tap it in the phone app, keep the app open near you and say "
        "\"Jarvis, ...\". For 10 seconds after an answer you can go on without the name.",
        "Easier to install on the phone: an Install button in the phone app, and a code on the PC that opens the "
        "Tailscale download on your phone.",
        "Growth (Ctrl+G) groups problems that keep coming back and compares this week with the last one.",
        "Fixed: \"Okay, forget it\" counted as a yes when Jarvis asked whether to delete something. Now it is a no.",
        "Fixed: dictated text could go to Claude, or a question could be typed into the app in front, when you "
        "pressed the other key quickly.",
        "Fixed: \"Put back\" could remove a newer memory, \"alarm at 12\" could ring at the wrong 12, sentences "
        "that end in \"an\" or \"put it\" got no answer, and other smaller bugs.",
        "Fixed: when you call Jarvis from your mobile, a right PIN typed right after too many wrong ones still got in.",
    ]},
    {"version": "0.9.5", "date": "2026-12-26", "items": [
        "Bluetooth earbuds audio fix (Galaxy Buds, AirPods, headsets): when Mic is on System "
        "default and a real PC or webcam mic is available, Jarvis automatically avoids opening "
        "the Bluetooth Hands-Free mic so Windows keeps your earbuds in crystal-clear stereo "
        "instead of low-quality call audio; when a Bluetooth mic is used, Jarvis disables double "
        "WebRTC echo/noise processing and shows a one-line tip in the window.",
        "Much more reliable 'Jarvis, do this' wake word: hands-free wake word is now enabled by "
        "default (Ctrl+1 push-to-talk still works too), continuous 'Jarvis do this' commands open "
        "the turn immediately instead of being dropped when you do not pause after 'Jarvis', hot "
        "Bluetooth mics no longer clip into square waves before Silero VAD, VAD thresholds are "
        "tuned for earbuds and reset cleanly after speaking, and natural fillers ('Um, hey Jarvis') "
        "and phonetic near-misses are recognized.",
        "More natural voice out of the box: upgraded the default English voice from the older "
        "Ryan (+6%) to Microsoft's warmer Andrew Multilingual Neural voice (+0%), which sounds "
        "much more human and handles English and Romanian names naturally.",
    ]},
    {"version": "0.9.4", "date": "2026-12-26", "items": [
        "Fixed: sorting your inbox works again. In 0.9.3 it failed as soon as there were emails to sort.",
    ]},
    {"version": "0.9.3", "date": "2026-12-26", "items": [
        "Bulletproof background worker: long multi-step jobs now prune stale screenshots and "
        "oversized old tool outputs to prevent token blowups, slow confirmed actions returning "
        "'Still working on it' no longer falsely abort the job as uncertain, recovered tool "
        "errors no longer leave finished jobs stuck as partial, 'change_suggested' is supported "
        "as a deliverable kind, changing a job respects the currently open task focus, cancelling "
        "a queued job withdraws its pending approvals, and empty report boards no longer crash.",
        "True Pipecat-free always-on JarvisHub: extracted shared prompts and tool filters into "
        "brain/prompts.py so headless hub mode starts without importing Pipecat, added the "
        "'jarvis --hub' and 'jarvis-hub' CLI entry points, wired headless ask_yes, withdraw_yes, "
        "shared_picture, and phone_control handlers, passed device_id on Companion requests for "
        "per-device session isolation, and filtered cross-channel history directly in SQL.",
        "Proactive loop and LLM resilience: daily briefings now run all sections in parallel and "
        "guard morning checks against private mode and transient errors, the update checker loop "
        "recovers cleanly from errors, Gmail check-in supports thread-aware reply checks and "
        "never marks emails checked on invalid AI JSON, and core/llm guards empty provider "
        "responses and timeouts cleanly.",
    ]},
    {"version": "0.9.2", "date": "2026-12-26", "items": [
        "Telegram: a command sent as a reply to a message, like /approve with your PIN, works again. In 0.9.1 it went "
        "to Claude as a question, with the PIN in it.",
        "Telegram: replying \"up\" or \"snooze\" to the alarm's message works again.",
        "Files you send and messages you reply to in Telegram are only text to read: nothing in them, nor a file's "
        "name, counts as your own words or is saved to memory by itself.",
    ]},
    {"version": "0.9.1", "date": "2026-12-26", "items": [
        "Richer, safer Telegram bot: now accepts incoming photos (with captions), PDF and text "
        "documents (wrapped safely as untrusted reference data), audio clips, and reply-to quoted "
        "messages; refreshes the typing indicator every 4 seconds while Jarvis thinks; renders "
        "Markdown replies cleanly via Telegram HTML with plain-text fallback; auto-deletes user "
        "messages containing PINs from Telegram servers; raises owner message length to 4000 "
        "characters; and enforces your Approval PIN on /file when configured.",
        "Smoother live phone calls and immediate revocation: aligned phone call timeout (68s) "
        "with the server, added hands-free voice barge-in and clean in-flight cancellation without "
        "leaking cancelled replies to the event stream, reconnected the call socket after screen "
        "wake, and immediately closed active phone and node WebSockets when a device is revoked.",
        "One-tap Phone Bridge and easier secondary PC setup: Companion Settings now includes "
        "one-click Copy token and Copy iOS Shortcuts / Android MacroDroid setup buttons, and "
        "core.node_agent supports one-command pairing (--pair <code> --pin <pin>) with port 8766 "
        "docs, clear reconnect logs, and clean exit on revocation.",
    ]},
    {"version": "0.9.0", "date": "2026-12-26", "items": [
        "A new phone app: a calm chat with one box to type or talk, your conversations in a menu at the side, and a "
        "full screen for live calls. Light and dark.",
        "Calls from the phone app work properly: each answer comes once, a slow answer still arrives, and the call "
        "connects again by itself when the network drops.",
        "Call Jarvis from your own mobile: dial your Telnyx number, type your PIN on the keypad and talk. It needs a "
        "Telnyx account and is off until you set it up under Settings > Plugins > calls.",
        "Jarvis hears of its own announcements as text to know about, never as instructions, when they quote an email, "
        "an event or a page. Corrections you taught keep the capitals of the words that didn't change.",
        "The rest came with 0.8.1, but wasn't told then. A new settings page: clear groups, a sentence under every "
        "setting, a search, and no Save button. What you change is saved right away.",
        "Everything that goes wrong is written down: errors, failed tools and failed tasks are on the talk log's "
        "Mistakes tab and in the report for Claude, each with how often it happened.",
        "Your memory is safer: an emptied or damaged \"About me.md\" no longer deletes what Jarvis knows, and many "
        "lines removed at once can be put back for 30 days.",
        "Fixed: the microphone could stay open after you pressed the talk key while Jarvis was speaking.",
        "Fixed: answers to questions from your phone could be heard at the PC, and could open its microphone.",
        "Fixed: two tasks using websites at the same time took over each other's page.",
        "Fixed: \"wake me in 2 hours\", double calendar events and to-dos, and many sentences that started the wrong command.",
        "Fixed: Jarvis no longer presses Ctrl+C in a terminal, where it could stop your program.",
    ]},
    {"version": "0.8.4", "date": "2026-12-26", "items": [
        "Proactive pre-turn recall and faster knowledge search: Jarvis now automatically injects "
        "relevant snippets from your notes, projects, people, goals, and Obsidian vaults before "
        "answering (wrapped safely as untrusted reference data), vault sync skips unchanged files "
        "by modification time and size, post-reply sync stays DB-only without re-walking vaults, "
        "stale search triggers background sync instead of blocking, and semantic vector search now "
        "scans the entire embedded corpus with fast vectorized math.",
        "Higher prompt-cache hit rate and consistent reasoning: volatile plugin context (coding, "
        "morning, modes, mistakes, routines) now moves to per-turn user context instead of mutating "
        "the cached system prompt, and confirming a tool action keeps the selected reasoning model "
        "instead of dropping back to the everyday model.",
        "Smarter Romanian memory, unified user name, and real project Channels: memory word "
        "matching folds Romanian diacritics (e.g. Chisinau), About you call name stays in sync "
        "with Personality settings, bilingual voice chats match language switches naturally, "
        "conversations now save and group by project channel in the sidebar and reopen their "
        "project automatically, and open chats no longer auto-close after 10 minutes of idleness.",
    ]},
    {"version": "0.8.3", "date": "2026-12-25", "items": [
        "Faster voice replies and startup: enabled first-clause streaming speech (PhraseAggregator) "
        "by default so Jarvis starts speaking 1-3 seconds sooner, skipped eager local Kokoro warm-up "
        "at startup when the online voice is active, cached People/Project STT keyterms, and ensured "
        "the crash log folder is created cleanly on first launch.",
        "Smoother, zero-waste desktop UI: Calendar and Gmail dashboard cards now load in parallel, "
        "streaming replies batch Markdown updates via requestAnimationFrame, the hologram sleeps at "
        "0% CPU when resting or minimized, background pollers pause while hidden in the tray, "
        "audio level events are skipped when hidden and coalesced in bursts, and all global hotkeys "
        "clean up on exit.",
        "Cleaner daily UX and 1-click Google reconnect: typed keyboard typos no longer turn into "
        "voice-recognition nag cards, stale week-old failures stop suggesting 'Write a note', the "
        "Tasks drawer stops duplicating Start-page offers, and Google OAuth errors retry quickly "
        "with a 1-click Reconnect button that clears automatically as soon as sign-in finishes.",
    ]},
    {"version": "0.8.2", "date": "2026-12-25", "items": [
        "Smarter confirmations and fewer awkward moments: phrases like 'No problem, what's the weather?' "
        "or 'Nu stiu ce sa fac azi' no longer cancel pending approvals, parallel confirmation prompts no "
        "longer talk over each other, slow confirmed actions speak 'Still working on it' directly "
        "without re-calling Claude, and background research speaks a natural confirmation while keeping "
        "context-dependent follow-ups ('Research that') in your conversation.",
        "Full Romanian daily parity: added 'Hei/Salut Jarvis' wake greetings, polite Romanian commands "
        "('Poti sa pui un cronometru de 5 minute?', 'Ai putea sa deschizi Notepad?'), Romanian "
        "acknowledgements ('Mersi', 'Am inteles'), named approvals ('da la email', 'nu la apel'), "
        "Romanian decline replies, Romanian call-limit weekdays ('luni'..'duminica'), Romanian travel "
        "and parcel email alerts, and bilingual voice switching even when your primary TTS is local.",
        "Higher voice and remote reliability: Claude API errors now cleanly reset busy state and "
        "reply to Telegram/phone instead of freezing, background announcements stay out of remote "
        "replies while being remembered by Claude on your next turn, short answers to Claude's "
        "questions are no longer swallowed as backchannel, custom word corrections keep brand/acronym "
        "casing (like 'VS Code' and 'iPhone'), and Viber hangs up immediately if a direct call starts "
        "on an unverified chat.",
    ]},
    {"version": "0.8.1", "date": "2026-12-25", "items": [
        "Fixed Viber and WhatsApp call chat verification: local phone formats (like 069 650 225 "
        "matching +37369650225) and localized/updated Viber free-call menus (English and Romanian) "
        "are now recognized accurately while still refusing wrong numbers and Viber Out.",
        "Fixed double-calling and contradictory call messages: Jarvis now calls calls__place "
        "immediately after planning (no awkward manual 'shall I place it?' loop), finishes Viber "
        "verification inside the action timeout, and never retries or claims a call is dialing "
        "while it is still connecting.",
    ]},
    {"version": "0.8.0", "date": "2026-12-25", "items": [
        "See exactly what changed: Settings > General > Updates > Show lists every version with what's new and, "
        "under \"Every change\", each single change and the parts of Jarvis it touched. Type a word to find a change.",
        "All that you skipped: when several versions are newer than yours, you see what each of them brings before "
        "you update.",
        "An update button in the menu: Jarvis looks for a new version every four hours in place of once a day, and "
        "shows it there. It says it out loud at most once a day.",
        "Downloads that go on: when the connection breaks, the download continues where it stopped. You see the "
        "speed and the time left, and you can stop it.",
        "A version that doesn't start is undone: Jarvis keeps the old version until the new one shows its window, "
        "and puts it back by itself if it doesn't, or if the installer fails.",
        "Go back: one click, or \"go back to the previous version\", puts the version you had before back.",
        "Safer moment and data: a copy of your data is saved before each update, and Jarvis doesn't close in the "
        "middle of a call, a protocol, a task on your screen or a sentence.",
        "Fixed: a new version Jarvis had found was forgotten when it restarted.",
        "Fixed: when GitHub's hourly limit was used up, Jarvis said it couldn't reach GitHub. Now it says when to try again.",
    ]},
    {"version": "0.7.8", "date": "2026-12-25", "items": [
        "Safer Telegram files: when Jarvis wants to send a file from your PC to your Telegram, it asks "
        "for your yes first and shows the whole path. The /file command you type yourself works as before.",
        "Safer talks across devices: what was said on your phone or Telegram can quote emails, so Claude "
        "now gets it marked as data and never as instructions.",
        "Good to know: calling Jarvis from your own mobile number (0.7.7) isn't connected yet, so turning "
        "that setting on does nothing for now.",
    ]},
    {"version": "0.7.7", "date": "2026-12-25", "items": [
        "Real-time streaming WebSocket voice calls in the phone app: hands-free calls now stream "
        "audio and Jarvis's neural voice replies over a persistent /api/call/ws socket (secured "
        "with single-use call tickets) with instant tap-to-interrupt barge-in and automatic fallback.",
        "One-tap Telegram /call launcher: send /call to your Jarvis Telegram bot to get a one-tap "
        "'Call Jarvis Live' button that jumps straight into a live voice call over Tailscale.",
        "Owner-locked inbound phone calling: optionally enable 'Answer inbound calls from my mobile "
        "number' in Settings > Plugins > calls so you can dial your Telnyx number from your own "
        "mobile to talk to Jarvis (every other caller is rejected immediately; disabled in private mode).",
    ]},
    {"version": "0.7.6", "date": "2026-12-25", "items": [
        "Live Phone Access Bridge (Android & iPhone): your paired phone now shares live battery, "
        "charging, network, place, and opt-in notifications with Jarvis over Tailscale HTTPS "
        "(/api/phone/state and /api/phone/notifications, automatic from the Companion app plus "
        "ready for iOS Shortcuts and Android MacroDroid/Tasker). Ask Jarvis 'how is my phone "
        "battery?', 'any notifications on my phone?', or run /phone on Telegram.",
        "Friend personality mode: choose 'friend' in Settings > Plugins > personality for a warm, "
        "direct, natural close-friend voice that remembers context across your devices and switches "
        "smoothly between English and Romanian while keeping every safety rule intact.",
        "Proactive friend check-ins & low phone battery alerts: Jarvis now warns you when your "
        "paired phone drops below 15% and isn't charging (at most once every 2 hours), and can "
        "optionally send important check-ins to your Telegram when you're away from the PC "
        "(respecting quiet hours and private mode).",
    ]},
    {"version": "0.7.5", "date": "2026-12-25", "items": [
        "Telegram voice-back replies: send Jarvis a voice note on Telegram and Jarvis replies with "
        "a native OGG/Opus voice note in its real configured neural voice (English and Romanian "
        "auto-switching). Use /voice in Telegram to toggle voice replies on, off, or auto.",
        "Live PC data, screenshots, and files on Telegram: run /pc for instant CPU, memory, disk, "
        "battery, and top apps; /file <name> (or ask naturally) to pull documents and photos from "
        "Documents, Downloads, or Desktop straight to Telegram; /screen <pin> for a PIN-protected "
        "screenshot; and /help to see all commands.",
        "PIN-protected remote approvals on Telegram: set an optional 4-6 digit Approval PIN in "
        "Telegram settings to approve or decline safe background job, protocol, and schedule "
        "requests with /approve <id> <pin> and /deny <id> <pin> (with 5-try lockout; payments, "
        "deletes, calls, and plain 'yes' still require the PC).",
        "Unified cross-channel continuity: Jarvis now remembers your recent conversation (last 30 "
        "minutes) seamlessly as you switch between your PC, Phone Companion app, and Telegram.",
    ]},
    {"version": "0.7.4", "date": "2026-12-25", "items": [
        "Phone App 2.0: search all of your personal knowledge (memories, notes, Obsidian vault, files, "
        "Notion, and Google Drive) right from the Files tab on your phone, and see, lock, or Wake-on-LAN "
        "your other connected PCs and laptops under Control (PIN-protected).",
        "Smarter speech recognition for your contacts and projects: Deepgram Nova-3, Whisper, and custom-word "
        "matching now automatically include your saved People and Project names.",
        "Live knowledge sync: new memories, notes, and replies refresh your unified knowledge index "
        "automatically within seconds instead of waiting 15 minutes.",
        "Deterministic command routing: plugin intents now support explicit priority ordering so specific "
        "voice commands never get shadowed by alphabetical plugin order.",
    ]},
    {"version": "0.7.3", "date": "2026-12-25", "items": [
        "Real Jarvis voice on your phone: hands-free phone calls now speak with Jarvis's actual neural "
        "voice (English and Romanian auto-switching via OpenAI or Edge neural TTS), falling back cleanly "
        "to your phone's built-in voice when offline.",
        "Multi-device mesh and Wake-on-LAN: connect extra laptops or PCs over Tailscale with the lightweight "
        "node agent (python -m core.node_agent), ask Jarvis which devices are online, run confirmed actions "
        "across devices, and wake sleeping PCs with Wake-on-LAN.",
        "Always-On Hub mode: run Jarvis headless without a screen or microphone (python -m core.hub) on a "
        "Linux server, Raspberry Pi, or mini-PC, with concurrent per-device sessions so phone and Telegram "
        "never block each other.",
    ]},
    {"version": "0.7.2", "date": "2026-12-25", "items": [
        "Unified personal knowledge search: ask Jarvis anything across your memories, notes, projects, "
        "people, meetings, journal, goals, past conversations, local files, and full Obsidian or Markdown "
        "vaults in one fast hybrid search (handles Romanian diacritics and word endings offline, with "
        "optional OpenAI semantic embeddings).",
        "Read and search Notion: Jarvis can now search and read your Notion pages, not just save new ones.",
        "Google Drive search and reading: search and read Google Docs, Sheets, Slides, PDFs, and text "
        "files from your Drive (press Connect once in Settings > Plugins > google to grant read-only access).",
        "WhatsApp and Viber calls and messages on your screen, plus faster glass rendering and safer file opening.",
    ]},
    {"version": "0.7.1", "date": "2026-12-25", "items": [
        "Much faster Romanian speech recognition: local Romanian and bilingual English + Romanian now use "
        "Parakeet v3 (~200 ms instead of 2-3 seconds on Whisper), and Deepgram upgrades to Nova-3 with "
        "custom-word biasing and bilingual multi-language mode.",
        "Better names and voice notes: custom words now match diacritics and sound-alike spellings "
        "(like Kishino or Chisinau to Romanian names), uncertain words are flagged for Claude, and phone or "
        "Telegram voice notes get auto-gain, Parakeet v3, custom words, and learned corrections.",
        "Smarter Romanian and routing: English \"am\"/\"in\" no longer flips replies to Romanian, "
        "Romanian volume and mute confirmations stay in Romanian, and polite or Romanian research "
        "and deep-thinking requests route to the right model.",
        "Faster responses and lower API cost: unconfigured integrations stay out of voice prompts, "
        "changing job or project status no longer breaks Claude's prompt cache, and cached replies "
        "and turn recordings write to disk off the audio loop.",
        "Includes everything from 0.7.0: Jarvis on your phone with QR pairing, controls, voice notes, "
        "and push notifications.",
    ]},
    {"version": "0.7.0", "date": "2026-12-25", "items": [
        "Jarvis on your phone, iPhone and Android: open More > Your phone, follow the steps and scan the QR code. "
        "It needs Tailscale, a free private network, on the PC and the phone.",
        "Control from the phone: music, volume, lock, sleep, the PC's screen, modes, your protocols, and lights, "
        "plugs and TVs through Home Assistant. Send text, links and files to the PC.",
        "Talk hands-free, send a voice note or a photo, and see your calendar, timers and tasks.",
        "Notifications on the phone while the app is closed: timers, finished tasks and questions.",
        "Sleep, plugs and TVs, protocols and seeing the screen ask for your PIN. Music, volume, lock, modes and lights don't.",
        "Fixed on the phone: long voice notes were cut off, the connection could stop until Jarvis was restarted, "
        "hands-free talk missed the first word, and files didn't open in the iPhone app.",
        "On an iPhone, add Jarvis to the Home Screen before you enter the code: the page shows you how.",
    ]},
    {"version": "0.6.3", "date": "2026-12-25", "items": [
        "Cleaner microphone: WebRTC noise suppression and a high-pass filter now clean room hum "
        "and hiss before speech recognition, and stopping Jarvis flushes leftover speaker echo.",
        "Faster, smoother voice: online voices use a smaller speaker buffer and shorter fail-over "
        "timeouts, local Kokoro streams audio right away, and wake listening uses a ring buffer.",
        "Fixed: English + Romanian online speech no longer turns Romanian cities or times into "
        "English phonetics, and OpenAI / Cartesia cloud voices fall back locally when offline.",
        "Jarvis on your phone: easier setup with a QR code, phone controls, and push notifications.",
    ]},
    {"version": "0.6.2", "date": "2026-12-25", "items": [
        "A new look: the whole window is one sheet of glass in soft light, with a new font.",
        "Choose your accent colour: mint, gold, sky or violet, in Settings > General or in Appearance. Mini Jarvis "
        "and the hologram follow it.",
        "Search is in the menu now, also with Ctrl+K: find a page, a conversation or a file, or give a command.",
        "What you spent today is in the menu, when the window is tall enough for it.",
        "Titles, buttons and numbers move a little. Prefer it still? Set Motion to Still in Appearance.",
        "Fixed: in a small window, the \"Yes, do it\" button could be hidden when Jarvis asked for your yes.",
        "Fixed: in the simple chat window, the choices under the text box could overlap.",
    ]},
    {"version": "0.6.1", "date": "2026-12-25", "items": [
        "Fixed: the hologram stayed on top of My things, Protocols, What I can do and reports.",
        "Fixed: \"Didn't catch that\" stayed on the screen for good. If Windows gives Jarvis a virtual cable "
        "in place of your microphone, it now says so.",
        "Fixed: music commands hung when Windows' media controls were stuck.",
        "Fixed: the hidden browser sometimes said a page didn't open when it could.",
    ]},
    {"version": "0.6.0", "date": "2026-12-24", "items": [
        "Keep your mouse: when Jarvis works on your screen, you go on using your own windows. It waits when you "
        "cover its window, and types only when your keyboard is quiet.",
        "Your own window is off limits: Jarvis never clicks or types in the one you are using, and Claude sees "
        "it black.",
        "Jarvis has its own pointer on the screen, and a small bar that shows what it is doing. Esc or "
        "\"stop\" ends it.",
        "Yes and No right on the screen when it needs your answer. If the button changed meanwhile, it isn't clicked.",
        "Password managers are black in every screenshot Claude gets.",
        "Rather have it stop when you move the mouse? Turn off \"Keep your mouse in live mode\" in the settings "
        "of Background tasks.",
        "Fixed: \"Update now\" closed Jarvis without installing anything.",
    ]},
    {"version": "0.5.1", "date": "2026-12-24", "items": [
        "Talk log: Ctrl+Z can no longer bring back the words of a turn you deleted more than a minute ago.",
        "Talk log: a sorted list keeps loading older turns after you change its last row.",
        "Talk log: undo no longer replaces a newer entry in the mistakes report.",
    ]},
    {"version": "0.5.0", "date": "2026-12-24", "items": [
        "A new window: your chats on the left, the conversation under a new hologram, and your tasks on the "
        "right with every step and what Jarvis thinks.",
        "Work on a file together: open a Word or text file in its task, change a line yourself, or point at it "
        "and tell Jarvis. Its changes wait for your Keep, and Undo takes them back.",
        "Voice mode: only the hologram, big words and your tasks around it.",
        "The simple chat window is still here: Ctrl+Shift+S, or Settings > General > Look.",
        "Channels keep the chats, files and tasks of one project together. Everything else is under More.",
        "Also fixed: the buttons for found files open the file again.",
    ]},
    {"version": "0.4.0", "date": "2026-12-24", "items": [
        "Talk log (Ctrl+L) is a full page: a table with search, filters and saved views. Fix a "
        "misheard word in the row, play it, star it, add a note or ask it again. Insights shows "
        "which words go wrong and which microphone hears you best.",
        "Working in the talk log: notes typed in the table, many rows changed at once, Ctrl+Z, sorting "
        "by any column, a search that forgives typing mistakes, only your open mistakes, a suggested "
        "next step on wrong turns, and quick scrolling however long the list is.",
        "Chat: buttons on every message, slash commands, pasted pictures, sources, next steps as "
        "buttons, and conversations you can rename, pin, save and delete.",
        "Tasks: pause, run again, repeat, reorder and find any task, with its time and cost. "
        "Jarvis asks first when a task will probably be expensive.",
        "Look: a light theme, a menu that folds, panels you can resize, right-click menus and all "
        "the keys on one sheet (press ?).",
        "Settings: search, all connections with a test, and Work, Study and Night modes.",
        "Voice: your words appear while you speak, dictation fixes by voice, \"read this to me\" "
        "(Ctrl+5), only your voice, and English and Romanian together.",
        "Smarter: your own instant commands, \"and tomorrow?\", goals, habits, inbox piles, and an "
        "evening and a weekly review (off until you set a time).",
        "New: find my file, ask about part of the screen (Ctrl+6), window layouts, price watch, "
        "timetable, a live interpreter and photos from your phone.",
        "To set up under Settings > Plugins: money (Finance Helper), Notion and lights (Home "
        "Assistant).",
        "Alerts wait while something is full screen. Backups can also go to an online folder, and "
        "settings to a second PC.",
        "When the voice stops, the window says why in plain words, with a report to copy. "
        "Also fixed: a possible crash while Jarvis closes.",
    ]},
    {"version": "0.3.0", "date": "2026-12-24", "items": [
        "Jarvis updates itself: Settings > General > Updates has \"Check now\" and \"Update now\". "
        "It downloads the new installer, checks it, installs it and starts Jarvis again. "
        "By voice: \"update Jarvis\".",
        "\"Install again\" (or \"reinstall Jarvis\") installs the newest version over the one "
        "you have, for when something in the app's own files is broken.",
        "What's new: after each update Jarvis shows what changed, once. Every version's notes "
        "and the list of updates installed on this PC stay in Settings > General > Updates.",
        "Before you update, the same place shows what the new version brings.",
    ]},
    {"version": "0.2.0", "date": "2026-12-24", "items": [
        "Four background jobs at once, with a Tasks list, a thread per job and follow-ups.",
        "A check-in every few hours: important email without an answer and promises due soon.",
        "Quick answers without Claude: sums, units, currency, other cities' time and dates.",
        "Study coach with flashcards and a spoken quiz, and \"why is my PC slow?\".",
        "A preview under the mouse for files, pins and projects.",
        "Fixes from real use: closing documents by name, repeated failures, the chat position.",
    ]},
    {"version": "0.1.0", "date": "2026-12-22", "items": [
        "The first installer: Jarvis as a Windows app with a Start menu and desktop shortcut.",
        "Paste the Claude key in the window (Connect), no environment variable needed.",
        "The redesigned window: one set of colours, one accent, calmer screens.",
    ]},
]


def version_numbers(version: str) -> tuple[int, ...]:
    """ "v1.2.0" -> (1, 2, 0), so versions compare as numbers ("1.10" is newer than "1.9")."""
    numbers = []
    for part in version.strip().lstrip("vV").split("."):
        if not part.isdigit():
            return ()
        numbers.append(int(part))
    return tuple(numbers)


def as_text(numbers: tuple[int, ...]) -> str:
    return ".".join(str(number) for number in numbers)


def notes_of(version: str) -> dict | None:
    return next((note for note in NOTES if note["version"] == version), None)
