// Plain words for what the engine reports. Never claimed from an animation or the time.
const STATUS_TEXT = {
  loading: "Starting up…",
  idle: "Mic ready",
  listening: "Listening",
  thinking: "Working",
  speaking: "Speaking",
  error: "Needs attention",
  muted: "Microphone muted",
};
const APPROVAL_TEXT = "Waiting for your approval";
// The window's half of core/failures.py REASONS: which codes offer "Ask again" (a temporary
// problem) or "Open Connect". tests/test_desktop_states.py keeps these lists in step.
const RETRY_REASONS = ["rate_limited", "timeout", "offline", "service_down", "bad_answer", "stale"];
const CONNECT_REASONS = ["not_set_up", "sign_in_needed", "sign_in_cancelled", "permission_denied", "no_location"];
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
      if (lastStatus === "loading" && event.value === "idle") {
        refreshDashboard();
        showUnseenUpdate();
      }
      if (event.value === "listening" && lastStatus !== "listening") beginTurn(true);
      setStatus(event.value);
      if (event.value === "idle") $("broken").hidden = true;
    }
    else if (event.type === "privacy") showPrivacy(event.enabled);
    else if (event.type === "hearing") { if (!event.dictate && lastStatus === "listening") showHearing(event.text); }
    else if (event.type === "overheard") $("announcer").textContent = "That didn't sound like you, so I left it.";
    else if (event.type === "dictated") { if (!$("settings").hidden) prefs("dictated").then(renderDictated); }
    else if (event.type === "user") {
      endHearing();
      document.body.classList.remove("understanding");
      addUserMessage(event.text, event.spoken, event.channel);
      heardWords(event);
      guideHeard(event.text);
    }
    else if (event.type === "assistant") {
      addReplyText(event.text);
      stageSay("jarvis", event.text);
    }
    else if (event.type === "sources") showSources(event.sources);
    else if (event.type === "found_files") foundFiles = event.files;
    else if (event.type === "ask_about_picture") askAboutPicture();
    else if (event.type === "memories_used") showMemoriesUsed(event.memories);
    else if (event.type === "mode") {
      state.settings = event.settings;
      fillAlerts();
      if (!$("settings").hidden) prefs("modes").then(renderModes);
    }
    else if (event.type === "assistant_end") {
      talkLogChanged();
      if (event.cost && currentReply) showCost(currentReply, event.cost, event.why);
      stageWho = "";
      keepStageLine();
      finishAnswer(currentReply);
      showFoundFiles();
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
    else if (event.type === "audio_profile") {
      const badge = $("stage-audio");
      if (badge) {
        badge.textContent = event.speakers ? "Speakers" : "Headphones";
        badge.title = event.pair || "";
        badge.hidden = !event.pair;
      }
    }
    else if (event.type === "level") setLevel(event.value);
    else if (event.type === "error") showError(event);
    else if (event.type === "broken") showBroken(event.message);
    else if (event.type === "muted") setMuted(event.value);
    else if (event.type === "confirm") showConfirm(event.prompt, event.preview);
    else if (event.type === "approvals") showApprovals(event.approvals);
    else if (event.type === "undo") setUndo(event);
    else if (event.type === "speech_failed") showSpeechFailed(event);
    else if (event.type === "replay_gone") {
      document.querySelector(".say-again")?.remove();
      if (outcome?.kind === "incomplete" && outcome.replay) setOutcome({...outcome, action: null, replay: false});
    }
    else if (event.type === "work") {
      const work = event.work;
      if (stageOn && !workCards[work.id] && isOpen(work) &&
          !(work.kind === "background" && state?.private) &&
          !document.body.matches(".board-open, .menu-open, .waking") && $("scrim").hidden) {
        openDrawer("chat");
      }
      showWork(work);
    }
    else if (event.type === "board") showBoard(event.board);
    else if (event.type === "media") showMedia(event);
    else if (event.type === "board_focus") focusCard(event.index);
    else if (event.type === "stage") setStage(event.on);
    else if (event.type === "open_mini_chat") {
      closePanels();
      if (!$("board").hidden) closeBoard();
      showHome(false);
      if (stageOn) {
        openDrawer("chat");
        document.dispatchEvent(new Event("mini-return"));
      }
      scrollDown();
    }
    else if (event.type === "wakeup") showWakeup(event);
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
  if (understanding) requestAnimationFrame(() => window.pywebview?.api?.mark?.("ack"));
  lastStatus = value;
  if (value === "idle" || value === "speaking") endHearing();
  const shown = muted && value === "idle" ? "muted" : value;
  if (document.body.dataset.state !== shown && stageOn && document.body.dataset.graphics === "full") flicker();
  document.body.dataset.state = shown;
  refreshStageActivity();
  stayAwake();
  const wakeWord = state?.settings.listen_mode === "wake_word";
  const hint = shown === "idle" && talkingFreely ? FREE_TALK_HINT
    : shown === "idle" && wakeWord ? WAKE_WORD_HINT
      : shown === "listening" && !held ? "" : HINTS[shown] || "";
  if ($("hint").dataset.shown !== hint) $("hint").innerHTML = $("hint").dataset.shown = hint;
  $("talk").disabled = $("talk-freely").disabled = muted || cannotAsk();
  showAskBox();
  document.querySelectorAll(".offer, .idea, .confirm-card button").forEach((button) => (button.disabled = cannotAsk()));
  decorateConfirm();
  showFace();
  showHeadline();
  if (value === "listening") hideBanner();
  else setLevel(null);
  const waiting = value === "thinking" && works.now?.status !== "working";
  if (waiting) addToChat($("thinking"), false);
  $("thinking").hidden = !waiting;
  if (value !== "idle") usedAt = Date.now();
}

const cannotAsk = () => lastStatus === "loading" || lastStatus === "error";

/* One short label for the state, the same on the big screen, in the headline and for a screen
   reader. A waiting yes comes first, then what the engine does, then how the last turn ended. */
function stateLabel() {
  const shown = document.body.dataset.state;
  if (shown === "loading" || shown === "error") return STATUS_TEXT[shown];
  if (!$("confirm").hidden) return $("confirm").dataset.expired ? "Approval expired" : APPROVAL_TEXT;
  if (shown !== "idle") return STATUS_TEXT[shown] || shown;
  return outcome ? outcome.label : STATUS_TEXT.idle;
}

/* The big words next to the eclipse: what Jarvis is doing, or a greeting on the start page. */
function showHeadline() {
  const shown = document.body.dataset.state;
  const running = works.now?.status === "working" && shown !== "listening";
  $("headline").textContent = !$("confirm").hidden ? stateLabel()
    : running ? "Working on it"
      : shown !== "idle" || (outcome && outcome.kind !== "failed") ? stateLabel()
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
    const waking = document.body.classList.contains("waking");
    if (["idle", "muted"].includes(document.body.dataset.state) && !waking) document.body.classList.add("resting");
  }, REST_AFTER_SECS * 1000);
}
let lastWakePointer = 0;
document.addEventListener("pointermove", () => {
  if (!document.body.classList.contains("resting")) return;
  const now = performance.now();
  if (now - lastWakePointer > 400) {
    lastWakePointer = now;
    stayAwake();
  }
}, { passive: true });

function blink() {
  if (stageOn || document.hidden || !document.body.classList.contains("resting")) return;
  document.body.classList.add("blink");
  setTimeout(() => document.body.classList.remove("blink"), 160);
}

