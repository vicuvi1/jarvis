/* The chat besides talking: buttons on messages, old conversations, slash commands, pasted
   pictures, and small helps while you read. The Python side is ui/chat_tools.py. */

const chatTool = (action, ...args) => window.pywebview.api.chat(action, ...args);
const FOLD_ROWS = 14, FOLD_LINES = 22;

/* More, on an answer */

function askedBefore(message) {
  let asked = message.previousElementSibling;
  while (asked && !asked.matches(".message.user")) asked = asked.previousElementSibling;
  return asked;
}

function answerMenu(message) {
  const asked = askedBefore(message);
  const said = (kind, action, words) => async () => {
    await keepAnswer(message, kind, action);
    showBanner(words);
    setTimeout(hideBanner, 2500);
    refreshDashboard();
  };
  return [
    ["Copy", () => window.pywebview.api.copy_text(plainReply(message.raw))],
    ["Edit result", () => openResult(message, message.raw)],
    null,
    ["Pin to the start page", said("pin", "add", "Pinned to the start page.")],
    ...(document.body.classList.contains("in-project") ? [["Keep in this channel", said("project_item", "keep", "Kept in this channel.")]] : []),
    ["Save as a note", async () => {
      await window.pywebview.api.change_thing("note", "add", null, plainReply(message.raw));
      showBanner("Saved in your notes.");
      setTimeout(hideBanner, 2500);
    }],
    ...(asked ? [["Make a task of this", () => startTyping(`Do this in the background: ${asked.raw}`)]] : []),
    null,
    ...(asked ? [["See in talk log", () => openTalkLog({ text: asked.raw, ts: asked.date / 1000 })]] : []),
    ["That was wrong", () => startTyping("No, I meant ")],
  ];
}

/* The little bar on an answer, seen under the mouse: like, reply, say it again, and the rest */
const ANSWER_ICONS = {
  "Like this answer": "M10 16.5S3.5 12.6 3.5 8a3.4 3.4 0 0 1 6.5-1.4A3.4 3.4 0 0 1 16.5 8c0 4.6-6.5 8.5-6.5 8.5z",
  "Reply to this": "M8 5L3.5 9.5 8 14M4 9.5h7.5a5 5 0 0 1 5 5V16",
  "Say it again": "M4 8v4h2.5l4 3.5v-11L6.5 8zM13.5 7.5a3.5 3.5 0 0 1 0 5M15.5 5a7 7 0 0 1 0 10",
};

function answerBar(message) {
  const bar = make("div", "answer-bar");
  const button = (label, action) => {
    const one = make("button", "icon");
    one.type = "button";
    one.title = label;
    one.setAttribute("aria-label", label);
    if (ANSWER_ICONS[label]) one.innerHTML = `<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true"><path stroke-width="1.6" d="${ANSWER_ICONS[label]}"/></svg>`;
    else one.textContent = "⋯";
    one.addEventListener("click", () => action(one));
    return one;
  };
  const more = button("More", () => showMenu(more, answerMenu(message)));
  more.setAttribute("aria-haspopup", "menu");
  bar.append(...(state?.private ? [] : [button("Like this answer", (one) => likeAnswer(message, one))]),
    button("Reply to this", () => replyTo(plainReply(message.raw).split("\n---")[0])),
    button("Say it again", () => chatTool("speak", message.raw)), ...(state?.private ? [] : [more]));
  menuOn(message, () => (state?.private ? [] : answerMenu(message)));
  return bar;
}

/* A like is a 👍 on that turn in the talk log; a second click takes it back. */
async function likeAnswer(message, button) {
  const asked = askedBefore(message);
  const turn = asked && await talk("find", asked.raw, asked.date / 1000);
  if (!turn) {
    showBanner("I can't find that one in the talk log, so I can't keep the like.");
    return void setTimeout(hideBanner, 3500);
  }
  const liked = button.getAttribute("aria-pressed") !== "true";
  await talk("rate", [turn], liked ? 1 : null);
  button.setAttribute("aria-pressed", liked);
}

