/* Tasks, on the right of the conversation: the list, and one open task with its steps, what Jarvis
   thought on the way, and the files it made (files.js). In voice mode the tasks stand around the
   hologram instead (duo.js). Private chat has no tasks. */

const DESK_OPENS_FROM = 1100; // px: narrower windows keep the room for the conversation
let deskJobs = [];
let deskIdeas = [];
let deskPlans = [];
let deskTask = null;
let deskThread = null;
let deskTab = "steps";
let deskTimer = 0;
let deskOpener = null;

function toggleDesk(open, focus = false) {
  document.body.classList.toggle("desk-open", open);
  $("desk").hidden = !open;
  $("desk-button").setAttribute("aria-expanded", open);
  $("tasks-button").setAttribute("aria-pressed", open);
  if (open && stageOn) openDrawer("chat");
  document.dispatchEvent(new Event("drawer-change"));
  if (open) {
    if (focus) {
      deskOpener = document.activeElement;
      $("desk-close").focus({ preventScroll: true });
    }
    refreshDesk();
  } else {
    openTask(null);
    if (focus && deskOpener?.checkVisibility()) deskOpener.focus({ preventScroll: true });
    else if (focus) $("desk-button").focus({ preventScroll: true });
    deskOpener = null;
  }
}

/* What the user opened or closed stays that way, also after a restart. */
function chooseDesk(open) {
  if (!simpleOn()) saveLayout({ desk_closed: open ? null : true });
  toggleDesk(open, true);
}

function deskChanged() {
  clearTimeout(deskTimer);
  deskTimer = setTimeout(refreshDesk, 120);
}

async function refreshDesk() {
  if (!window.pywebview?.api) return;
  const load = async () => (state?.private ? [] : (await window.pywebview.api.tasks_list()) || []);
  await loadSection($("desk-list"), load, showDesk, { what: "Your tasks" });
}

async function showDesk(jobs) {
  deskJobs = jobs;
  const waiting = deskJobs.filter((job) => job.status === "needs_you").length;
  $("tasks-waiting").textContent = $("desk-count").textContent = waiting || "";
  $("tasks-waiting").title = waiting ? "Tasks that need you" : "";
  if (deskTask) await renderThread();
  else if (!$("desk").hidden && !document.querySelector(".task.dragged")) renderDesk();
  showTasksAround();
  flyLights();
}

/* All, only what Jarvis suggests, or only what is planned; or what the search finds in every task
   ever done. Two groups: what matters now, and what is finished (closed until a click). */
const DESK_FILTERS = ["All", "Suggested", "Scheduled"];
const DESK_ORDER = ["needs", "failed", "work", "ready", "paused", "next"];
const deskFolded = new Set(["Finished"]);
let deskShown = "All";
let deskFound = null;
let deskSeen = null; // the tasks that were on the list before: a new one slides in

function renderDesk() {
  const list = $("desk-list");
  const focused = list.contains(document.activeElement) ? document.activeElement.closest("[data-task]")?.dataset.task : null;
  const jobs = deskFound || deskJobs;
  const important = jobs.filter((job) => !["done", "stopped"].includes(lookOf(job)))
    .sort((a, b) => DESK_ORDER.indexOf(lookOf(a)) - DESK_ORDER.indexOf(lookOf(b))
      || (a.status === "queued" ? b.priority - a.priority || a.started - b.started : b.started - a.started));
  const finished = jobs.filter((job) => ["done", "stopped"].includes(lookOf(job)));
  const ideas = state?.private || deskFound ? [] : deskIdeas;
  const plans = state?.private || deskFound ? [] : deskPlans;
  const groups = deskShown === "Suggested" ? [["Suggested", ideas.map(ideaRow)]]
    : deskShown === "Scheduled" ? [["Scheduled", plans.map(planRow)]]
      : [["Important", important.map(deskRow)], ["Finished", finished.map(deskRow)]];
  const parts = groups.filter(([, rows]) => rows.length).map(([name, rows]) => deskGroup(name, rows));
  if (!parts.length) {
    parts.push(make("p", "note desk-empty", state?.private ? "Tasks are hidden in private chat."
      : deskFound ? "No task has these words."
        : { All: "No task here. Add one above and Jarvis starts on it.", Suggested: "Nothing to suggest right now.",
          Scheduled: "Nothing is planned. Say “every morning at 8, …” and it stands here." }[deskShown]));
  }
  $("desk-states").replaceChildren(...DESK_FILTERS.map((name) => {
    const tab = make("button", "tab", name);
    tab.type = "button";
    tab.setAttribute("aria-pressed", name === deskShown);
    tab.addEventListener("click", () => {
      deskShown = name;
      renderDesk();
    });
    return tab;
  }));
  $("desk-add").hidden = deskShown !== "All" || Boolean(state?.private);
  list.replaceChildren(...parts);
  const queued = [...list.querySelectorAll(".look-next[data-job]")];
  if (queued.length > 1 && !deskFound) sortable(queued);
  deskSeen = new Set(deskJobs.map((job) => job.id));
  if (focused) list.querySelector(`[data-task="${focused}"]`)?.focus({ preventScroll: true });
}

