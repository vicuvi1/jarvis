const STATUS_TEXT = {
  loading: "Starting up…",
  idle: "Ready",
  listening: "I'm listening",
  thinking: "Thinking",
  speaking: "Speaking",
  error: "Needs attention",
  muted: "Microphone muted",
};
const PUSH_TO_TALK_HINT = "Hold <kbd>Ctrl</kbd> + <kbd>1</kbd> and talk, or type below";
const WAKE_WORD_HINT = "Say “Jarvis, …”, hold <kbd>Ctrl</kbd> + <kbd>1</kbd>, or type below";
const FREE_TALK_HINT = "The microphone is open. Say “that's all” when you're done";
const HINTS = {
  loading: "Loading voice models…",
  idle: PUSH_TO_TALK_HINT,
  listening: "Let go to send",
  thinking: "Say “stop” to stop me",
  speaking: "Just start talking to interrupt me",
  error: "Fix the problem above, then quit and start Jarvis again",
  muted: "Click Muted at the top to turn it back on",
};
const ICONS = {
  timer: '<svg viewBox="0 0 24 24"><path d="M9 1h6v2H9zm10 6.4 1.4-1.4L19 4.6l-1.4 1.4A8.5 8.5 0 1 0 19 7.4ZM12 20a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13Zm1-11h-2v5h2Z"/></svg>',
  reminder: '<svg viewBox="0 0 24 24"><path d="M12 22a2.5 2.5 0 0 0 2.5-2.5h-5A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.8V3a1.5 1.5 0 0 0-3 0v1.2A7 7 0 0 0 5 11v5l-2 2v1h18v-1Z"/></svg>',
  cloud: '<svg viewBox="0 0 24 24"><path d="M6.5 19a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.6 1.5A3.8 3.8 0 0 1 17 19Z"/></svg>',
  sun: '<svg viewBox="0 0 24 24"><path d="M12 7a5 5 0 1 1 0 10 5 5 0 0 1 0-10ZM11 1h2v4h-2zm0 18h2v4h-2zM1 11h4v2H1zm18 0h4v2h-4zM3.5 4.9 4.9 3.5l2.8 2.8-1.4 1.4zm12.8 12.8 1.4-1.4 2.8 2.8-1.4 1.4zM3.5 19.1l2.8-2.8 1.4 1.4-2.8 2.8zM16.3 6.3l2.8-2.8 1.4 1.4-2.8 2.8z"/></svg>',
  partly: '<svg viewBox="0 0 24 24"><path d="M16 2h2v3h-2zm5.2 2.4 1.4 1.4-2 2-1.4-1.4zM21 11h3v2h-3zM12 7.2a5 5 0 0 1 7.6 6.2A7.5 7.5 0 0 0 12 7.2ZM5.5 21a4 4 0 0 1-.5-8 5.4 5.4 0 0 1 10.4 1.4A3.4 3.4 0 0 1 15 21Z"/></svg>',
  rain: '<svg viewBox="0 0 24 24"><path d="M6.5 15a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.6 1.5A3.8 3.8 0 0 1 17 15ZM7 17h2l-1 5H6zm5 0h2l-1 5h-2zm5 0h2l-1 5h-2z"/></svg>',
  snow: '<svg viewBox="0 0 24 24"><path d="M6.5 15a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.6 1.5A3.8 3.8 0 0 1 17 15ZM7 17h2v2H7zm4 3h2v2h-2zm4-3h2v2h-2z"/></svg>',
  storm: '<svg viewBox="0 0 24 24"><path d="M6.5 15a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.6 1.5A3.8 3.8 0 0 1 17 15ZM12 16h4l-2 3h2l-5 5 1.5-4H10z"/></svg>',
  fog: '<svg viewBox="0 0 24 24"><path d="M6.5 14a4.5 4.5 0 0 1-.6-9 6 6 0 0 1 11.6 1.5A3.8 3.8 0 0 1 17 14ZM4 16h16v2H4zm3 4h10v2H7z"/></svg>',
};
const WEATHER_ICONS = [
  [/thunder/, "storm"], [/snow/, "snow"], [/rain|drizzle/, "rain"], [/fog/, "fog"],
  [/partly/, "partly"], [/cloud/, "cloud"], [/clear/, "sun"],
];
const CONFIRM_SHOWN_SECS = 60;
const FACES = {
  loading: "sleep", idle: "idle", listening: "listen", thinking: "think", speaking: "speak",
  error: "deaf", muted: "sleep",
};
const FACE_STAYS_SECS = 8;
const HAPPY_SECS = 2.5;
const HOME_AFTER_MINUTES = 10;
const REST_AFTER_SECS = 8;
const BLINK_EVERY_SECS = 9;
const PLAYER_EVERY_SECS = 3;
const OFFERS_SHOWN = 3;
const IDEAS_SHOWN = 5;
const GO_ON_DAYS = 2;
const SURE_SECS = 3;
const PINS_SHOWN = 3;
const TOO_SHORT_MS = 350;
const VOICE_BARS = 56;
const STATUS_NAMES = { loaded: "On", disabled: "Off", failed: "Failed", invalid: "Broken" };

const $ = (id) => document.getElementById(id);
let currentReply = null;
let talkingFreely = false;
let held = false;
let state = null;
let lastStatus = "loading";
let muted = false;
let happyUntil = 0;
let faceTimer = null;

const jarvis = {
  onEvent(event) {
    if (event.type === "status") {
      if (lastStatus === "loading" && event.value === "idle") refreshDashboard();
      setStatus(event.value);
    }
    else if (event.type === "user") {
      document.body.classList.remove("understanding");
      if ($("confirm").hidden) $("stage-state").textContent = STATUS_TEXT[lastStatus] || lastStatus;
      addUserMessage(event.text, event.spoken);
      stageSay("you", event.text);
    }
    else if (event.type === "assistant") {
      addReplyText(event.text);
      stageSay("jarvis", event.text);
    }
    else if (event.type === "assistant_end") {
      stageWho = "";
      $("announcer").textContent = lastMessage("jarvis")?.raw || "";
      currentReply = null;
      placeUndo();
      refreshDashboard();
      refreshConversations();
      refreshProtocols();
    }
    else if (event.type === "sound_check") $("sound-check").textContent = event.message;
    else if (event.type === "output_level" && lastStatus === "speaking" && stageOn) {
      const amplitude = Math.min(1, Math.max(0, (event.value + 52) / 40));
      $("holo").style.setProperty("--voice", amplitude.toFixed(2));
    }
    else if (event.type === "level") setLevel(event.value);
    else if (event.type === "error") showBanner(event.message);
    else if (event.type === "muted") setMuted(event.value);
    else if (event.type === "confirm") showConfirm(event.prompt, event.preview);
    else if (event.type === "undo") setUndo(event);
    else if (event.type === "work") showWork(event.work);
    else if (event.type === "board") showBoard(event.board);
    else if (event.type === "board_focus") focusCard(event.index);
    else if (event.type === "stage") setStage(event.on);
    else if (event.type === "conversation") setTalkingFreely(event.value);
    else if (event.type === "overheard") markOverheard();
    else if (event.type === "new_conversation") clearChat(event.id);
    else if (event.type === "files") carry({ files: event.files });
    else if (event.type === "project") carry({ project: event.name });
    else if (event.type === "conversations") refreshConversations();
  },
};

function setStatus(value) {
  if (lastStatus === "speaking" && value === "idle") {
    happyUntil = Date.now() + HAPPY_SECS * 1000;
    setTimeout(showFace, HAPPY_SECS * 1000 + 50);
  }
  if (value !== "speaking") $("holo").style.removeProperty("--voice");
  const understanding = lastStatus === "listening" && value === "thinking";
  document.body.classList.toggle("understanding", understanding);
  lastStatus = value;
  const shown = muted && value === "idle" ? "muted" : value;
  if (document.body.dataset.state !== shown && stageOn && document.body.dataset.graphics === "full") flicker();
  document.body.dataset.state = shown;
  $("stage-state").textContent = !$("confirm").hidden ? "Approval needed"
    : understanding ? "Understanding" : STATUS_TEXT[shown] || shown;
  stayAwake();
  const wakeWord = state?.settings.listen_mode === "wake_word";
  const hint = shown === "idle" && talkingFreely ? FREE_TALK_HINT
    : shown === "idle" && wakeWord ? WAKE_WORD_HINT
      : shown === "listening" && !held ? "" : HINTS[shown] || "";
  if ($("hint").dataset.shown !== hint) $("hint").innerHTML = $("hint").dataset.shown = hint;
  $("talk").disabled = $("talk-freely").disabled = muted || cannotAsk();
  showAskBox();
  document.querySelectorAll(".offer, .idea, .confirm-card button").forEach((button) => (button.disabled = cannotAsk()));
  showFace();
  showHeadline();
  if (value === "listening") hideBanner();
  else setLevel(null);
  const waiting = value === "thinking" && works.now?.status !== "running";
  if (waiting) addToChat($("thinking"), false);
  $("thinking").hidden = !waiting;
  if (value !== "idle") usedAt = Date.now();
}

const cannotAsk = () => lastStatus === "loading" || lastStatus === "error";

/* The big words next to the eclipse: what Jarvis is doing, or a greeting on the start page. */
function showHeadline() {
  const shown = document.body.dataset.state;
  const running = works.now?.status === "running" && shown !== "listening";
  $("headline").textContent = !$("confirm").hidden ? "I need your yes"
    : running ? "Working on it"
      : shown !== "idle" ? STATUS_TEXT[shown] || shown
        : talkingFreely ? "I'm here, just talk"
          : atHome() ? greeting() : "What's next?";
}

function setTalkingFreely(on) {
  talkingFreely = on;
  $("talk-freely").setAttribute("aria-pressed", on);
  $("talk-freely-title").textContent = on ? "We're talking" : "Let's talk";
  $("talk-freely-note").textContent = on ? "Click, or say “that's all”, to stop" : "No key, no “Jarvis”. Just speak";
  setStatus(lastStatus);
}

function showFace() {
  const shown = document.body.dataset.state;
  let face = FACES[shown];
  if (!$("confirm").hidden) face = "ask";
  else if (shown === "idle" && Date.now() < happyUntil) face = "happy";
  document.body.dataset.face = face;
  wakeFace();
}

function wakeFace() {
  document.body.classList.add("awake");
  clearTimeout(faceTimer);
  faceTimer = setTimeout(() => {
    if (document.body.dataset.face === "idle" && !atHome() && !$("talk").matches(":hover")) {
      document.body.classList.remove("awake");
    }
  }, FACE_STAYS_SECS * 1000);
}

/* The light moves while something happens. When nothing does, it stands still: an endless
   animation keeps the graphics chip and a part of the CPU busy. Only a blink is left. */
let restTimer = null;

function stayAwake() {
  document.body.classList.remove("resting");
  clearTimeout(restTimer);
  restTimer = setTimeout(() => {
    if (["idle", "muted"].includes(document.body.dataset.state)) document.body.classList.add("resting");
  }, REST_AFTER_SECS * 1000);
}

function blink() {
  if (document.hidden || !document.body.classList.contains("resting")) return;
  document.body.classList.add("blink");
  setTimeout(() => document.body.classList.remove("blink"), 160);
}

let confirmTimer = null;

/* A risky action waits for a yes: the card stands at the end of the conversation. */
function showConfirm(prompt, preview = "") {
  clearTimeout(confirmTimer);
  $("confirm").hidden = !prompt;
  $("stage-state").textContent = prompt ? "Approval needed" : STATUS_TEXT[document.body.dataset.state] || lastStatus;
  showFace();
  showHeadline();
  if (!prompt) return;
  $("confirm").dataset.prompt = prompt.trim();
  $("confirm-preview").textContent = preview;
  $("confirm-preview").hidden = !preview;
  $("confirm-text").textContent = prompt.replace(/ Say yes or no\.$/, "");
  const last = lastMessage("jarvis");
  if (last?.raw.trim() === prompt.trim()) last.remove();
  currentReply = null;
  closePanels();
  addToChat($("confirm"));
  if (stageOn) openDrawer("chat");
  confirmTimer = setTimeout(() => {
    showConfirm(null);
    if (works.now?.status === "asking") showWork({ ...works.now, status: "stopped", result: "You didn't answer, so I left it." });
  }, CONFIRM_SHOWN_SECS * 1000);
}