/* Older answers show what Jarvis said; the arrow opens the written part again. */
function foldOlderAnswers() {
  for (const message of $("chat").querySelectorAll(".message.jarvis:not([data-folds])")) {
    if (!message.querySelector(".has-written .spoken") || message === lastMessage("jarvis")) continue;
    message.dataset.folds = "yes";
    const flip = make("button", "icon flip");
    flip.type = "button";
    flip.innerHTML = '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path stroke-width="1.8" d="M3 5l4 4 4-4"/></svg>';
    const fold = (folded) => {
      message.classList.toggle("answer-folded", folded);
      flip.setAttribute("aria-expanded", !folded);
      flip.setAttribute("aria-label", folded ? "Show the whole answer" : "Show less");
    };
    flip.addEventListener("click", () => fold(!message.classList.contains("answer-folded")));
    message.append(flip);
    fold(true);
  }
}

/* Long tables and code fold; the sources of a web search stand under the answer. */

function finishAnswer(message) {
  if (!message) return;
  for (const box of message.querySelectorAll(".written .table, .written .code-block")) {
    const rows = box.matches(".table") ? box.querySelectorAll("tr").length : box.querySelector("pre").textContent.split("\n").length;
    if (box.classList.contains("folded") || rows <= (box.matches(".table") ? FOLD_ROWS : FOLD_LINES)) continue;
    box.classList.add("folded");
    const open = make("button", "fold-button", box.matches(".table") ? `Show all ${rows - 1} rows` : `Show all ${rows} lines`);
    open.type = "button";
    open.addEventListener("click", () => {
      box.classList.remove("folded");
      open.remove();
    });
    box.after(open);
  }
}

function showSources(sources) {
  const answer = lastMessage("jarvis");
  if (!answer || answer.querySelector(".sources")) return;
  const box = make("div", "sources");
  box.append(...sources.map(({ title, url }) => {
    const chip = link(new URL(url).hostname.replace(/^www\./, ""), url);
    chip.title = `${title}\n${url}`;
    return chip;
  }));
  answer.querySelector(".meta").before(box);
}

/* What an answer cost, and why that AI gave it */
function showCost(message, cost, why) {
  const time = message.querySelector(".meta > span");
  if (!why) return void (time.textContent += ` · ${cost}`);
  const button = metaButton(cost, () => showMenu(button, [
    [`${why.name}. ${why.reason}`, () => {}],
    null,
    ...(why.kind ? [["Never for questions like this", async () => {
      await prefs("keep_haiku", why.kind, true);
      showBanner("Haiku answers questions like this from now on. Change it in Settings, AI.");
      setTimeout(hideBanner, 4000);
    }]] : []),
    ...(why.name === "Opus" ? [] : [["Think harder about it", () => askNextStep("Think harder")]]),
  ]));
  button.classList.add("cost");
  button.setAttribute("aria-haspopup", "menu");
  time.after(button);
}

/* The memories an answer seems to rest on: a click corrects or forgets one */
function showMemoriesUsed(memories) {
  const answer = lastMessage("jarvis");
  if (!answer || answer.querySelector(".used")) return;
  const box = make("div", "sources used");
  box.append(make("span", "note", "From memory:"), ...memories.map((memory) => {
    const chip = make("button", "", memory.text.length > 48 ? `${memory.text.slice(0, 46)}…` : memory.text);
    chip.type = "button";
    chip.title = memory.text;
    chip.setAttribute("aria-haspopup", "menu");
    chip.addEventListener("click", () => showMenu(chip, [
      ["Correct it", () => startTyping(`Change what you remember: “${memory.text}” should be `)],
      ["Forget it", async () => {
        await window.pywebview.api.change_about_you("forget", memory.id);
        chip.remove();
        if (!box.querySelector("button")) box.remove();
      }, "Really forget it?"],
      null,
      ["Everything you remember", () => $("about-button").click()],
    ]));
    return chip;
  }));
  answer.querySelector(".meta").before(box);
}

/* The next steps Jarvis offers under an answer (answer.js draws them) */
function askNextStep(text) {
  if (!cannotAsk()) ask(text)();
}

/* Earlier conversations: a right click, or the dots on the row */