/* A risky action waits for a yes: the card stands at the end of the conversation. */
function showConfirm(prompt, preview = "") {
  if (prompt) document.dispatchEvent(new Event("command-dismiss"));
  if (prompt && $("signal-panel").matches(":popover-open")) $("signal-panel").hidePopover();
  if (prompt && $("result-studio").open) $("result-studio").close();
  delete $("confirm").dataset.review;
  $("confirm").hidden = !prompt;
  refreshStageActivity();
  showFace();
  showHeadline();
  if (!prompt) return;
  $("confirm").dataset.prompt = prompt.trim();
  $("confirm-preview").textContent = preview;
  $("confirm-preview").hidden = !preview;
  $("confirm-text").textContent = prompt.replace(/ Say yes or no\.$/, "");
  decorateConfirm();
  const last = lastMessage("jarvis");
  if (last?.raw.trim() === prompt.trim()) last.remove();
  currentReply = null;
  closePanels();
  addToChat($("confirm"));
  if (stageOn) openDrawer("chat");
}

/* Work: the steps of what Jarvis does now stand under the request, a background job gets a
   card. works holds the newest snapshot of each kind, workCards the card of every work. */

const STEP_STATE = { asking: "Waiting for your yes", stopped: "Not done", unknown: "May have run", error: "Failed" };
const works = {};
const workCards = {};
const backgroundJobs = new Map();

const isOpen = (work) => OPEN_STATUSES.includes(work?.status);

// Keep the selection by ID. Work snapshots replace objects and arrive out of order across jobs.
let selectedTaskId = null;

function taskProgress(work) {
  const planned = work.plan?.length > 0;
  const items = planned ? work.plan : work.steps;
  const completed = items.filter(item => planned ? item.done : item.status === "ok").length;
  return {completed, total: items.length, planned};
}

function renderTaskPicker(live) {
  const panel = $("task-picker");
  const owner = $("task-toggle");
  const focused = panel.contains(document.activeElement) ? document.activeElement.dataset.job : null;
  const jobs = [works.now, ...backgroundJobs.values()].filter(Boolean);
  const recent = jobs.filter(job => !isOpen(job)).sort((a,b) =>
    (b.started || 0) + (b.secs || 0) - (a.started || 0) - (a.secs || 0)).slice(0, 4);
  owner.hidden = !jobs.length;
  $("task-total").textContent = live.length || "";
  if (!jobs.length && panel.matches(":popover-open")) panel.hidePopover();
  const content = document.createDocumentFragment();
  const groups = [
    ["Needs you", live.filter(job => job.status === "needs_you")],
    ["In progress", live.filter(job => ["working", "verifying"].includes(job.status))],
    ["Waiting", live.filter(job => job.status === "waiting")],
    ["Queued", live.filter(job => job.status === "queued")],
    ["Recent", recent],
  ];
  let restore;
  for (const [name, group] of groups) {
    if (!group.length) continue;
    content.append(make("h3", "", name + " · " + group.length));
    for (const work of group) {
      const button = make("button", "task-choice");
      button.type = "button";
      button.dataset.job = work.id;
      button.setAttribute("aria-pressed", String(selectedTaskId === work.id));
      const step = work.steps.find(item => item.status === "running");
      const detail = work.status === "working" ? step?.title || work.step : "";
      const {completed, total, planned} = taskProgress(work);
      const meta = [detail || TASK_STATUS[work.status]];
      if (total) meta.push(planned ? completed + "/" + total + " planned" : some(completed, "step done", "steps done"));
      button.append(make("strong", "", work.goal || "Current request"), make("span", "", meta.join(" · ")));
      if (planned) {
        const meter = make("progress");
        meter.max = total;
        meter.value = completed;
        meter.setAttribute("aria-label", "Plan progress");
        button.append(meter);
      }
      button.onclick = () => {
        panel.hidePopover();
        showBackgroundWork(work.id);
      };
      if (focused === String(work.id)) restore = button;
      content.append(button);
    }
  }
  // Keep a pointer press or keyboard focus intact during identical status updates.
  if (content.childNodes.length === panel.childNodes.length &&
      [...content.childNodes].every((node, index) => node.isEqualNode(panel.childNodes[index]))) return;
  panel.replaceChildren(content);
  if (restore) restore.focus({preventScroll: true});
  else if (focused) owner.focus({preventScroll: true});
}

$("task-picker").addEventListener("beforetoggle", event => {
  if (event.newState !== "open") return;
  const x = $("task-toggle").getBoundingClientRect().left;
  $("task-picker").style.left = Math.max(12, Math.min(x, innerWidth - 392)) + "px";
});


function showWork(work) {
  if (work.kind === "background" && state?.private) return;
  // A late snapshot of an older request only updates its own card (work ids only grow).
  const older = work.kind === "now" && typeof work.id === "number" && typeof works.now?.id === "number" && work.id < works.now.id;
  if (older) {
    if (workCards[work.id]) {
      const card = workCard(work);
      replaceWorkCard(workCards[work.id], card);
      workCards[work.id] = card;
    }
    return;
  }
  const previous = work.kind === "background" ? backgroundJobs.get(work.id) : works.now;
  const finished = previous?.id === work.id && isOpen(previous) && !isOpen(work);
  works[work.kind] = work;
  const card = workCard(work);
  if (workCards[work.id]) {
    card.style.animation = "none";
    replaceWorkCard(workCards[work.id], card);
    if (card.isConnected && nearBottom() && !selectedTaskId) scrollDown();
  } else if (work.kind === "now") {
    addToChat(card);
    currentReply = null;
  } else {
    addToChat(card, false);
  }
  workCards[work.id] = card;
  if (work.kind === "background") {
    backgroundJobs.set(work.id, work);
    refreshAutomation().catch(console.warn);
    document.dispatchEvent(new CustomEvent("jobs-changed", {detail: {started: !previous && isOpen(work)}}));
  } else $("thinking").hidden = true;
  if (work.kind === "now") outcomeOfWork(work);
  if (finished || isOpen(work)) stageWorkChanged(finished ? work.status : "");
  else refreshStageActivity();
  renderRuns();
  showHeadline();
}

function workCard(work) {
  const card = make("section", `work-card ${work.kind} ${work.status}`);
  card.classList.toggle("selected-task", work.id === selectedTaskId);
  if (work.kind === "background") {
    const header = make("button", "task-header");
    header.type = "button";
    header.append(make("span", "work-kind", TASK_STATUS[work.status] || work.status),
      make("strong", "work-goal", work.goal));
    header.setAttribute("aria-pressed", String(selectedTaskId === work.id));
    header.onclick = () => {
      if (selectedTaskId === work.id) {
        selectedTaskId = null;
        card.classList.remove("selected-task");
        header.setAttribute("aria-pressed", "false");
        refreshStageActivity();
        card.scrollIntoView({block: "nearest"});
      } else showBackgroundWork(work.id);
    };
    card.append(header);
    if (work.plan?.length || work.counts?.steps || work.counts?.sources) card.append(jobGauges(work));
    if (work.plan?.length) card.append(planList(work.plan));
  }
  const steps = make("ol", "steps");
  steps.append(...work.steps.map(stepRow));
  if (work.status === "working" && !work.steps.some((step) => step.status === "running")) {
    steps.append(stepRow({ title: work.steps.length ? "Working out what's next" : "Planning the job", detail: "", status: "running" }));
  }
  card.append(steps);
  if (work.result && work.status !== "working") {
    const result = make("div", "work-result bubble");
    renderReply(result, work.result);
    card.append(result, resultButton(result, () => work.result));
  }
  if ((work.kind === "background" && isOpen(work)) ||
      (work.status === "working" && work.steps.length > 1)) {
    const stop = make("button", "secondary small stop-task", work.kind === "background" ? "Stop task" : "Stop");
    stop.setAttribute("aria-label", "Stop " + (work.goal || work.id));
    stop.type = "button";
    stop.addEventListener("click", () => stopWork(work));
    card.append(stop);
  } else if (!isOpen(work) && work.steps.length > 1) {
    card.append(make("p", "note", finishedNote(work)));
  }
  if (!isOpen(work) && work.counts?.cards) {
    card.append(smallButton("Show the report", () => window.pywebview.api.show_report(work.id)));
  }
  return card;
}