/* Work: the steps of what Jarvis does now stand under the request, a background job gets a
   card. works holds the newest snapshot of each kind, workCards the card of every work. */

const STEP_STATE = { asking: "Waiting for your yes", stopped: "Not done", error: "Failed" };
const works = {};
const workCards = {};

const isOpen = (work) => work?.status === "running" || work?.status === "asking";

function showWork(work) {
  works[work.kind] = work;
  const card = workCard(work);
  if (workCards[work.id]) {
    card.style.animation = "none";
    workCards[work.id].replaceWith(card);
    if (nearBottom()) scrollDown();
  } else if (work.kind === "now") {
    addToChat(card);
    currentReply = null;
  } else {
    addToChat(card, false);
  }
  workCards[work.id] = card;
  if (work.kind === "background") showStageJob(work);
  $("thinking").hidden = true;
  renderRuns();
  showHeadline();
}

function workCard(work) {
  const card = make("section", `work-card ${work.kind} ${work.status}`);
  if (work.kind === "background") {
    card.append(make("p", "work-kind", "In the background"), make("p", "work-goal", work.goal));
    if (work.counts?.steps) card.append(jobGauges(work));
  }
  const steps = make("ol", "steps");
  steps.append(...work.steps.map(stepRow));
  if (work.status === "running" && !work.steps.some((step) => step.status === "running")) {
    steps.append(stepRow({ title: work.steps.length ? "Working out what's next" : "Planning the job", detail: "", status: "running" }));
  }
  card.append(steps);
  if (work.result && work.status !== "running") {
    const result = make("div", "work-result bubble");
    renderReply(result, work.result);
    card.append(result);
  }
  if (work.status === "running" && (work.kind === "background" || work.steps.length > 1)) {
    const stop = make("button", "secondary small", "Stop");
    stop.type = "button";
    stop.addEventListener("click", () => stopWork(work));
    card.append(stop);
  } else if (!isOpen(work) && work.steps.length > 1) {
    card.append(make("p", "note", finishedNote(work)));
  }
  if (!isOpen(work) && work.counts?.cards) {
    card.append(smallButton("Show the report", () => window.pywebview.api.show_report()));
  }
  return card;
}

/* A background job's numbers: time so far, how far through its steps, cards and sources. */
function jobGauges(work) {
  const counts = work.counts;
  const gauges = make("div", "job-gauges");
  const head = make("div", "job-head");
  const label = { running: "Active", asking: "Waiting", done: "Done", failed: "Failed", stopped: "Stopped" };
  head.append(make("span", "job-state", `Research // ${label[work.status] || work.status}`));
  const clock = make("span", "job-clock", clockText(isOpen(work) ? Date.now() / 1000 - work.started : work.secs));
  if (isOpen(work)) clock.dataset.started = work.started;
  head.append(clock);
  const bar = make("div", "job-bar");
  const fill = make("span");
  fill.style.width = `${isOpen(work) ? Math.min(100, (100 * counts.step) / counts.steps) : 100}%`;
  bar.append(fill);
  const numbers = make("div", "job-numbers");
  numbers.append(make("span", "", some(counts.cards, "card", "cards")), make("span", "", some(counts.sources, "source", "sources")));
  gauges.append(head, bar, numbers);
  return gauges;
}

function clockText(secs) {
  const whole = Math.max(0, Math.floor(secs));
  return `${String(Math.floor(whole / 60)).padStart(2, "0")}:${String(whole % 60).padStart(2, "0")}`;
}

function tickJobClocks() {
  for (const clock of document.querySelectorAll(".job-clock[data-started]")) {
    clock.textContent = clockText(Date.now() / 1000 - Number(clock.dataset.started));
  }
}

/* The big screen: the window goes full screen, the eclipse moves into the middle of a
   hologram (rings of light that turn with what Jarvis does) and the chat makes way for one
   line of what was said. A report board puts the hologram in the corner. Esc, Exit, F11 or
   "back to normal" leave it. The rings stop turning when the page rests, like the eclipse. */
let stageOn = false;
let stageForBoard = false;
let stageWho = "";

function setStage(on, forBoard = false) {
  if (on === stageOn) return;
  stageOn = on;
  stageForBoard = on && forBoard;
  document.body.classList.toggle("stage-on", on);
  $("stage").hidden = !on;
  if (on) {
    $("holo-core").append($("talk"));
    if (!$("confirm").hidden) openDrawer("chat");
    unfold();
    tickStageClock();
  } else {
    document.querySelector(".hero").prepend($("talk"));
    if (!$("board").hidden) closeBoard();
    openDrawer(null);
  }
  stayAwake();
  window.pywebview?.api.set_big_screen(on);
}

/* Arriving: the hologram starts in pieces and folds into the badge. */
function unfold() {
  $("holo").classList.add("apart");
  setTimeout(() => $("holo").classList.remove("apart"), 1300);
}

function flicker() {
  const holo = $("holo");
  holo.classList.remove("flicker");
  void holo.offsetWidth;
  holo.classList.add("flicker");
}

/* One line under the hologram: what you said, then what Jarvis says (the spoken part only). */
function stageSay(who, text) {
  const line = $("stage-said");
  if (who !== stageWho || who === "you") {
    line.dataset.raw = "";
    line.dataset.opened = "";
  }
  stageWho = who;
  line.dataset.raw = (line.dataset.raw || "") + text;
  const [spoken, written] = line.dataset.raw.split("\n---");
  if (who === "jarvis" && written?.trim() && stageOn && !line.dataset.opened) {
    line.dataset.opened = "yes";
    if (!document.body.classList.contains("menu-open")) openDrawer("chat");
  }
  line.dataset.who = who === "you" ? "You" : "Jarvis";
  line.textContent = spoken.trim().length > 240 ? `…${spoken.trim().slice(-240)}` : spoken.trim();
}

/* On the big screen the chat and the menu are drawers: the chat slides in from the right
   (typing opens it, and so does an answer with a written part), the menu from the left. */
function openDrawer(which) {
  if (which !== "chat" && stageWho === "jarvis") $("stage-said").dataset.opened = "yes";
  document.body.classList.toggle("chat-open", which === "chat");
  document.body.classList.toggle("menu-open", which === "menu");
  $("stage-chat").setAttribute("aria-expanded", which === "chat");
  $("stage-menu").setAttribute("aria-expanded", which === "menu");
}

function toggleDrawer(which) {
  openDrawer(document.body.classList.contains(`${which}-open`) ? null : which);
}

function showStageJob(work) {
  const box = $("stage-job");
  box.hidden = false;
  document.body.classList.toggle("job-running", isOpen(work));
  const running = work.steps.find((step) => step.status === "running");
  box.replaceChildren(
    make("h3", "", work.goal),
    make("p", "stage-job-step", running ? running.title : isOpen(work) ? "Working out what's next" : "Done"),
  );
  if (work.counts?.steps) box.append(jobGauges(work));
}