function conversationMenu(item) {
  const save = (kind) => async () => {
    const saved = await chatTool("export", item.id, kind);
    showBanner(saved.error || `Saved ${saved.name} in ${saved.folder}.`);
  };
  return [
    ["Open", () => openConversation(item.id)],
    ["Rename", () => renameConversation(item)],
    [item.pinned ? "Unpin" : "Pin to the top", async () => showConversations(await chatTool("pin", item.id, !item.pinned))],
    null,
    ["Save as PDF", save("pdf")],
    ["Save as text", save("txt")],
    null,
    ["Delete", async () => {
      showConversations(await chatTool("delete", item.id));
      if (item.id !== openId) return;
      clearChat(null);
      showHome(true);
    }, "Delete it and its words in the talk log?"],
  ];
}

function showConversations(list) {
  conversations = list || [];
  renderRuns();
}

function conversationRow(item, live) {
  const row = runRow(item.title, live ? works.now?.status || "" : "", "", () => openConversation(item.id));
  row.dataset.conversation = item.id;
  const dots = make("span", "run-dots", "⋯");
  dots.title = "Rename, pin, save or delete";
  dots.addEventListener("click", (event) => {
    event.stopPropagation();
    showMenu(dots, conversationMenu(item));
  });
  row.append(dots);
  menuOn(row, () => conversationMenu(item));
  row.addEventListener("keydown", (event) => { if (event.key === "F2") renameConversation(item); });
  return row;
}

function renameConversation(item) {
  const row = document.querySelector(`.run[data-conversation="${item.id}"]`);
  if (!row) return;
  const input = make("input", "run-rename");
  input.type = "text";
  input.maxLength = 80;
  input.value = item.title;
  input.setAttribute("aria-label", "New name");
  let over = false;
  const close = async (save) => {
    if (over) return;
    over = true;
    if (save && input.value.trim() && input.value.trim() !== item.title) showConversations(await chatTool("rename", item.id, input.value));
    else renderRuns();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") close(true);
    if (event.key === "Escape") { event.preventDefault(); close(false); }
  });
  input.addEventListener("blur", () => close(true));
  row.replaceWith(input);
  input.focus();
  input.select();
}

/* What the search on the left finds, with the words marked */
function foundRow(item, query) {
  const row = runRow("", "", shortTimeLabel(new Date(item.ts * 1000)), () => openConversation(item.conversation, item.text));
  row.classList.add("found-row");
  row.title = item.title;
  const text = row.querySelector("span");
  const words = query.split(/\s+/).filter(Boolean).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  item.snippet.split(new RegExp(`(${words.join("|")})`, "gi")).forEach((part, index) => text.append(index % 2 ? make("mark", "", part) : part));
  if (item.role === "assistant") text.prepend(make("b", "", "Jarvis: "));
  return row;
}

/* What you typed but didn't send stays with its conversation. */
const drafts = new Map();

function keepDraft(from, to) {
  const input = $("ask-input");
  if (input.value.trim()) drafts.set(from, input.value);
  else drafts.delete(from);
  input.value = drafts.get(to) || "";
  showAskBox();
}

/* ↑ in an empty box brings back what you asked, older with each press */
let recallPlace = -1;

function recallAsked(step) {
  const asked = [...$("chat").querySelectorAll(".message.user")].map((message) => message.raw).reverse();
  if (lastTyped && !asked.includes(lastTyped)) asked.unshift(lastTyped);
  const texts = [...new Set(asked)];
  const next = recallPlace + step;
  if (next >= texts.length) return;
  recallPlace = Math.max(-1, next);
  startTyping(recallPlace < 0 ? "" : texts[recallPlace]);
}

/* Slash commands: a short way to write what Jarvis understands anyway. Each one is
   [name, what to type after it, what it does, the sentence, or an action without text] */

const TIMER_WORDS = /^(\d+(?:[.,]\d+)?)\s*(s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)?\b\s*(.*)$/i;

function timerSentence(rest) {
  const found = rest.match(TIMER_WORDS);
  if (!found) return `Set a timer for ${rest}`;
  const unit = { s: "second", h: "hour" }[(found[2] || "m")[0].toLowerCase()] || "minute";
  return `Set a timer for ${found[1]} ${unit}${found[1] === "1" ? "" : "s"}${found[3] ? ` for ${found[3]}` : ""}`;
}

