// Plain words for what the engine reports. Never claimed from an animation or the time.
const STATUS_TEXT = {
  loading: "Starting up…",
  idle: "Ready when you are",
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
  listening: "Let go, or click again, to send",
  thinking: "Say “stop” to stop me",
  speaking: "Just start talking to interrupt me",
  error: "Fix the problem above, then quit and start Jarvis again",
  muted: "",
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
const HOME_AFTER_MINUTES = 10;
const REST_AFTER_SECS = 8;
const PLAYER_EVERY_SECS = 3;
const OFFERS_SHOWN = 3;
const IDEAS_SHOWN = 5;
const GO_ON_DAYS = 2;
const SURE_SECS = 3;
const PINS_SHOWN = 3;
const TOO_SHORT_MS = 350;
const STATUS_NAMES = { loaded: "On", disabled: "Off", failed: "Failed", invalid: "Broken" };

const $ = (id) => document.getElementById(id);
let currentReply = null;
let talkingFreely = false;
let held = false;
let state = null;
let lastStatus = "loading";
let muted = false;

const jarvis = {
  onEvent(event) {
    if (["assistant_end", "user", "work"].includes(event.type) && event.work?.kind !== "background")
      $("orbit-writing")?.remove();
    if (event.type === "status") {
      if (lastStatus === "loading" && event.value === "idle") {
        refreshDashboard();
        showUnseenUpdate();
      }
      if (event.value === "listening" && lastStatus !== "listening") beginTurn(true);
      // The voice stopped: only a new start ("loading", then "idle") says it works again. An
      // "idle" that was already on its way must not put "Ready" beside the fault.
      if (voiceBroken && event.value === "loading") voiceRecovering = true;
      if (voiceBroken && !voiceRecovering && event.value === "idle") return;
      setStatus(event.value);
      if (event.value === "idle") {
        voiceBroken = voiceRecovering = false;
        $("broken").hidden = true;
        showHeadline();
        refreshStageActivity();
      }
    }
    else if (event.type === "privacy") showPrivacy(event.enabled);
    else if (event.type === "update") onUpdateEvent(event);
    else if (event.type === "hearing") { if (!event.dictate && lastStatus === "listening") showHearing(event.text); }
    else if (event.type === "stranger") showQuietly(IGNORED.stranger);
    else if (event.type === "ignored") showQuietly(IGNORED[event.why]);
    else if (event.type === "dictated") { if (!$("settings").hidden) prefs("dictated").then(renderDictated); }
    else if (event.type === "user") {
      endHearing();
      document.body.classList.remove("understanding");
      if (event.went_on) lastMessage("user")?.remove();  // it was only the first half of this sentence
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
      flushStreamReply();
      talkLogChanged();
      if (event.cost && currentReply) showCost(currentReply, event.cost, event.why);
      stageWho = "";
      keepStageLine();
      finishAnswer(currentReply);
      if (currentReply && document.body.classList.contains("ink") && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
        const reply = currentReply;
        reply.classList.add("ink-land");
        setTimeout(() => reply.classList.remove("ink-land"), 850);
      }
      showFoundFiles();
      $("announcer").textContent = lastMessage("jarvis")?.raw || "";
      currentReply = null;
      placeUndo();
      refreshDashboard();
      refreshConversations();
      refreshProtocols();
    }
    else if (event.type === "sound_check") $("sound-check").textContent = event.message;
    else if (event.type === "mic_check") showMicLevel(event);
    else if (event.type === "mic_recovery") showAudioRoute(event);
    else if (event.type === "output_level") {
      const level = lastStatus === "speaking" ? Math.min(1, Math.max(0, (event.value + 52) / 40)) : 0;
      document.documentElement.style.setProperty("--out-level", level.toFixed(3));
      if (lastStatus === "speaking") holo.level(level);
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
      showWork(event.work);
    }
    else if (event.type === "board") showBoard(event.board);
    else if (event.type === "media") showMedia(event);
    else if (event.type === "board_focus") focusCard(event.index);
    else if (event.type === "open_growth" && !state?.private) {
      $("growth-button").click();
      if (event.place) document.dispatchEvent(new CustomEvent("growth-place", {detail: event.place}));
    } else if (event.type === "growth_pack" || event.type === "growth_changed") {
      if (event.learned) Object.assign(state.settings, event.learned);
      document.dispatchEvent(new Event(event.type.replace("_", "-")));
    }
    else if (event.type === "growth_stopped") document.dispatchEvent(new Event("growth-stopped"));
    else if (event.type === "stage") setStage(event.on);
    else if (event.type === "open_mini_chat") {
      closePanels();
      if (!$("board").hidden) closeBoard();
      showHome(false);
      if (stageOn) openDrawer("chat");
      scrollDown();
    }
    else if (event.type === "wakeup") showWakeup(event);
    else if (event.type === "conversation") setTalkingFreely(event.value);
    else if (event.type === "overheard") markOverheard();
    else if (event.type === "new_conversation") clearChat(event.id);
    else if (event.type === "files") carry({ files: event.files });
    else if (event.type === "project") carry({ project: event.name });
    else if (event.type === "conversations") refreshConversations();
    else if (event.type === "audio_profile") {
      showAudioRoute(event);
      if (event.avoided) sayOtherMicrophone(event);
      // Only when it needs you: a microphone that is fine says nothing
      $("mic-health-pill").textContent = "Earbuds in call mode: harder to understand";
      $("mic-health-pill").hidden = !event.bluetooth_hfp;
      if (event.bluetooth_hfp) {
        const tip = event.pc_mic
          ? `Bluetooth earbud mic lowers Windows audio quality. Switch Mic to “${event.pc_mic}” for clear stereo voice.`
          : "Bluetooth earbud mic lowers Windows audio quality (Hands-Free call mode). Use a PC or webcam mic for clear stereo voice.";
        showBanner(tip, 14);
      }
    }
  },
};

function setStatus(value) {
  if (["idle", "error", "listening", "loading"].includes(value)) $("orbit-writing")?.remove();
  const understanding = lastStatus === "listening" && value === "thinking";
  document.body.classList.toggle("understanding", understanding);
  if (understanding) requestAnimationFrame(() => window.pywebview?.api?.mark?.("ack"));
  lastStatus = value;
  settingsStatus(value);
  if (value === "idle" || value === "speaking") endHearing();
  if (value === "thinking" || value === "error") held = latched = false; // the turn is over
  const shown = muted && value === "idle" ? "muted" : value;
  document.body.dataset.state = shown;
  refreshStageActivity();
  stayAwake();
  const wakeWord = state?.settings.listen_mode === "wake_word";
  const hint = shown === "idle" && talkingFreely ? FREE_TALK_HINT
    : shown === "idle" && wakeWord ? WAKE_WORD_HINT
      : shown === "listening" && !held ? "" : HINTS[shown] || "";
  if ($("hint").dataset.shown !== hint) $("hint").innerHTML = $("hint").dataset.shown = hint;
  $("talk").disabled = $("talk-freely").disabled = muted || cannotAsk();
  $("unmute").hidden = shown !== "muted";
  showStageTalk();
  showAskBox();
  document.querySelectorAll(".offer, .idea, .confirm-card button").forEach((button) => (button.disabled = cannotAsk()));
  decorateConfirm();
  showHeadline();
  if (value === "listening") hideBanner();
  else setLevel(null);
  const waiting = value === "thinking" && works.now?.status !== "working";
  if (waiting) addToChat($("thinking"), false);
  $("thinking").hidden = !waiting;
  if (value !== "idle") usedAt = Date.now();
}

const cannotAsk = () => lastStatus === "loading" || lastStatus === "error";

/* One short label for the state, the same in voice mode, in the headline and for a screen
   reader. A waiting yes comes first, then what the engine does, then how the last turn ended. */
let voiceBroken = false; // a voice part stopped (event "broken") and no new start has finished since
let voiceRecovering = false; // a new start is under way after that

function stateLabel() {
  const shown = document.body.dataset.state;
  if (voiceBroken) return voiceRecovering ? "Starting the voice again…" : "Voice unavailable";
  if (shown === "loading" || shown === "error") return STATUS_TEXT[shown];
  if (!$("confirm").hidden) return $("confirm").dataset.expired ? "Approval expired" : APPROVAL_TEXT;
  if (shown !== "idle") return STATUS_TEXT[shown] || shown;
  return outcome ? outcome.label : STATUS_TEXT.idle;
}

/* The line under the hologram: what Jarvis is doing. The greeting is on the start page. */
function showHeadline() {
  const shown = document.body.dataset.state;
  const running = works.now?.status === "working" && shown !== "listening";
  document.body.classList.toggle("voice-out", voiceBroken);
  $("headline").textContent = !$("confirm").hidden || voiceBroken ? stateLabel()
    : running ? "Working on it"
      : shown !== "idle" || (outcome && outcome.kind !== "failed") ? stateLabel()
        : talkingFreely ? "I'm here, just talk" : workingLabel() || (simpleOn() && !atHome() ? "What's next?" : STATUS_TEXT.idle);
  spellOut($("hello"), greeting());
}

/* "Working on 2 tasks", or nothing */
function workingLabel() {
  const busy = [...backgroundJobs.values()].filter((job) => ["working", "verifying"].includes(job.status)).length;
  return busy ? `Working on ${some(busy, "task", "tasks")}` : "";
}

function setTalkingFreely(on) {
  talkingFreely = on;
  $("talk-freely").setAttribute("aria-pressed", on);
  $("talk-freely-title").textContent = on ? "We're talking" : "Let's talk";
  document.body.classList.toggle("talking-freely", on);
  setStatus(lastStatus);
}

/* The light moves while something happens. When nothing does, it stands still: an endless
   animation keeps the graphics chip and a part of the CPU busy. */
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

/* A risky action waits for a yes: the card stands at the end of the conversation. */
function showConfirm(prompt, preview = "") {
  if (prompt) document.dispatchEvent(new Event("command-dismiss"));
  if (prompt && $("signal-panel").matches(":popover-open")) $("signal-panel").hidePopover();
  if (prompt && $("result-studio").open) $("result-studio").close();
  delete $("confirm").dataset.review;
  $("confirm").hidden = !prompt;
  refreshStageActivity();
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

/* Work: the steps of what Jarvis does now stand under the request; a background task gets one
   line there, and everything else about it is in the panel on the right (desk.js). works holds the newest snapshot of each kind, workCards the card of every work. */

const STEP_STATE = { asking: "Waiting for your yes", stopped: "Not done", unknown: "May have run", error: "Failed" };
const works = {};
const workCards = {};
const backgroundJobs = new Map();

const isOpen = (work) => OPEN_STATUSES.includes(work?.status);

function taskProgress(work) {
  const planned = work.plan?.length > 0;
  const items = planned ? work.plan : work.steps;
  const completed = items.filter(item => planned ? item.done : item.status === "ok").length;
  return {completed, total: items.length, planned};
}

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
    if (card.isConnected && nearBottom()) scrollDown();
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

/* The colour and the words of a task's state (also in desk.js and voice mode) */
const LOOKS = { needs_you: "needs", working: "work", verifying: "work", waiting: "work", queued: "next", paused: "paused",
  done: "ready", partial: "needs", uncertain: "needs", failed: "failed", cancelled: "stopped" };
const lookOf = (job) => (!isOpen(job) && job.reviewed ? "done" : LOOKS[job.status] || "next");

/* "Trip to Brașov  Working": the line above the messages that belong to a background task */
function taskChip(work) {
  const chip = make("button", `chip look-${lookOf(work)}`);
  chip.type = "button";
  chip.innerHTML = '<svg width="18" height="24" viewBox="0 0 18 24" aria-hidden="true"><path stroke-width="1.6" d="M17 8H9a6 6 0 0 0-6 6v10"/></svg>';
  chip.append(make("b", "cut", work.goal.split("\n")[0]), make("span", "look-ink", lookWords(work)));
  chip.addEventListener("click", () => openTask(work.id, true));
  return chip;
}

function workCard(work) {
  if (work.kind === "background") return taskChip(work);
  const card = make("section", `work-card ${work.kind} ${work.status}`);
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
  if (work.status === "working" && work.steps.length > 1) {
    const stop = make("button", "small stop-task", "Stop");
    stop.setAttribute("aria-label", "Stop " + (work.goal || work.id));
    stop.type = "button";
    stop.addEventListener("click", () => stopWork(work));
    card.append(stop);
  } else if (!isOpen(work) && work.steps.length > 1) {
    card.append(make("p", "note", finishedNote(work)));
  }
  return card;
}

function stepAction(label) {
  return /^(read|reading|open|opened|edit|edited|write|wrote|inspect|check)\b.*\bfile\b|^(read|reading|open file|edit file|write file)\b/i.test(label) ? "file"
    : /^(run|ran|running|terminal|command)\b/i.test(label) ? "command"
    : /^(search|searching|found|find|look up|looking up)\b/i.test(label) ? "search" : "other";
}

/* What the big Dot does while a tool runs: "reading", "searching" or "acting"; "" when none runs. */
function dotDoing(work) {
  const step = work?.status === "working" ? work.steps.findLast((one) => one.status === "running") : null;
  if (!step) return "";
  const action = stepAction(step.title || "");
  if (action === "search") return "searching";
  return action === "file" || /^(check|look)\b/i.test(step.title || "") ? "reading" : "acting";
}

function stepRow(step, index) {
  const row = make("li", "step " + step.status);
  row.dataset.action = stepAction(String(step.title || ""));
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
  const detail = [step.status !== "error" && STEP_STATE[step.status], step.detail].filter(Boolean).join(" · ");
  const expandable = detail || sources.length;
  const head = make(expandable ? "summary" : "div", "step-head");
  const caption = make("b", "", step.title);
  // Only show a recognized file's basename inline. Keep the argument list in Details.
  if (row.dataset.action === "file" && ["running", "ok"].includes(step.status)) {
    const name = String(step.detail || "").split(", ")[0].split(/[\\/]/).pop();
    if (/^[\w .()-]{1,90}\.[a-z0-9]{1,8}$/i.test(name)) caption.append(make("span", "ink-file", name));
  }
  head.append(caption);
  // What went wrong is what Jarvis says about it; the step only keeps the details for a click
  if (step.status === "error") head.append(make("span", "step-failed", STEP_STATE.error));
  if (sources.length) head.append(make("span", "source-total", some(sources.length, "source", "sources")));
  if (step.secs >= 0.1) head.append(make("span", "step-time", step.secs.toFixed(1) + " s"));
  if (!expandable) {
    row.append(head);
    return row;
  }
  const details = make("details");
  details.dataset.step = step.id ?? index;
  details.open = ["asking", "running", "stopped", "unknown"].includes(step.status);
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
  if (previous === focused) restore = card;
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
  if (works.now?.id === work.id && isOpen(works.now)) window.pywebview.api.send_text("stop");
}

function answerConfirm(answer) {
  // A card that is gone was answered: a second click must never answer another approval.
  if ($("confirm").hidden || $("confirm").dataset.expired) return;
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

/* Earlier chats (in "More"), newest first. The one on screen is the one you are in: opening an
   old one goes on with it. */

let conversations = [];
let openId = null;

async function refreshConversations() {
  if (!window.pywebview?.api) return;
  if ($("find").value.trim()) return findRequests();
  await loadSection($("runs"), () => window.pywebview.api.conversations(), showConversations, { what: "Your chats" });
}

function renderRuns() {
  if ($("find").value.trim()) return;
  const rows = [];
  const activeProject = carried.project || "";
  const ordered = activeProject
    ? [
        ...conversations.filter((item) => item.project_id === activeProject),
        ...conversations.filter((item) => item.project_id !== activeProject),
      ]
    : conversations;
  let day = null;
  for (const item of ordered) {
    const group = item.project_id && item.project_id === activeProject
      ? `Project: ${activeProject}`
      : item.pinned ? "Pinned" : item.project_id ? `Project: ${item.project_id}` : dayLabel(new Date(item.ts * 1000));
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
  if (!query) return refreshConversations();
  await loadSection($("runs"), () => chatTool("find", query), (found) => {
    if (query !== $("find").value.trim()) return;
    $("runs").replaceChildren(...(found || []).map((item) => foundRow(item, query)));
    if (!found?.length) $("runs").append(make("p", "runs-label", `No question or answer has “${query}”.`));
  }, { what: "The search" });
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

/* Empty the page for another conversation. The dots and the yes card live in the chat too. */
function clearChat(id) {
  if (id !== openId) keepDraft(openId, id);
  openId = id;
  currentReply = null;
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
  stayAwake();
  document.body.classList.remove("at-things", "at-protocols", "at-everything", "at-growth", "at-history");
  document.body.classList.toggle("at-home", on);
  showHeadline();
  showAskBox();
  renderRuns();
  if (on) refreshDashboard();
}

/* My things, Protocols and What I can do stand in the place of the conversation. */
function showPage(...names) {
  closePanels();
  stayAwake();
  usedAt = Date.now();
  document.body.classList.remove("at-home", "at-protocols", "at-everything", "at-growth", "at-history");
  document.body.classList.add("at-things", ...names);
  showMakes(false);
  renderRuns();
  const active = document.activeElement;
  if (active !== document.body && active.checkVisibility()) return;
  // The button that led here went away with its page: the keyboard goes on from the new title
  const title = [...document.querySelectorAll(".things > h2, .things-head h2")].find((one) => one.checkVisibility());
  if (!title) return;
  title.tabIndex = -1;
  title.focus({ preventScroll: true });
}

/* Escape with nothing open in front: a task leads back to the list, the list and a page back to the
   chat. Words that are being typed and a protocol that is being changed stay. */
function stepBack(from) {
  closePanels();
  if (document.body.classList.contains("places-shown") || (from.matches?.("textarea, input") && from.type !== "checkbox" && from.value)) return;
  if ($("desk").contains(from)) {
    if (deskTask) return openTask(null, true);
    chooseDesk(false);
    return $($("tasks-button").checkVisibility() ? "tasks-button" : "ask-input").focus();
  }
  if (!atThings() || !$("protocol-editor").hidden) return;
  showHome(!$("chat").querySelector(".message"));
  $("ask-input").focus();
}

const atHome = () => document.body.classList.contains("at-home");
const atThings = () => document.body.classList.contains("at-things");

/* Conversations stay open until the user chooses to start a new one or go Home. */
function leaveOldConversation() {
  return;
}

function setLevel(dbfs) {
  const level = dbfs === null ? 0 : Math.min(1, Math.max(0, (dbfs + 60) / 35));
  if (document.body.classList.contains("focus")) $(stageOn ? "stage-orb" : "hero").style.setProperty("--level", level);
  if (dbfs !== null || lastStatus !== "speaking") holo.level(level);
}

function setMuted(value) {
  muted = value;
  $("mute-button").classList.toggle("muted", muted);
  $("mute-button").querySelector(".mute-label").textContent = muted ? "Turn the microphone on" : "Mute the microphone";
  setStatus(lastStatus);
}

let userName = "";

function greeting() {
  const hour = new Date().getHours();
  const hello = hour < 5 ? "Up late" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  return hello + (userName ? `, ${userName}` : "");
}

/* An error stays until the next turn. One that is only news goes away by itself (forSecs). */
let bannerTimer = 0;

function showBanner(message, forSecs = 0) {
  clearTimeout(bannerTimer);
  if (forSecs) bannerTimer = setTimeout(forgetNotHeard, forSecs * 1000);
  $("banner").textContent = message;
  $("banner").hidden = false;
  refreshAttention();
}

/* The voice part stopped: what happened, and the report for Claude */
async function showBroken(what) {
  voiceBroken = true;
  voiceRecovering = false;
  hideBanner();
  $("broken-what").textContent = what;
  $("broken-note").textContent = "";
  $("broken").hidden = false;
  showHeadline();
  refreshStageActivity();
  $("broken-report").textContent = await window.pywebview.api.broken_report();
}

$("broken-retry").addEventListener("click", () => {
  $("broken-note").textContent = "Starting…";
  window.pywebview.api.restart_voice();
});
$("broken-copy").addEventListener("click", async () => {
  const copied = await window.pywebview.api.copy_broken();
  $("broken-note").textContent = copied ? "Copied. Nothing in it names you, your keys or your files." : "Windows didn't let Jarvis use the clipboard. Try again.";
});

function forgetNotHeard() {
  hideBanner();
  if (outcome?.kind === "not_heard") setOutcome(null);
}

function hideBanner() {
  clearTimeout(bannerTimer);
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
  if (kind === "jarvis") {
    message.append(waveMark());
    renderReply(bubble, text);
    foldOlderAnswers();
  } else renderAsked(bubble, text);
  const meta = make("div", "meta");
  meta.append(make("span", "", timeLabel(date)));
  if (FROM_PHONE[channel]) meta.append(make("span", "from-phone", FROM_PHONE[channel]));
  if (kind === "user" && !state?.private) {
    meta.append(metaButton("Not what I said? Fix it", () => fixMessage(message)),
      metaButton("See in talk log", () => openTalkLog({ text: message.raw, ts: message.date / 1000 })));
  }
  message.append(bubble);
  if (kind === "jarvis") message.append(answerBar(message));
  message.append(meta);
  if (text) finishAnswer(message);
  for (const older of $("chat").querySelectorAll(".message.newest")) older.classList.remove("newest");
  message.classList.add("newest");
  addToChat(message, open);
  return message;
}

/* The four little bars of a voice, before what Jarvis says and what you said out loud */
function waveMark() {
  const wave = make("span", "say-wave");
  wave.setAttribute("aria-hidden", "true");
  wave.append(make("i"), make("i"), make("i"), make("i"));
  return wave;
}

/* An answer to one message of Jarvis is sent with that message in front (chat.js replyTo):
   here it is drawn as a small line above your words. */
const ANSWERS_TO = /^About “([^”]+)”: ([\s\S]+)$/;

function renderAsked(bubble, text) {
  const about = text.match(ANSWERS_TO);
  if (!about) return void (bubble.textContent = text);
  bubble.append(make("small", "asked-about cut", about[1]), make("span", "", about[2]));
}

function openResult(node, text, photo = null) {
  document.dispatchEvent(new CustomEvent("result-open", {detail: {node, text, photo}}));
}

function resultButton(node, text, photo = null) {
  const button = metaButton(photo ? "Gallery" : "Edit result", () => openResult(node, text(), photo));
  button.classList.add("result-launch");
  return button;
}

function metaButton(text, action) {
  const button = make("button", "wrong", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

/* Keeps an answer on the start page ("pin", "add") or in the open project, under what you asked */
const keepAnswer = (message, kind, action) =>
  window.pywebview.api.change_thing(kind, action, askedBefore(message)?.raw || "", message.raw);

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
  delete works.now;
  stageWorkChanged();
  const message = addMessage("user", text, new Date(), true, channel);
  message.spoken = spoken;
  if (spoken) {
    message.classList.add("said");
    message.prepend(waveMark());
  }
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

// Never after a step that may have changed something: a write that failed (a draft that timed
// out) may still have gone through, so asking again could make it twice.
function canAskAgain(work = works.now) {
  if (!turnText || cannotAsk()) return false;
  if (!work || work.goal !== turnText) return true;
  return !work.steps.some((step) => step.asked || (step.writes && step.status === "error")
    || ["ok", "unknown", "asking", "running"].includes(step.status));
}

const askAgainAction = () => ({ label: "Ask again", title: "Sends your request again as a new request. Anything that needs your yes asks again.",
  run: () => window.pywebview.api.send_text(turnText) });

const NOT_HEARD_SECS = 8;

function showError(event) {
  // A microphone that can't hear you stays on the screen: that one needs you.
  showBanner(plainText(event.message), event.outcome === "not_heard" && !event.reason ? NOT_HEARD_SECS : 0);
  const text = plainText(event.message);
  if (event.outcome === "incomplete") {
    setOutcome({ kind: "incomplete", label: "Speech incomplete", text, action: canAskAgain() ? askAgainAction() : null });
  } else if (event.outcome === "not_heard") {
    wordsPending = false; // the recording is over: what comes next is a new turn
    setOutcome({ kind: "not_heard", label: "Didn't catch that", text, action: null });
  } else if (event.reason === "offline") {
    setOutcome({ kind: "offline", label: "Offline", text, action: canAskAgain() ? askAgainAction() : null });
  } else if (event.turn && lastStatus !== "loading") {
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
  // The failed step says that it failed and Jarvis says why: here only the button, when there is one.
  if (outcome.kind !== "uncertain" && !(outcome.kind === "failed" && outcome.action)) return;
  const card = make("section", `outcome-card ${outcome.kind}`);
  card.setAttribute("aria-label", outcome.label);
  if (outcome.kind === "uncertain") card.append(make("b", "", outcome.label), make("p", "", outcome.text));
  if (outcome.action) card.append(button());
  addToChat(card, false);
}

/* Something waits for the user (a yes, an error, how a turn ended): the big screen's controls
   stay bright while the page rests. The rest still stops moving. */
function refreshAttention() {
  document.body.classList.toggle("attention", !$("confirm").hidden || !$("banner").hidden || !$("broken").hidden || Boolean(outcome));
}

/* In an open conversation: the last sentence was for somebody else. */
/* Sound that opened no request, and why: one quiet line for a few seconds, in every look. It says
   the reason only, never the words. */
const IGNORED = {
  playing: "Something is playing, so I only listen for “Jarvis” or the talk key.",
  echo: "That was my own voice, so I left it.",
  noise: "That was only an “um”, so I left it.",
  phone: "Your phone heard that too and took care of it.",
  no_words: "I heard a sound but no words, so I left it.",
  stranger: "That didn't sound like you, so I left it.",
};
const QUIET_NOTE_SECS = 7;
let whyQuietTimer = 0;

function showQuietly(text, forSecs = QUIET_NOTE_SECS) {
  if (!text) return;
  clearTimeout(whyQuietTimer);
  $("ignored-note").textContent = $("announcer").textContent = text;
  $("ignored-note").hidden = false;
  whyQuietTimer = setTimeout(() => { $("ignored-note").hidden = true; }, forSecs * 1000);
}

/* Windows' choice was a virtual cable: said once, not at every start of the voice */
let otherMicrophoneSaid = "";

function sayOtherMicrophone(event) {
  const mic = (event.pair || "").split(" / ")[0];
  if (otherMicrophoneSaid === mic) return;
  otherMicrophoneSaid = mic;
  showQuietly(`“${event.avoided}” isn't a real microphone, so I'm listening with “${mic}”.`, 15);
}

function markOverheard() {
  const message = lastMessage("user");
  if (!message) return;
  message.classList.add("overheard");
  message.querySelector(".meta").append(make("span", "", "Not for me, I think. I stayed quiet."));
  renderRuns();
}

let streamRenderRaf = 0;

function flushStreamReply() {
  if (streamRenderRaf) {
    cancelAnimationFrame(streamRenderRaf);
    streamRenderRaf = 0;
  }
  if (!currentReply) return;
  renderReply(currentReply.querySelector(".bubble"), currentReply.raw);
  followReply();
}

function addReplyText(text) {
  if (!currentReply && !$("confirm").hidden && text.trim() === $("confirm").dataset.prompt) return;
  if (!currentReply) currentReply = addMessage("jarvis", "", new Date(), !document.body.classList.contains("at-growth"));
  if (!currentReply.raw && text && document.body.matches(".ink,[data-scene=orbit]")) {
    const writing = make("span", "orbit-activity", "Writing");
    writing.id = "orbit-writing";
    writing.setAttribute("role", "status");
    currentReply.querySelector(".bubble").before(writing);
  }
  currentReply.raw += text;
  $("thinking").hidden = true;
  if (!streamRenderRaf) streamRenderRaf = requestAnimationFrame(flushStreamReply);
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
  showBrief(false);
  showHome(true);
  if (lastStatus !== "idle" || isOpen(works.now) || !$("confirm").hidden) return;
  window.pywebview.api.leave_conversation();
}

/* The typing box. Its big button talks while the box is empty, sends what you typed, and
   stops Jarvis while it is busy. */

let lastTyped = "";

const BUTTON_LABELS = { talk: "Talk: hold it, or click and click again when you're done", send: "Send", stop: "Stop" };

function showAskBox() {
  const input = $("ask-input");
  const shown = document.body.dataset.state;
  const empty = !input.value.trim();
  const job = !empty ? "send" : ["thinking", "speaking"].includes(shown) ? "stop" : "talk";
  const button = $("ask-main");
  $("ask").classList.toggle("empty", empty);
  button.classList.toggle("on", latched);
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
  if (shown === "listening") return latched ? "Click the microphone again when you're done" : "";
  if (shown === "loading") return "Starting up…";
  const file = carried.files[carried.files.length - 1];
  if (file) return `Ask about ${file.name}`;
  if (carried.project) return `Ask about ${carried.project}, or add something to it`;
  return document.body.classList.contains("focus") ? "Ask Jarvis anything…" : "Talk, or type here";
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
  else text = withReply(text);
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

/* Every talk button works both ways: hold it while you talk, or click it, talk, and click it
   again. latched: the microphone is open after such a click. */
let latched = false;
let pressedAt = 0;

function pressTalk(event) {
  if (event.button) return;
  event.currentTarget.setPointerCapture(event.pointerId);
  if (latched) return release();
  pressedAt = Date.now();
  press();
}

function releaseTalk() {
  if (!held || latched) return;
  if (Date.now() - pressedAt > TOO_SHORT_MS) return release();
  latched = true;
  showAskBox();
}

/* The keyboard: Enter or Space on a talk button starts, and once more ends. */
function toggleTalk(event) {
  if (event.detail !== 0) return;
  if (latched) return release();
  press();
  latched = held;
  showAskBox();
}

function talkWith(button, wanted = () => true) {
  button.addEventListener("pointerdown", (event) => {
    talkClick = wanted();
    if (talkClick) pressTalk(event);
  });
  button.addEventListener("pointerup", releaseTalk);
  button.addEventListener("pointercancel", releaseTalk);
  button.addEventListener("click", (event) => { if (wanted()) toggleTalk(event); });
}

/* The click that ended the talking isn't a "Stop", although the button says so by then. */
let talkClick = false;
function clickMain(event) {
  const job = $("ask-main").dataset.job;
  if (talkClick && event.detail) return;
  if (job === "send") sendTyped();
  else if (job === "stop") window.pywebview.api.send_text("Stop");
}

/* Voice mode has one big button */
function showStageTalk() {
  const shown = document.body.dataset.state;
  $("stage-talk").textContent = shown === "listening" ? "Listening" : ["thinking", "speaking"].includes(shown) ? "Stop" : "Talk";
  $("stage-talk").disabled = muted || cannotAsk();
}

let timers = [];
let timerChips = new Map(); // what is drawn: the timer, its chip, the big screen's small one, and how long it was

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

/* Every second. A chip stays the same one while its timer runs: drawn again, the × would lose the
   keyboard, or a click that was just on its way. */
function renderTimers() {
  const now = Date.now() / 1000;
  timers = timers.filter((timer) => timer.due > now - 2);
  const before = timerChips;
  timerChips = new Map(timers.map((timer) => {
    const key = `${timer.id}@${timer.due}@${timer.label}`;
    return [key, before.get(key) || timerChip(timer, timer.due - now)];
  }));
  const chips = [...timerChips.values()];
  for (const { timer, row, small, length } of chips) {
    const left = timer.due - now;
    const when = timer.kind === "timer" || left < 3600 ? formatLeft(left) : shortTimeLabel(new Date(timer.due * 1000));
    row.classList.toggle("soon", timer.kind === "timer" && left < 60);
    row.style.setProperty("--left", Math.max(0, left / length).toFixed(3));
    row.querySelector(".glance-time").textContent = when;
    small.title = small.querySelector(".glance-text").textContent = `${timer.label} ${when}`;
  }
  if (timerChips.size === before.size && [...timerChips.keys()].every((key) => before.has(key))) return;
  $("timers").replaceChildren(...chips.map(({ row }) => row));
  $("stage-timers").replaceChildren(...chips.slice(0, 2).map(({ small }) => small));
}

function timerChip(timer, left) {
  const icon = timer.kind === "timer" ? "timer" : "reminder";
  const row = glanceChip(icon, timer.label);
  row.classList.add(timer.kind);
  const cancel = make("button", "", "×");
  cancel.title = "Cancel";
  cancel.setAttribute("aria-label", `Cancel ${timer.label}`);
  cancel.addEventListener("click", async () => {
    timers = await window.pywebview.api.cancel_timer(timer.id);
    renderTimers();
  });
  row.append(make("span", "glance-time"), cancel);
  return { timer, row, small: glanceChip(icon, timer.label), length: Math.max(left, 1) };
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
  $("brand-clock").textContent = `${$("clock").textContent}, ${$("today").textContent}`;
  renderTimers();
}

async function refreshDashboard() {
  if (!window.pywebview?.api) return;
  await loadSection($("home-data"), () => window.pywebview.api.dashboard(), showDashboard,
    { what: "Your timers and suggestions", waits: false });
}

function showDashboard(data) {
  timers = data.timers;
  renderTimers();
  renderWeather(data.weather);
  userName = data.name;
  showHeadline();
  renderSince(data.since || []);
  renderOffers(data);
  renderPins(data.pins);
  renderNumbers(data.today);
  showSuggested(data);
  renderSetup(data.setup);
}

let dailyLimit = 0;

function renderNumbers(today) {
  dailyLimit = today.limit;
  $("bar-questions").textContent = today.questions ? some(today.questions, "question", "questions") : "";
  const used = today.limit && today.spent ? today.spent.dollars / today.limit : 0;
  const spent = today.spent ? groupCost(today.spent) : "$0";
  $("bar-spent").textContent = spent + (today.limit ? ` of ${money(today.limit)}` : "");
  $("rail-spent").hidden = !today.limit;
  countTo($("rail-spent-now"), today.spent?.dollars >= 0.01 ? `$${today.spent.dollars.toFixed(2)}` : spent);
  $("rail-spent-limit").textContent = today.limit ? `of ${money(today.limit)} a day` : "";
  for (const place of [$("bar-spent"), $("rail-spent-now")]) {
    place.classList.toggle("warn", used >= 0.8 && used < 1);
    place.classList.toggle("bad", used >= 1);
  }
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
      : "Your calendar and email couldn't be read just now", connect ? "Reconnect" : "Try again",
      connect ? async () => {
        const res = await window.pywebview.api.connect_google();
        if (res?.error) openConnect("google");
        else showBanner("Google sign-in opened in your browser. Your cards will refresh once you finish.");
      } : ask("What's on my calendar today?"));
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
const ideaStrokes = {
  "Play some music": "M9 18V5l11-2v13M9 9l11-2M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0M20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  "What's on my screen?": "M2 5h20v13H2zM8 21h8M12 18v3",
  "Research something": "M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0M16 16l5 5",
  "How was my day?": "M4 5h16v16H4zM4 10h16M8 3v4M16 3v4"
};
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
    button.dataset.icon = offer.icon;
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
    const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const path = document.createElementNS(icon.namespaceURI, "path");
    path.setAttribute("d", ideaStrokes[title] || "M6 3l14 9-14 9z");
    icon.setAttribute("viewBox", "0 0 24 24");
    icon.setAttribute("aria-hidden", "true");
    icon.append(path);
    button.prepend(icon);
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
  await loadSection($("about-body"), () => window.pywebview.api.about_you(), renderAbout);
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
  showPage();
  $("things-message").textContent = "";
  if (await loadSection($("things-cards"), () => window.pywebview.api.things(), renderThings, { what: "Your library" })) loadTodos();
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
  $("project-title").textContent = name;
  forgetSection($("project-body"));
  openPanel("project");
  await loadSection($("project-body"), () => window.pywebview.api.things(), (things) => {
    const project = things.projects.find((item) => item.name === name);
    if (project) renderProject(project);
    else closePanels(); // deleted in the meantime
  });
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
  await loadSection($("todo-list"), () => window.pywebview.api.todo_list(), showTodos, { what: "Your to-dos" });
}

function showTodos({ tasks, error }) {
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
  fillMicrophones($("bar-mic"));
}

async function quickSetting(key, value) {
  hideBanner();
  state.settings = await window.pywebview.api.quick_setting(key, value);
  fillSettings();
}

function press() {
  if (held || $("talk").disabled) return;
  held = true;
  window.pywebview.api.press();
}

function release() {
  if (!held) return;
  held = latched = false;
  window.pywebview.api.release();
  showAskBox();
}

function showPrivacy(enabled) {
  document.dispatchEvent(new Event("result-clear"));
  state.private = enabled;
  document.dispatchEvent(new Event("privacy-changed"));
  backgroundJobs.clear();
  for (const id of Object.keys(workCards)) delete workCards[id];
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
  $("thinking").hidden = true;
  $("privacy-banner").hidden = !enabled;
  $("privacy-button").lastChild.textContent = enabled ? "Exit private chat" : "Private chat";
  $("privacy-button").setAttribute("aria-pressed", enabled);
}

for (const id of ["privacy-button", "privacy-banner"]) {
  $(id).addEventListener("click", () => window.pywebview.api.set_private(!state.private));
}
$("pause-jobs").addEventListener("change", async event => {
  const enabled = event.target.checked;
  await window.pywebview.api.pause_paid_jobs(enabled);
  state.settings.pause_paid_jobs = enabled;
});

talkWith($("talk"));
talkWith($("ask-main"), () => $("ask-main").dataset.job === "talk");
$("ask-main").addEventListener("click", clickMain);
const stageStops = () => ["thinking", "speaking"].includes(document.body.dataset.state);
talkWith($("stage-talk"), () => !stageStops());
$("stage-talk").addEventListener("click", (event) => {
  if (!(talkClick && event.detail) && stageStops()) window.pywebview.api.send_text("Stop");
});
$("unmute").addEventListener("click", () => window.pywebview.api.toggle_mute());
$("performance-refresh").addEventListener("click", refreshPerformance);
$("why-slow").addEventListener("click", showWhySlow);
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
function openRouterSettings() {
  $("claude-key").value = "";
  return openModels("OpenRouter");
}
$("provider-router").addEventListener("click", openRouterSettings);
$("connect-provider").addEventListener("click", openRouterSettings);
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
$("ask-input").addEventListener("input", showAskBox);
$("ask-input").addEventListener("keydown", askKey);
$("ask").addEventListener("click", (event) => {
  if (!event.target.closest("button, select, label, .file")) $("ask-input").focus();
});
document.addEventListener("keydown", typeAnywhere);
window.addEventListener("resize", showAskBox);
$("pick-file").addEventListener("click", () => window.pywebview.api.pick_file());
$("home-button").addEventListener("click", goHome);
$("rail-spent").addEventListener("click", openSpending);
document.querySelector(".brand").addEventListener("click", goHome);
$("talk-freely").addEventListener("click", () => window.pywebview.api.set_conversation(!talkingFreely));
$("bar-mode").addEventListener("change", (event) => quickSetting("listen_mode", event.target.value));
$("bar-mic").addEventListener("change", (event) => {
  quickSetting("input_device", event.target.value === "" ? null : Number(event.target.value));
});
async function chooseBrain(brain) {
  if (providersNow.brain && brain !== providersNow.brain) {
    const provider = providersNow.providers.find(item => item.id === brain);
    const destination = brain === "claude" ? "Anthropic (Claude)" :
      provider ? [modelName(provider), provider.base_url].filter(Boolean).join(" · ") : brain;
    if (!window.confirm(`Switch to ${destination}?\n\nFuture requests can include conversation history, file excerpts and tool results. Private chat also sends requests to the selected service.`)) {
      renderProviders(providersNow);
      return;
    }
  }
  hideBanner();
  renderProviders(await window.pywebview.api.choose_brain(brain));
}

$("brain").addEventListener("change", (event) => chooseBrain(event.target.value));
$("jobs-brain").addEventListener("change", async (event) => {
  renderProviders(await window.pywebview.api.choose_jobs_brain(event.target.value));
});
$("bar-brain").addEventListener("change", (event) => {
  if (event.target.value !== ADD_PROVIDER) return chooseBrain(event.target.value);
  event.target.value = $("brain").value; // still the one that answers, until another is added
  openModels("", true);
});
$("quiet-switch").addEventListener("change", async (event) => {
  renderAutomation(await window.pywebview.api.set_do_not_disturb(event.target.checked));
});
setInterval(() => { if (!document.hidden) refreshAutomation(); }, 5000);
setInterval(() => { if (!document.hidden) leaveOldConversation(); }, 30000);
setInterval(() => { if (!document.hidden) refreshPlayer(); }, PLAYER_EVERY_SECS * 1000);
document.addEventListener("visibilitychange", () => {
  if (document.hidden || !window.pywebview?.api) return;
  tickClock();
  tickStageClock();
  refreshDashboard();
  refreshAutomation();
  refreshPlayer();
});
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
$("start-with-windows").addEventListener("change", async (event) => {
  event.target.checked = await window.pywebview.api.set_start_with_windows(event.target.checked);
});
$("language").addEventListener("change", () => {
  fillSttOptions($("language").value, $("stt").value);
  fillTtsOptions($("language").value, $("tts").value);
  showEdgeVoice();
  saveSoon("stt", "tts"); // another language can need another one
});
$("tts").addEventListener("change", showKokoroVoice);
for (const id of ["edge-rate", "edge-pitch"]) $(id).addEventListener("input", showVoiceSliders);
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
$("preview-backup").addEventListener("click", () => soundCheck(false, false, true));
$("cartesia-preview").addEventListener("click", () => previewCartesia());
$("cartesia-key-form").addEventListener("submit", saveCartesiaKey);
$("cartesia-remove").addEventListener("click", () => changeCartesia("remove"));
$("cartesia-free").addEventListener("change", (event) => changeCartesia("free_only", event.target.checked));
$("cartesia-day").addEventListener("change", (event) => changeCartesia("day", Number(event.target.value)));
$("calibrate").addEventListener("click", () => soundCheck(true));
$("stop-check").addEventListener("click", () => window.pywebview.api.stop_sound_check());
$("mic-check").addEventListener("click", checkMicrophone);
$("mic-check-cancel").addEventListener("click", () => window.pywebview.api.stop_sound_check());
$("mic-check-other").addEventListener("click", () => $("input-device").focus());
$("basic-voice").addEventListener("click", () => showSettingsTab("voice"));
document.addEventListener("keydown", (event) => {
  if (event.key === "F11") {
    event.preventDefault();
    if (!event.repeat) setStage(!stageOn);
  }
  if (event.key !== "Escape" || event.defaultPrevented || event.repeat) return;
  if (event.target.closest?.("dialog[open]")) return;
  if (document.querySelector(":popover-open")) return; // Escape closes that menu first
  if (!$("board").hidden) closeBoard();
  else if ($("scrim").hidden && document.body.matches(".focus.at-home.brief-shown")) {
    showBrief(false);
    $("brief-button").focus();
  } else if (!$("scrim").hidden) closePanels();
  else if (!stageOn) stepBack(event.target);
  else if (document.body.classList.contains("chat-open")) openDrawer(null, true);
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
$("stage-chat").addEventListener("click", () => openDrawer("chat", true));
setInterval(() => { if (!document.hidden) tickStageClock(); }, 15000);
$("board-close").addEventListener("click", closeBoard);
tickClock();
setInterval(() => { if (!document.hidden) tickClock(); }, 1000);

$("backup-data")?.addEventListener("click", async () => {
  const status = $("backup-status");
  if (!window.pywebview?.api?.backup_data) return;
  status.textContent = "Creating backup…";
  const result = await window.pywebview.api.backup_data();
  status.textContent = result.error ? `Backup failed: ${result.error}` : `Saved backup to ${result.path}`;
});
// Keep push-to-talk inactive until the native bridge is ready.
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
  refreshConversations();
  window.pywebview.api.providers().then(renderProviders).catch(console.warn);
  refreshDashboard();
  setInterval(() => { if (!document.hidden) refreshDashboard(); }, 30000);
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
    openConnect("claude");
    $("claude-key").focus();
  }
});

// A separate input keeps local questions out of the normal composer, draft and history paths.
{
  const sheet = $("local-only"), input = $("local-only-input"), output = $("local-only-output");
  let generation = 0;
  $("local-only-open").onclick = () => sheet.showModal();
  $("local-only-close").onclick = () => sheet.close();
  sheet.addEventListener("close", () => {
    generation++;
    input.value = output.textContent = "";
    $("local-only-send").disabled = false;
  });
  $("local-only-form").onsubmit = async event => {
    event.preventDefault();
    const turn = ++generation;
    $("local-only-send").disabled = true;
    output.textContent = "Waiting for Ollama…";
    try {
      const reply = await window.pywebview.api.private_local_question(input.value);
      if (turn === generation) output.textContent = reply;
    } catch {
      if (turn === generation) output.textContent = "Local model unavailable. No cloud fallback.";
    } finally {
      if (turn === generation) $("local-only-send").disabled = false;
    }
  };
}
