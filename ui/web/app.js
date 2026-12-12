const STATUS_TEXT = {
  loading: "Starting up…",
  idle: "Ready",
  listening: "I'm listening",
  thinking: "Thinking",
  speaking: "Speaking",
  error: "Needs attention",
  muted: "Microphone muted",
};
const PUSH_TO_TALK_HINT = "Hold to talk · <kbd>Ctrl</kbd> + <kbd>1</kbd>";
const WAKE_WORD_HINT = "Say “Jarvis, …” · or hold <kbd>Ctrl</kbd> + <kbd>1</kbd>";
const HINTS = {
  loading: "Loading voice models…",
  idle: PUSH_TO_TALK_HINT,
  listening: "Release to send",
  thinking: "",
  speaking: "Press to interrupt",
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
const SPARK_AT_MAIL = "214deg";
const SPARK_AT_REST = "-45deg";
const WIRE_ANGLES = { mail: 214, files: 180, memory: 146, today: -34, job: 0, notes: 34 };
const RIM_RADIUS = 0.375;
const STATUS_NAMES = { loaded: "On", disabled: "Off", failed: "Failed", invalid: "Broken" };

const $ = (id) => document.getElementById(id);
let currentReply = null;
let captionText = "";
let askedJustNow = false;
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
    else if (event.type === "user") addUserMessage(event.text);
    else if (event.type === "assistant") addReplyText(event.text);
    else if (event.type === "assistant_end") {
      currentReply = null;
      refreshDashboard();
    }
    else if (event.type === "level") setLevel(event.value);
    else if (event.type === "error") showBanner(event.message);
    else if (event.type === "muted") setMuted(event.value);
    else if (event.type === "confirm") showConfirm(event.prompt);
    else if (event.type === "work") showWork(event.work);
  },
};

function setStatus(value) {
  if (lastStatus === "speaking" && value === "idle") {
    happyUntil = Date.now() + HAPPY_SECS * 1000;
    setTimeout(showFace, HAPPY_SECS * 1000 + 50);
  }
  lastStatus = value;
  const shown = muted && value === "idle" ? "muted" : value;
  document.body.dataset.state = shown;
  $("status-text").textContent = STATUS_TEXT[shown] || shown;
  const wakeWord = state?.settings.listen_mode === "wake_word";
  $("hint").innerHTML = shown === "idle" && wakeWord ? WAKE_WORD_HINT : HINTS[shown] || "";
  $("talk").disabled = muted || value === "loading" || value === "error";
  const cannotAsk = value === "loading" || value === "error";
  $("ask-input").disabled = $("ask-send").disabled = cannotAsk;
  document.querySelectorAll(".suggestion, .tile, .confirm button").forEach((button) => (button.disabled = cannotAsk));
  showFace();
  if (value === "listening") {
    hideBanner();
    startCaption();
  } else {
    setLevel(null);
  }
  if (value === "idle" && !$("caption-user").textContent) showWelcome();
  $("caption").classList.toggle("waiting", value === "thinking" && !$("caption-reply").textContent);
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
    if (document.body.dataset.face === "idle" && !$("talk").matches(":hover")) {
      document.body.classList.remove("awake");
    }
  }, FACE_STAYS_SECS * 1000);
}

function startCaption() {
  $("caption-user").textContent = "";
  $("caption-reply").textContent = "";
  captionText = "";
  $("welcome").hidden = true;
  $("caption").hidden = false;
}

function showWelcome() {
  $("caption").hidden = true;
  $("welcome").hidden = false;
}

let confirmTimer = null;

function showConfirm(prompt) {
  clearTimeout(confirmTimer);
  $("confirm").hidden = !prompt;
  showFace();
  if (!prompt) return;
  $("confirm-text").textContent = prompt;
  confirmTimer = setTimeout(() => {
    showConfirm(null);
    if (works.now?.status === "asking") showWork({ ...works.now, status: "stopped", result: "You didn't answer, so I left it." });
  }, CONFIRM_SHOWN_SECS * 1000);
}

/* Work mode: the chat stays, the cards make room, and a panel on the right shows each step.
   works holds the newest snapshot of each kind: what Jarvis does now, and the background job. */