/* The background worker's own plan, as a checklist. */
function planList(plan) {
  const list = make("ul", "job-plan");
  for (const item of plan) list.append(make("li", item.done ? "done" : "", item.text));
  return list;
}

/* A background job's numbers: time so far, how far through its steps, cards and sources. */
function jobGauges(work) {
  const counts = work.counts || {};
  const gauges = make("div", "job-gauges");
  const head = make("div", "job-head");
  head.append(make("span", "job-state", TASK_STATUS[work.status] || work.status));
  const clock = make("span", "job-clock", clockText(isOpen(work) ? Date.now() / 1000 - work.started : work.secs));
  if (isOpen(work)) clock.dataset.started = work.started;
  head.append(clock);
  const {completed, total, planned} = taskProgress(work);
  const numbers = make("div", "job-numbers");
  gauges.append(head);
  if (total) {
    const label = planned ? completed + " of " + total + " planned steps complete"
      : completed + " completed · " + total + " recorded";
    gauges.append(make("div", "job-numbers", label));
    if (planned) {
      const meter = make("progress");
      meter.max = total;
      meter.value = completed;
      meter.setAttribute("aria-label", label);
      gauges.append(meter);
    }
  }
  if (counts.cards) numbers.append(make("span", "", some(counts.cards, "card", "cards")));
  if (counts.sources) numbers.append(make("span", "", some(counts.sources, "source", "sources")));
  if (numbers.children.length) gauges.append(numbers);
  if (isOpen(work) && counts.hands) {
    gauges.append(make("p", "job-hands", "Using your mouse and keyboard. Move the mouse, type or press Esc to take them back."));
  }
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

function stepRow(step, index) {
  const row = make("li", "step " + step.status);
  const sources = [];
  for (const source of step.sources || []) {
    let url;
    try { url = new URL(source.url); } catch { continue; }
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) continue;
    const link = make("button", "step-source");
    link.type = "button";
    link.title = url.href;
    link.append(make("b", "", source.title || url.hostname), make("span", "", url.hostname + " ↗"));
    link.onclick = () => window.pywebview.api.open_link(url.href);
    sources.push(link);
  }
  const detail = [STEP_STATE[step.status], step.detail].filter(Boolean).join(" · ");
  const expandable = detail || sources.length;
  const head = make(expandable ? "summary" : "div", "step-head");
  head.append(make("b", "", step.title));
  if (sources.length) head.append(make("span", "source-total", some(sources.length, "source", "sources")));
  if (step.secs >= 0.1) head.append(make("span", "step-time", step.secs.toFixed(1) + " s"));
  if (!expandable) {
    row.append(head);
    return row;
  }
  const details = make("details");
  details.dataset.step = step.id ?? index;
  details.open = ["asking", "error", "running", "stopped", "unknown"].includes(step.status);
  details.append(head);
  if (detail) details.append(make("p", "step-detail", detail));
  details.append(...sources);
  row.append(details);
  return row;
}

function replaceWorkCard(previous, card) {
  // Preserve disclosure choices and keyboard focus when an unrelated step changes.
  const oldSteps = new Map(Array.from(previous.querySelectorAll("details"), item => [item.dataset.step, item]));
  const focused = document.activeElement;
  let restore;
  for (const item of card.querySelectorAll("details")) {
    const old = oldSteps.get(item.dataset.step);
    if (!old) continue;
    if (!item.closest(".asking,.error,.stopped,.unknown") || item.parentNode.className === old.parentNode.className) {
      item.open = old.open;
    }
    if (old.contains(focused)) {
      restore = [...item.querySelectorAll("button")].find(link => link.title === focused.title) ||
        item.querySelector("summary");
    }
  }
  if (previous.contains(focused) && focused.matches(".stop-task")) restore = card.querySelector(".stop-task");
  if (previous.contains(focused) && focused.matches(".task-header")) restore = card.querySelector(".task-header");
  previous.replaceWith(card);
  if (restore) restore.focus({preventScroll: true});
}