const SLASH = [
  ["timer", "10 min pasta", "Start a timer", timerSentence],
  ["remind", "call the dentist at 6 pm", "Set a reminder", (rest) => `Remind me to ${rest.replace(/^(me )?to /i, "")}`],
  ["note", "ask about the heating", "Write a note", (rest) => `Take a note: ${rest}`],
  ["todo", "call the bank tomorrow", "Add to your to-do list", (rest) => `Add ${rest} to my to-do list`],
  ["task", "compare the three apartments", "Work on it in the background", (rest) => `Do this in the background: ${rest}`],
  ["protocol", "study", "Start one of your protocols", (rest) => `Start the ${rest} protocol`],
  ["web", "train times to Brașov", "Search the web", (rest) => `Search the web for ${rest}`],
  ["picture", "a cat on the moon", "Make a picture", (rest) => `Make a picture of ${rest}`],
  ["log", null, "Open the talk log", () => openTalkLog()],
  ["tasks", null, "Open the task list", () => toggleDesk(true, true)],
  ["settings", null, "Open the settings", () => openSettings()],
];
let slashShown = [];
let slashPlace = 0;
let protocolNames = null;

/* "/timer 10 min" -> its sentence; null when the text isn't a finished command */
function slashSentence(text) {
  const found = text.match(/^\/(\w+)\s*([\s\S]*)$/);
  const command = found && SLASH.find(([name]) => name === found[1].toLowerCase());
  if (!command) return null;
  if (command[1] === null) return { action: command[3] };
  return found[2].trim() ? { text: command[3](found[2].trim()) } : { missing: true };
}

async function showSlash() {
  const text = $("ask-input").value;
  const list = $("slash");
  const name = text.match(/^\/(\w*)$/);
  const protocol = text.match(/^\/protocol\s+(.*)$/i);
  if (protocol) {
    protocolNames ??= await chatTool("protocols") || [];
    slashShown = protocolNames.filter((one) => one.toLowerCase().includes(protocol[1].toLowerCase()) && one !== protocol[1])
      .map((one) => ({ title: one, note: "", fill: `/protocol ${one}` }));
  } else {
    slashShown = name ? SLASH.filter(([one]) => one.startsWith(name[1].toLowerCase()))
      .map(([one, example, note]) => ({ title: `/${one}`, note, example, fill: example === null ? `/${one}` : `/${one} ` })) : [];
  }
  if (!text) protocolNames = null;
  slashPlace = Math.min(slashPlace, Math.max(0, slashShown.length - 1));
  list.hidden = !slashShown.length;
  $("ask-input").setAttribute("aria-expanded", Boolean(slashShown.length));
  list.replaceChildren(...slashShown.map((item, place) => {
    const row = make("button", "slash-row");
    row.type = "button";
    row.id = `slash-${place}`;
    row.setAttribute("role", "option");
    row.setAttribute("aria-selected", place === slashPlace);
    row.append(make("b", "", item.title), make("span", "", item.note), make("small", "", item.example || ""));
    row.addEventListener("mousedown", (event) => event.preventDefault());
    row.addEventListener("click", () => takeSlash(place));
    return row;
  }));
}

function takeSlash(place) {
  const item = slashShown[place];
  startTyping(item.fill);
  showSlash();
  if (item.example === null) sendTyped();
}

/* Keys in the box while the list is open. True: it was for the list. */
function slashKey(event) {
  if ($("slash").hidden) return false;
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (step) {
    slashPlace = (slashPlace + step + slashShown.length) % slashShown.length;
    showSlash();
  } else if (event.key === "Tab" || event.key === "Enter") takeSlash(slashPlace);
  else if (event.key === "Escape") $("slash").hidden = true;
  else return false;
  event.preventDefault();
  return true;
}

/* Instant or Claude: said while you type, before you send */
let routeTimer = 0;
const ROUTES = {
  instant: ["Instant · free", "Jarvis does this by itself, without AI"],
  asks: ["Instant · asks first", "Jarvis does this by itself after your yes"],
  ai: ["AI", "This goes to the AI that answers you"],
};

