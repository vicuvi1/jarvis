/* Tasks: the list of jobs beside the conversation, and each job's own thread. In the normal window
   it is a column on the right; on the big screen it slides in opposite the conversation, with the
   hologram between them. Private chat has no tasks. */

const DESK_GROUPS = [
  ["Needs you", (job) => job.status === "needs_you"],
  ["Working", (job) => ["working", "verifying", "waiting"].includes(job.status)],
  ["Paused", (job) => job.status === "paused"],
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
  else if (!document.querySelector(".desk-row.dragged")) renderDesk();
}

/* Only the groups the user chose ("" is all), or what the search finds in every job ever done */
let deskShown = "";
let deskFound = null;

function renderDesk() {
  const list = $("desk-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.closest("[data-task]")?.dataset.task : null;
  const parts = [];
  const jobs = deskFound || deskJobs;
  const groups = DESK_GROUPS.map(([name, belongs]) => [name, jobs.filter(belongs)]).filter(([, group]) => group.length);
  if (!groups.some(([name]) => name === deskShown)) deskShown = "";
  for (const [name, group] of groups) {
    if (deskShown && name !== deskShown) continue;
    if (name === "Up next") group.sort((a, b) => b.priority - a.priority || a.started - b.started);
    const box = make("section", "desk-group");
    box.dataset.group = name;
    box.append(make("h3", "", name), ...group.map(deskRow));
    if (name === "Up next" && group.length > 1 && !deskFound) sortable(box);
    parts.push(box);
  }
  if (!parts.length) {
    parts.push(make("p", "note desk-empty", state?.private ? "Tasks are hidden in private chat." : deskFound ? "No task has these words."
      : "Ask for something that takes a while, or for a few things at once. Each gets its own place here, and you can keep talking."));
  }
  $("desk-states").replaceChildren(...(groups.length > 2 ? [["All", jobs], ...groups].map(([name, group]) =>
    filterButton(`${name} ${group.length}`, name === (deskShown || "All"), () => {
      deskShown = name === "All" ? "" : name;
      renderDesk();
    })) : []));
  list.replaceChildren(...parts);
  if (focused) list.querySelector(`[data-task="${focused}"]`)?.focus({ preventScroll: true });
}

/* "6 min · $0.12 · 4 sources" */
function deskNumbers(job) {
  const time = job.worked ? (job.worked < 90 ? `${Math.round(job.worked)} s` : `${Math.round(job.worked / 60)} min`) : "";
  const cost = job.spent ? (job.spent < 0.005 ? "under 1 cent" : `$${job.spent.toFixed(2)}`) : "";
  const pages = deskWork(job)?.counts?.sources || job.pages;
  const guess = job.estimate && !cost ? `probably $${job.estimate.dollars.toFixed(2)}, ${Math.max(1, Math.round(job.estimate.secs / 60))} min` : "";
  return [time, cost, pages ? some(pages, "source", "sources") : "", guess].filter(Boolean).join(" · ");
}

const deskWork = (job) => backgroundJobs.get(job.id);

function deskRow(job) {
  const row = make("div", `desk-row ${job.status}`);
  const open = make("button", "desk-job");
  open.type = "button";
  open.dataset.task = row.dataset.job = job.id;
  open.append(make("strong", "", job.goal.split("\n")[0]));
  // The group already says the state; here is what the group doesn't say.
  const result = (job.result || "").split("\n")[0];
  const asked = approvalList.filter((item) => item.job_id === job.id && !item.expired);
  const note = asked.length ? "" : job.status === "working" ? job.step || "Working out what's next"
    : isOpen(job) ? (job.status === "needs_you" ? "Waiting for your yes" : ["queued", "paused"].includes(job.status) ? "" : TASK_STATUS[job.status])
      : job.status === "done" ? result : [TASK_STATUS[job.status], result].filter(Boolean).join(" · ");
  if (note) open.append(make("span", "", note));
  const numbers = deskNumbers(job);
  if (numbers) open.append(make("small", "", numbers));
  if (isOpen(job) && job.total) {
    const meter = make("progress");
    meter.max = job.total;
    meter.value = job.done;
    meter.setAttribute("aria-label", `${job.done} of ${job.total} steps done`);
    open.append(meter);
  }
  open.addEventListener("click", () => openTask(job.id, true));
  row.append(open, ...asked.map(deskApproval));
  menuOn(row, () => deskMenu(job));
  return row;
}

/* What can be done with a job, for the right click and the buttons in its thread */
function deskMenu(job) {
  const now = [];
  if (["working", "waiting", "needs_you"].includes(job.status)) now.push(["Pause", () => deskDo("pause", job.id)]);
  if (job.status === "paused") now.push(["Go on", () => deskDo("resume", job.id)]);
  if (isOpen(job)) now.push(["Stop task", () => window.pywebview.api.cancel_task(job.id).then(refreshDesk)]);
  else {
    now.push(["Run again…", () => runAgain(job)]);
    if (!job.reviewed) now.push(["Mark as done", () => reviewTask(job, true)]);
  }
  now.push(["Repeat…", () => openTask(job.id).then(() => { $("desk-repeat").hidden = false; $("desk-repeat-time").focus(); })]);
  if (job.board) now.push(["Open report", () => window.pywebview.api.show_report(job.id)]);
  return now;
}

async function deskDo(action, ...args) {
  const problem = await window.pywebview.api.task(action, ...args);
  if ($("desk-thread").hidden) { if (problem) showBanner(problem); } else $("desk-error").textContent = problem || "";
  await refreshDesk();
  return !problem;
}

async function reviewTask(job, done) {
  await window.pywebview.api.review_task(job.id, done);
  openTask(null, true);
  refreshDesk();
}

/* The same job again: its words come back in the box, to change before it starts */
let deskAgain = false;
async function runAgain(job) {
  await openTask(job.id);
  deskAgain = true;
  $("desk-input").value = job.goal;
  $("desk-input").focus();
  $("desk-send").textContent = "Start";
  $("desk-error").textContent = "Change the words if you like, then press Start. It becomes a new task.";
}

/* Waiting jobs can be dragged (or moved with Alt+↑ and Alt+↓) into another order. */
function sortable(box) {
  const ids = () => [...box.querySelectorAll(".desk-row")].map((row) => row.dataset.job);
  for (const row of box.querySelectorAll(".desk-row")) {
    row.draggable = true;
    row.title = "Drag to change the order";
    row.addEventListener("dragstart", (event) => {
      event.dataTransfer.setData("text/plain", row.dataset.job);
      row.classList.add("dragged");
    });
    row.addEventListener("dragend", () => { row.classList.remove("dragged"); deskDo("order", ids()); });
    row.addEventListener("dragover", (event) => {
      const dragged = box.querySelector(".dragged");
      if (!dragged || dragged === row) return;
      event.preventDefault();
      const half = row.getBoundingClientRect().top + row.offsetHeight / 2;
      row[event.clientY < half ? "before" : "after"](dragged);
    });
    row.addEventListener("keydown", (event) => {
      const other = event.altKey && { ArrowUp: row.previousElementSibling, ArrowDown: row.nextElementSibling }[event.key];
      if (!other?.matches(".desk-row")) return;
      event.preventDefault();
      other[event.key === "ArrowUp" ? "before" : "after"](row);
      row.querySelector(".desk-job").focus();
      deskDo("order", ids());
    });
  }
}

/* A file dragged over a job belongs to that job when it is dropped there (ui/app.py on_drop). */
let deskDropOver = null;
document.addEventListener("dragover", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  const over = event.target.closest?.(".desk-row")?.dataset.job || (event.target.closest?.("#desk-thread") ? deskTask : null);
  if (over === deskDropOver) return;
  document.querySelector(".drop-over")?.classList.remove("drop-over");
  if (over) (document.querySelector(`.desk-row[data-job="${over}"]`) || $("desk-thread")).classList.add("drop-over");
  deskDropOver = over;
  window.pywebview.api.drop_on_task(over);
});
document.addEventListener("drop", () => {
  document.querySelector(".drop-over")?.classList.remove("drop-over");
  deskDropOver = null;
  setTimeout(() => deskChanged(), 600);
});