function tickStageClock() {
  if (stageOn) $("stage-clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/* The report board: a background job's cards full screen. Esc, the cross or "close the
   report" takes it away. Its text comes from web pages: only ever set as textContent. */
function showBoard(board) {
  const shown = $("board");
  if (board && !stageOn) setStage(true, true);
  else if (!board && stageForBoard) setStage(false);
  shown.hidden = !board;
  document.body.classList.toggle("board-open", Boolean(board));
  focusCard(null);
  if (!board) return;
  $("board-title").textContent = board.title;
  $("board-count").textContent = `${some(board.cards.length, "card", "cards")} · ${some(board.sources.length, "source", "sources")}`;
  const grid = $("board-cards");
  grid.replaceChildren(...board.cards.map(boardCard));
  if (board.sources.length) grid.append(sourcesCard(board.sources));
  [...grid.children].forEach((card, index) => { card.style.animationDelay = `${index * 70}ms`; });
  shown.scrollTop = 0;
}

function closeBoard() {
  showBoard(null);
  window.pywebview.api.board_closed();
}

/* While Jarvis presents the board, the card he talks about lights up and the rest dim. */
function focusCard(index) {
  const cards = [...$("board-cards").children];
  $("board").classList.toggle("presenting", index != null);
  cards.forEach((card, at) => card.classList.toggle("focus", at === index));
  if (index != null) cards[index]?.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function boardCard(card) {
  const node = make("article", `board-card ${card.kind}`);
  if (card.kind === "picture" || card.kind === "video") return pictureCard(node, card);
  if (card.kind === "number") {
    node.append(make("p", "board-value", card.value), make("h3", "", card.title));
    if (card.text) node.append(make("p", "board-text", card.text));
    return node;
  }
  node.append(make("h3", "", card.title));
  if (card.kind === "bars") node.append(boardBars(card.bars));
  if (card.kind === "list") {
    const list = make("ul", "board-points");
    list.append(...card.points.map((point) => make("li", "", point)));
    node.append(list);
  }
  if (card.text) node.append(make("p", "board-text", card.text));
  return node;
}

/* A picture comes as a small data: URL the app fetched, never straight from the web. */
function pictureCard(node, card) {
  const frame = make(card.kind === "video" ? "button" : "div", "board-picture");
  if (card.picture?.startsWith("data:image/")) {
    const picture = make("img");
    picture.src = card.picture;
    picture.alt = card.title;
    frame.append(picture);
  }
  if (card.kind === "video") {
    frame.type = "button";
    frame.title = "Play on YouTube";
    frame.append(make("span", "board-play", "▶"));
    frame.addEventListener("click", () => window.pywebview.api.open_link(card.page));
  }
  node.append(frame, make("h3", "", card.title));
  if (card.text) node.append(make("p", "board-text", card.text));
  return node;
}

function boardBars(bars) {
  const top = Math.max(...bars.map((bar) => Math.abs(bar.value))) || 1;
  const chart = make("div", "board-bars");
  for (const bar of bars) {
    const column = make("div", "board-bar");
    const fill = make("span", "board-fill");
    fill.style.height = `${Math.max(3, (100 * Math.abs(bar.value)) / top)}%`;
    column.append(make("b", "", bar.value.toLocaleString()), fill, make("small", "", bar.label));
    chart.append(column);
  }
  return chart;
}

function sourcesCard(sources) {
  const node = make("article", "board-card sources");
  node.append(make("h3", "", "Sources"));
  const list = make("ol", "board-sources");
  for (const source of sources) {
    const item = make("li");
    const link = make("button", "link", source.title);
    link.type = "button";
    link.title = source.url;
    link.addEventListener("click", () => window.pywebview.api.open_link(source.url));
    item.append(link, make("span", "board-site", new URL(source.url).hostname.replace(/^www\./, "")));
    list.append(item);
  }
  node.append(list);
  return node;
}

function stepRow(step) {
  const row = make("li", `step ${step.status}`);
  const head = make("div", "step-head");
  head.append(make("b", "", step.title));
  if (step.secs != null) head.append(make("span", "step-time", `${step.secs.toFixed(1)} s`));
  row.append(head);
  const detail = [STEP_STATE[step.status], step.detail].filter(Boolean).join(" · ");
  if (detail) row.append(make("span", "step-detail", detail));
  return row;
}

function finishedNote(work) {
  const done = work.steps.filter((step) => step.status === "ok").length;
  const secs = Math.round(work.secs);
  const time = secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min ${secs % 60} s`;
  return `${done} of ${work.steps.length} steps done in ${time}`;
}

function stopWork(work) {
  if (work.kind === "background") window.pywebview.api.cancel_task();
  else window.pywebview.api.send_text("stop");
}

function answerConfirm(answer) {
  showConfirm(null);
  window.pywebview.api.answer_button(answer);
}

/* The list on the left: background work, then your conversations, newest first. The one on
   screen is the one you are in: opening an old one goes on with it. */

let conversations = [];
let openId = null;

async function refreshConversations() {
  if (!window.pywebview?.api) return;
  conversations = await window.pywebview.api.conversations();
  renderRuns();
}

function renderRuns() {
  if ($("find").value.trim()) return;
  const rows = [];
  if (works.background) {
    const { goal, status, id } = works.background;
    rows.push(make("p", "runs-label", "In the background"), runRow(goal, status, "", () => showBackgroundWork(id)));
  }
  let day = null;
  for (const item of conversations) {
    const date = new Date(item.ts * 1000);
    if (dayLabel(date) !== day) {
      day = dayLabel(date);
      rows.push(make("p", "runs-label", day));
    }
    const live = item.id === openId;
    const row = runRow(item.title, live ? works.now?.status || "" : "",
      "", () => openConversation(item.id));
    row.classList.toggle("live", live && !atHome());
    rows.push(row);
  }
  if (!rows.length) rows.push(make("p", "runs-label", "Your conversations show up here."));
  $("runs").replaceChildren(...rows);
}

/* The search box looks through everything you ever asked. */
async function findRequests() {
  const query = $("find").value.trim();
  if (!query) return renderRuns();
  const found = await window.pywebview.api.find_requests(query);
  if (query !== $("find").value.trim()) return;
  $("runs").replaceChildren(...found.map((item) => runRow(item.text, "",
    shortTimeLabel(new Date(item.ts * 1000)), () => openConversation(item.conversation, item.text))));
  if (!found.length) $("runs").append(make("p", "runs-label", "Nothing found."));
}

function runRow(text, status, note, open) {
  const row = make("button", `run ${status}`);
  row.type = "button";
  row.title = text;
  row.append(make("i"), make("span", "", text), make("small", "", note));
  row.addEventListener("click", open);
  return row;
}

async function openConversation(id, sentence) {
  if (isOpen(works.now) && id !== openId) return showBanner("Jarvis is still working. Say “stop”, or wait until it's done.");
  if (id !== openId) {
    const messages = await window.pywebview.api.open_conversation(id);
    if (!messages.length) return;
    clearChat(id);
    for (const item of messages) addHistoryMessage(item);
  } else {
    window.pywebview.api.open_conversation(id);
  }
  showHome(false);
  scrollDown();
  renderRuns();
  if (sentence) markFound([...$("chat").querySelectorAll(".message.user")].find((message) => message.raw === sentence));
}

function markFound(node) {
  if (!node) return;
  node.scrollIntoView({ block: "start" });
  node.classList.add("found");
}

function showBackgroundWork(id) {
  if (!workCards[id].isConnected) addToChat(workCards[id]);
  showHome(false);
  workCards[id].scrollIntoView({ block: "start" });
}

/* Empty the page for another conversation. The dots and the yes card live in the chat too. */
function clearChat(id) {
  openId = id;
  currentReply = null;
  delete works.now;
  for (const node of [...$("chat").children]) if (!node.id) node.remove();
}

/* Now playing: what Windows plays, with its buttons and the speaker volume */
let playing = null;

async function refreshPlayer() {
  if (document.hidden || cannotAsk() || !window.pywebview?.api) return;
  renderPlayer(await window.pywebview.api.player());
}

function renderPlayer(now) {
  playing = now;
  $("player").hidden = !now;
  if (!now) return;
  $("player-title").textContent = $("player-title").title = now.title;
  $("player-artist").textContent = now.artist;
  const action = now.paused ? "Play" : "Pause";
  $("player").classList.toggle("paused", now.paused);
  $("player-toggle").dataset.play = action.toLowerCase();
  $("player-toggle").title = action;
  $("player-toggle").setAttribute("aria-label", action);
  if (document.activeElement !== $("player-volume") && now.volume != null) {
    $("player-volume").value = now.volume;
  }
}

function dayLabel(date) {
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
}

/* Start page or conversation */

let usedAt = Date.now();

function showHome(on) {
  usedAt = Date.now();
  if (atHome() === on && !atThings()) return;
  document.body.classList.remove("at-things", "at-protocols");
  document.body.classList.toggle("at-home", on);
  showHeadline();
  showAskBox();
  renderRuns();
  if (on) refreshDashboard();
}

const atHome = () => document.body.classList.contains("at-home");
const atThings = () => document.body.classList.contains("at-things");

/* Nobody used the conversation for a while and nothing is going on: back to the start page. */
function leaveOldConversation() {
  const quiet = lastStatus === "idle" && !talkingFreely && !isOpen(works.now) && $("confirm").hidden;
  if (!atHome() && quiet && !document.hidden && Date.now() - usedAt > HOME_AFTER_MINUTES * 60000) goHome();
}

function setLevel(dbfs) {
  const level = dbfs === null ? 0 : Math.min(1, Math.max(0, (dbfs + 60) / 35));
  document.body.style.setProperty("--level", level.toFixed(2));
  if (stageOn) $("stage-db").textContent = dbfs === null ? "– dB" : `${dbfs.toFixed(1)} dB`;
}

function setMuted(value) {
  muted = value;
  $("mute-button").classList.toggle("muted", muted);
  $("mute-button").title = muted ? "Unmute microphone" : "Mute microphone";
  $("stage-mute").textContent = muted ? "Unmute" : "Mute";
  $("stage-mute").classList.toggle("on", muted);
  setStatus(lastStatus);
}

let userName = "";

function greeting() {
  const hour = new Date().getHours();
  const hello = hour < 5 ? "Up late" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return hello + (userName ? `, ${userName}` : "") + (hour < 5 ? "?" : "");
}

function showBanner(message) {
  $("banner").textContent = message;
  $("banner").hidden = false;
}

function hideBanner() {
  $("banner").hidden = true;
}

const nearBottom = () => $("chat").scrollHeight - $("chat").scrollTop - $("chat").clientHeight < 160;

/* Put something at the end of the conversation and show it. */
function addToChat(node, open = true) {
  if (open) showHome(false);
  $("chat").append(node);
  scrollDown();
}

function lastMessage(kind) {
  return [...$("chat").querySelectorAll(`.message.${kind}`)].pop();
}

function scrollDown() {
  $("chat").scrollTop = $("chat").scrollHeight;
}

/* Goes down with a growing answer until the question is at the top, so a long one can be read
   from its beginning. */
function followReply() {
  const chat = $("chat");
  const question = [...chat.querySelectorAll(".message.user")].at(-1);
  const above = question ? question.getBoundingClientRect().top - chat.getBoundingClientRect().top : Infinity;
  const down = Math.min(chat.scrollHeight - chat.clientHeight - chat.scrollTop, above - 10);
  if (down > 0) chat.scrollTop += down;
}

function timeLabel(date) {
  const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  return `${date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}, ${time}`;
}

function shortTimeLabel(date) {
  const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  if (Math.abs(date - new Date()) < 6 * 86400000) {
    return `${date.toLocaleDateString([], { weekday: "short" })} ${time}`;
  }
  return date.toLocaleDateString([], { day: "numeric", month: "short" });
}

function addMessage(kind, text, date = new Date(), open = true) {
  const message = make("div", `message ${kind}`);
  const bubble = make("div", "bubble");
  message.raw = text;
  message.date = date;
  if (kind === "jarvis") renderReply(bubble, text);
  else bubble.textContent = text;
  const meta = make("div", "meta");
  meta.append(make("span", "", timeLabel(date)));
  if (kind === "jarvis") {
    meta.append(copyButton(() => message.raw), keepButton(message, "Pin", "Pinned", "pin", "add"),
      keepButton(message, "Keep in the project", "Kept", "project_item", "keep"), metaButton("That was wrong", () => startTyping("No, I meant ")));
  } else {
    meta.append(metaButton("Not what I said? Fix it", () => fixMessage(message)));
  }
  message.append(bubble, meta);
  addToChat(message, open);
  return message;
}

function metaButton(text, action) {
  const button = make("button", "wrong", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function copyButton(text) {
  const button = metaButton("Copy", async () => {
    button.textContent = await window.pywebview.api.copy_text(text()) ? "Copied" : "Couldn't copy";
    setTimeout(() => (button.textContent = "Copy"), 1500);
  });
  return button;
}

/* Keeps an answer on the start page or in the open project, under what you asked */
function keepButton(message, text, done, kind, action) {
  const button = metaButton(text, async () => {
    let asked = message.previousElementSibling;
    while (asked && !asked.matches(".message.user")) asked = asked.previousElementSibling;
    button.disabled = true;
    await window.pywebview.api.change_thing(kind, action, asked?.raw || "", message.raw);
    button.textContent = done;
  });
  if (kind === "project_item") button.classList.add("keep");
  return button;
}

function openPin(pin) {
  openPanel("pin");
  $("pin-title").textContent = pin.title;
  renderReply($("pin-text"), pin.text);
  $("pin-buttons").replaceChildren(
    smallButton("Copy", () => window.pywebview.api.copy_text(pin.text)),
    smallButton("Unpin", () => {
      closePanels();
      changeThing("pin", "delete", pin.id);
    }));
}

function renderPins(pins) {
  $("pins").replaceChildren(...pins.slice(0, PINS_SHOWN).map((pin) => {
    const card = make("button", "pin-card");
    card.type = "button";
    const plain = pin.text.replace(/[*#`]+|^\s*- /gm, "").replace(/\s+/g, " ");
    card.append(make("b", "", pin.title), make("small", "", plain));
    card.addEventListener("click", () => openPin(pin));
    return card;
  }));
}

function addUserMessage(text, spoken) {
  if (!text) return;
  currentReply = null;
  delete works.now;
  lastMessage("user")?.classList.remove("newest");
  const message = addMessage("user", text);
  message.spoken = spoken;
  message.classList.toggle("newest", Boolean(spoken));
  refreshConversations();
}

/* Correct a sentence: Jarvis does it again with the right words, and if it had heard them
   wrong, it remembers them for next time. */
function fixMessage(message) {
  if (message.querySelector("form")) return;
  const bubble = message.querySelector(".bubble");
  const form = make("form", "fix");
  const input = make("input");
  input.type = "text";
  input.value = message.raw;
  input.setAttribute("aria-label", "What you really said");
  const again = make("button", "primary small", "Ask again");
  again.type = "submit";
  const close = () => {
    form.replaceWith(bubble);
    message.classList.remove("fixing");
  };
  form.append(input, again, smallButton("Cancel", close));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const meant = input.value.trim();
    if (!meant || cannotAsk()) return;
    close();
    askAgain(message, meant);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close();
  });
  message.classList.add("fixing");
  bubble.replaceWith(form);
  input.focus();
  input.select();
}

async function askAgain(message, meant) {
  hideBanner();
  if (!message.spoken || meant === message.raw) return window.pywebview.api.send_text(meant);
  message.classList.add("overheard");
  const { learned } = await window.pywebview.api.fix_heard(message.raw, meant);
  if (!learned) return;
  const note = make("span", "", `From now on “${learned.heard}” means “${learned.meant}”`);
  const forget = metaButton("Forget that", async () => {
    await window.pywebview.api.forget_correction(learned.heard);
    note.remove();
    forget.remove();
  });
  message.querySelector(".meta").append(note, forget);
}

/* Undo: a button under the answer of the action, for as long as it can be undone */
let undo = null;

function setUndo(event) {
  document.querySelector(".undo")?.remove();
  clearTimeout(undo?.timer);
  undo = event.what ? { what: event.what, timer: setTimeout(() => setUndo({}), event.secs * 1000) } : null;
}

function placeUndo() {
  const answer = lastMessage("jarvis");
  if (!undo || undo.placed || !answer) return;
  undo.placed = true;
  const button = metaButton("Undo", () => ask("Undo that")());
  button.classList.add("undo");
  button.title = `Then ${undo.what}`;
  answer.querySelector(".meta span").after(button);
}

/* In an open conversation: the last sentence was for somebody else. */
function markOverheard() {
  const message = lastMessage("user");
  if (!message) return;
  message.classList.add("overheard");
  message.querySelector(".meta").append(make("span", "", "Not for me, I think. I stayed quiet."));
  renderRuns();
}

function addReplyText(text) {
  if (!currentReply && !$("confirm").hidden && text.trim() === $("confirm").dataset.prompt) return;
  if (!currentReply) currentReply = addMessage("jarvis", "");
  currentReply.raw += text;
  renderReply(currentReply.querySelector(".bubble"), currentReply.raw);
  $("thinking").hidden = true;
  followReply();
}

function addHistoryMessage(item) {
  addMessage(item.role === "user" ? "user" : "jarvis", item.text, new Date(item.ts * 1000), false);
}

/* Above the typing box: the open project, and the files you dropped on the window or chose
   with +. The next questions are about them. */
const carried = { project: null, files: [] };

