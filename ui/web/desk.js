/* Tasks: the list of jobs beside the conversation, and each job's own thread. In the normal window
   it is a column on the right; on the big screen it slides in opposite the conversation, with the
   hologram between them. Private chat has no tasks. */

const DESK_GROUPS = [
  ["Needs you", (job) => job.status === "needs_you"],
  ["Working", (job) => ["working", "verifying", "waiting"].includes(job.status)],
  ["Up next", (job) => job.status === "queued"],
  ["Ready for review", (job) => !isOpen(job) && !job.reviewed],
  ["Done", (job) => !isOpen(job) && job.reviewed],
];
const DESK_OPENS_BY_ITSELF = 1280; // px: narrower windows keep the room for the conversation
let deskJobs = [];
let deskTask = null;
let deskClosedByUser = false;
let deskTimer = 0;
let deskOpener = null;
let deskAsked = 0;

function toggleDesk(open, focus = false) {
  document.body.classList.toggle("desk-open", open);
  $("desk").hidden = !open;
  for (const id of ["desk-button", "stage-tasks"]) $(id).setAttribute("aria-expanded", open);
  // Both drawers and the hologram need room: on a small big screen one drawer at a time.
  if (open && stageOn && innerWidth < 1180 && document.body.classList.contains("chat-open")) openDrawer(null);
  document.dispatchEvent(new Event("drawer-change"));
  renderRuns();
  if (open) {
    if (focus) {
      deskOpener = document.activeElement;
      $("desk-close").focus({ preventScroll: true });
    }
    refreshDesk();
  } else {
    openTask(null);
    if (focus && deskOpener?.isConnected) deskOpener.focus({ preventScroll: true });
    deskOpener = null;
  }
}

function deskChanged() {
  clearTimeout(deskTimer);
  deskTimer = setTimeout(() => refreshDesk().catch(console.warn), 120);
}

async function refreshDesk() {
  if (!window.pywebview?.api) return;
  const asked = ++deskAsked;
  const jobs = state?.private ? [] : (await window.pywebview.api.tasks_list()) || [];
  if (asked !== deskAsked) return; // a newer look is already on its way
  deskJobs = jobs;
  const waiting = deskJobs.filter((job) => job.status === "needs_you" || (!isOpen(job) && !job.reviewed)).length;
  for (const id of ["desk-count", "stage-tasks-count"]) $(id).textContent = waiting || "";
  if ($("desk").hidden) return;
  if (deskTask) await renderThread();
  else renderDesk();
}