function deskGroup(name, rows) {
  const box = make("section", "desk-group");
  box.dataset.group = name;
  const closed = deskFolded.has(name) && !deskFound;
  const head = make("button", "group");
  head.type = "button";
  head.setAttribute("aria-expanded", !closed);
  head.innerHTML = '<svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path stroke-width="1.7" d="M3 5l4 4 4-4"/></svg>';
  head.prepend(make("span", "", name), make("small", "", rows.length));
  head.addEventListener("click", () => {
    deskFolded[closed ? "delete" : "add"](name);
    renderDesk();
    $("desk-list").querySelector(`[data-group="${name}"] .group`)?.focus({ preventScroll: true });
  });
  box.append(head, ...(closed ? [] : rows));
  return box;
}

const deskWork = (job) => backgroundJobs.get(job.id);

/* How far a task is, in percent, by its own checklist */
function deskPart(job) {
  if (!isOpen(job)) return ["done", "partial"].includes(job.status) ? 100 : 0;
  const { completed, total, planned } = deskWork(job) ? taskProgress(deskWork(job)) : { completed: job.done, total: job.total, planned: true };
  return total && planned ? Math.round(100 * completed / total) : 0;
}

/* The ring before a task: its colour is the state, the bright part how far it is */
const RING_ICONS = {
  ready: "M8.8 12.2l2.2 2.2 4.2-4.6", done: "M8.8 12.2l2.2 2.2 4.2-4.6", paused: "M10.3 9.5v5M13.7 9.5v5",
  sched: "M12 8v4.300l2.8 1.7", next: "M12 8v4.300l2.8 1.7", failed: "M12 8.3v4.200M12 15.4v.1",
  idea: "M9.5 15h5M10.5 17.500h3M12 5.500a4.8 4.8 0 0 0-2.7 8.700h5.400A4.8 4.8 0 0 0 12 5.5",
};
const RING_LENGTH = 53.4;