function carry(change) {
  const before = carried.files.length;
  Object.assign(carried, change);
  const { project, files } = carried;
  $("carried").hidden = !files.length && !project;
  showAskBox();
  document.body.classList.toggle("in-project", Boolean(project));
  const chips = files.map((file) => {
    const chip = make("span", "file", file.name);
    chip.title = file.path;
    chip.append(crossButton(`Take ${file.name} away`, () => window.pywebview.api.take_back_file(file.path)));
    return chip;
  });
  if (project) {
    const chip = make("span", "file open-project");
    const name = make("button", "", project);
    name.type = "button";
    name.title = "See what is in this project";
    name.addEventListener("click", () => openProject(project));
    chip.append(name, crossButton(`Close ${project}`, () => changeThing("project", "close")));
    chips.unshift(chip);
  }
  const newest = files[files.length - 1];
  const questions = !newest ? [] : newest.picture ? ["What is on this picture?", "Read the text on it"]
    : ["Summarize this file", "What do I have to do here?"];
  if (files.filter((file) => !file.picture).length > 1) questions.push("Compare these files");
  $("carried").replaceChildren(...chips, ...questions.map((question) => {
    const button = make("button", "idea", question);
    button.type = "button";
    button.addEventListener("click", ask(question));
    return button;
  }));
  if (files.length > before) $("ask-input").focus();
}

/* Python gets the drop itself (ui/app.py): only there the full path of the file is known. */
let dropTimer = null;
document.addEventListener("dragover", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  $("drop-here").hidden = false;
  clearTimeout(dropTimer);
  dropTimer = setTimeout(() => ($("drop-here").hidden = true), 250);
});

/* The start page. What you ask from there is a new conversation, unless something still runs. */
function goHome() {
  showHome(true);
  if (lastStatus !== "idle" || isOpen(works.now) || !$("confirm").hidden) return;
  window.pywebview.api.leave_conversation();
}

/* The typing box. Its big button talks while the box is empty, sends what you typed, and
   stops Jarvis while it is busy. */

let lastTyped = "";
let holdTipUntil = 0;

const BUTTON_LABELS = { talk: "Hold to talk", send: "Send", stop: "Stop" };

function showAskBox() {
  const input = $("ask-input");
  const shown = document.body.dataset.state;
  const empty = !input.value.trim();
  const job = !empty ? "send" : ["thinking", "speaking"].includes(shown) ? "stop" : "talk";
  const button = $("ask-main");
  $("ask").classList.toggle("empty", empty);
  input.disabled = cannotAsk();
  input.placeholder = askPlaceholder(shown);
  button.dataset.job = job;
  button.title = BUTTON_LABELS[job];
  button.setAttribute("aria-label", BUTTON_LABELS[job]);
  button.disabled = cannotAsk() || (job === "talk" && muted);
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
}

function askPlaceholder(shown) {
  if (shown === "listening") return "";
  if (shown === "loading") return "Starting up…";
  if (Date.now() < holdTipUntil) return "Keep the button down while you talk";
  const file = carried.files[carried.files.length - 1];
  if (file) return `Ask about ${file.name}`;
  if (carried.project) return `Ask about ${carried.project}, or add something to it`;
  return atHome() ? "Ask me anything, or drop a file here" : "Ask more, or something new";
}

function sendTyped() {
  const input = $("ask-input");
  const text = input.value.trim();
  if (!text || input.disabled) return;
  lastTyped = text;
  input.value = "";
  showAskBox();
  hideBanner();
  window.pywebview.api.send_text(text);
}

function askKey(event) {
  const input = $("ask-input");
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    sendTyped();
  } else if (event.key === "ArrowUp" && !input.value && lastTyped) {
    event.preventDefault();
    startTyping(lastTyped);
  }
}

/* A letter typed anywhere on the page starts a request */
function typeAnywhere(event) {
  const busy = event.target.closest("input, textarea, select, button") || !$("scrim").hidden;
  const letter = event.key.length === 1 && event.key !== " " && !event.ctrlKey && !event.altKey && !event.metaKey;
  if (!letter || busy || $("ask-input").disabled) return;
  if (stageOn) openDrawer("chat");
  $("ask-input").focus();
}

let mainPressedAt = 0;

function pressMain(event) {
  if ($("ask-main").dataset.job !== "talk" || event.button) return;
  $("ask-main").setPointerCapture(event.pointerId);
  mainPressedAt = Date.now();
  press();
}

function releaseMain() {
  if (!held) return;
  release();
  if (Date.now() - mainPressedAt > TOO_SHORT_MS) return;
  holdTipUntil = Date.now() + 2500;
  showAskBox();
  setTimeout(showAskBox, 2600);
}

/* Not for "talk": that one works while it is held down. detail is 0 when a key clicked it. */
function clickMain(event) {
  const job = $("ask-main").dataset.job;
  if (job === "send") sendTyped();
  else if (job === "stop" && Date.now() - mainPressedAt > TOO_SHORT_MS) window.pywebview.api.send_text("Stop");
  else if (job === "talk" && event.detail === 0) startTyping("");
}

let timers = [];
let timerLengths = {};