function finishedNote(work) {
  const done = work.steps.filter((step) => step.status === "ok").length;
  const secs = Math.round(work.secs);
  const time = secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min ${secs % 60} s`;
  return `${done} of ${work.steps.length} steps done in ${time}`;
}

function stopWork(work) {
  if (work.kind === "background") {
    if (work.id && isOpen(backgroundJobs.get(work.id))) window.pywebview.api.cancel_task(work.id);
  } else if (works.now?.id === work.id && isOpen(works.now)) window.pywebview.api.send_text("stop");
}

function answerConfirm(answer) {
  if ($("confirm").dataset.expired) return;
  const review = $("confirm").dataset.review;
  showConfirm(null);
  if (review) return answerApproval(review, answer === "yes");
  const newest = approvalList.at(-1);
  if (newest) answerApproval(newest.id, answer === "yes");
  else {
    if (answer === "yes") document.dispatchEvent(new Event("approval-given"));
    window.pywebview.api.answer_button(answer);
  }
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
  const jobs = [...backgroundJobs.values()].reverse();
  if (jobs.length && !state?.private && !document.body.classList.contains("desk-open")) {
    rows.push(make("p", "runs-label", "In the background"));
    for (const {goal, status, id} of [...jobs.filter(isOpen), ...jobs.filter(j => !isOpen(j)).slice(0, 3)]) {
      rows.push(runRow(goal, status, TASK_STATUS[status] || status, () => showBackgroundWork(id)));
    }
  }
  let day = null;
  for (const item of conversations) {
    const group = item.pinned ? "Pinned" : dayLabel(new Date(item.ts * 1000));
    if (group !== day) {
      day = group;
      rows.push(make("p", "runs-label", day));
    }
    const live = item.id === openId;
    const row = conversationRow(item, live);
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
  const found = await chatTool("find", query) || [];
  if (query !== $("find").value.trim()) return;
  $("runs").replaceChildren(...found.map((item) => foundRow(item, query)));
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
    if (!messages.length || state?.private) return;
    clearChat(id);
    for (const item of messages) addHistoryMessage(item);
  } else {
    window.pywebview.api.open_conversation(id);
  }
  showHome(false);
  scrollDown();
  renderRuns();
  if (sentence) markFound([...$("chat").querySelectorAll(".message")].find((message) => message.raw === sentence));
}

function markFound(node) {
  if (!node) return;
  node.scrollIntoView({ block: "start" });
  node.classList.add("found");
}

function showBackgroundWork(id) {
  if (!workCards[id]) return;
  workCards[selectedTaskId]?.classList.remove("selected-task");
  workCards[selectedTaskId]?.querySelector(".task-header")?.setAttribute("aria-pressed", "false");
  selectedTaskId = id;
  workCards[id].querySelector(".task-header")?.setAttribute("aria-pressed", "true");
  workCards[id].classList.add("selected-task");
  if (stageOn) openDrawer("chat");
  if (!workCards[id].isConnected) addToChat(workCards[id]);
  refreshStageActivity();
  showHome(false);
  workCards[id].scrollIntoView({ block: "start" });
}

/* Empty the page for another conversation. The dots and the yes card live in the chat too. */
function clearChat(id) {
  if (id !== openId) keepDraft(openId, id);
  openId = id;
  selectedTaskId = null;
  currentReply = null;
  if (selectedTaskId === works.now?.id) selectedTaskId = null;
  delete works.now;
  stageWorkChanged();
  for (const node of [...$("chat").children]) if (!node.id) node.remove();
}

/* Now playing: what Windows plays, with its buttons and the speaker volume */
let playing = null;

let playerBusy = false;

async function refreshPlayer() {
  if (playerBusy || document.hidden || cannotAsk() || !window.pywebview?.api) return;
  playerBusy = true;
  try {
    renderPlayer(await window.pywebview.api.player());
  } finally {
    playerBusy = false;
  }
}

function renderPlayer(now) {
  playing = now;
  if ($("player").hidden !== !now) $("player").hidden = !now;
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
  document.body.classList.remove("at-things", "at-protocols", "at-everything");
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
  $("mute-button").dataset.name = muted ? "Unmute" : "Microphone";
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
  refreshAttention();
}

/* The voice part stopped: what happened, and the report for Claude */
async function showBroken(what) {
  hideBanner();
  $("broken-what").textContent = what;
  $("broken-note").textContent = "";
  $("broken").hidden = false;
  refreshAttention();
  $("broken-report").textContent = await window.pywebview.api.broken_report();
}

$("broken-retry").addEventListener("click", () => {
  $("broken-note").textContent = "Starting…";
  window.pywebview.api.restart_voice();
});
$("broken-copy").addEventListener("click", async () => {
  const copied = await window.pywebview.api.copy_broken();
  $("broken-note").textContent = copied ? "Copied. Paste it to Claude." : "Windows didn't let Jarvis use the clipboard. Try again.";
});

function hideBanner() {
  $("banner").hidden = true;
  refreshAttention();
}

const nearBottom = () => $("chat").scrollHeight - $("chat").scrollTop - $("chat").clientHeight < 160;

/* Put something at the end of the conversation and show it. */
let restoringHistory = false;
function addToChat(node, open = true) {
  if (open) showHome(false);
  $("chat").append(node);
  if (!restoringHistory) scrollDown();
}

/* A picture or video Jarvis made, in the chat. A video plays right here (it never starts by
   itself, so it can't talk over Jarvis); Open, or a click on a picture, opens the file itself. */
function showMedia(media) {
  const message = make("div", "message jarvis media");
  const open = () => window.pywebview.api.open_media(media.number);
  let shown;
  if (media.kind === "video" && media.src) {
    shown = make("div", "media-card video-player");
    const player = make("video");
    Object.assign(player, { src: media.src, controls: true, preload: "metadata", playsInline: true });
    player.addEventListener("loadedmetadata", () => shown.classList.add("reveal"), { once: true });
    shown.append(player);
  } else {
    shown = make("button", `media-card ${media.kind}`);
    shown.title = `Open ${media.name}`;
    if (media.kind === "image") {
      const picture = make("img");
      picture.src = media.src;
      picture.alt = media.name;
      picture.addEventListener("load", () => shown.classList.add("reveal"), { once: true });
      shown.append(picture);
    } else {
      shown.append(make("span", "media-play", "▶"), make("span", "", media.name));
    }
    shown.addEventListener("click", open);
  }
  const meta = make("div", "meta");
  meta.append(make("span", "", media.name), metaButton("Open", open));
  if (shown.querySelector("img")) meta.append(resultButton(message, () => "", shown.querySelector("img")));
  message.append(shown, meta);
  addToChat(message);
  if (stageOn) openDrawer("chat");
}

function lastMessage(kind) {
  return [...$("chat").querySelectorAll(`.message.${kind}`)].pop();
}

let chatAtEnd = true;

function scrollDown() {
  chatAtEnd = true;
  $("chat").scrollTop = $("chat").scrollHeight;
}

/* At the end of the conversation it stays at the end when the window or the view changes size.
   On the way down (it glides) it isn't there yet; the wheel turned up means somebody reads. */
$("chat").addEventListener("wheel", (event) => {
  if (event.deltaY < 0) chatAtEnd = false;
}, { passive: true });
let chatSize = "";
const sizeOfChat = () => `${$("chat").clientWidth} ${$("chat").clientHeight}`;
$("chat").addEventListener("scrollend", () => {
  // With a new size the place is only right after the observer below has run
  if (sizeOfChat() === chatSize) chatAtEnd = nearBottom();
});
new ResizeObserver(() => {
  chatSize = sizeOfChat();
  if (chatAtEnd && $("confirm").hidden) $("chat").scrollTo({ top: $("chat").scrollHeight, behavior: "instant" });
}).observe($("chat"));

/* Goes down with a growing answer until the question is at the top, so a long one can be read
   from its beginning. */
function followReply() {
  const chat = $("chat");
  const question = [...chat.querySelectorAll(".message.user")].at(-1);
  const above = question ? question.getBoundingClientRect().top - chat.getBoundingClientRect().top : Infinity;
  const down = Math.min(chat.scrollHeight - chat.clientHeight - chat.scrollTop, above - 10);
  if (down > 0) chat.scrollTop += down;
  chatAtEnd = nearBottom();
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

const FROM_PHONE = {telegram: "📱 From Telegram", phone: "📱 From your phone"};

function addMessage(kind, text, date = new Date(), open = true, channel = "") {
  const message = make("div", `message ${kind}`);
  const bubble = make("div", "bubble");
  message.raw = text;
  message.date = date;
  if (kind === "jarvis") renderReply(bubble, text);
  else bubble.textContent = text;
  const meta = make("div", "meta");
  meta.append(make("span", "", timeLabel(date)));
  if (FROM_PHONE[channel]) meta.append(make("span", "from-phone", FROM_PHONE[channel]));
  if (state?.private) {
    meta.append(copyButton(() => message.raw));
  } else if (kind === "jarvis") {
    meta.append(copyButton(() => plainReply(message.raw)), keepButton(message, "Pin", "Pinned", "pin", "add"),
      keepButton(message, "Keep in the project", "Kept", "project_item", "keep"), moreButton(message));
  } else {
    meta.append(metaButton("Not what I said? Fix it", () => fixMessage(message)));
  }
  if (kind === "jarvis") meta.append(resultButton(message, () => plainReply(message.raw)));
  if (kind === "user" && !state?.private) meta.append(metaButton("See in talk log", () => openTalkLog({ text: message.raw, ts: message.date / 1000 })));
  message.append(bubble, meta);
  if (text) finishAnswer(message);
  addToChat(message, open);
  return message;
}

function resultButton(node, text, photo = null) {
  const button = metaButton(photo ? "Gallery" : "Edit result", () => {
    const detail = {node, text: text(), photo};
    document.dispatchEvent(new CustomEvent("result-open", {detail}));
  });
  button.classList.add("result-launch");
  return button;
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

function addUserMessage(text, spoken, channel) {
  if (!text) return;
  currentReply = null;
  if (selectedTaskId === works.now?.id) selectedTaskId = null;
  delete works.now;
  stageWorkChanged();
  lastMessage("user")?.classList.remove("newest");
  const message = addMessage("user", text, new Date(), true, channel);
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

/* The voice broke off: the whole answer stays written. A button speaks the cut part again with
   the local voice (only the text, nothing is run again); without one, a note says it is only written. */
function showSpeechFailed(event) {
  document.querySelector(".say-again")?.remove();
  const answer = lastMessage("jarvis");
  if (!answer) return;
  let note;
  if (event.replay) {
    note = metaButton("Say it again", () => {
      note.remove();
      if (outcome?.kind === "incomplete") setOutcome(null);
      window.pywebview.api.replay_speech();
    });
    note.title = "The voice stopped mid-sentence. Say that part again with the local voice.";
  } else {
    note = make("span", "", "The voice failed here, so this answer is only written.");
  }
  note.classList.add("say-again");
  answer.querySelector(".meta").append(note);
  setOutcome({ kind: "incomplete", label: "Speech incomplete", replay: event.replay,
    text: "The voice stopped before the end. The whole answer is written in the conversation.",
    action: event.replay ? { label: "Say it again", title: "Says the cut-off part again with the local voice. Nothing is run again.",
      run: () => { document.querySelector(".say-again")?.remove(); window.pywebview.api.replay_speech(); } } : null });
}

/* How the last turn ended, in words: what failed and one way on. Cleared when the next turn
   begins, so an older turn can never colour the new one. "Say it again" only replays audio
   (replay_speech); "Ask again" is a new request, offered only when nothing in the turn ran or
   waited for a yes, so it can never repeat an action. Private chat shows no details. */
let turnNumber = 0;
let turnText = "";
let heard = null;
let outcome = null;
let wordsPending = false;

function beginTurn(byVoice = false) {
  turnNumber += 1;
  turnText = "";
  heard = null;
  wordsPending = byVoice;
  setOutcome(null);
}

function heardWords(event) {
  if (!wordsPending) beginTurn();
  wordsPending = false;
  turnText = event.text;
  heard = { text: event.text, how: event.channel ? "From your phone" : event.spoken ? "Heard" : "You typed" };
  stageWho = "";
  $("stage-said").textContent = $("stage-said").dataset.raw = "";
  renderHeard();
}

function renderHeard() {
  const line = $("stage-heard");
  const shown = Boolean(heard) && !state?.private;
  line.hidden = !shown;
  line.replaceChildren();
  if (!shown) return;
  const text = heard.text.length > 160 ? heard.text.slice(0, 159).trimEnd() + "…" : heard.text;
  line.append(make("span", "heard-label", heard.how), make("q", "", text));
}

// What the window may show of an error's own text: one line, no traceback, nothing like a key.
function plainText(text) {
  const lines = String(text || "").split("\n").map((line) => line.trim()).filter(Boolean);
  const line = (lines[0]?.startsWith("Traceback") ? lines.at(-1) : lines[0]) || "";
  return line.replace(/\b(?:sk|pk|rk|key|tok)[-_][\w-]{12,}|\bBearer\s+\S+|\b[\w-]{32,}\b/g, "[hidden]").slice(0, 200);
}

function setOutcome(next) {
  outcome = next ? { ...next, turn: turnNumber } : null;
  renderOutcome();
  refreshStageActivity();
  showHeadline();
}

function canAskAgain(work = works.now) {
  if (!turnText || cannotAsk()) return false;
  if (!work || work.goal !== turnText) return true;
  return !work.steps.some((step) => step.asked || ["ok", "unknown", "asking", "running"].includes(step.status));
}

const askAgainAction = () => ({ label: "Ask again", title: "Sends your request again as a new request. Anything that needs your yes asks again.",
  run: () => window.pywebview.api.send_text(turnText) });

function showError(event) {
  showBanner(plainText(event.message));
  const text = plainText(event.message);
  if (event.outcome === "incomplete") {
    setOutcome({ kind: "incomplete", label: "Speech incomplete", text, action: canAskAgain() ? askAgainAction() : null });
  } else if (event.outcome === "not_heard") {
    setOutcome({ kind: "not_heard", label: "Didn't catch that", text, action: null });
  } else if (event.reason === "offline") {
    setOutcome({ kind: "offline", label: "Offline", text, action: canAskAgain() ? askAgainAction() : null });
  } else if (lastStatus !== "loading") {
    setOutcome({ kind: "error", label: "Something went wrong", text, action: null });
  }
}

function outcomeOfWork(work) {
  if (isOpen(work)) return;
  const unsure = work.steps.find((step) => step.status === "unknown");
  const failed = work.steps.find((step) => step.status === "error");
  if (work.status === "uncertain" || unsure) {
    setOutcome({ kind: "uncertain", label: "May have run",
      text: state?.private ? "A step may have finished before you interrupted. Check before asking again."
        : `${unsure?.title || "A step"} was running when you interrupted. It may have finished. Check before asking again.`,
      action: { label: "Open Activity", title: "Shows what ran and how it ended.", run: openActivity } });
  } else if (failed) {
    const reason = failed.reason || "";
    const action = CONNECT_REASONS.includes(reason)
      ? { label: "Open Connect", title: "Sign in or set it up, then ask again.", run: () => openConnect(null) }
      : RETRY_REASONS.includes(reason) && canAskAgain(work) ? askAgainAction() : null;
    setOutcome({ kind: "failed", label: "Action failed",
      text: state?.private ? "A step didn't work." : `${failed.title} failed. ${plainText(failed.detail)}`.trim(),
      action });
  }
}

function renderOutcome() {
  const box = $("stage-outcome");
  box.classList.toggle("failed", outcome?.kind === "failed");
  document.querySelector("#chat .outcome-card")?.remove();
  box.hidden = !outcome;
  box.replaceChildren();
  refreshAttention();
  if (!outcome) return;
  const sameAsBanner = !$("banner").hidden && $("banner").textContent === outcome.text;
  const button = () => {
    const { label, title, run } = outcome.action;
    const node = make("button", "secondary small outcome-action", label);
    node.type = "button";
    node.title = title;
    node.addEventListener("click", () => {
      setOutcome(null);
      run();
    });
    return node;
  };
  if (!sameAsBanner) box.append(make("span", "outcome-text", outcome.text));
  if (outcome.action) box.append(button());
  // The failed step is already in the chat with its reason: a card only when there is something to do.
  if (outcome.kind !== "uncertain" && !(outcome.kind === "failed" && outcome.action)) return;
  const card = make("section", `outcome-card ${outcome.kind}`);
  card.setAttribute("aria-label", "What happened");
  card.append(make("b", "", outcome.label));
  if (outcome.kind === "uncertain") card.append(make("p", "", outcome.text));
  if (outcome.action) card.append(button());
  addToChat(card, false);
}

/* Something waits for the user (a yes, an error, how a turn ended): the big screen's controls
   stay bright while the page rests. The rest still stops moving. */
function refreshAttention() {
  document.body.classList.toggle("attention", !$("confirm").hidden || !$("banner").hidden || !$("broken").hidden || Boolean(outcome));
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
  addMessage(item.role === "user" ? "user" : "jarvis", item.text, new Date(item.ts * 1000), false,
             item.channel);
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
    if (!file.picture) chip.append(chipButton("Flashcards", `Make flashcards from ${file.name}`, () => chat("cards", file.path)));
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
  let text = input.value.trim();
  if (!text || input.disabled) return;
  lastTyped = text;
  const command = slashSentence(text);
  if (command?.missing) return;
  recallPlace = -1;
  $("slash").hidden = $("ask-route").hidden = true;
  if (command) text = command.text;
  input.value = "";
  showAskBox();
  hideBanner();
  if (command?.action) command.action();
  else window.pywebview.api.send_text(text);
}

function askKey(event) {
  const input = $("ask-input");
  if (slashKey(event)) return;
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    sendTyped();
  } else if (["ArrowUp", "ArrowDown"].includes(event.key) && (recallPlace >= 0 || (!input.value && event.key === "ArrowUp"))) {
    event.preventDefault();
    recallAsked(event.key === "ArrowUp" ? 1 : -1);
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
  $("timers").replaceChildren();
  $("stage-timers").replaceChildren();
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
    if (stageOn && $("stage-timers").childElementCount < 2) $("stage-timers").append(glanceChip(timer.kind === "timer" ? "timer" : "reminder", `${timer.label} ${when}`));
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
  renderSince(data.since || []);
  renderOffers(data);
  renderPins(data.pins);
  renderNumbers(data.today);
  renderWidgets(data);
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

const OFFER_ICONS = {
  job: '<svg viewBox="0 0 24 24"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg>',
  today: '<svg viewBox="0 0 24 24"><path d="M4 6h16v14H4zM4 10h16M8 3v5m8-5v5"/></svg>',
  mail: '<svg viewBox="0 0 24 24"><path d="M4 6h16v12H4zM4 7l8 6 8-6"/></svg>',
  memory: '<svg viewBox="0 0 24 24"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM5 20a7 7 0 0 1 14 0"/></svg>',
  notes: '<svg viewBox="0 0 24 24"><path d="M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5 20 20"/></svg>',
};

/* What matters now, the most important first. The first one gets the big card. */
function offersFrom(data) {
  const offers = [];
  const offer = (icon, title, note, action, run) => offers.push({ icon, title, note, action, run });
  const { emails = [], events = [] } = data.google || {};
  const todos = data.todos || [];
  const coming = events.filter((event) => minutesUntil(event.time) >= 0);
  if (["done", "partial", "uncertain"].includes(data.task?.status)) {
    offer("job", TASK_STATUS[data.task.status], data.task.goal, "Tell me", ask("What did " + data.task.id + " find?"));
  }
  if (data.usual) {
    const mode = data.usual.kind === "mode";
    offer("today", `You usually start ${mode ? `${data.usual.name} mode` : `“${data.usual.name}”`} now`,
      `On ${data.usual.days} days lately, around this time`, "Start it", ask(mode ? `${data.usual.name} mode` : data.usual.name));
  }
  if (data.briefing) {
    offer("job", "Reuse your briefing outline", "Two recent briefs used the same headings. " +
      "Start with the outline from " + data.briefing + ".", "Draft request",
      () => startTyping("In the background, prepare a Word briefing in the same format as " + data.briefing + " about "));
  }
  if (data.google?.error) {
    const connect = data.google.action === "connect";
    offer("mail", data.google.error, connect ? "Your calendar and email show here again after that"
      : "Your calendar and email couldn't be read just now", connect ? "Connect" : "Try again",
      connect ? () => openConnect("google") : ask("What's on my calendar today?"));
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
    button.style.animationDelay = `${index * 0.06}s`;
    button.disabled = cannotAsk();
    const text = make("div", "offer-text");
    text.append(make("b", "", offer.title), make("small", "", offer.note));
    const icon = make("i", "offer-icon");
    icon.innerHTML = OFFER_ICONS[offer.icon];
    button.append(icon, text, make("span", "", offer.action));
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

function jobPin(enabled, text, change) {
  const button = smallButton(enabled ? "In jobs" : "Use in jobs", () => change(enabled ? "unpin" : "pin"));
  button.classList.add("job-pin");
  button.setAttribute("aria-pressed", String(enabled));
  button.setAttribute("aria-label", "Use in background jobs · " + text.slice(0, 72));
  button.title = enabled ? "Remove from future jobs" : "Include in future jobs";
  button.disabled = !!state?.private;
  return button;
}

function renderAbout(about) {
  if (document.activeElement !== $("call-name")) $("call-name").value = about.name;
  $("noticed-card").hidden = !about.suggestions.length;
  fillList($("noticed"), about.suggestions, "", (item) => [
    make("span", "memory-text", item.text),
    smallButton("Yes", () => changeAbout("save", item.id)), smallButton("No", () => changeAbout("skip", item.id))]);
  fillList($("facts"), about.facts, ["Nothing yet. Say it, or type it below:", "Remember that I…", () => { closePanels(); startTyping("Remember that I "); }], (fact) => [
    editableText(fact.text, 300, (text) => changeAbout("edit", fact.id, text)),
    jobPin(!!fact.pinned, fact.text, action => changeAbout(action, fact.id)),
    crossButton(`Forget ${fact.text}`, () => changeAbout("forget", fact.id))]);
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

/* empty: what to say when there is nothing, or [that, an example to click, what the click does].
   menu(item): what a right click on its row offers. */
function fillList(list, items, empty, parts, menu) {
  list.replaceChildren(...items.map((item) => {
    const row = make("li", "memory");
    row.append(...parts(item));
    if (menu) menuOn(row, () => menu(item));
    return row;
  }));
  if (items.length || !empty) return;
  const [text, example, action] = [empty].flat();
  const row = make("li", "note empty-help", text);
  if (example) {
    const button = make("button", "idea", example);
    button.type = "button";
    button.addEventListener("click", action || ask(example));
    row.append(button);
  }
  list.append(row);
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
  document.body.classList.remove("at-home", "at-protocols", "at-everything");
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

const THING_KINDS = { all: "All", notes: "Notes", todos: "To-dos", goals: "Goals", habits: "Habits", projects: "Projects", pins: "Pinned", files: "Files", clips: "Copied", timers: "Timers", routines: "Protocols" };
let thingKind = "all";
let thingsShown = null;

/* The search and the order, for one list. text and when say what a thing has. */
function thingsFit(items, text, when) {
  const words = $("things-find").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const order = $("things-sort").value;
  const found = (items || []).filter((item) => words.every((word) => text(item).toLowerCase().includes(word)));
  if (order === "name") return found.sort((a, b) => text(a).localeCompare(text(b)));
  return when ? found.sort((a, b) => (order === "old" ? 1 : -1) * (when(a) - when(b))) : order === "old" ? found.reverse() : found;
}

function renderThings(things = thingsShown) {
  if (!things) return;
  thingsShown = things;
  hidePreview();
  $("things-message").textContent = things.message || "";
  const searching = Boolean($("things-find").value.trim());
  const shown = {
    notes: thingsFit(things.notes, (note) => note.text, (note) => note.ts),
    projects: thingsFit(things.projects, (project) => `${project.name} ${project.items.map((item) => `${item.title} ${item.text}`).join(" ")}`),
    goals: thingsFit(things.goals || [], (goal) => goal.text),
    habits: thingsFit(things.habits || [], (habit) => habit.name),
    pins: thingsFit(things.pins, (pin) => `${pin.title} ${pin.text}`),
    files: thingsFit(things.files, (file) => file.name, (file) => file.made),
    clips: thingsFit(things.clips || [], (clip) => clip.text, (clip) => clip.ts).sort((a, b) => b.pinned - a.pinned),
    // What comes first is what you want to see first
    timers: thingsFit(things.timers, (timer) => timer.label, (timer) => -timer.due),
    routines: thingsFit(things.routines, (routine) => `${routine.name} ${routine.steps.join(" ")}`),
  };
  const none = (...help) => (searching ? "Nothing found." : help);
  fillList($("notes"), shown.notes, none("None yet.", "Take a note: call the landlord"), (note) => [
    editableText(note.text, 2000, (text) => changeThing("note", "edit", note.id, text)),
    make("small", "thing-when", shortTimeLabel(new Date(note.ts * 1000))),
    deleteButton("Delete this note", () => changeThing("note", "delete", note.id))], (note) => [
    ["Copy", () => window.pywebview.api.copy_text(note.text)],
    ["Make it a to-do", () => ask(`Add ${note.text} to my to-do list`)()],
    ["Remind me of it", () => startTyping(`Remind me to ${note.text} `)],
    ["Work on it in the background", () => startTyping(`Do this in the background: ${note.text}`)],
    null, ["Delete", () => changeThing("note", "delete", note.id), "Really delete it?"]]);
  $("todos-card").hidden = !things.has_todos;
  $("pins-card").hidden = !things.pins.length;
  fillList($("projects"), shown.projects, none("Notes, files and answers of one thing, together.", "Start a project: Rome trip", () => changeThing("project", "open", null, "Rome trip")), (project) => {
    const open = make("button", "memory-edit", project.name);
    open.type = "button";
    open.addEventListener("click", () => openProject(project.name));
    const items = project.items.slice(0, 6).map((item) => item.title || item.text).join("\n");
    showOnHover(open, `project-${project.id}-${items}`, () => ({ kind: "text", text: items }));
    return [open, make("small", "thing-when", project.open ? "open" : some(project.items.length, "thing", "things"))];
  }, (project) => [
    ["Look inside", () => openProject(project.name)],
    project.open ? ["Close it", () => changeThing("project", "close")] : ["Work on it", () => changeThing("project", "open", null, project.name)]]);
  fillList($("pin-list"), shown.pins, searching ? "Nothing found." : "", (pin) => {
    const open = make("button", "memory-edit", pin.title);
    open.type = "button";
    open.addEventListener("click", () => openPin(pin));
    showOnHover(open, `pin-${pin.id}`, () => ({ kind: "markdown", text: pin.text }));
    return [open, deleteButton(`Unpin ${pin.title}`, () => changeThing("pin", "delete", pin.id))];
  }, (pin) => [["Open", () => openPin(pin)], ["Copy", () => window.pywebview.api.copy_text(pin.text)], null, ["Unpin", () => changeThing("pin", "delete", pin.id)]]);
  renderGoals(things, shown, none);
  renderClips(things, shown, searching);
  $("made-card").hidden = !things.files?.length;
  const openFile = (file) => async () => {
    const problem = await window.pywebview.api.open_made_file(file.id);
    if (problem) $("things-message").textContent = problem;
  };
  fillList($("made-list"), shown.files, searching ? "Nothing found." : "", (file) => {
    const open = make("button", "memory-edit", file.name);
    open.type = "button";
    open.title = `Open ${file.name}`;
    open.addEventListener("click", openFile(file));
    showOnHover(open, `file-${file.id}-${file.made}`, () => window.pywebview.api.file_preview(file.id));
    return [open, make("small", "thing-when", shortTimeLabel(new Date(file.made * 1000)))];
  }, (file) => [["Open", openFile(file)], ["Ask about it", async () => {
    const problem = await window.pywebview.api.use_made_file(file.id);
    if (problem) $("things-message").textContent = problem;
    else { showHome(false); $("ask-input").focus(); }
  }], ["Copy its name", () => window.pywebview.api.copy_text(file.name)]]);
  fillList($("alarm-list"), shown.timers, none("Nothing is running.", "Set a timer for 10 minutes"), (timer) => [
    make("span", "memory-text", timer.label),
    make("small", "thing-when", shortTimeLabel(new Date(timer.due * 1000))),
    deleteButton(`Cancel ${timer.label}`, () => changeThing("timer", "delete", timer.id))]);
  fillList($("routines"), shown.routines, none("A protocol does several things with one sentence.", "Make one", () => openProtocols()), (routine) => {
    const text = make("div", "routine-text");
    text.append(make("div", "routine-name", routine.name), make("div", "routine-steps", routine.steps.join(" → ")));
    const run = smallButton("Run", () => {
      run.disabled = true;
      changeThing("routine", "run", routine.name);
    });
    return [text, run, deleteButton(`Delete protocol ${routine.name}`, () => changeThing("routine", "delete", routine.name))];
  }, (routine) => [["Run", () => changeThing("routine", "run", routine.name)], ["Open the protocols", () => openProtocols()]]);
  const counts = { ...Object.fromEntries(Object.entries(shown).map(([kind, items]) => [kind, items.length])), todos: things.has_todos ? $("todo-list").querySelectorAll(".memory").length : 0 };
  if (thingKind !== "all" && !searching && $(THING_CARDS[thingKind]).hidden) thingKind = "all";
  $("things-kinds").replaceChildren(...Object.entries(THING_KINDS).filter(([kind]) => kind === "all" || !$(THING_CARDS[kind]).hidden)
    .map(([kind, title]) => filterButton(kind === "all" || !counts[kind] ? title : `${title} ${counts[kind]}`, kind === thingKind, () => {
      thingKind = kind;
      renderThings();
    })));
  document.querySelector("#things .things-cards").classList.toggle("one-kind", thingKind !== "all");
  for (const [kind, card] of Object.entries(THING_CARDS)) {
    $(card).classList.toggle("chosen", kind === thingKind);
    $(card).classList.toggle("nothing-found", searching && thingKind === "all" && kind !== "todos" && !counts[kind]);
  }
}
const THING_CARDS = { notes: "notes-card", todos: "todos-card", goals: "goals-card", habits: "habits-card", projects: "projects-card", pins: "pins-card", files: "made-card", clips: "clips-card", timers: "timers-card", routines: "routines-card" };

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
    make("span", "memory-text", note.text),
    jobPin(!!project.pins?.includes(note.id), note.text, action => changeProject(action, note.id)),
    remove(note)]);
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
  fillList($("todo-list"), tasks, error || ["All done.", "Add call the bank tomorrow to my to-do list"], (task) => [
    smallButton("Done", () => changeThing("todo", "finish", task.id, task.text)),
    make("span", "memory-text", task.text),
    make("small", "thing-when", task.due ? dayOfTask(task.due) : "")], (task) => [
    ["Done", () => changeThing("todo", "finish", task.id, task.text)],
    ["Work on it in the background", () => startTyping(`Do this in the background: ${task.text}`)],
    ["Copy", () => window.pywebview.api.copy_text(task.text)]]);
  renderThings();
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

async function connectClaude(event) {
  event.preventDefault();
  const typed = $("claude-key").value.trim();
  if (!typed) return;
  tell("claude-note", "Checking with Claude…", true);
  const result = await window.pywebview.api.connect_claude(typed);
  if (result.error) return tell("claude-note", result.error, false);
  $("claude-key").value = "";
  tell("claude-note", result.restart ? "Saved. Quit Jarvis and start it again to use it everywhere."
    : "Saved. Jarvis is starting; the first time it downloads its speech models.", true);
  hideBanner();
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

const ADD_PROVIDER = "add";
let presets = {};

function renderProviders(data) {
  presets = data.presets;
  const others = data.providers.map((provider) => [provider.id, `${provider.name} · ${provider.model}`]);
  fillSelect($("brain"), [["claude", "Claude Haiku (recommended)"], ...others], data.brain);
  fillSelect($("bar-brain"), [["claude", "Claude Haiku"], ...others, [ADD_PROVIDER, "Add another AI…"]], data.brain);
  fillSelect($("jobs-brain"), [["claude", "Claude (recommended)"], ...others], data.jobs_brain);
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

function showPrivacy(enabled) {
  document.dispatchEvent(new Event("result-clear"));
  state.private = enabled;
  document.dispatchEvent(new Event("privacy-changed"));
  backgroundJobs.clear();
  selectedTaskId = null;
  for (const id of Object.keys(workCards)) delete workCards[id];
  document.body.classList.remove("job-running");
  renderRuns();
  lastTyped = "";
  clearChat(null);
  closePanels();
  showHome(true);
  stageWho = "";
  $("stage-said").textContent = $("stage-said").dataset.raw = "";
  $("ask-input").value = $("announcer").textContent = "";
  heard = null;
  turnText = "";
  renderHeard();
  setOutcome(null);
  $("stage-job").hidden = true;
  $("stage-job").replaceChildren();
  $("thinking").hidden = true;
  $("privacy-banner").hidden = !enabled;
  $("privacy-button").textContent = enabled ? "Exit private chat" : "Private chat";
  for (const id of ["privacy-button", "stage-private"]) $(id).setAttribute("aria-pressed", enabled);
}

for (const id of ["privacy-button", "stage-private", "privacy-banner"]) {
  $(id).addEventListener("click", () => window.pywebview.api.set_private(!state.private));
}
$("pause-jobs").addEventListener("change", async event => {
  const enabled = event.target.checked;
  await window.pywebview.api.pause_paid_jobs(enabled);
  state.settings.pause_paid_jobs = enabled;
});

$("talk").addEventListener("pointerdown", (event) => {
  $("talk").setPointerCapture(event.pointerId);
  press();
});
$("talk").addEventListener("pointerup", release);
$("talk").addEventListener("pointercancel", release);
$("talk").addEventListener("pointerenter", wakeFace);
$("performance-refresh").addEventListener("click", refreshPerformance);
$("settings-button").addEventListener("click", () => openSettings());
for (const tab of document.querySelectorAll(".settings-tabs [data-tab]")) {
  tab.addEventListener("click", () => showSettingsTab(tab.dataset.tab));
}
$("activity-button").addEventListener("click", openActivity);
$("open-tasks").addEventListener("click", () => { closePanels(); toggleDesk(true, true); });
$("activity-close").addEventListener("click", closePanels);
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
$("recordings-yes").addEventListener("click", async () => showTalkLog(await window.pywebview.api.set_keep_recordings(true)));
$("recordings-no").addEventListener("click", async () => showTalkLog(await window.pywebview.api.set_keep_recordings(false)));
$("keep-history").addEventListener("change", async (event) => {
  showTalkLog(await window.pywebview.api.set_keep_history(event.target.checked));
});
/* Deleting is its own step: Jarvis says what and how many first, and deletes only that */
let deletionPlan = null;
async function askToDelete(scope) {
  const plan = await window.pywebview.api.plan_deletion(scope);
  $("delete-note").textContent = "";
  if (plan.error || !plan.count) {
    deletionPlan = null;
    $("delete-ask").hidden = true;
    $("delete-note").textContent = plan.error || "There is nothing to delete.";
    return;
  }
  deletionPlan = plan;
  $("delete-what").textContent = `Delete ${plan.what}? This can't be undone. ${plan.keeps}`;
  $("delete-confirm").textContent = `Delete ${plan.count}`;
  $("delete-ask").hidden = false;
}
$("delete-recordings").addEventListener("click", () => askToDelete("recordings"));
$("delete-talk-text").addEventListener("click", () => askToDelete("talk_log_text"));
$("delete-cancel").addEventListener("click", () => {
  deletionPlan = null;
  $("delete-ask").hidden = true;
  $("delete-note").textContent = "Nothing was deleted.";
});
$("delete-confirm").addEventListener("click", async () => {
  if (!deletionPlan) return;
  const plan = deletionPlan;
  deletionPlan = null;
  $("delete-ask").hidden = true;
  const result = await window.pywebview.api.delete_saved(plan.scope, plan.token);
  $("delete-note").textContent = result.error || result.result;
  showTalkLog(await window.pywebview.api.talk_log());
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
$("claude-form").addEventListener("submit", connectClaude);
$("claude-key-change").addEventListener("click", () => openConnect("claude"));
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
$("things-find").addEventListener("input", () => renderThings());
$("things-sort").addEventListener("change", () => renderThings());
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
$("jobs-brain").addEventListener("change", async (event) => {
  renderProviders(await window.pywebview.api.choose_jobs_brain(event.target.value));
});
$("bar-brain").addEventListener("change", async (event) => {
  if (event.target.value !== ADD_PROVIDER) return chooseBrain(event.target.value);
  await openSettings("ai");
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
$("quiet-full-screen").addEventListener("change", (event) => saveAlert("quiet_full_screen", event.target.checked));
$("mini-window").addEventListener("change", event => saveAlert("mini_window", event.target.checked));
$("confirm-yes").addEventListener("click", () => answerConfirm("yes"));
$("confirm-no").addEventListener("click", () => answerConfirm("no"));
$("confirm-more").addEventListener("click", openActivity);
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
  showEdgeVoice();
});
$("tts").addEventListener("change", showKokoroVoice);
$("tts-engine").addEventListener("change", showEdgeVoice);
$("reset-profile").addEventListener("click", async () => {
  const cleared = await window.pywebview.api.reset_audio_profile($("reset-profile").dataset.pair);
  $("sound-check").textContent = cleared ? "Using default levels." : "Wait until Jarvis is ready and retry.";
  await showProfile();
});
$("cloud-sample").addEventListener("click", () => {
  if (window.confirm("Play one paid Deepgram sample? Only a fixed English sentence is sent. Deepgram bills your account separately.")) {
    soundCheck(false, true);
  }
});

$("preview-voice").addEventListener("click", () => soundCheck(false));
$("calibrate").addEventListener("click", () => soundCheck(true));
$("stop-check").addEventListener("click", () => window.pywebview.api.stop_sound_check());
document.addEventListener("keydown", (event) => {
  if (event.key === "F11") {
    event.preventDefault();
    if (!event.repeat) setStage(!stageOn);
  }
  if (event.key !== "Escape" || event.defaultPrevented || event.repeat) return;
  if (event.target.closest?.("dialog[open]")) return;
  if (document.querySelector(".panel :popover-open")) return; // Escape closes that menu first
  if (!$("board").hidden) closeBoard();
  else if (!$("scrim").hidden || !stageOn) closePanels();
  else if (document.body.matches(".chat-open, .menu-open")) openDrawer(null);
  else setStage(false);
});
$("offline-brief").addEventListener("click", async () => {
  try {
    await window.pywebview.api.open_offline_brief();
  } catch {
    showBanner("Couldn't open the sample briefing. Try the standalone offline launcher.");
  }
});
$("stage-button").addEventListener("click", () => setStage(true));
$("stage-exit").addEventListener("click", () => setStage(false));
$("sunrise-up").addEventListener("click", () => window.pywebview.api.wake_up(false));
$("sunrise-snooze").addEventListener("click", () => window.pywebview.api.wake_up(true));
$("sunrise-rate").addEventListener("click", (event) => {
  const rating = event.target.closest("[data-rate]")?.dataset.rate;
  if (rating) window.pywebview.api.rate_sleep(Number(rating));
});
$("stage-chat").addEventListener("click", () => toggleDrawer("chat", true));
$("stage-menu").addEventListener("click", () => toggleDrawer("menu", true));
$("stage").addEventListener("click", (event) => {
  if (!event.target.closest("button, #ask, #signal-panel, #stage-job")) openDrawer(null);
});
document.querySelector(".rail").addEventListener("click", (event) => {
  if (!stageOn || !event.target.closest("button")) return;
  const inChat = event.target.closest(".run, #home-button, #things-button, #protocols-button, #everything-button");
  openDrawer(inChat ? "chat" : null);
});
$("stage-mute").addEventListener("click", () => $("mute-button").click());
$("stage-report").addEventListener("click", () => window.pywebview.api.show_report());
setInterval(tickStageClock, 15000);
$("board-close").addEventListener("click", closeBoard);
tickClock();
setInterval(tickClock, 1000);
setInterval(tickJobClocks, 1000);

// Keep push-to-talk inactive until the native bridge is ready.
$("dismiss-chat").addEventListener("click", () => {
  openDrawer(null);
  $("stage-chat").focus();
});
document.querySelectorAll("[data-stage-open]").forEach((button) => {
  button.addEventListener("click", () => {
    const target = button.dataset.stageOpen;
    if (target === "about") $("about-button")?.click();
    else if (target === "settings") $("settings-button")?.click();
    else if (target === "things") { setStage(false); $("things-button")?.click(); }
    else if (target === "protocols") { setStage(false); $("protocols-button")?.click(); }
  });
});
$("backup-data")?.addEventListener("click", async () => {
  const status = $("backup-status");
  if (!window.pywebview?.api?.backup_data) return;
  status.textContent = "Creating backup…";
  const result = await window.pywebview.api.backup_data();
  status.textContent = result.error ? `Backup failed: ${result.error}` : `Saved backup to ${result.path}`;
});
$("talk").inert = true;
window.addEventListener("pywebviewready", async () => {
  try {
    state = await window.pywebview.api.ready();
  } catch (error) {
    console.error(error);
    $("stage").inert = false;
    document.body.dataset.state = "error";
    showBanner("Jarvis could not start. Please restart the app.");
    $("stage-state").textContent = "Startup failed";
    $("stage-said").textContent = "Jarvis could not start. Please restart the app.";
    return;
  }
  $("stage").inert = $("talk").inert = false;
  layout = state.settings?.layout || {};
  document.dispatchEvent(new Event("layout-ready"));
  document.dispatchEvent(new CustomEvent("appearance-ready", {detail: state.appearance}));
  openId = state.conversation;
  if (state.private) showPrivacy(true);
  // Avoid a forced layout and scroll on every restored bubble.
  restoringHistory = true;
  try {
    for (const item of state.history) addHistoryMessage(item);
  } finally {
    restoringHistory = false;
    scrollDown();
  }
  fillSettings();
  showApprovals(state.approvals);
  for (const job of state.jobs || []) showWork(job);
  refreshConversations().catch(console.warn);
  window.pywebview.api.providers().then(renderProviders).catch(console.warn);
  refreshDashboard();
  setInterval(refreshDashboard, 30000);
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
    openConnect("claude");
    $("claude-key").focus();
  }
});