function renderDesk() {
  const list = $("desk-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset.task : null;
  const parts = [];
  for (const [name, belongs] of DESK_GROUPS) {
    const group = deskJobs.filter(belongs);
    if (!group.length) continue;
    const box = make("section", "desk-group");
    box.append(make("h3", "", name), ...group.map(deskRow));
    parts.push(box);
  }
  if (!parts.length) {
    parts.push(make("p", "note desk-empty", state?.private ? "Tasks are hidden in private chat."
      : "Ask for something that takes a while, or for a few things at once. Each gets its own place here, and you can keep talking."));
  }
  list.replaceChildren(...parts);
  if (focused) list.querySelector(`[data-task="${focused}"]`)?.focus({ preventScroll: true });
}

function deskRow(job) {
  const row = make("button", `desk-row ${job.status}`);
  row.type = "button";
  row.dataset.task = job.id;
  row.append(make("strong", "", job.goal.split("\n")[0]));
  // The group already says the state; here is what the group doesn't say.
  const result = (job.result || "").split("\n")[0];
  const note = job.status === "working" ? job.step || "Working out what's next"
    : isOpen(job) ? (job.status === "needs_you" ? "Waiting for your yes" : job.status === "queued" ? "" : TASK_STATUS[job.status])
      : job.status === "done" ? result : [TASK_STATUS[job.status], result].filter(Boolean).join(" · ");
  if (note) row.append(make("span", "", note));
  if (isOpen(job) && job.total) {
    const meter = make("progress");
    meter.max = job.total;
    meter.value = job.done;
    meter.setAttribute("aria-label", `${job.done} of ${job.total} steps done`);
    row.append(meter);
  }
  row.addEventListener("click", () => openTask(job.id, true));
  return row;
}

async function openTask(id, focus = false) {
  if (id === deskTask) return;
  const before = deskTask;
  deskTask = id;
  window.pywebview?.api.look_at_task(id);
  $("desk-list").hidden = Boolean(id);
  $("desk-thread").hidden = $("desk-back").hidden = !id;
  $("desk-title").hidden = Boolean(id);
  $("desk-error").textContent = "";
  $("desk-input").value = "";
  $("desk-messages").replaceChildren();
  if (id) {
    if ($("desk").hidden) toggleDesk(true);
    await renderThread();
    $("desk-messages").scrollTop = $("desk-messages").scrollHeight;
    if (focus && deskTask === id) $("desk-input").focus({ preventScroll: true });
  } else {
    renderDesk();
    if (focus) $("desk-list").querySelector(`[data-task="${before}"]`)?.focus({ preventScroll: true });
  }
}

async function renderThread() {
  const id = deskTask;
  const thread = await window.pywebview.api.task_thread(id);
  if (id !== deskTask) return;
  if (!thread) return openTask(null);
  const job = deskJobs.find((one) => one.id === id) || { id, goal: thread.goal, status: "done", reviewed: true };
  const box = $("desk-messages");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const nodes = thread.messages.map((item) => {
    const bubble = make("div", `desk-message ${item.who}`);
    if (item.who === "jarvis") renderReply(bubble, item.text);
    else bubble.textContent = item.text;
    return bubble;
  });
  if (isOpen(job)) nodes.push(deskProgress(job));
  const asked = approvalList.filter((item) => item.job_id === id && !item.expired);
  nodes.push(...asked.map(deskApproval));
  box.replaceChildren(...nodes);
  if (atEnd) box.scrollTop = box.scrollHeight;
  renderDeskActions(job);
  const live = isOpen(job);
  $("desk-input").placeholder = live ? "Change this task" : "Go on with this task";
  $("desk-input").setAttribute("aria-label", $("desk-input").placeholder);
}

/* While it works: its plan as a checklist, or the step it is on. */
function deskProgress(job) {
  const box = make("div", "desk-progress");
  const work = backgroundJobs.get(job.id);
  box.append(make("p", "desk-state " + job.status, job.status === "working" ? job.step || "Working out what's next" : TASK_STATUS[job.status]));
  if (work?.plan?.length) box.append(planList(work.plan));
  return box;
}

function deskApproval(item) {
  const box = make("div", "desk-approval");
  box.append(make("p", "", item.summary));
  if (item.preview) box.append(make("p", "note", item.preview));
  const buttons = make("div", "job-actions");
  buttons.append(smallButton("Yes", () => answerApproval(item.id, true)), smallButton("No", () => answerApproval(item.id, false)));
  box.append(buttons);
  return box;
}

function renderDeskActions(job) {
  const buttons = [];
  const review = (label, done) => smallButton(label, async () => {
    await window.pywebview.api.review_task(job.id, done);
    openTask(null, true);
    refreshDesk();
  });
  if (isOpen(job)) buttons.push(smallButton("Stop task", () => window.pywebview.api.cancel_task(job.id)));
  else if (!job.reviewed) buttons.push(review("Mark as done", true));
  if (job.board) buttons.push(smallButton("Open report", () => window.pywebview.api.show_report(job.id)));
  const labels = buttons.map((button) => button.textContent).join();
  if ($("desk-actions").dataset.shows === job.id + labels) return; // keep a button under the pointer
  $("desk-actions").dataset.shows = job.id + labels;
  $("desk-actions").replaceChildren(...buttons);
}

async function sendToTask(event) {
  event.preventDefault();
  const text = $("desk-input").value.trim();
  const id = deskTask;
  if (!text || !id) return;
  $("desk-send").disabled = true;
  $("desk-error").textContent = "";
  try {
    const answer = await window.pywebview.api.message_task(id, text);
    if (deskTask !== id) return;
    if (answer?.error) $("desk-error").textContent = answer.error;
    else {
      $("desk-input").value = "";
      await refreshDesk();
      $("desk-messages").scrollTop = $("desk-messages").scrollHeight;
    }
  } catch {
    $("desk-error").textContent = "That didn't reach the task. Try again.";
  } finally {
    $("desk-send").disabled = false;
  }
}

$("desk-button").addEventListener("click", () => {
  deskClosedByUser = !$("desk").hidden;
  toggleDesk($("desk").hidden, true);
});
$("stage-tasks").addEventListener("click", () => toggleDesk($("desk").hidden, true));
$("desk-close").addEventListener("click", () => {
  deskClosedByUser = true;
  toggleDesk(false, true);
});
$("desk-back").addEventListener("click", () => openTask(null, true));
$("desk-form").addEventListener("submit", sendToTask);
document.addEventListener("jobs-changed", (event) => {
  if (event.detail?.started && !stageOn && !deskClosedByUser && innerWidth >= DESK_OPENS_BY_ITSELF && $("desk").hidden) toggleDesk(true);
  deskChanged();
});
document.addEventListener("privacy-changed", () => {
  openTask(null);
  refreshDesk();
});
document.addEventListener("approvals-changed", () => {
  if (deskTask && !$("desk").hidden) deskChanged();
});
window.addEventListener("pywebviewready", () => refreshDesk().catch(console.warn));