function formatLeft(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

function glanceChip(icon, text) {
  const chip = make("div", "glance-chip");
  const mark = make("span", "glance-icon");
  mark.innerHTML = ICONS[icon];
  chip.append(mark, make("span", "glance-text", text));
  chip.title = text;
  return chip;
}

function renderTimers() {
  const now = Date.now() / 1000;
  timers = timers.filter((timer) => timer.due > now - 2);
  $("timers").innerHTML = "";
  const lengths = {};
  for (const timer of timers) {
    const left = timer.due - now;
    const row = glanceChip(timer.kind === "timer" ? "timer" : "reminder", timer.label);
    row.classList.add(timer.kind);
    row.classList.toggle("soon", timer.kind === "timer" && left < 60);
    const key = `${timer.id}@${timer.due}`;
    if (key in timerLengths) row.style.animation = "none";
    lengths[key] = timerLengths[key] ?? Math.max(left, 1);
    row.style.setProperty("--left", Math.max(0, left / lengths[key]).toFixed(3));
    const when = timer.kind === "timer" || left < 3600
      ? formatLeft(left) : shortTimeLabel(new Date(timer.due * 1000));
    row.append(make("span", "glance-time", when));
    const cancel = make("button", "", "×");
    cancel.title = "Cancel";
    cancel.setAttribute("aria-label", `Cancel ${timer.label}`);
    cancel.addEventListener("click", async () => {
      timers = await window.pywebview.api.cancel_timer(timer.id);
      renderTimers();
    });
    row.append(cancel);
    $("timers").append(row);
  }
  timerLengths = lengths;
}

function renderWeather(weather) {
  const box = $("weather");
  box.innerHTML = "";
  if (!weather || weather.error) return;
  const rain = weather.rain == null ? "" : ` · ${weather.rain}% rain`;
  box.title = `${weather.city}\nToday ${weather.high}° / ${weather.low}°${rain}\nTomorrow: ${weather.tomorrow}`;
  const icon = WEATHER_ICONS.find(([words]) => words.test(weather.now || ""))?.[1] || "cloud";
  box.innerHTML = ICONS[icon];
  box.append(make("b", "", `${weather.temp}°`), make("span", "", weather.now));
}

function tickClock() {
  const now = new Date();
  $("clock").textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("today").textContent = now.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  renderTimers();
}

async function refreshDashboard() {
  if (!window.pywebview?.api) return;
  const data = await window.pywebview.api.dashboard();
  timers = data.timers;
  renderTimers();
  renderWeather(data.weather);
  userName = data.name;
  showHeadline();
  renderOffers(data);
  renderPins(data.pins);
  renderNumbers(data.today);
  renderSetup(data.setup);
}

let dailyLimit = 0;

function renderNumbers(today) {
  dailyLimit = today.limit;
  $("bar-questions").textContent = today.questions ? some(today.questions, "question", "questions") : "";
  const used = today.limit && today.spent ? today.spent.dollars / today.limit : 0;
  $("bar-spent").textContent = (today.spent ? groupCost(today.spent) : "$0") + (today.limit ? ` of ${money(today.limit)}` : "");
  $("bar-spent").classList.toggle("warn", used >= 0.8 && used < 1);
  $("bar-spent").classList.toggle("bad", used >= 1);
}

/* Start page: what Jarvis can do for you right now. Each offer is one click. */

const ask = (text) => () => {
  hideBanner();
  window.pywebview.api.send_text(text);
};
const some = (count, one, many) => `${count} ${count === 1 ? one : many}`;

/* Minutes until a time of today like "14:30"; negative when it is over. */
function minutesUntil(time) {
  const [hours, minutes] = time.split(":").map(Number);
  return Math.round((new Date().setHours(hours, minutes, 0, 0) - Date.now()) / 60000);
}

function inWords(minutes) {
  return minutes < 1 ? "now" : minutes < 60 ? `in ${some(minutes, "minute", "minutes")}`
    : `in ${some(Math.round(minutes / 60), "hour", "hours")}`;
}

/* What matters now, the most important first. The first one gets the big card. */
function offersFrom(data) {
  const offers = [];
  const offer = (colour, title, note, action, run) => offers.push({ colour, title, note, action, run });
  const { emails = [], events = [] } = data.google || {};
  const todos = data.todos || [];
  const coming = events.filter((event) => minutesUntil(event.time) >= 0);
  if (data.task?.status === "done") {
    offer("job", "Your background job is done", data.task.goal, "Tell me", ask("What did the background task find?"));
  }
  if (coming.length) {
    offer("today", `${coming[0].title} ${inWords(minutesUntil(coming[0].time))}`,
      [`At ${coming[0].time}`, coming.length > 1 ? `then ${coming.length - 1} more today` : "the last thing in your calendar today"].join(", "),
      "Tell me more", ask("What's on my calendar today?"));
  }
  if (todos.length) {
    offer("today", `${some(todos.length, "task", "tasks")} for today`, todos.slice(0, 3).join(", "), "Go through them", ask("What do I have to do today?"));
  }
  if (emails.length) {
    offer("mail", some(emails.length, "new email", "new emails"), `From ${emails.map((email) => email.sender).join(", ")}`, "Read them to me", ask("Read me my new emails"));
  }
  if (data.noticed) {
    offer("memory", `I noticed ${some(data.noticed, "thing", "things")} about you`,
      "Tell me if it's right, then I'll remember it", "Look", openAbout);
  }
  if (data.today.questions) {
    offer("notes", `I have ${some(data.today.questions, "question", "questions")} for you`,
      "So I stop making the same mistake", "Answer", openTalkLog);
  }
  const last = conversations[0];
  if (last && last.asked > 1 && Date.now() / 1000 - last.ts < GO_ON_DAYS * 86400) {
    offer("job", "Go on where we stopped", last.title, "Open it", () => openConversation(last.id));
  }
  if (!offers.length) {
    offer("notes", "Give me something to research", "I work on it in the background and tell you when it's done", "Give me a topic", () => startTyping("In the background, research "));
  }
  return offers;
}

/* Always there, as small buttons */
function ideasFrom(data) {
  return [
    ...data.routines.slice(0, 3).map((name) => [`Run “${name}”`, ask(name)]),
    ...(playing ? [] : [["Play some music", ask("Play some music")]]),
    ["What's on my screen?", ask("Explain what is on my screen.")],
    ["Research something", () => startTyping("In the background, research ")],
    ["How was my day?", ask("What did I do today?")],
  ].slice(0, IDEAS_SHOWN);
}

let offersShown = "";

function renderOffers(data) {
  const offers = offersFrom(data).slice(0, OFFERS_SHOWN);
  const ideas = ideasFrom(data);
  const key = JSON.stringify([offers, ideas]);
  if (key === offersShown) return;
  offersShown = key;
  $("offers").replaceChildren(...offers.map((offer, index) => {
    const button = make("button", index ? "offer" : "offer main-offer");
    button.type = "button";
    button.style.setProperty("--c", `var(--${offer.colour})`);
    button.style.animationDelay = `${index * 0.06}s`;
    button.disabled = cannotAsk();
    const text = make("div", "offer-text");
    text.append(make("b", "", offer.title), make("small", "", offer.note));
    button.append(text, make("span", "", offer.action));
    button.addEventListener("click", offer.run);
    return button;
  }));
  $("ideas").replaceChildren(...ideas.map(([title, run]) => {
    const button = make("button", "idea", title);
    button.type = "button";
    button.disabled = cannotAsk();
    button.addEventListener("click", run);
    return button;
  }));
}

function startTyping(text) {
  const input = $("ask-input");
  input.value = text;
  showAskBox();
  input.focus();
  input.setSelectionRange(text.length, text.length);
}

/* About you: everything Jarvis keeps, to check and correct */

async function openAbout() {
  openPanel("about");
  renderAbout(await window.pywebview.api.about_you());
}

async function changeAbout(action, id, text = "") {
  renderAbout(await window.pywebview.api.change_about_you(action, id, text));
  refreshDashboard();
}

function renderAbout(about) {
  if (document.activeElement !== $("call-name")) $("call-name").value = about.name;
  $("noticed-card").hidden = !about.suggestions.length;
  fillList($("noticed"), about.suggestions, "", (item) => [
    make("span", "memory-text", item.text),
    smallButton("Yes", () => changeAbout("save", item.id)), smallButton("No", () => changeAbout("skip", item.id))]);
  fillList($("facts"), about.facts, "Nothing yet. Say “remember that…”, or type it below.", (fact) => [
    editableText(fact.text, 300, (text) => changeAbout("edit", fact.id, text)), crossButton(`Forget ${fact.text}`, () => changeAbout("forget", fact.id))]);
  $("tidied-card").hidden = !about.tidied.length;
  fillList($("tidied"), about.tidied, "", (change) => {
    const text = make("span", "memory-text", change.text);
    for (const old of change.was) text.append(make("span", "was", old));
    return [text, smallButton("Put back", () => changeAbout("put_back", change.id))];
  });
  fillList($("lessons"), about.lessons, "No lessons yet.", (lesson) => [
    make("span", "memory-text", lesson.text),
    crossButton("Forget this lesson", () => changeAbout("forget_lesson", lesson.id))]);
}

function fillList(list, items, empty, parts) {
  list.replaceChildren(...items.map((item) => {
    const row = make("li", "memory");
    row.append(...parts(item));
    return row;
  }));
  if (!items.length && empty) list.append(make("li", "note", empty));
}

function smallButton(text, action) {
  const button = make("button", "secondary small", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function crossButton(label, action) {
  const button = make("button", "memory-forget", "×");
  button.type = "button";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.addEventListener("click", action);
  return button;
}

/* Click a text and it becomes a text box: Enter saves it, Escape leaves it as it was. */
function editableText(text, maxLength, save) {
  const button = make("button", "memory-edit", text);
  button.type = "button";
  button.title = "Change this";
  button.addEventListener("click", () => {
    const input = make("input");
    input.type = "text";
    input.maxLength = maxLength;
    input.value = text;
    input.setAttribute("aria-label", "Change this");
    let done = false;
    const finish = (keep) => {
      if (done) return;
      done = true;
      const changed = input.value.trim();
      if (keep && changed && changed !== text) save(changed);
      else input.replaceWith(button);
    };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") event.stopPropagation();
      if (event.key === "Enter" || event.key === "Escape") finish(event.key === "Enter");
    });
    input.addEventListener("blur", () => finish(true));
    button.replaceWith(input);
    input.focus();
  });
  return button;
}

/* My things: notes, to-dos, timers and routines on one page */

/* The first click asks, the second one deletes */
function deleteButton(label, action, text = "×") {
  const button = crossButton(label, () => {
    if (button.classList.contains("sure")) return action();
    button.classList.add("sure");
    button.textContent = "Delete?";
    setTimeout(() => {
      button.classList.remove("sure");
      button.textContent = text;
    }, SURE_SECS * 1000);
  });
  button.textContent = text;
  button.classList.toggle("worded", text !== "×");
  return button;
}

async function openThings() {
  closePanels();
  usedAt = Date.now();
  document.body.classList.remove("at-home", "at-protocols");
  document.body.classList.add("at-things");
  renderRuns();
  $("things-message").textContent = "";
  renderThings(await window.pywebview.api.things());
  loadTodos();
}

async function changeThing(kind, action, id = null, text = "") {
  renderThings(await window.pywebview.api.change_thing(kind, action, id, text));
  if (kind === "todo") loadTodos();
  refreshDashboard();
}

function renderThings(things) {
  $("things-message").textContent = things.message || "";
  fillList($("notes"), things.notes, "None yet. Say “take a note…”, or write it above.", (note) => [
    editableText(note.text, 2000, (text) => changeThing("note", "edit", note.id, text)),
    make("small", "thing-when", shortTimeLabel(new Date(note.ts * 1000))),
    deleteButton("Delete this note", () => changeThing("note", "delete", note.id))]);
  $("todos-card").hidden = !things.has_todos;
  $("pins-card").hidden = !things.pins.length;
  fillList($("projects"), things.projects, "None yet. Keep notes, files and answers of one thing together.", (project) => {
    const open = make("button", "memory-edit", project.name);
    open.type = "button";
    open.addEventListener("click", () => openProject(project.name));
    return [open, make("small", "thing-when", project.open ? "open" : some(project.items.length, "thing", "things"))];
  });
  fillList($("pin-list"), things.pins, "", (pin) => {
    const open = make("button", "memory-edit", pin.title);
    open.type = "button";
    open.addEventListener("click", () => openPin(pin));
    return [open, deleteButton(`Unpin ${pin.title}`, () => changeThing("pin", "delete", pin.id))];
  });
  fillList($("alarm-list"), things.timers, "Nothing is running.", (timer) => [
    make("span", "memory-text", timer.label),
    make("small", "thing-when", shortTimeLabel(new Date(timer.due * 1000))),
    deleteButton(`Cancel ${timer.label}`, () => changeThing("timer", "delete", timer.id))]);
  fillList($("routines"), things.routines, "None yet. A routine does several things with one sentence.", (routine) => {
    const text = make("div", "routine-text");
    text.append(make("div", "routine-name", routine.name), make("div", "routine-steps", routine.steps.join(" → ")));
    const run = smallButton("Run", () => {
      run.disabled = true;
      changeThing("routine", "run", routine.name);
    });
    return [text, run, deleteButton(`Delete routine ${routine.name}`, () => changeThing("routine", "delete", routine.name))];
  });
}

/* One project: its tasks, notes, answers and files */
let shownProject = null;

async function openProject(name) {
  const things = await window.pywebview.api.things();
  const project = things.projects.find((item) => item.name === name);
  if (!project) return;
  openPanel("project");
  renderProject(project);
}

async function changeProject(action, item, text = "") {
  const things = await window.pywebview.api.change_thing("project_item", action, item, text);
  const project = things.projects.find((each) => each.id === shownProject.id);
  if (project) renderProject(project);
  renderThings(things);
}

function renderProject(project) {
  shownProject = project;
  $("project-title").textContent = project.name;
  const work = smallButton("Work on it", async () => {
    closePanels();
    await changeThing("project", "open", null, project.name);
    showHome(false);
    $("ask-input").focus();
  });
  $("project-buttons").replaceChildren(...(project.open ? [] : [work]),
    deleteButton(`Delete ${project.name} and everything in it`, () => {
      closePanels();
      changeThing("project", "delete", project.id);
    }, "Delete project"));
  const kind = (wanted) => project.items.filter((item) => item.kind === wanted).reverse();
  const remove = (item) => deleteButton("Take it out", () => changeProject("delete", item.id));
  const tasks = kind("task").sort((one, other) => one.done - other.done);
  fillList($("project-tasks"), tasks, "Nothing to do.", (task) => [
    smallButton(task.done ? "Not done" : "Done", () => changeProject(task.done ? "not_done" : "done", task.id)),
    make("span", `memory-text${task.done ? " done" : ""}`, task.text), remove(task)]);
  fillList($("project-notes"), kind("note"), "No notes yet.", (note) => [
    make("span", "memory-text", note.text), remove(note)]);
  fillList($("project-answers"), kind("answer"), "Under an answer, click “Keep in the project”.", (answer) => {
    const more = make("details", "memory-text");
    const text = make("div", "bubble pin-text");
    renderReply(text, answer.text);
    more.append(make("summary", "", answer.title || "An answer"), text);
    return [more, remove(answer)];
  });
  fillList($("project-files"), kind("file"), "Drop a file on the window while the project is open.", (file) => {
    const name = make("span", "memory-text", file.title);
    name.title = file.text;
    return [name, remove(file)];
  });
}

async function loadTodos() {
  if ($("todos-card").hidden) return;
  if (!$("todo-list").children.length) $("todo-list").append(make("li", "note", "Asking Todoist…"));
  const { tasks, error } = await window.pywebview.api.todo_list();
  fillList($("todo-list"), tasks, error || "All done.", (task) => [
    smallButton("Done", () => changeThing("todo", "finish", task.id, task.text)),
    make("span", "memory-text", task.text),
    make("small", "thing-when", task.due ? dayOfTask(task.due) : "")]);
}

/* Todoist gives "2026-12-14" or "2026-12-14T09:00:00" */
function dayOfTask(due) {
  const date = new Date(due.includes("T") ? due : `${due}T00:00`);
  return date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}

function addFromForm(form, input, kind) {
  $(form).addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $(input).value.trim();
    $(input).value = "";
    if (text) changeThing(kind, "add", null, text);
  });
}

/* Connect: city, Todoist and Google, each with only the steps that are needed */

let setupWaiting = [];

function openConnect(plugin) {
  openPanel("connect");
  if (plugin) $(`connect-${plugin}`).scrollIntoView({ block: "start" });
}

function renderSetup(setup) {
  setupWaiting = setup.map((item) => item.plugin);
  $("setup-button").hidden = !setup.length;
  $("bar-setup").textContent = setup.length || "";
  for (const plugin of ["weather", "todo", "google"]) {
    $(`connect-${plugin}`).hidden = !setupWaiting.includes(plugin);
  }
  $("connect-done").hidden = setup.length > 0;
}

function tell(id, text, good) {
  $(id).textContent = text;
  $(id).className = `note ${good ? "good" : "bad"}`;
}

async function saveCity(event) {
  event.preventDefault();
  const city = $("city").value.trim();
  if (!city) return;
  const result = await window.pywebview.api.set_plugin_setting("weather", "city", city);
  if (result.error) return tell("city-note", result.error, false);
  refreshDashboard();
}

async function connectTodoist(event) {
  event.preventDefault();
  const token = $("todoist-token").value.trim();
  if (!token) return;
  tell("todoist-note", "Checking with Todoist…", true);
  const result = await window.pywebview.api.connect_todoist(token);
  $("todoist-token").value = "";
  if (result.error) return tell("todoist-note", result.error, false);
  refreshDashboard();
}

/* Google's sign-in happens in the browser: look every few seconds whether it is finished. */
async function connectGoogle() {
  const result = await window.pywebview.api.connect_google();
  if (result.error) return tell("google-note", result.error, false);
  tell("google-note", "Finish signing in, in your browser. I'm waiting for it.", true);
  for (let tries = 0; tries < 100 && setupWaiting.includes("google"); tries++) {
    await new Promise((resolve) => setTimeout(resolve, 3000));
    await refreshDashboard();
  }
}

const SHORT_MODES = { push_to_talk: "Hold Ctrl+1", wake_word: "Say “Jarvis”" };

function fillBarPicks() {
  const modes = Object.keys(state.listen_modes).map((mode) => [mode, SHORT_MODES[mode] || mode]);
  fillSelect($("bar-mode"), modes, state.settings.listen_mode);
  fillSelect($("bar-mic"), [["", "Default mic"], ...state.devices.map((d) => [d.index, d.name])],
    state.settings.input_device ?? "");
}

async function quickSetting(key, value) {
  hideBanner();
  state.settings = await window.pywebview.api.quick_setting(key, value);
  fillSettings();
}

function press() {
  if (held || $("talk").disabled) return;
  held = true;
  $("talk").classList.add("held");
  window.pywebview.api.press();
}

function release() {
  if (!held) return;
  held = false;
  $("talk").classList.remove("held");
  window.pywebview.api.release();
}

function fillSelect(select, options, selected) {
  select.innerHTML = "";
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = String(value) === String(selected);
    select.appendChild(option);
  }
}

