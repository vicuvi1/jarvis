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