function showRoute() {
  clearTimeout(routeTimer);
  const typed = $("ask-input").value.trim();
  const command = slashSentence(typed);
  const text = command ? command.text || "" : typed;
  if (!text || state?.private || typed.startsWith("/") && !command) return void ($("ask-route").hidden = true);
  routeTimer = setTimeout(async () => {
    const route = ROUTES[await chatTool("route", text)];
    if ($("ask-input").value.trim() !== typed) return;
    $("ask-route").hidden = !route;
    if (route) [$("ask-route").textContent, $("ask-route").title] = route;
  }, 160);
}

/* Select words in an answer to ask about exactly them. */
function offerQuote() {
  const chosen = getSelection();
  const text = String(chosen).replace(/\s+/g, " ").trim();
  const inside = chosen.rangeCount && chosen.anchorNode?.parentElement?.closest("#chat .message.jarvis .bubble");
  const button = $("ask-about");
  button.hidden = !inside || text.length < 3 || cannotAsk();
  if (button.hidden) return;
  const box = chosen.getRangeAt(0).getBoundingClientRect();
  button.style.left = `${Math.max(8, Math.min(box.left + box.width / 2 - 60, innerWidth - 150))}px`;
  button.style.top = `${Math.max(8, box.top - 38)}px`;
  button.onclick = () => {
    button.hidden = true;
    chosen.removeAllRanges();
    startTyping(`About “${text.slice(0, 300)}”: `);
  };
}

/* A picture on the clipboard, pasted anywhere in the chat */
function pastePicture(event) {
  const picture = [...(event.clipboardData?.items || [])].find((item) => item.type.startsWith("image/"));
  if (!picture || !$("scrim").hidden) return;
  event.preventDefault();
  const reader = new FileReader();
  reader.addEventListener("load", async () => {
    const problem = await chatTool("picture", reader.result);
    if (problem) showBanner(problem);
    else $("ask-input").focus();
  });
  reader.readAsDataURL(picture.getAsFile());
}

$("ask-input").addEventListener("input", () => { recallPlace = -1; slashPlace = 0; showSlash(); showRoute(); });
$("ask-input").addEventListener("blur", () => setTimeout(() => ($("slash").hidden = true), 120));
document.addEventListener("paste", pastePicture);
document.addEventListener("selectionchange", () => { if (String(getSelection()).trim() === "") $("ask-about").hidden = true; });
$("chat").addEventListener("mouseup", () => setTimeout(offerQuote));
$("chat").addEventListener("scroll", () => {
  $("ask-about").hidden = true;
  $("to-newest").hidden = nearBottom() || atHome() || atThings();
}, { passive: true });
$("to-newest").addEventListener("click", scrollDown);

/* Files a search found: they open from under the answer */
let foundFiles = [];

function showFoundFiles() {
  const answer = lastMessage("jarvis");
  const files = foundFiles;
  foundFiles = [];
  if (!answer || !files.length) return;
  const list = make("div", "found-files");
  list.append(...files.map((file) => {
    const open = make("button", "found-file");
    open.type = "button";
    open.title = file.path;
    open.append(make("b", "", file.name), make("small", "", `${file.folder}, ${shortTimeLabel(new Date(file.changed * 1000))}`));
    open.addEventListener("click", async () => {
      const problem = await chatTool("open_found", file.path);
      if (problem) showBanner(problem);
    });
    return open;
  }));
  (answer.querySelector(".meta") || answer.lastElementChild).before(list);
  scrollDown();
}

function chipButton(text, label, act) {
  const button = make("button", "chip-action", text);
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.addEventListener("click", act);
  return button;
}

/* A box was drawn on the screen: its picture is in the conversation, now the question. */
function askAboutPicture() {
  showHome(false);
  startTyping("");
  const usual = $("ask-input").placeholder;
  $("ask-input").placeholder = "What would you like to know about it?";
  $("ask-input").addEventListener("input", () => { $("ask-input").placeholder = usual; }, { once: true });
}