function taskRing(look, part = 0) {
  const ring = make("span", "task-ring");
  const lit = ["ready", "done"].includes(look) ? 100 : ["work", "needs"].includes(look) ? Math.max(8, part) : ["paused", "failed"].includes(look) ? part : 0;
  ring.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true"><circle class="ring-base" cx="12" cy="12" r="8.5"/>
    <circle class="ring-part" cx="12" cy="12" r="8.5" transform="rotate(-90 12 12)" stroke-dasharray="${lit / 100 * RING_LENGTH} 60"/>
    <path d="${RING_ICONS[look] || ""}"/></svg>`;
  return ring;
}

const LOOK_WORDS = { needs: "Needs your yes", work: "Working", ready: "Ready for you", paused: "Paused", stopped: "Stopped",
  next: "Up next", failed: "Failed", done: "Done", idea: "Suggested", sched: "Scheduled" };

function lookWords(job) {
  if (job.status === "waiting" && job.counts?.waiting_for) return `Waiting for ${job.counts.waiting_for}`;
  if (job.status === "waiting" || job.status === "partial" || job.status === "uncertain") return TASK_STATUS[job.status];
  return LOOK_WORDS[lookOf(job)];
}

/* What the state doesn't say: the step it is on, what it asks, or the first line of the result */
function deskNote(job) {
  const asked = approvalList.find((item) => item.job_id === job.id && !item.expired);
  if (asked) return asked.summary;
  if (["working", "verifying"].includes(job.status)) return job.step || "working out what's next";
  if (job.estimate) return `probably $${job.estimate.dollars.toFixed(2)}, ${Math.max(1, Math.round(job.estimate.secs / 60))} min`;
  return isOpen(job) ? "" : (job.result || "").split("\n").find((line) => line.trim()) || "";
}

/* "6 min · $0.12" */
function deskNumbers(job) {
  const time = job.worked ? (job.worked < 90 ? `${Math.round(job.worked)} s` : `${Math.round(job.worked / 60)} min`) : "";
  const cost = job.spent ? (job.spent < 0.005 ? "under 1 cent" : `$${job.spent.toFixed(2)}`) : "";
  return [time, cost].filter(Boolean).join(" · ");
}

function ago(ts) {
  const minutes = Math.floor((Date.now() / 1000 - ts) / 60);
  return minutes < 1 ? "now" : minutes < 60 ? `${minutes} m` : minutes < 1440 ? `${Math.floor(minutes / 60)} h` : `${Math.floor(minutes / 1440)} d`;
}

/* One row: ring, name, age, state and note, and one button. quiet: only seen under the mouse. */
function taskRow({ look, part, title, words, note, age, open, action, quiet, peek }) {
  const row = make("div", `task look-${look}`);
  const main = make("button", "open");
  main.type = "button";
  const text = make("span", "task-text");
  const line = make("span", "task-line cut");
  line.append(make("b", "look-ink", words), note ? `, ${note}` : "");
  const name = make("span", "task-name");
  name.append(make("strong", "cut", title), make("small", "", age || ""));
  text.append(name, line);
  if (peek) text.append(make("span", "peek", peek));
  main.append(taskRing(look, part), text);
  main.addEventListener("click", open);
  row.append(main);
  if (action) {
    const button = make("button", `small task-act${quiet ? " quiet" : ""}`, action[0]);
    button.type = "button";
    button.addEventListener("click", action[1]);
    row.append(button);
  }
  return row;
}

function deskRow(job) {
  const look = lookOf(job);
  const [action, quiet] = { needs: isOpen(job) ? [["See it", () => openTask(job.id, true)]] : [["Done", () => reviewTask(job, true)], true],
    work: [["Pause", () => deskDo("pause", job.id)], true], ready: [["Done", () => reviewTask(job, true)], true],
    failed: [["Done", () => reviewTask(job, true)], true], paused: [["Go on", () => deskDo("resume", job.id)]],
    stopped: [["Again", () => runAgain(job)], true] }[look] || [];
  const result = plainReply(job.result || "").trim();
  const row = taskRow({ look, quiet, action, part: deskPart(job), title: job.goal.split("\n")[0], words: lookWords(job),
    note: deskNote(job), age: ago(job.finished || job.started), open: () => openTask(job.id, true),
    peek: look === "ready" && result.length > 60 ? result.slice(0, 170) : "" });
  row.dataset.job = row.querySelector(".open").dataset.task = job.id;
  row.title = deskNumbers(job);
  row.classList.toggle("fresh", Boolean(deskSeen) && !deskSeen.has(job.id));
  menuOn(row, () => deskMenu(job));
  return row;
}

/* What the start page offers is also here, as tasks nobody started yet */
const ideaRow = (idea) => taskRow({ look: "idea", title: idea.title, words: "Suggested", note: idea.note, open: idea.run,
  action: [idea.action, idea.run] });

const planRow = (plan) => taskRow({ look: "sched", title: plan.title, words: "Scheduled", note: plan.when, open: () => openPlan(plan),
  action: plan.run ? ["Run now", ask(plan.run)] : null, quiet: true });

function openPlan(plan) {
  if (plan.kind === "protocol") $("protocols-button").click();
  else ask("What is scheduled?")();
}

function showSuggested(data) {
  deskIdeas = offersFrom(data).filter((offer) => offer.icon !== "notes" || offer.run === openTalkLog);
  window.pywebview.api.scheduled().then((plans) => {
    deskPlans = plans || [];
    if (!$("desk").hidden && !deskTask) deskChanged();
  }).catch(console.warn);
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
  if (deskTask) openTask(null, true);
  refreshDesk();
}

/* The same job again: its words come back in the box, to change before it starts */
let deskAgain = false;
async function runAgain(job) {
  await openTask(job.id);
  deskAgain = true;
  $("desk-send").setAttribute("aria-label", "Start it again");
  $("desk-input").value = job.goal;
  $("desk-input").focus();
  $("desk-error").textContent = "Change the words if you like, then press Enter. It becomes a new task.";
}

/* Waiting jobs can be dragged (or moved with Alt+↑ and Alt+↓) into another order. */
function sortable(rows) {
  const box = rows[0].parentElement;
  const ids = () => [...box.querySelectorAll(".look-next[data-job]")].map((row) => row.dataset.job);
  for (const row of rows) {
    row.draggable = true;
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
      if (!other?.matches(".look-next[data-job]")) return;
      event.preventDefault();
      other[event.key === "ArrowUp" ? "before" : "after"](row);
      row.querySelector(".open").focus();
      deskDo("order", ids());
    });
  }
}

/* A file dragged over a job belongs to that job when it is dropped there (ui/app.py on_drop). */
let deskDropOver = null;
document.addEventListener("dragover", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  const over = event.target.closest?.(".task")?.dataset.job || (event.target.closest?.("#desk-thread") ? deskTask : null);
  if (over === deskDropOver) return;
  document.querySelector(".drop-over")?.classList.remove("drop-over");
  if (over) (document.querySelector(`.task[data-job="${over}"]`) || $("desk-thread")).classList.add("drop-over");
  deskDropOver = over;
  window.pywebview.api.drop_on_task(over);
});
document.addEventListener("drop", () => {
  document.querySelector(".drop-over")?.classList.remove("drop-over");
  deskDropOver = null;
  setTimeout(() => deskChanged(), 600);
});

async function openTask(id, focus = false) {
  if (id && stageOn) openDrawer("chat");
  if (id === deskTask) return;
  const before = deskTask;
  deskTask = id;
  deskThread = null;
  deskTab = "steps";
  deskAgain = false;
  $("desk-send").setAttribute("aria-label", "Send to this task");
  window.pywebview?.api.look_at_task(id);
  $("desk-all").hidden = Boolean(id);
  $("desk-thread").hidden = !id;
  document.body.classList.toggle("task-open", Boolean(id));
  $("desk-repeat").hidden = true;
  $("desk-error").textContent = $("desk-input").value = "";
  aboutLine(null);
  $("desk-messages").replaceChildren();
  $("desk-tabs").replaceChildren();
  $("desk-actions").replaceChildren();
  $("desk-state").replaceChildren();
  forgetSection($("desk-messages"));
  closeFile();
  if (id) {
    if ($("desk").hidden) toggleDesk(true);
    $("desk-title").textContent = (deskJobs.find((one) => one.id === id)?.goal || "").split("\n")[0];
    if (focus) $("desk-back").focus({ preventScroll: true }); // the row that had it is gone now
    await renderThread(true);
    $("desk-messages").scrollTop = $("desk-messages").scrollHeight;
  } else {
    renderDesk();
    if (focus) $("desk-list").querySelector(`[data-task="${before}"]`)?.focus({ preventScroll: true });
  }
}

async function renderThread(first = false) {
  const id = deskTask;
  await loadSection($("desk-messages"), () => window.pywebview.api.task_thread(id), (thread) => showThread(id, thread, first), { what: "This task" });
}

function showThread(id, thread, first) {
  if (id !== deskTask) return;
  if (!thread) return openTask(null);
  deskThread = thread;
  const job = deskJobs.find((one) => one.id === id) || { id, goal: thread.goal, status: "done", reviewed: true };
  const files = thread.files || [];
  // A finished task shows what it made; while it works you watch the steps.
  if (first && files.length && !isOpen(job)) deskTab = files[0].id;
  if (deskTab !== "steps" && !files.some((file) => file.id === deskTab)) deskTab = "steps";
  $("desk-title").textContent = thread.goal.split("\n")[0];
  const line = $("desk-state");
  line.className = `desk-state look-${lookOf(job)}`;
  const numbers = deskNumbers(job);
  line.replaceChildren(make("b", "look-ink", lookWords(job)), make("span", "", [isOpen(job) ? deskNote(job) : "", numbers].filter(Boolean).map((part) => `, ${part}`).join("")));
  renderDeskTabs(job, files);
  renderThreadSteps(job, thread);
  renderDeskActions(job);
  $("desk-messages").hidden = deskTab !== "steps";
  $("desk-file").hidden = deskTab === "steps";
  if (deskTab !== "steps") showFile(files.find((file) => file.id === deskTab));
  $("desk-input").placeholder = isOpen(job) ? "Change something in this task" : "Go on with this task";
  $("desk-input").setAttribute("aria-label", $("desk-input").placeholder);
}

/* The steps are the newest the window knows; after the end the saved ones. */
const deskSteps = (job, thread) => (isOpen(job) && deskWork(job)?.steps.length ? deskWork(job).steps : thread.steps || []);

function deskStep(step) {
  if (step.status === "thought") return make("p", "think", step.title);
  const row = make("div", `step ${step.status}`);
  row.dataset.action = stepKind(step);
  const text = make("div", "step-words", stepWords(step));
  const file = ["running", "ok"].includes(step.status) && stepFile(step);
  if (file) text.append(make("span", "ink-file", file));
  const detail = [STEP_STATE[step.status], !file && step.detail].filter(Boolean).join(" · ");
  if (detail) text.append(make("small", "", detail));
  const pages = sourceChips(step);
  if (pages) text.append(pages);
  row.append(step.status === "running" ? make("i", "work-dot") : stepIcon(step), text,
    make("small", "step-time", step.secs >= 0.1 ? `${step.secs.toFixed(1)} s` : ""));
  return row;
}

/* Steps and thinking: what you asked, every step with the thoughts between them, what is left of
   the plan, then what was said about it. */
function renderThreadSteps(job, thread) {
  const box = $("desk-messages");
  const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const [asked, ...said] = thread.messages.map((item) => {
    const bubble = make("div", `desk-message ${item.who}`);
    if (item.who === "jarvis") renderReply(bubble, item.text);
    else bubble.textContent = item.text;
    return bubble;
  });
  const steps = deskSteps(job, thread).map(deskStep);
  const left = isOpen(job) ? (deskWork(job)?.plan || []).filter((item) => !item.done).map((item) => deskStep({ title: item.text, status: "plan" })) : [];
  const page = beingWritten.get(job.id);
  if (page) steps.push(page.card);
  else if (job.status === "working" && !steps.some((step) => step.matches(".running"))) {
    steps.push(deskStep({ title: "Working out what's next", status: "running" }));
  }
  const pages = make("div", "sources");
  pages.append(...(thread.sources || []).filter((one) => one.url?.startsWith("https://")).map((one) => link(one.title || one.url, one.url)));
  const waiting = approvalList.filter((item) => item.job_id === job.id && !item.expired).map(deskApproval);
  box.replaceChildren(...[asked, ...steps, ...left, ...waiting, ...said, pages.childElementCount ? pages : null].filter(Boolean));
  if (atEnd) box.scrollTop = box.scrollHeight;
  const newest = deskSteps(job, thread).at(-1);
  $("desk-last").hidden = deskTab === "steps" || !newest;
  if (newest) $("desk-last").replaceChildren(deskStep(newest));
}

function renderDeskTabs(job, files) {
  const tabs = [{ id: "steps", name: "Steps and thinking", busy: job.status === "working" }, ...files];
  const shows = JSON.stringify([tabs, deskTab]);
  if ($("desk-tabs").dataset.shows === shows && $("desk-tabs").childElementCount) return;
  $("desk-tabs").dataset.shows = shows;
  $("desk-tabs").replaceChildren(...tabs.map((tab) => {
    const button = make("button", "tab");
    button.type = "button";
    button.setAttribute("aria-pressed", tab.id === deskTab);
    button.append(make("i", tab.busy ? "tab-dot busy" : tab.id === "steps" ? "tab-dot" : "tab-dot file-dot"), make("span", "", tab.name));
    button.title = tab.name;
    button.addEventListener("click", () => {
      deskTab = tab.id;
      renderThread();
    });
    return button;
  }));
}

function deskApproval(item) {
  const box = make("div", "desk-approval");
  box.append(make("p", "", item.summary));
  if (item.preview) box.append(make("p", "confirm-preview", item.preview));
  const buttons = make("div", "job-actions");
  const yes = make("button", "yes", "Yes");
  yes.type = "button";
  yes.addEventListener("click", () => answerApproval(item.id, true));
  buttons.append(yes, smallButton("No", () => answerApproval(item.id, false)));
  box.append(buttons);
  return box;
}

/* The one or two things you probably want, and the rest behind ⋯ */
function renderDeskActions(job) {
  const menu = deskMenu(job);
  const waiting = approvalList.find((item) => item.job_id === job.id && !item.expired);
  const first = waiting ? [["Yes", () => answerApproval(waiting.id, true)], ["Not yet", () => answerApproval(waiting.id, false)]]
    : menu.filter(([label]) => ["Pause", "Go on", "Stop task", "Mark as done", "Open report"].includes(label));
  const rest = menu.filter(([label]) => !first.some(([one]) => one === label));
  const shows = [job.id, waiting?.id, ...first.map(([label]) => label)].join();
  if ($("desk-actions").dataset.shows === shows) return; // keep a button under the pointer
  $("desk-actions").dataset.shows = shows;
  const more = make("button", "icon", "⋯");
  more.type = "button";
  more.setAttribute("aria-label", "More");
  more.setAttribute("aria-haspopup", "menu");
  more.addEventListener("click", () => showMenu(more, rest));
  $("desk-actions").replaceChildren(...first.map(([label, action]) => {
    const button = make("button", { Yes: "yes", "Mark as done": "keep", "Go on": "keep" }[label] || "small", label);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
  }), ...(rest.length ? [more] : []));
}

async function sendToTask(event) {
  event.preventDefault();
  const typed = $("desk-input").value.trim();
  const id = deskTask;
  if (!typed || !id) return;
  const text = withLine(typed);
  if (deskAgain) {
    if (await deskDo("again", id, typed)) openTask(null, true);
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
      aboutLine(null);
      deskTab = "steps";
      await refreshDesk();
      $("desk-messages").scrollTop = $("desk-messages").scrollHeight;
    }
  } catch {
    $("desk-error").textContent = "That didn't reach the task. Try again.";
  } finally {
    $("desk-send").disabled = false;
  }
}

$("desk-button").addEventListener("click", () => chooseDesk(true));
$("tasks-button").addEventListener("click", () => {
  if (deskTask) openTask(null);
  else chooseDesk($("desk").hidden);
});
$("desk-close").addEventListener("click", () => chooseDesk(false));
$("desk-last").addEventListener("click", () => {
  deskTab = "steps";
  renderThread();
});
$("desk-search").addEventListener("click", () => {
  const open = $("desk-search-row").hidden;
  $("desk-search-row").hidden = !open;
  $("desk-search").setAttribute("aria-pressed", open);
  if (open) return $("desk-find").focus();
  $("desk-find").value = "";
  deskFound = null;
  renderDesk();
});
$("desk-add").addEventListener("submit", (event) => {
  event.preventDefault();
  const goal = $("desk-new").value.trim();
  if (!goal || cannotAsk()) return;
  $("desk-new").value = "";
  hideBanner();
  window.pywebview.api.send_text(`Do this in the background: ${goal}`);
});
let deskFindTimer = 0;
$("desk-find").addEventListener("input", () => {
  clearTimeout(deskFindTimer);
  deskFindTimer = setTimeout(async () => {
    const words = $("desk-find").value.trim();
    const found = words ? await window.pywebview.api.task("find", words) : null;
    if (words !== $("desk-find").value.trim()) return;
    deskFound = Array.isArray(found) ? found : null;
    deskShown = "All";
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
document.addEventListener("layout-ready", () => {
  resizable($("desk-edge"), $("desk"), "desk", { side: "left", least: 300, most: () => innerWidth * 0.7 });
  if (layout.classic && !layout.desk_closed && !layout.simple && innerWidth >= DESK_OPENS_FROM) toggleDesk(true);
});
$("desk-back").addEventListener("click", () => openTask(null, true));
$("desk-form").addEventListener("submit", sendToTask);
/* Claude began to write something long for the open task: the page comes in the place of "Working out what's next" */
document.addEventListener("draft-changed", (event) => {
  const page = beingWritten.get(event.detail);
  if (deskTask !== event.detail || !page || page.card.isConnected) return;
  const box = $("desk-messages");
  const waits = [...box.querySelectorAll(".step.running")].at(-1);
  if (waits) waits.replaceWith(page.card);
  else box.append(page.card);
  page.card.scrollIntoView({ block: "nearest" });
});

document.addEventListener("jobs-changed", (event) => {
  deskChanged();
});
document.addEventListener("privacy-changed", () => {
  openTask(null);
  refreshDesk();
});
document.addEventListener("approvals-changed", () => {
  if (!$("desk").hidden) deskChanged();
});
window.addEventListener("pywebviewready", refreshDesk);