function fillSttOptions(language, selected) {
  const options = Object.entries(state.stt_options).filter(
    ([key]) => language === "en" || !state.english_only.includes(key)
  );
  if (!options.some(([key]) => key === selected)) selected = options[0][0];
  fillSelect($("stt"), options, selected);
}

function fillTtsOptions(language, selected) {
  const options = Object.entries(state.tts_options).filter(
    ([key]) => language === "en" || !state.english_only_tts.includes(key)
  );
  if (!options.some(([key]) => key === selected)) selected = options[0][0];
  fillSelect($("tts"), options, selected);
  showKokoroVoice();
}

function showKokoroVoice() {
  $("kokoro-voice-row").hidden = $("tts").value === "piper";
}

async function showProfile() {
  const profile = await window.pywebview.api.audio_profile();
  $("profile-name").textContent = profile.pair
    ? (profile.saved ? "Calibrated on " : "Using ") + profile.pair : "Waiting for audio devices";
  $("reset-profile").hidden = !profile.saved;
  $("reset-profile").dataset.pair = profile.pair;
}

async function soundCheck(calibrate) {
  const message = $("sound-check");
  if (calibrate && $("input-device").value !== String(state.settings.input_device ?? "")) {
    message.textContent = "Save the new microphone first, then reopen settings.";
    return;
  }
  $("settings-save").disabled = $("preview-voice").disabled = $("calibrate").disabled = true;
  $("stop-check").hidden = false;
  message.textContent = "Preparing the selected voice...";
  try {
    const result = await window.pywebview.api.sound_check(
      $("language").value, $("tts").value, $("kokoro-voice").value, calibrate);
    message.textContent = result.message || result.error;
    if (calibrate) await showProfile();
  } catch {
    message.textContent = "Could not run the sound check.";
  } finally {
    $("settings-save").disabled = $("preview-voice").disabled = $("calibrate").disabled = false;
    $("stop-check").hidden = true;
  }
}

function fillSettings() {
  $("graphics").value = document.body.dataset.graphics = state.settings.graphics || "balanced";
  const devices = [["", "System default"], ...state.devices.map((d) => [d.index, d.name])];
  fillSelect($("input-device"), devices, state.settings.input_device ?? "");
  fillSelect($("language"), Object.entries(state.languages), state.settings.language);
  fillSttOptions(state.settings.language, state.settings.stt);
  fillTtsOptions(state.settings.language, state.settings.tts);
  fillSelect($("kokoro-voice"), Object.entries(state.kokoro_voices), state.settings.kokoro_voice);
  fillSelect($("gain"), Object.entries(state.gain_options), state.settings.gain);
  $("custom-words").value = state.settings.custom_words;
  fillSelect($("dictation-key"), Object.entries(state.dictation_keys), state.settings.dictation_key);
  $("dictation-cleanup").checked = state.settings.dictation_cleanup;
  fillSelect($("explain-key"), Object.entries(state.dictation_keys), state.settings.explain_key);
  $("follow-up").checked = state.settings.follow_up;
  $("barge-in").checked = state.settings.barge_in;
  $("mini-window").checked = state.settings.mini_window;
  $("quiet-music").checked = state.settings.quiet_music;
  fillSelect($("listen-mode"), Object.entries(state.listen_modes), state.settings.listen_mode);
  $("start-with-windows").checked = state.start_with_windows;
  fillBarPicks();
}

async function saveSettings() {
  const device = $("input-device").value;
  state.settings = await window.pywebview.api.save_settings({
    input_device: device === "" ? null : Number(device),
    language: $("language").value,
    stt: $("stt").value,
    graphics: $("graphics").value,
    tts: $("tts").value,
    kokoro_voice: $("kokoro-voice").value,
    gain: $("gain").value,
    custom_words: $("custom-words").value,
    dictation_key: $("dictation-key").value,
    dictation_cleanup: $("dictation-cleanup").checked,
    explain_key: $("explain-key").value,
    follow_up: $("follow-up").checked,
    barge_in: $("barge-in").checked,
    quiet_music: $("quiet-music").checked,
    listen_mode: $("listen-mode").value,
  });
  document.body.dataset.graphics = state.settings.graphics;
  fillBarPicks();
  setStatus(lastStatus);
  closePanels();
}

function openPanel(id) {
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = panel.id !== id));
  $("scrim").hidden = false;
}

function closePanels() {
  if (!$("stop-check").hidden) window.pywebview.api.stop_sound_check();
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = true));
  $("scrim").hidden = true;
}

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function refreshPerformance() {
  const { rows, cuts, gaps } = await window.pywebview.api.performance();
  const mean = (values) => values.reduce((sum, value) => sum + value, 0) / values.length;
  const samples = (key) => rows.map((row) => row[key]).filter(Number.isFinite);
  const total = mean(samples("total"));
  const stages = [
    ["endpoint", "End of speech to release"],
    ["stt", "Speech recognition"],
    ["model", "Model request to first text"],
    ["tts", "Speech synthesis"],
    ["output", "Audio ready to device write"],
  ];
  $("performance-summary").textContent = rows.length
    ? `Estimated average to output · ${ms(total)} across ${rows.length} recent voice replies`
    : "No new measurements yet. Ask a question by voice, then refresh.";
  $("performance-bars").replaceChildren(...stages.flatMap(([key, label]) => {
    const values = samples(key);
    if (!values.length) return [];
    const average = mean(values);
    return [barRow(label, ms(average), Math.min(1, average / Math.max(1, total)),
      `${values.length} samples`)];
  }));
  const cpu = rows.length ? `Jarvis CPU during startup of replies · ${mean(samples("cpu")).toFixed(1)}%. ` : "";
  $("performance-health").textContent = cpu +
    `Last 24 hours · ${cuts} speech interruptions · ${gaps} output gaps over 150 ms, including possible pauses.`;
}

$("performance-refresh").addEventListener("click", refreshPerformance);

async function openSettings() {
  openPanel("settings");
  showProfile();
  refreshPerformance();
  renderCorrections(await window.pywebview.api.corrections());
  renderProviders(await window.pywebview.api.providers());
  renderPlugins(await window.pywebview.api.plugins());
  renderMcpServers(await window.pywebview.api.mcp_servers());
}

function renderMcpServers(servers) {
  $("mcp-servers").innerHTML = "";
  for (const server of servers) $("mcp-servers").appendChild(mcpCard(server));
}

function mcpCard(server) {
  const card = make("div", "card plugin");
  const top = make("div", "plugin-top");
  const badge = make("span", `badge ${server.status}`, STATUS_NAMES[server.status] || server.status);
  top.append(make("span", "plugin-name", server.title), badge);
  const toggle = switchInput(server.enabled, async (checked) => {
    badge.textContent = checked ? "Starting…" : "Stopping…";
    const result = await window.pywebview.api.set_mcp_enabled(server.name, checked);
    renderMcpServers(result.servers);
  });
  toggle.title = "Turn on or off";
  top.append(toggle);
  card.append(top, make("p", "plugin-description", server.description));
  if (server.error) card.append(make("p", "plugin-problem", server.error));
  if (server.tools.length) {
    card.append(make("p", "plugin-description", `Tools: ${server.tools.join(", ")}`));
  }
  return card;
}

function renderPlugins(plugins) {
  $("plugins").innerHTML = "";
  for (const plugin of plugins) $("plugins").appendChild(pluginCard(plugin));
}

function switchInput(checked, onChange) {
  const wrapper = make("span", "switch");
  const input = make("input");
  input.type = "checkbox";
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  wrapper.append(input, make("span", "track"));
  return wrapper;
}

function pluginCard(plugin) {
  const card = make("div", "card plugin");
  card.id = `plugin-${plugin.name}`;
  const top = make("div", "plugin-top");
  top.append(make("span", "plugin-name", plugin.name));
  if (plugin.version) top.append(make("span", "plugin-version", `v${plugin.version}`));
  top.append(make("span", `badge ${plugin.status}`, STATUS_NAMES[plugin.status] || plugin.status));
  if (plugin.enabled !== undefined) {
    const toggle = switchInput(plugin.enabled, async (checked) => {
      const result = await window.pywebview.api.set_plugin_enabled(plugin.name, checked);
      renderPlugins(result.plugins);
    });
    toggle.title = "Turn on or off";
    top.append(toggle);
  }
  card.append(top);
  if (plugin.description) card.append(make("p", "plugin-description", plugin.description));
  if (plugin.error) card.append(make("p", "plugin-problem", plugin.error));
  if (plugin.permissions?.length) {
    card.append(make("p", "plugin-description", `Permissions: ${plugin.permissions.join(", ")}`));
  }
  for (const field of plugin.settings || []) card.append(settingField(plugin.name, field));
  return card;
}

function settingField(pluginName, field) {
  const label = make("label", field.type === "boolean" ? "checkbox" : "", field.title);
  let input;
  if (field.enum) {
    input = make("select");
    fillSelect(input, field.enum.map((value) => [value, value]), field.value);
  } else {
    input = make("input");
    input.type = field.type === "boolean" ? "checkbox"
      : field.secret ? "password"
      : field.type === "string" ? "text" : "number";
    if (field.type === "boolean") input.checked = field.value;
    else if (field.secret) input.placeholder = field.value ? "Saved (type to replace)" : "Not set";
    else input.value = field.value ?? "";
    if (field.min !== undefined) input.min = field.min;
    if (field.max !== undefined) input.max = field.max;
    if (field.type === "number") input.step = "any";
  }
  if (field.type === "boolean") label.prepend(input);
  else label.append(input);
  if (field.description) label.title = field.description;
  const error = make("span", "field-error");
  label.append(error);
  input.addEventListener("change", async () => {
    let value = input.value;
    if (field.type === "boolean") value = input.checked;
    else if (field.type === "number" || field.type === "integer") value = Number(value);
    const result = await window.pywebview.api.set_plugin_setting(pluginName, field.key, value);
    error.textContent = result.error || "";
    if (!result.error) refreshDashboard();
    if (field.secret && !result.error) {
      input.value = "";
      input.placeholder = value ? "Saved (type to replace)" : "Not set";
    }
  });
  return label;
}

const ms = (value) => (value == null ? "–" : `${Math.round(value)} ms`);
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString();

function fillTable(body, rows) {
  body.innerHTML = "";
  if (!rows.length) {
    const cell = make("td", "empty-row", "Nothing yet");
    cell.colSpan = 5;
    body.append(make("tr"));
    body.lastChild.append(cell);
  }
  for (const cells of rows) {
    const row = make("tr");
    for (const [text, className] of cells) row.append(make("td", className, text));
    body.append(row);
  }
}

const TASK_STATUS = {
  running: "Working on it…", done: "Done", failed: "Failed", cancelled: "Cancelled",
  stopped: "Stopped",
};

function renderAutomation(data) {
  const task = $("task");
  task.innerHTML = "";
  if (!data.task) {
    task.append(make("p", "note", "None today. Say \"in the background, research…\" to start one."));
  } else {
    const head = make("div", "row");
    head.append(make("span", `task-status ${data.task.status}`,
      `${TASK_STATUS[data.task.status] || data.task.status} · started ${clock(data.task.started)}`));
    if (data.task.status === "running") {
      const cancel = make("button", "secondary small", "Cancel");
      cancel.addEventListener("click", async () => {
        renderAutomation(await window.pywebview.api.cancel_task());
      });
      head.append(cancel);
    }
    task.append(head, make("p", "task-goal", data.task.goal));
    if (data.task.result) task.append(make("p", "note task-result", data.task.result));
  }

  $("quiet-card").hidden = !data.quiet.available;
  $("quiet-switch").checked = data.quiet.on;
  $("quiet-note").textContent = !data.quiet.on
    ? "Jarvis may speak up about meetings, email and rain."
    : data.quiet.until
      ? `Quiet until ${clock(data.quiet.until)}. Timers still ring.`
      : "Quiet until you turn it off. Timers still ring.";
}

async function refreshAutomation() {
  if (!$("activity").hidden) renderAutomation(await window.pywebview.api.automation());
}