async function openTask(id, focus = false) {
  if (id === deskTask) return;
  const before = deskTask;
  deskTask = id;
  window.pywebview?.api.look_at_task(id);
  $("desk-list").hidden = Boolean(id);
  $("desk-thread").hidden = $("desk-back").hidden = !id;
  $("desk-title").hidden = $("desk-tools").hidden = Boolean(id);
  $("desk-repeat").hidden = true;
  deskAgain = false;
  $("desk-send").textContent = "Send";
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
  if (thread.steps?.length || thread.sources?.length) nodes.push(howItWasDone(thread, box.querySelector(".desk-how")?.open));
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

function howItWasDone(thread, open) {
  const box = make("details", "desk-how");
  box.open = Boolean(open);
  box.append(make("summary", "", ["How it was done", thread.steps?.length && some(thread.steps.length, "step", "steps"),
    thread.sources?.length && some(thread.sources.length, "source", "sources")].filter(Boolean).join(" · ")));
  const list = make("ol");
  for (const step of thread.steps || []) {
    const line = make("li", step.status, step.title);
    if (step.detail) line.append(make("small", "", step.detail));
    if (step.secs) line.append(make("small", "", `${step.secs.toFixed(1)} s`));
    list.append(line);
  }
  const pages = make("div", "sources");
  pages.append(...(thread.sources || []).filter((one) => one.url?.startsWith("https://")).map((one) => link(one.title || one.url, one.url)));
  box.append(list, pages);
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
  const buttons = deskMenu(job).map(([label, action]) => smallButton(label, action));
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
  if (deskAgain) {
    if (await deskDo("again", id, text)) openTask(null, true);
    return;
  }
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
let deskFindTimer = 0;
$("desk-find").addEventListener("input", () => {
  clearTimeout(deskFindTimer);
  deskFindTimer = setTimeout(async () => {
    const words = $("desk-find").value.trim();
    const found = words ? await window.pywebview.api.task("find", words) : null;
    if (words !== $("desk-find").value.trim()) return;
    deskFound = Array.isArray(found) ? found : null;
    renderDesk();
  }, 180);
});
const REPEAT_DAYS = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };
$("desk-repeat-days").append(...Object.entries(REPEAT_DAYS).map(([key, name]) => {
  const button = filterButton(name, true, () => button.setAttribute("aria-pressed", button.getAttribute("aria-pressed") !== "true"));
  button.dataset.day = key;
  return button;
}));
$("desk-repeat").addEventListener("submit", async (event) => {
  event.preventDefault();
  const days = [...document.querySelectorAll('#desk-repeat-days [aria-pressed="true"]')].map((button) => button.dataset.day);
  if (!days.length) return void ($("desk-error").textContent = "Choose at least one day.");
  if (!await deskDo("repeat", deskTask, $("desk-repeat-time").value, days)) return;
  $("desk-repeat").hidden = true;
  $("desk-error").textContent = `It will run at ${$("desk-repeat-time").value}, while Jarvis is open. “What is scheduled?” lists it.`;
});
$("desk-wide").addEventListener("click", () => setDeskWide(!document.body.classList.contains("desk-wide")));

/* Wide: the list as columns side by side, a thread with room for its tables */
function setDeskWide(on) {
  document.body.classList.toggle("desk-wide", on);
  $("desk-wide").setAttribute("aria-pressed", on);
  $("desk-wide").title = on ? "Narrow view" : "Wide view";
  saveLayout({ desk_wide: on || null });
  document.dispatchEvent(new Event("drawer-change"));
}
document.addEventListener("layout-ready", () => {
  resizable($("desk-edge"), $("desk"), "desk", { side: "left", least: 300, most: () => innerWidth * 0.7,
    also: (width) => document.body.style.setProperty("--desk", width ? `${width}px` : "") });
  if (layout.desk_wide) setDeskWide(true);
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
  if (!$("desk").hidden) deskChanged();
});
window.addEventListener("pywebviewready", () => refreshDesk().catch(console.warn));