const WORK_STATE = {
  running: "Working on it", asking: "I need your yes", done: "Done", failed: "That didn't work", stopped: "Stopped",
};
const STEP_STATE = { asking: "Waiting for your yes", stopped: "Not done", error: "Failed" };
const works = {};

const isOpen = (work) => work.status === "running" || work.status === "asking";

function showWork(work) {
  const isNew = works[work.kind]?.id !== work.id;
  works[work.kind] = work;
  renderWork();
  if (isNew || (work.status === "asking" && $("work").hidden)) setWorkMode(true);
}

/* startViewTransition lets the browser glide from one layout to the other. */
function setWorkMode(on) {
  if ($("work").hidden === !on) return;
  const change = () => {
    $("work").hidden = !on;
    document.body.classList.toggle("working", on);
    (on ? $("work") : document.body).append($("confirm"));
    renderWork();
    drawWires();
  };
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.startViewTransition(change);
  } else change();
}

/* The next message after everything is finished goes back to the plain chat. */
function leaveFinishedWork() {
  if (!Object.values(works).some(isOpen)) setWorkMode(false);
  else if (works.now && !isOpen(works.now)) {
    delete works.now;
    renderWork();
  }
}

function renderWork() {
  const list = Object.values(works).sort((a, b) => b.started - a.started);
  if (!list.length) return;
  const shown = list.find((work) => work.status === "asking") || list.find(isOpen) || list[0];
  $("work-state").textContent = WORK_STATE[shown.status];
  $("work").dataset.status = shown.status;
  $("work-button").hidden = !$("work").hidden;
  $("work-button").classList.toggle("live", isOpen(shown));
  $("bar-work").textContent = WORK_STATE[shown.status].toLowerCase();
  $("work-list").replaceChildren(...[shown, ...list.filter((work) => work !== shown)].map(workCard));
  $("work-list").querySelector(".step.asking, .step.running")?.scrollIntoView({ block: "nearest" });
}

function workCard(work) {
  const card = element("section", `work-card ${work.status}`);
  card.append(element("p", "work-kind", work.kind === "background" ? "In the background" : "You asked"),
    element("p", "work-goal", work.goal));
  const steps = element("ol", "steps");
  steps.append(...work.steps.map(stepRow));
  if (work.status === "running" && !work.steps.some((step) => step.status === "running")) {
    steps.append(stepRow({ title: work.steps.length ? "Working out what's next" : "Planning the job", detail: "", status: "running" }));
  }
  card.append(steps);
  if (work.result && work.status !== "running") {
    const result = element("div", "work-result bubble");
    renderReply(result, work.result);
    card.append(result);
  }
  if (work.status === "running") card.append(workButton("Stop", () => stopWork(work)));
  else if (!isOpen(work)) card.append(element("p", "note", finishedNote(work)));
  return card;
}

function stepRow(step) {
  const row = element("li", `step ${step.status}`);
  const head = element("div", "step-head");
  head.append(element("b", "", step.title));
  if (step.secs != null) head.append(element("span", "step-time", `${step.secs.toFixed(1)} s`));
  row.append(head);
  const detail = [STEP_STATE[step.status], step.detail].filter(Boolean).join(" · ");
  if (detail) row.append(element("span", "step-detail", detail));
  return row;
}