async function openActivity() {
  openPanel("activity");
  renderAutomation(await window.pywebview.api.automation());
  const data = await window.pywebview.api.activity();
  const avg = data.average;
  $("avg-stt").textContent = ms(avg.stt);
  $("avg-llm").textContent = ms(avg.llm);
  $("avg-audio").textContent = ms(avg.audio);
  $("latency-average").textContent = avg.turns
    ? `Averages over the last ${avg.turns} answers, measured from key release or automatic turn end. See Settings for separate stage times.`
    : "No answers yet. Ask something first.";
  fillTable($("latency-rows"), data.latency.map((row) => [
    [clock(row.ts)], [row.stt], [ms(row.stt_ms)],
    [row.llm_ms == null ? "instant" : ms(row.llm_ms)], [ms(row.audio_ms)],
  ]));
  fillTable($("tool-rows"), data.tool_calls.map((row) => [
    [clock(row.ts)], [`${row.plugin}__${row.tool}`],
    [row.status, { ok: "ok", error: "bad" }[row.status] || ""],
  ]));
}

const HOW = { key: "Talk key", voice: "Voice", typed: "Typed", button: "Confirmation button", jarvis: "Jarvis on its own" };
const ACTION_STATUS = {
  ok: "done", error: "failed", running: "didn't finish", "asked for a yes": "asked you first",
};
let turns = [];
let shownKind = null;

function handledBy(turn) {
  const who = turn.answered_by;
  if (!who) return "nobody";
  if (who.startsWith("instant: ")) return `instant command (${who.slice(9)}), no AI`;
  return { stop: "stopped talking", quiet: "stayed quiet", confirmed: "you said yes", declined: "you said no" }[who] || who;
}

function detailRow(label, value, className) {
  const row = make("div", "turn-detail");
  row.append(make("span", "turn-label", label), make("span", className || "", value));
  return row;
}

function teachForm(turn) {
  const form = make("form", "teach");
  form.autocomplete = "off";
  const line = make("div", "inline-form");
  const input = make("input");
  input.type = "text";
  input.value = turn.text;
  input.setAttribute("aria-label", "What you really said");
  const button = make("button", "secondary small", "Teach");
  button.type = "submit";
  const note = make("p", "note", "Heard wrong? Change the words to what you really said.");
  line.append(input, button);
  form.append(line, note);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const { learned, error } = await window.pywebview.api.teach(turn.text, input.value);
    note.classList.toggle("bad-text", Boolean(error));
    note.textContent = error || `Learned. From now on: ${correctionText(learned)}`;
  });
  return form;
}

function correctionText(correction) {
  return `“${correction.heard}” → “${correction.meant}”${correction.whole ? " (only as a whole sentence)" : ""}`;
}

function renderCorrections(corrections) {
  $("corrections").replaceChildren(...corrections.map((correction) => {
    const item = make("li", "memory");
    const forget = make("button", "memory-forget", "×");
    forget.title = "Forget";
    forget.setAttribute("aria-label", `Forget ${correction.heard}`);
    forget.addEventListener("click", async () => {
      renderCorrections(await window.pywebview.api.forget_correction(correction.heard));
    });
    item.append(make("span", "memory-text", correctionText(correction)), forget);
    return item;
  }));
  if (!corrections.length) $("corrections").append(make("li", "note", "Nothing yet."));
}

function turnCard(turn) {
  const card = make("details", "turn");
  card.classList.toggle("bad", turn.problems.length > 0);
  const head = make("summary");
  head.append(make("span", "turn-time", `${timeLabel(new Date(turn.ts * 1000))} · ${HOW[turn.how] || turn.how}`),
    make("span", "turn-said", turn.text || "(no words understood)"),
    make("span", "turn-reply", turn.reply || "(no answer)"));
  if (turn.problems.length) {
    const kinds = make("span", "turn-kinds");
    for (const problem of turn.problems) kinds.append(make("span", "badge failed", problem.kind));
    head.append(kinds);
  }
  card.append(head);

  const body = make("div", "turn-body");
  for (const problem of turn.problems) body.append(make("p", "plugin-problem", `${problem.kind}: ${problem.text}`));
  const audio = make("div", "turn-audio");
  body.append(audio);
  if (turn.how === "key" || turn.how === "voice") {
    body.append(detailRow("Heard", turn.heard || "nothing"));
    if (turn.text && turn.text !== turn.heard) body.append(detailRow("Corrected to", turn.text));
  }
  body.append(detailRow("Answered by", handledBy(turn)));
  for (const action of turn.actions) {
    const args = Object.entries(action.args).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(", ");
    const name = action.name === "confirmed" ? "Confirmed" : action.name.replace("__", " → ").replaceAll("_", " ");
    const detail = action.name === "confirmed" ? action.status === "ok" ? "" : action.detail : args;
    body.append(detailRow("Action", `${name}${detail ? ` (${detail})` : ""}: ${ACTION_STATUS[action.status] || action.status}`,
      action.status === "error" ? "bad-text" : ""));
  }
  body.append(detailRow("Said", turn.reply || "nothing"));
  if (turn.audio_ms != null) {
    body.append(detailRow("Speed", `words after ${ms(turn.stt_ms)}, ${turn.llm_ms == null ? "" : `answer after ${ms(turn.llm_ms)}, `}voice after ${ms(turn.audio_ms)}`));
  }
  if (turn.text && (turn.how === "key" || turn.how === "voice")) body.append(teachForm(turn));
  card.append(body);
  card.addEventListener("toggle", () => {
    if (card.open && turn.recording && !audio.childNodes.length) showRecording(audio, turn.id);
  });
  return card;
}

async function showRecording(box, turnId) {
  const recording = await window.pywebview.api.recording(turnId);
  if (!recording || box.childNodes.length) return;
  const player = new Audio(recording.src);
  const button = make("button", "secondary small", "Play");
  button.addEventListener("click", () => {
    if (player.paused) player.play();
    else player.pause();
  });
  player.addEventListener("play", () => (button.textContent = "Pause"));
  player.addEventListener("pause", () => (button.textContent = "Play"));
  const wave = make("div", "wave");
  for (const peak of recording.peaks) {
    const bar = make("i");
    bar.style.height = `${Math.max(4, Math.round(peak * 100))}%`;
    wave.append(bar);
  }
  player.addEventListener("timeupdate", () => {
    const played = player.currentTime / player.duration * wave.children.length;
    [...wave.children].forEach((bar, index) => bar.classList.toggle("played", index < played));
  });
  box.append(button, wave);
}

function filterButton(text, pressed, onClick) {
  const button = make("button", "filter", text);
  button.type = "button";
  button.setAttribute("aria-pressed", pressed);
  button.addEventListener("click", onClick);
  return button;
}

function renderTurns() {
  const counts = {};
  for (const turn of turns) {
    for (const kind of new Set(turn.problems.map((problem) => problem.kind))) counts[kind] = (counts[kind] || 0) + 1;
  }
  const bad = turns.filter((turn) => turn.problems.length).length;
  $("problem-summary").textContent = !turns.length
    ? "Nothing logged yet. Say something to Jarvis and it shows up here."
    : bad ? `${bad} of the last ${turns.length} things you said may have gone wrong. Open one to see why.`
      : `No problems in the last ${turns.length} things you said.`;
  if (shownKind && !counts[shownKind]) shownKind = null;
  const kinds = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const show = (kind) => () => { shownKind = kind; renderTurns(); };
  $("problem-kinds").replaceChildren(...(kinds.length ? [
    filterButton(`Everything ${turns.length}`, shownKind === null, show(null)),
    ...kinds.map(([kind, count]) => filterButton(`${kind} ${count}`, shownKind === kind, show(kind))),
  ] : []));
  $("turns").replaceChildren(...turns
    .filter((turn) => !shownKind || turn.problems.some((problem) => problem.kind === shownKind))
    .map(turnCard));
}

function showTalkLog(data) {
  turns = data.turns;
  $("keep-recordings").checked = data.keep_recordings;
  renderSpeeds(data.speeds);
  renderTurns();
}

function renderSpeeds(speeds) {
  $("speed-card").hidden = !speeds.length;
  const slowest = Math.max(...speeds.map((speed) => speed.ms));
  $("speeds").replaceChildren(...speeds.map((speed) => barRow(speed.name, `${(speed.ms / 1000).toFixed(1)} s`,
    speed.ms / slowest, `${speed.turns} ${speed.turns === 1 ? "answer" : "answers"}`)));
}

/* A sentence that was probably heard wrong, or that went wrong twice: one click or one line */
function renderQuestions(questions) {
  $("questions-card").hidden = !questions.length;
  const answer = (question, text) => async () => {
    const result = await window.pywebview.api.answer_question(question.key, text());
    $("questions-note").textContent = result.error || "";
    if (result.error) return;
    renderQuestions(result.questions);
    refreshDashboard();
  };
  $("questions").replaceChildren(...questions.map((question) => {
    const row = make("li", "memory question");
    if (question.kind === "misheard") {
      const text = make("span", "memory-text", `I heard “${question.heard}”. Did you say “${question.meant}”?`);
      row.append(text, smallButton("Yes", answer(question, () => "yes")), smallButton("No", answer(question, () => "")));
      return row;
    }
    const form = make("form", "inline-form");
    const input = make("input");
    input.type = "text";
    input.maxLength = 180;
    input.placeholder = "Open Excel";
    input.setAttribute("aria-label", `What to do for ${question.heard}`);
    const save = make("button", "secondary small", "Save");
    save.type = "submit";
    form.append(input, save, smallButton("Skip", answer(question, () => "")));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (input.value.trim()) answer(question, () => input.value)();
    });
    row.append(make("span", "memory-text", `I got “${question.heard}” wrong twice. What should I do when you say that?`), form);
    return row;
  }));
}

async function openTalkLog() {
  $("questions-note").textContent = "";
  window.pywebview.api.questions().then(renderQuestions);
  $("mistakes-note").textContent = "";
  openPanel("talk-log");
  showTalkLog(await window.pywebview.api.talk_log());
}

const PERIODS = { today: "Today", week: "7 days", month: "This month", all: "All time" };
let period = "month";

function periodStart(name) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  if (name === "all") return 0;
  if (name === "week") start.setDate(start.getDate() - 6);
  if (name === "month") start.setDate(1);
  return start.getTime() / 1000;
}

function money(dollars) {
  if (dollars == null) return "no price";
  if (dollars === 0) return "$0";
  if (dollars < 0.0001) return "<$0.0001";
  return `$${dollars.toFixed(dollars < 0.01 ? 4 : dollars < 1 ? 3 : 2)}`;
}

const tokens = (count) => Intl.NumberFormat([], { notation: "compact", maximumFractionDigits: 1 }).format(count);

function groupCost(group) {
  return group.unpriced === group.calls ? "no price" : money(group.dollars);
}

function barRow(name, value, share, note) {
  const row = make("div", "bar-row");
  const top = make("div", "bar-top");
  top.append(make("span", "bar-name", name), make("b", "", value));
  const track = make("div", "bar-track");
  const fill = make("i");
  fill.style.width = `${share * 100}%`;
  track.append(fill);
  row.append(top, track, make("span", "note", note));
  return row;
}

function renderBars(box, groups, name = (group) => group.name) {
  const most = Math.max(...groups.map((group) => group.dollars), 0);
  box.replaceChildren(...groups.map((group) => barRow(name(group), groupCost(group),
    most ? group.dollars / most : 0,
    `${group.calls} ${group.calls === 1 ? "call" : "calls"} · ${tokens(group.tokens_in)} tokens in, ${tokens(group.tokens_out)} out`)));
  if (!groups.length) box.append(make("p", "note", "Nothing in this period."));
}

function showLimit(limit, error) {
  dailyLimit = limit;
  if (!error) $("limit").value = limit || "";
  $("limit-note").classList.toggle("bad-text", Boolean(error));
  $("limit-note").textContent = error || "In dollars. Jarvis tells you at 80 % and at 100 %, but keeps working. Empty means no limit.";
}

