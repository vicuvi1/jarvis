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
  queued: "Queued", working: "Working on it…", waiting: "Waiting", needs_you: "Needs you", paused: "Paused",
  verifying: "Checking the results", done: "Done", partial: "Partly done", failed: "Failed",
  cancelled: "Cancelled", uncertain: "Not sure it went through",
};
const OPEN_STATUSES = ["queued", "working", "waiting", "needs_you", "paused", "verifying"];

function renderAutomation(data) {
  const jobs = state?.private ? [] : data.jobs || [];
  const open = jobs.filter(isOpen).length;
  const waiting = jobs.filter((job) => job.status === "needs_you").length;
  $("job-summary").textContent = state?.private ? "Hidden in private chat."
    : !open ? "Nothing in the background now." : `${some(open, "task", "tasks")} going${waiting ? `, ${waiting} waiting for your yes` : ""}`;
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

/* What the yes means for the actions asked about most: [the card's heading, the yes button].
   Anything else keeps the plain "Yes, do it". */
const YES_KINDS = {
  google__gmail_send: ["Send this email", "Send email"],
  google__calendar_add: ["Add this to your calendar", "Add event"],
  google__calendar_add_many: ["Add these to your calendar", "Add events"],
  google__calendar_delete: ["Delete this event", "Delete event"],
  calls__place: ["Make this call", "Call"],
  tasks__on_screen: ["Let Jarvis use the screen", "Start"],
};

/* The yes card names the verified target and when the question ends. */
function decorateConfirm() {
  const card = $("confirm");
  if (card.hidden) return;
  const summary = card.dataset.prompt?.replace(/ Say yes or no\.$/, "");
  const item = approvalList.find(one => one.id === card.dataset.review) ||
    [...approvalList].reverse().find(one => one.summary === summary);
  // The headline already says that an approval waits: the card says what the yes will do.
  $("confirm-label").textContent = YES_KINDS[item?.tool]?.[0] || "Before I do this";
  $("confirm-yes").textContent = YES_KINDS[item?.tool]?.[1] || "Yes, do it";
  $("confirm-target").hidden = !item?.target || Boolean(summary?.includes(item.target));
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
  if ($("activity").hidden) return;
  renderAutomation(await window.pywebview.api.automation().catch(console.warn) || { quiet: {} });
}

async function openActivity() {
  openPanel("activity");
  await loadSection($("activity-body"), () => Promise.all([window.pywebview.api.automation(), window.pywebview.api.activity()]), renderActivity);
}

function renderActivity([automation, data]) {
  renderAutomation(automation);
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

/* What the talk log keeps, and the question about recordings; the table is in talk.js */
function showTalkLog(data) {
  $("keep-recordings").checked = data.keep_recordings;
  $("keep-history").checked = data.keep_history;
  const count = data.recordings_count;
  $("recordings-count").textContent = count ? `${count} ${count === 1 ? "recording is" : "recordings are"} kept until you delete them.` : "none are kept now.";
  $("recordings-ask").hidden = data.recordings_asked;
  $("recordings-ask-text").textContent = data.keep_recordings
    ? "Jarvis has been keeping the sound of the last 50 things you said, on this PC only, so you can play what it heard. It goes on doing that until you choose."
    : "Jarvis can keep the sound of the last 50 things you said, on this PC only, so you can play what it heard. Nothing is recorded until you say yes.";
}

/* A sentence that was probably heard wrong, or that went wrong twice: one click or one line */
function renderQuestions(questions) {
  $("questions-none").hidden = questions.length > 0;
  countOnTab("questions", questions.length);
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