function finishedNote(work) {
  const done = work.steps.filter((step) => step.status === "ok").length;
  const secs = Math.round(work.secs);
  const time = secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min ${secs % 60} s`;
  return `${done} of ${work.steps.length} steps done in ${time}`;
}

function workButton(text, action) {
  const button = element("button", "secondary", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function stopWork(work) {
  if (work.kind === "background") window.pywebview.api.cancel_task();
  else window.pywebview.api.send_text("stop");
}

function answerConfirm(answer) {
  showConfirm(null);
  window.pywebview.api.send_text(answer);
}

function setLevel(dbfs) {
  const level = dbfs === null ? 0 : Math.min(1, Math.max(0, (dbfs + 60) / 35));
  document.body.style.setProperty("--level", level.toFixed(2));
}

function setMuted(value) {
  muted = value;
  $("mute-button").classList.toggle("muted", muted);
  $("mute-button").title = muted ? "Unmute microphone" : "Mute microphone";
  setStatus(lastStatus);
}

function greet() {
  const hour = new Date().getHours();
  $("greeting").textContent = hour < 5 ? "Up late?" : hour < 12 ? "Good morning"
    : hour < 18 ? "Good afternoon" : "Good evening";
}

function showBanner(message) {
  $("banner").textContent = message;
  $("banner").hidden = false;
}

function hideBanner() {
  $("banner").hidden = true;
}

function scrollDown() {
  $("chat").scrollTop = $("chat").scrollHeight;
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

function addMessage(kind, text, date = new Date()) {
  $("chat-empty")?.remove();
  const message = element("div", `message ${kind}`);
  const bubble = element("div", "bubble");
  message.raw = text;
  if (kind === "jarvis") renderReply(bubble, text);
  else bubble.textContent = text;
  message.append(bubble);
  const meta = element("div", "meta");
  meta.append(element("span", "", timeLabel(date)));
  message.append(meta);
  $("chat").appendChild(message);
  scrollDown();
  return message;
}

function addUserMessage(text) {
  if (!text) return;
  currentReply = null;
  askedJustNow = true;
  addMessage("user", text);
  leaveFinishedWork();
  startCaption();
  $("caption-user").textContent = text;
}

function addReplyText(text) {
  if (!currentReply) {
    currentReply = addMessage("jarvis", "");
    if (!askedJustNow) startCaption();
    askedJustNow = false;
  }
  currentReply.raw += text;
  renderReply(currentReply.querySelector(".bubble"), currentReply.raw);
  captionText += text;
  renderReply($("caption-reply"), captionText);
  $("caption").classList.remove("waiting");
  $("caption-reply").scrollTop = $("caption-reply").scrollHeight;
  scrollDown();
}

function renderReply(box, text) {
  box.replaceChildren();
  let list = null;
  for (const line of text.split("\n")) {
    const item = line.match(/^\s*(?:[-*•]|(\d+)\.)\s+(.*)$/);
    if (item) {
      const tag = item[1] ? "ol" : "ul";
      if (list?.localName !== tag) {
        list = element(tag);
        if (item[1]) list.start = Number(item[1]);
        box.append(list);
      }
      list.append(addInline(element("li"), item[2]));
      continue;
    }
    list = null;
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    box.append(addInline(element("p", heading ? "heading" : ""), heading ? heading[1] : line));
  }
}

function addInline(node, text) {
  for (const part of text.split(/(\*\*[^*]+\*\*|`[^`]+`)/)) {
    if (/^\*\*[^*]+\*\*$/.test(part)) node.append(element("strong", "", part.slice(2, -2)));
    else if (/^`[^`]+`$/.test(part)) node.append(element("code", "", part.slice(1, -1)));
    else if (part) node.append(part);
  }
  return node;
}

function showHistory(history) {
  if (!history.length) return;
  for (const item of history) {
    const message = addMessage(item.role === "user" ? "user" : "jarvis", item.text, new Date(item.ts * 1000));
    message.classList.add("earlier");
  }
  $("chat").insertBefore(element("div", "divider", "Earlier"), $("chat").firstChild);
  $("chat").append(element("div", "divider", "Now"));
  scrollDown();
}

function sendTyped(event) {
  event.preventDefault();
  const text = $("ask-input").value.trim();
  if (!text || $("ask-input").disabled) return;
  $("ask-input").value = "";
  hideBanner();
  window.pywebview.api.send_text(text);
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
  const chip = element("div", "glance-chip");
  const mark = element("span", "glance-icon");
  mark.innerHTML = ICONS[icon];
  chip.append(mark, element("span", "glance-text", text));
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
    row.append(element("span", "glance-time", when));
    const cancel = element("button", "", "×");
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
  box.append(element("b", "", `${weather.temp}°`), element("span", "", weather.now));
}

function line(strong, soft, time) {
  const row = element("span", "line");
  if (time) row.append(element("span", "time", time));
  row.append(element("b", "", strong));
  if (soft) row.append(element("span", "", soft));
  return row;
}

function fillTile(name, count, rows, empty) {
  $(`${name}-count`).textContent = count || "";
  $(`${name}-body`).replaceChildren(...(rows.length ? rows : [element("span", "tile-note", empty)]));
}

function renderTiles(data) {
  const emails = data.google?.emails || [];
  fillTile("mail", emails.length ? `${emails.length} new` : "",
    emails.slice(0, 3).map((email) => line(email.sender, email.subject)),
    data.google ? "No new email." : "Not connected. Set up Google in the settings.");
  document.body.style.setProperty("--spark", emails.length ? SPARK_AT_MAIL : SPARK_AT_REST);

  const events = data.google?.events || [];
  fillTile("today", new Date().toLocaleDateString([], { weekday: "short", day: "numeric" }),
    events.slice(0, 3).map((event) => line(event.title, "", event.time)),
    data.google ? "Nothing planned today." : "Not connected. Set up Google in the settings.");

  fillTile("files", "",
    data.files.map((file) => line(file.name, shortTimeLabel(new Date(file.changed * 1000)))),
    "No files read yet. Turn on “search inside files” in the settings.");

  const known = element("span", "tile-big");
  known.append(element("b", "", data.memory.count),
    element("span", "", data.memory.count === 1 ? "thing I know about you" : "things I know about you"));
  fillTile("memory", "",
    data.memory.count ? [known, element("span", "tile-note", data.memory.newest)] : [],
    "Nothing yet. Say “remember that…”");

  fillTile("job", data.task ? TASK_STATUS[data.task.status] || data.task.status : "",
    data.task ? [element("span", "tile-note", data.task.goal)] : [],
    "No job running. Say “in the background, research…”");

  fillTile("notes", data.note_count || "",
    [...data.notes].reverse().slice(0, 3).map((note) => line(note.text, shortTimeLabel(new Date(note.ts * 1000)))),
    "No notes. Say “note: buy milk”.");
}

function drawWires() {
  const home = $("home").getBoundingClientRect();
  const moon = $("talk").getBoundingClientRect();
  const centreX = moon.left - home.left + moon.width / 2;
  const centreY = moon.top - home.top + moon.height / 2;
  let lines = "";
  for (const [name, angle] of Object.entries(WIRE_ANGLES)) {
    const tile = $(`${name}-card`).getBoundingClientRect();
    if (!tile.width) continue;
    const fromX = (tile.left < moon.left ? tile.right : tile.left) - home.left;
    const fromY = tile.top - home.top + tile.height / 2;
    const toX = centreX + moon.width * RIM_RADIUS * Math.cos((angle * Math.PI) / 180);
    const toY = centreY + moon.width * RIM_RADIUS * Math.sin((angle * Math.PI) / 180);
    const middle = (fromX + toX) / 2;
    lines += `<path class="c-${name}" d="M${fromX} ${fromY}C${middle} ${fromY} ${middle} ${toY} ${toX} ${toY}"/>`
      + `<circle class="c-${name}" cx="${toX}" cy="${toY}" r="3.5"/>`;
  }
  $("wires").innerHTML = lines;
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
  renderTiles(data);
  renderBar(data.today, data.setup);
}

let dailyLimit = 0;

function renderBar(today, setup) {
  dailyLimit = today.limit;
  const problems = today.problems;
  $("bar-problems").textContent = problems ? `${problems} ${problems === 1 ? "problem" : "problems"} today` : "";
  $("bar-problems").classList.toggle("bad", problems > 0);
  const used = today.limit && today.spent ? today.spent.dollars / today.limit : 0;
  $("bar-spent").textContent = (today.spent ? groupCost(today.spent) : "$0") + (today.limit ? ` of ${money(today.limit)}` : "");
  $("bar-spent").classList.toggle("warn", used >= 0.8 && used < 1);
  $("bar-spent").classList.toggle("bad", used >= 1);
  renderSetup(setup);
}

function renderSetup(setup) {
  $("setup-button").hidden = $("setup-card").hidden = !setup.length;
  $("bar-setup").textContent = `${setup.length} to set up`;
  $("setup-items").replaceChildren(...setup.map((item) => {
    const button = element("button", "secondary small", item.text);
    button.addEventListener("click", () => {
      $(`plugin-${item.plugin}`)?.scrollIntoView({ block: "center" });
      $(`plugin-${item.plugin}`)?.querySelector("input[type=text], input[type=password]")?.focus();
    });
    return button;
  }));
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
  $("kokoro-voice-row").hidden = $("tts").value !== "kokoro";
}

function fillSettings() {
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
  fillBarPicks();
  setStatus(lastStatus);
  closePanels();
}

function openPanel(id) {
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = panel.id !== id));
  $("scrim").hidden = false;
}

function closePanels() {
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = true));
  $("scrim").hidden = true;
}

function openTranscript() {
  openPanel("transcript");
  scrollDown();
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function openSettings() {
  openPanel("settings");
  renderCorrections(await window.pywebview.api.corrections());
  renderProviders(await window.pywebview.api.providers());
  renderMemories(await window.pywebview.api.memories());
  renderPlugins(await window.pywebview.api.plugins());
  renderMcpServers(await window.pywebview.api.mcp_servers());
}

function renderMcpServers(servers) {
  $("mcp-servers").innerHTML = "";
  for (const server of servers) $("mcp-servers").appendChild(mcpCard(server));
}

function mcpCard(server) {
  const card = element("div", "card plugin");
  const top = element("div", "plugin-top");
  const badge = element("span", `badge ${server.status}`, STATUS_NAMES[server.status] || server.status);
  top.append(element("span", "plugin-name", server.title), badge);
  const toggle = switchInput(server.enabled, async (checked) => {
    badge.textContent = checked ? "Starting…" : "Stopping…";
    const result = await window.pywebview.api.set_mcp_enabled(server.name, checked);
    renderMcpServers(result.servers);
  });
  toggle.title = "Turn on or off";
  top.append(toggle);
  card.append(top, element("p", "plugin-description", server.description));
  if (server.error) card.append(element("p", "plugin-problem", server.error));
  if (server.tools.length) {
    card.append(element("p", "plugin-description", `Tools: ${server.tools.join(", ")}`));
  }
  return card;
}

function renderMemories(memories) {
  $("memories").innerHTML = "";
  if (!memories.length) {
    $("memories").append(element("li", "note", "Nothing saved yet."));
    return;
  }
  for (const memory of memories) {
    const item = element("li", "memory");
    item.append(element("span", "memory-text", memory.text));
    const forget = element("button", "memory-forget", "×");
    forget.title = "Forget";
    forget.setAttribute("aria-label", `Forget ${memory.text}`);
    forget.addEventListener("click", async () => {
      renderMemories(await window.pywebview.api.forget_memory(memory.id));
    });
    item.append(forget);
    $("memories").append(item);
  }
}

function renderPlugins(plugins) {
  $("plugins").innerHTML = "";
  for (const plugin of plugins) $("plugins").appendChild(pluginCard(plugin));
}

function switchInput(checked, onChange) {
  const wrapper = element("span", "switch");
  const input = element("input");
  input.type = "checkbox";
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  wrapper.append(input, element("span", "track"));
  return wrapper;
}

function pluginCard(plugin) {
  const card = element("div", "card plugin");
  card.id = `plugin-${plugin.name}`;
  const top = element("div", "plugin-top");
  top.append(element("span", "plugin-name", plugin.name));
  if (plugin.version) top.append(element("span", "plugin-version", `v${plugin.version}`));
  top.append(element("span", `badge ${plugin.status}`, STATUS_NAMES[plugin.status] || plugin.status));
  if (plugin.enabled !== undefined) {
    const toggle = switchInput(plugin.enabled, async (checked) => {
      const result = await window.pywebview.api.set_plugin_enabled(plugin.name, checked);
      renderPlugins(result.plugins);
    });
    toggle.title = "Turn on or off";
    top.append(toggle);
  }
  card.append(top);
  if (plugin.description) card.append(element("p", "plugin-description", plugin.description));
  if (plugin.error) card.append(element("p", "plugin-problem", plugin.error));
  if (plugin.permissions?.length) {
    card.append(element("p", "plugin-description", `Permissions: ${plugin.permissions.join(", ")}`));
  }
  for (const field of plugin.settings || []) card.append(settingField(plugin.name, field));
  return card;
}

function settingField(pluginName, field) {
  const label = element("label", field.type === "boolean" ? "checkbox" : "", field.title);
  let input;
  if (field.enum) {
    input = element("select");
    fillSelect(input, field.enum.map((value) => [value, value]), field.value);
  } else {
    input = element("input");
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
  const error = element("span", "field-error");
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
    const cell = element("td", "empty-row", "Nothing yet");
    cell.colSpan = 5;
    body.append(element("tr"));
    body.lastChild.append(cell);
  }
  for (const cells of rows) {
    const row = element("tr");
    for (const [text, className] of cells) row.append(element("td", className, text));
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
    task.append(element("p", "note", "None today. Say \"in the background, research…\" to start one."));
  } else {
    const head = element("div", "row");
    head.append(element("span", `task-status ${data.task.status}`,
      `${TASK_STATUS[data.task.status] || data.task.status} · started ${clock(data.task.started)}`));
    if (data.task.status === "running") {
      const cancel = element("button", "secondary small", "Cancel");
      cancel.addEventListener("click", async () => {
        renderAutomation(await window.pywebview.api.cancel_task());
      });
      head.append(cancel);
    }
    task.append(head, element("p", "task-goal", data.task.goal));
    if (data.task.result) task.append(element("p", "note task-result", data.task.result));
  }

  $("quiet-card").hidden = !data.quiet.available;
  $("quiet-switch").checked = data.quiet.on;
  $("quiet-note").textContent = !data.quiet.on
    ? "Jarvis may speak up about meetings, email and rain."
    : data.quiet.until
      ? `Quiet until ${clock(data.quiet.until)}. Timers still ring.`
      : "Quiet until you turn it off. Timers still ring.";

  $("routines").innerHTML = "";
  $("routine-message").textContent = data.message || "";
  if (!data.routines.length) {
    $("routines").append(element("li", "note",
      "None yet. Say \"when I say work mode, open VS Code and play music\"."));
  }
  for (const routine of data.routines) {
    const item = element("li", "memory");
    const text = element("div", "routine-text");
    text.append(element("div", "routine-name", routine.name),
      element("div", "routine-steps", routine.steps.join(" → ")));
    const run = element("button", "secondary small", "Run");
    run.addEventListener("click", async () => {
      run.disabled = true;
      renderAutomation(await window.pywebview.api.run_routine(routine.name));
    });
    const remove = element("button", "memory-forget", "×");
    remove.title = "Delete";
    remove.setAttribute("aria-label", `Delete routine ${routine.name}`);
    remove.addEventListener("click", async () => {
      renderAutomation(await window.pywebview.api.delete_routine(routine.name));
    });
    item.append(text, run, remove);
    $("routines").append(item);
  }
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
    ? `Averages over the last ${avg.turns} answers, counted from when you release the talk key.`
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

const HOW = { key: "Talk key", voice: "Voice", typed: "Typed", jarvis: "Jarvis on its own" };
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
  const row = element("div", "turn-detail");
  row.append(element("span", "turn-label", label), element("span", className || "", value));
  return row;
}

function teachForm(turn) {
  const form = element("form", "teach");
  form.autocomplete = "off";
  const line = element("div", "inline-form");
  const input = element("input");
  input.type = "text";
  input.value = turn.text;
  input.setAttribute("aria-label", "What you really said");
  const button = element("button", "secondary small", "Teach");
  button.type = "submit";
  const note = element("p", "note", "Heard wrong? Change the words to what you really said.");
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
    const item = element("li", "memory");
    const forget = element("button", "memory-forget", "×");
    forget.title = "Forget";
    forget.setAttribute("aria-label", `Forget ${correction.heard}`);
    forget.addEventListener("click", async () => {
      renderCorrections(await window.pywebview.api.forget_correction(correction.heard));
    });
    item.append(element("span", "memory-text", correctionText(correction)), forget);
    return item;
  }));
  if (!corrections.length) $("corrections").append(element("li", "note", "Nothing yet."));
}

function turnCard(turn) {
  const card = element("details", "turn");
  card.classList.toggle("bad", turn.problems.length > 0);
  const head = element("summary");
  head.append(element("span", "turn-time", `${timeLabel(new Date(turn.ts * 1000))} · ${HOW[turn.how] || turn.how}`),
    element("span", "turn-said", turn.text || "(no words understood)"),
    element("span", "turn-reply", turn.reply || "(no answer)"));
  if (turn.problems.length) {
    const kinds = element("span", "turn-kinds");
    for (const problem of turn.problems) kinds.append(element("span", "badge failed", problem.kind));
    head.append(kinds);
  }
  card.append(head);

  const body = element("div", "turn-body");
  for (const problem of turn.problems) body.append(element("p", "plugin-problem", `${problem.kind}: ${problem.text}`));
  const audio = element("div", "turn-audio");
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
  const button = element("button", "secondary small", "Play");
  button.addEventListener("click", () => {
    if (player.paused) player.play();
    else player.pause();
  });
  player.addEventListener("play", () => (button.textContent = "Pause"));
  player.addEventListener("pause", () => (button.textContent = "Play"));
  const wave = element("div", "wave");
  for (const peak of recording.peaks) {
    const bar = element("i");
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
  const button = element("button", "filter", text);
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

async function openTalkLog() {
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
  const row = element("div", "bar-row");
  const top = element("div", "bar-top");
  top.append(element("span", "bar-name", name), element("b", "", value));
  const track = element("div", "bar-track");
  const fill = element("i");
  fill.style.width = `${share * 100}%`;
  track.append(fill);
  row.append(top, track, element("span", "note", note));
  return row;
}

function renderBars(box, groups, name = (group) => group.name) {
  const most = Math.max(...groups.map((group) => group.dollars), 0);
  box.replaceChildren(...groups.map((group) => barRow(name(group), groupCost(group),
    most ? group.dollars / most : 0,
    `${group.calls} ${group.calls === 1 ? "call" : "calls"} · ${tokens(group.tokens_in)} tokens in, ${tokens(group.tokens_out)} out`)));
  if (!groups.length) box.append(element("p", "note", "Nothing in this period."));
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
    const item = element("li", "memory");
    const text = element("div", "routine-text");
    const note = element("div", "routine-steps", provider.price_in == null
      ? `${provider.model} · no price filled in`
      : `${provider.model} · $${provider.price_in} in, $${provider.price_out} out per 1M tokens`);
    text.append(element("div", "provider-name", provider.name), note);
    const test = element("button", "secondary small", "Test");
    test.addEventListener("click", async () => {
      test.disabled = true;
      note.textContent = "Asking it something…";
      const result = await window.pywebview.api.test_provider(provider.id);
      note.textContent = result.message;
      note.classList.toggle("bad-text", !result.ok);
      test.disabled = false;
    });
    const remove = element("button", "memory-forget", "×");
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
new ResizeObserver(drawWires).observe($("home"));
document.querySelectorAll(".tile").forEach((tile) => {
  tile.addEventListener("click", () => {
    hideBanner();
    window.pywebview.api.send_text(tile.dataset.ask);
  });
});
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
$("setup-button").addEventListener("click", async () => {
  await openSettings();
  $("setup-card").scrollIntoView({ block: "center" });
});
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
$("transcript-button").addEventListener("click", openTranscript);
$("transcript-close").addEventListener("click", closePanels);
$("work-close").addEventListener("click", () => setWorkMode(false));
$("work-button").addEventListener("click", () => setWorkMode(true));
$("confirm-yes").addEventListener("click", () => answerConfirm("yes"));
$("confirm-no").addEventListener("click", () => answerConfirm("no"));
$("mute-button").addEventListener("click", () => window.pywebview.api.toggle_mute());
$("settings-close").addEventListener("click", closePanels);
$("scrim").addEventListener("click", closePanels);
document.querySelectorAll(".suggestion").forEach((button) => {
  button.addEventListener("click", () => {
    hideBanner();
    window.pywebview.api.send_text(button.textContent);
  });
});
$("settings-save").addEventListener("click", saveSettings);
$("ask").addEventListener("submit", sendTyped);
$("start-with-windows").addEventListener("change", async (event) => {
  event.target.checked = await window.pywebview.api.set_start_with_windows(event.target.checked);
});
$("language").addEventListener("change", () => {
  fillSttOptions($("language").value, $("stt").value);
  fillTtsOptions($("language").value, $("tts").value);
});
$("tts").addEventListener("change", showKokoroVoice);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closePanels();
});
greet();
tickClock();
setInterval(tickClock, 1000);

window.addEventListener("pywebviewready", async () => {
  state = await window.pywebview.api.ready();
  showHistory(state.history);
  fillSettings();
  renderProviders(await window.pywebview.api.providers());
  refreshDashboard();
  setInterval(refreshDashboard, 30000);
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
  }
});