async function openSpending() {
  openPanel("spending");
  showLimit(dailyLimit);
  $("spend-periods").replaceChildren(...Object.entries(PERIODS).map(([name, label]) =>
    filterButton(label, name === period, () => { period = name; openSpending(); })));
  const asked = period;
  const data = await window.pywebview.api.spending(periodStart(period));
  if (asked !== period) return;
  const total = data.total || { dollars: 0, calls: 0, tokens_in: 0, tokens_out: 0, unpriced: 0 };
  $("spend-total").textContent = total.calls ? groupCost(total) : "$0";
  $("spend-calls").textContent = total.calls;
  $("spend-tokens").textContent = tokens(total.tokens_in + total.tokens_out);
  $("spend-note").textContent = "An estimate from the token counts. The exact bill is in your provider's console."
    + (total.unpriced ? ` Not in the total: ${total.unpriced} ${total.unpriced === 1 ? "call" : "calls"} to a provider with no prices filled in.` : "");
  renderBars($("spend-sources"), data.by_source);
  renderBars($("spend-models"), data.by_model);
  renderBars($("spend-days"), data.by_day.slice(-14), (group) =>
    new Date(`${group.name}T00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }));
  fillTable($("spend-rows"), data.recent.map((call) => [
    [shortTimeLabel(new Date(call.ts * 1000))], [`${call.source} · ${call.model}`],
    [tokens(call.tokens_in)], [tokens(call.tokens_out)], [money(call.dollars)],
  ]));
}

const ADD_PROVIDER = "add";
let presets = {};

function renderProviders(data) {
  presets = data.presets;
  const others = data.providers.map((provider) => [provider.id, `${provider.name} · ${provider.model}`]);
  fillSelect($("brain"), [["claude", "Claude Haiku (recommended)"], ...others], data.brain);
  fillSelect($("bar-brain"), [["claude", "Claude Haiku"], ...others, [ADD_PROVIDER, "Add another AI…"]], data.brain);
  $("providers").replaceChildren(...data.providers.map((provider) => {
    const item = make("li", "memory");
    const text = make("div", "routine-text");
    const note = make("div", "routine-steps", provider.price_in == null
      ? `${provider.model} · no price filled in`
      : `${provider.model} · $${provider.price_in} in, $${provider.price_out} out per 1M tokens`);
    text.append(make("div", "provider-name", provider.name), note);
    const test = make("button", "secondary small", "Test");
    test.addEventListener("click", async () => {
      test.disabled = true;
      note.textContent = "Asking it something…";
      const result = await window.pywebview.api.test_provider(provider.id);
      note.textContent = result.message;
      note.classList.toggle("bad-text", !result.ok);
      test.disabled = false;
    });
    const remove = make("button", "memory-forget", "×");
    remove.title = "Remove";
    remove.setAttribute("aria-label", `Remove ${provider.name}`);
    remove.addEventListener("click", async () => {
      renderProviders(await window.pywebview.api.remove_provider(provider.id));
    });
    item.append(text, test, remove);
    return item;
  }));
}

function usePreset() {
  const name = $("provider-preset").value;
  $("provider-name").value = name;
  $("provider-url").value = presets[name] || "";
}

function openProviderForm() {
  $("provider-form").reset();
  $("provider-error").textContent = "";
  fillSelect($("provider-preset"), [...Object.keys(presets).map((name) => [name, name]), ["", "Something else"]]);
  usePreset();
  $("provider-form").hidden = false;
  $("provider-new").hidden = true;
}

async function saveProvider(event) {
  event.preventDefault();
  const result = await window.pywebview.api.add_provider({
    name: $("provider-name").value, base_url: $("provider-url").value,
    model: $("provider-model").value, key: $("provider-key").value,
    price_in: $("provider-price-in").value.replace(",", "."),
    price_out: $("provider-price-out").value.replace(",", "."),
  });
  $("provider-error").textContent = result.error || "";
  if (result.error) return;
  $("provider-form").reset();
  $("provider-form").hidden = true;
  $("provider-new").hidden = false;
  renderProviders(result);
}

$("talk").addEventListener("pointerdown", (event) => {
  $("talk").setPointerCapture(event.pointerId);
  press();
});
$("talk").addEventListener("pointerup", release);
$("talk").addEventListener("pointercancel", release);
$("talk").addEventListener("pointerenter", wakeFace);
$("settings-button").addEventListener("click", openSettings);
$("activity-button").addEventListener("click", openActivity);
$("activity-close").addEventListener("click", closePanels);
$("talk-log-button").addEventListener("click", openTalkLog);
$("talk-log-close").addEventListener("click", closePanels);
$("copy-mistakes").addEventListener("click", async () => {
  const copied = await window.pywebview.api.copy_mistakes();
  $("mistakes-note").textContent = copied ? "Copied. Paste it to Claude." : "Windows didn't let Jarvis use the clipboard. Try again.";
});
$("review-mistakes").addEventListener("click", async () => {
  const closed = await window.pywebview.api.review_mistakes();
  $("mistakes-note").textContent = closed ? `${closed} marked as reviewed.` : "There was nothing new.";
});
$("keep-recordings").addEventListener("change", async (event) => {
  showTalkLog(await window.pywebview.api.set_keep_recordings(event.target.checked));
});
$("spending-button").addEventListener("click", openSpending);
$("spending-close").addEventListener("click", closePanels);
$("limit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = await window.pywebview.api.set_daily_limit($("limit").value.trim().replace(",", "."));
  showLimit(result.limit, result.error);
  refreshDashboard();
});
$("setup-button").addEventListener("click", () => openConnect());
$("connect-close").addEventListener("click", closePanels);
$("city-form").addEventListener("submit", saveCity);
$("todoist-form").addEventListener("submit", connectTodoist);
$("google-connect").addEventListener("click", connectGoogle);
document.querySelectorAll("[data-page]").forEach((button) => {
  button.addEventListener("click", () => window.pywebview.api.open_setup_page(button.dataset.page));
});
$("about-button").addEventListener("click", openAbout);
$("about-close").addEventListener("click", closePanels);
$("pin-close").addEventListener("click", closePanels);
$("fact-form").addEventListener("submit", (event) => {
  event.preventDefault();
  changeAbout("add", null, $("fact-new").value);
  $("fact-new").value = "";
});
$("name-form").addEventListener("submit", (event) => {
  event.preventDefault();
  changeAbout("name", null, $("call-name").value);
  $("call-name").blur();
});
$("things-button").addEventListener("click", openThings);
addFromForm("note-form", "new-note", "note");
addFromForm("todo-form", "new-todo", "todo");
$("project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("new-project").value.trim();
  $("new-project").value = "";
  if (name) await changeThing("project", "open", null, name);
});
for (const kind of ["task", "note"]) {
  $(`project-${kind}-form`).addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $(`project-${kind}`).value.trim();
    $(`project-${kind}`).value = "";
    if (text) changeProject(kind, shownProject.id, text);
  });
}
$("project-close").addEventListener("click", closePanels);
$("new-reminder").addEventListener("click", () => startTyping("Remind me "));
$("new-routine").addEventListener("click", () => startTyping("Make a routine called "));
$("voice").append(...Array.from({ length: VOICE_BARS }, () => make("i")));
$("ask-input").addEventListener("input", showAskBox);
$("ask-input").addEventListener("keydown", askKey);
$("ask-main").addEventListener("pointerdown", pressMain);
$("ask-main").addEventListener("pointerup", releaseMain);
$("ask-main").addEventListener("pointercancel", releaseMain);
$("ask-main").addEventListener("click", clickMain);
$("ask").addEventListener("click", (event) => {
  if (!event.target.closest("button, select, label, .file")) $("ask-input").focus();
});
document.addEventListener("keydown", typeAnywhere);
window.addEventListener("resize", showAskBox);
$("pick-file").addEventListener("click", () => window.pywebview.api.pick_file());
$("home-button").addEventListener("click", goHome);
$("talk-freely").addEventListener("click", () => window.pywebview.api.set_conversation(!talkingFreely));
$("bar-mode").addEventListener("change", (event) => quickSetting("listen_mode", event.target.value));
$("bar-mic").addEventListener("change", (event) => {
  quickSetting("input_device", event.target.value === "" ? null : Number(event.target.value));
});
async function chooseBrain(brain) {
  hideBanner();
  renderProviders(await window.pywebview.api.choose_brain(brain));
}

$("brain").addEventListener("change", (event) => chooseBrain(event.target.value));
$("bar-brain").addEventListener("change", async (event) => {
  if (event.target.value !== ADD_PROVIDER) return chooseBrain(event.target.value);
  await openSettings();
  openProviderForm();
  $("provider-form").scrollIntoView({ block: "center" });
});
$("provider-new").addEventListener("click", openProviderForm);
$("provider-preset").addEventListener("change", usePreset);
$("provider-form").addEventListener("submit", saveProvider);
$("quiet-switch").addEventListener("change", async (event) => {
  renderAutomation(await window.pywebview.api.set_do_not_disturb(event.target.checked));
});
setInterval(refreshAutomation, 5000);
setInterval(leaveOldConversation, 30000);
setInterval(refreshPlayer, PLAYER_EVERY_SECS * 1000);
setInterval(blink, BLINK_EVERY_SECS * 1000);
let findTimer = null;
$("find").addEventListener("input", () => {
  clearTimeout(findTimer);
  findTimer = setTimeout(findRequests, 150);
});
document.querySelectorAll("[data-play]").forEach((button) => {
  button.addEventListener("click", async () => renderPlayer(await window.pywebview.api.control_player(button.dataset.play)));
});
$("player-volume").addEventListener("input", (event) => {
  window.pywebview.api.set_volume(Number(event.target.value));
});
$("player-volume").addEventListener("change", (event) => event.target.blur());
$("mini-window").addEventListener("change", (event) => window.pywebview.api.set_mini_window(event.target.checked));
$("confirm-yes").addEventListener("click", () => answerConfirm("yes"));
$("confirm-no").addEventListener("click", () => answerConfirm("no"));
$("mute-button").addEventListener("click", () => window.pywebview.api.toggle_mute());
$("settings-close").addEventListener("click", closePanels);
$("scrim").addEventListener("click", closePanels);
$("settings-save").addEventListener("click", saveSettings);
$("start-with-windows").addEventListener("change", async (event) => {
  event.target.checked = await window.pywebview.api.set_start_with_windows(event.target.checked);
});
$("language").addEventListener("change", () => {
  fillSttOptions($("language").value, $("stt").value);
  fillTtsOptions($("language").value, $("tts").value);
});
$("tts").addEventListener("change", showKokoroVoice);
$("reset-profile").addEventListener("click", async () => {
  const cleared = await window.pywebview.api.reset_audio_profile($("reset-profile").dataset.pair);
  $("sound-check").textContent = cleared ? "Using default levels." : "Wait until Jarvis is ready and retry.";
  await showProfile();
});
$("preview-voice").addEventListener("click", () => soundCheck(false));
$("calibrate").addEventListener("click", () => soundCheck(true));
$("stop-check").addEventListener("click", () => window.pywebview.api.stop_sound_check());
document.addEventListener("keydown", (event) => {
  if (event.key === "F11") {
    event.preventDefault();
    setStage(!stageOn);
  }
  if (event.key !== "Escape") return;
  if (!$("board").hidden) closeBoard();
  else if (!$("scrim").hidden || !stageOn) closePanels();
  else openDrawer(null);
});
$("stage-button").addEventListener("click", () => setStage(true));
$("stage-exit").addEventListener("click", () => setStage(false));
$("stage-chat").addEventListener("click", () => toggleDrawer("chat"));
$("stage-menu").addEventListener("click", () => toggleDrawer("menu"));
$("stage").addEventListener("click", (event) => {
  if (!event.target.closest("button")) openDrawer(null);
});
document.querySelector(".rail").addEventListener("click", (event) => {
  if (!stageOn || !event.target.closest("button")) return;
  const inChat = event.target.closest(".run, #home-button, #things-button, #protocols-button");
  openDrawer(inChat ? "chat" : null);
});
$("stage-mute").addEventListener("click", () => $("mute-button").click());
$("stage-report").addEventListener("click", () => window.pywebview.api.show_report());
setInterval(tickStageClock, 15000);
$("board-close").addEventListener("click", closeBoard);
tickClock();
setInterval(tickClock, 1000);
setInterval(tickJobClocks, 1000);

window.addEventListener("pywebviewready", async () => {
  state = await window.pywebview.api.ready();
  openId = state.conversation;
  for (const item of state.history) addHistoryMessage(item);
  await refreshConversations();
  fillSettings();
  renderProviders(await window.pywebview.api.providers());
  refreshDashboard();
  setInterval(refreshDashboard, 30000);
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
  }
  setStage(true);
});
