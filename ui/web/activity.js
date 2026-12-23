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

// The same list as STATUSES in core/work.py (a test compares them).
const TASK_STATUS = {
  queued: "Queued", working: "Working on it…", waiting: "Waiting", needs_you: "Needs you",
  verifying: "Checking the results", done: "Done", partial: "Partly done", failed: "Failed",
  cancelled: "Cancelled", uncertain: "Not sure it went through",
};
const OPEN_STATUSES = ["queued", "working", "waiting", "needs_you", "verifying"];

function renderAutomation(data) {
  const task = $("task");
  const previous = document.activeElement?.dataset.queueAction;
  const jobs = state?.private ? [] : data.jobs || (data.task ? [data.task] : []);
  const running = jobs.filter(j => j.status !== "queued" && OPEN_STATUSES.includes(j.status))
    .sort((a,b) => Number(b.status === "needs_you") - Number(a.status === "needs_you"));
  const queued = jobs.filter(j => j.status === "queued")
    .sort((a,b) => b.priority - a.priority || a.started - b.started);
  const history = jobs.filter(j => !running.includes(j) && !queued.includes(j));
  const summary = running.length + " active · " + queued.length + " queued · " + history.length + " recent";
  if ($("job-summary").textContent !== summary) $("job-summary").textContent = summary;
  task.replaceChildren();
  if (!jobs.length) task.append(make("p", "note", state?.private ? "Hidden in private chat." :
    "Ask Jarvis to work on something in the background."));
  for (const job of [...running, ...queued, ...history]) {
    const row = make("article", "queue-job " + job.status);
    const actions = make("div", "job-actions");
    const action = (label, handler) => {
      const button = smallButton(label, async () => {
        button.disabled = true;
        try {
          const data = await handler();
          if (data?.quiet) renderAutomation(data);
        } catch {
          button.textContent = "Retry " + label.toLowerCase();
        } finally { button.disabled = false; }
      });
      button.dataset.queueAction = job.id + label;
      button.setAttribute("aria-label", label + " · " + job.goal);
      actions.append(button);
    };
    const label = TASK_STATUS[job.status] || job.status;
    const head = make("div", "queue-heading");
    const when = new Date(job.started * 1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
    head.append(make("span", "task-status " + job.status, label),
      make("span", "queue-time", when));
    row.append(head, make("p", "task-goal", job.goal));
    const references = [job.project, job.format_from && "Format from " + job.format_from];
    for (const kind of ["Preference", "Project note"]) {
      const count = (job.sources || []).filter(value => value === kind).length;
      if (count) references.push(count + " " + kind.toLowerCase() + (count > 1 ? "s" : ""));
    }
    if (references.some(Boolean)) row.append(make("p", "job-context", references.filter(Boolean).join(" · ")));
    if (job.step) row.append(make("p", "note task-result", job.step));
    if (job.status === "queued") {
      if (job.parent) row.append(make("p", "note task-result", "After " + job.parent));
      if (job.priority) row.append(make("p", "note task-result", "High priority"));
      else action("Prioritize", () => window.pywebview.api.prioritize_task(job.id));
    }
    if (job.status === "needs_you") action("Review", () => {
      closePanels();
      if (stageOn) openDrawer("chat");
      $("confirm-no").focus();
    });
    if (isOpen(job)) action("Stop task", () => window.pywebview.api.cancel_task(job.id));
    if (job.board) action("Open report", async () => {
      if (await window.pywebview.api.show_report(job.id)) closePanels();
      else throw new Error("Report unavailable");
    });
    for (const line of [job.result, ...(job.receipts || [])]) {
      if (line) row.append(make("p", "note task-result", line));
    }
    if (actions.children.length) row.append(actions);
    task.append(row);
  }
  if (previous) {
    const next = [...task.querySelectorAll("button")].find(b => b.dataset.queueAction === previous);
    (next || $("activity-close")).focus({preventScroll:true});
  }
  $("quiet-card").hidden = !data.quiet.available;
  $("quiet-switch").checked = data.quiet.on;
  $("quiet-note").textContent = !data.quiet.on
    ? "Jarvis may speak up about meetings, email and rain."
    : data.quiet.until
      ? `Quiet until ${clock(data.quiet.until)}. Timers still ring.`
      : "Quiet until you turn it off. Timers still ring.";
}

/* Every action waiting for a yes (core/approvals.py), newest first, each with Yes and No. */
let approvalList = [];

function showApprovals(list) {
  approvalList = list || [];
  const box = $("approvals");
  box.replaceChildren();
  box.hidden = !approvalList.length;
  if (approvalList.length) box.append(make("h3", "", "Waiting for your yes"));
  for (const item of [...approvalList].reverse()) {
    const row = make("article", "queue-job needs_you");
    row.dataset.approval = item.id;
    row.append(make("p", "task-goal", item.summary));
    if (item.preview) row.append(make("p", "note task-result", item.preview));
    const buttons = make("div", "job-actions");
    buttons.append(smallButton("Yes", () => answerApproval(item.id, true)),
      smallButton("No", () => answerApproval(item.id, false)));
    row.append(buttons);
    box.append(row);
  }
  // A workspace review is also available when the voice pipeline is offline.
  const newest = approvalList.at(-1);
  if (newest?.source === "workspace") {
    if ($("confirm").hidden || $("confirm").dataset.prompt !== newest.summary) {
      showConfirm(newest.summary, newest.preview);
    }
    $("confirm").dataset.review = newest.id;
  } else if ($("confirm").dataset.review) {
    showConfirm(newest?.summary, newest?.preview);
  }
  const more = approvalList.length - 1;
  $("confirm-more").hidden = more < 1;
  $("confirm-more").textContent = more === 1 ? "1 more waiting" : more + " more waiting";
  watchExpiry();
  document.dispatchEvent(new Event("approvals-changed"));
}

/* An approval has its own end time: at that moment its buttons stop working, before the
   engine's own notice arrives, so an old yes can never be pressed. */
let expiryTimer = 0;
function watchExpiry() {
  clearTimeout(expiryTimer);
  const now = Date.now() / 1000;
  for (const item of approvalList) {
    if (item.expires && item.expires <= now) item.expired = true;
  }
  for (const row of document.querySelectorAll("#approvals [data-approval]")) {
    const item = approvalList.find(one => one.id === row.dataset.approval);
    if (!item?.expired) continue;
    row.querySelectorAll("button").forEach(button => (button.disabled = true));
    if (!row.querySelector(".approval-expired")) row.append(make("p", "note approval-expired", "Expired. Nothing was done."));
  }
  decorateConfirm();
  if (approvalList.some(item => item.expired)) {
    refreshStageActivity();
    showHeadline();
  }
  const next = Math.min(...approvalList.filter(item => !item.expired && item.expires).map(item => item.expires));
  if (Number.isFinite(next)) expiryTimer = setTimeout(watchExpiry, Math.max(50, (next - now) * 1000 + 30));
}

/* The yes card names the verified target and when the question ends. */
function decorateConfirm() {
  const card = $("confirm");
  if (card.hidden) return;
  const summary = card.dataset.prompt?.replace(/ Say yes or no\.$/, "");
  const item = approvalList.find(one => one.id === card.dataset.review) ||
    [...approvalList].reverse().find(one => one.summary === summary);
  $("confirm-target").hidden = !item?.target;
  $("confirm-target").textContent = item?.target ? "Target: " + item.target : "";
  const expired = Boolean(item?.expired);
  if (expired) card.dataset.expired = "yes";
  else delete card.dataset.expired;
  $("confirm-expiry").hidden = !item?.expires;
  $("confirm-expiry").textContent = expired ? "This request expired. Nothing was done."
    : item?.expires ? "Answer by " + new Date(item.expires * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : "";
  for (const id of ["confirm-yes", "confirm-no"]) $(id).disabled = expired || cannotAsk();
}

function answerApproval(id, yes) {
  if (yes) document.dispatchEvent(new Event("approval-given")); // the hologram's ripple
  window.pywebview.api.answer_approval(id, yes);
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
    [row.reason ? `${row.status}: ${row.reason.replaceAll("_", " ")}` : row.status,
      { ok: "ok", empty: "ok", error: "bad" }[row.status] || ""],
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
    make("span", "turn-said", turn.text_kept === 0 ? "(words not kept)" : turn.text || "(no words understood)"),
    make("span", "turn-reply", turn.text_kept === 0 ? "" : turn.reply || "(no answer)"));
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
  $("keep-history").checked = data.keep_history;
  const count = data.recordings_count;
  $("recordings-count").textContent = count ? `${count} ${count === 1 ? "recording is" : "recordings are"} kept until you delete them.` : "none are kept now.";
  $("recordings-ask").hidden = data.recordings_asked;
  $("recordings-ask-text").textContent = data.keep_recordings
    ? "Jarvis has been keeping the sound of the last 50 things you said, on this PC only, so you can play what it heard. It goes on doing that until you choose."
    : "Jarvis can keep the sound of the last 50 things you said, on this PC only, so you can play what it heard. Nothing is recorded until you say yes.";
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
