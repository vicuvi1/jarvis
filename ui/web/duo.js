/* What stands around the conversation: the menu on the left with your channels and protocols, the
   "Make" row, answering one message of Jarvis, the views, and in voice mode the tasks around the
   hologram. The tasks on the right are in desk.js. */

/* Channels are your projects: Jarvis keeps the chats, files and tasks of the open one together. */
const CHANNEL_COLOURS = 5;
const RAIL_PROTOCOLS = 5;

function railRow(text, count, action) {
  const row = make("button", "nav");
  row.type = "button";
  row.append(make("span", "cut", text), make("small", "", count || ""));
  row.addEventListener("click", action);
  return row;
}

async function refreshRail() {
  if (!window.pywebview?.api) return;
  const api = window.pywebview.api;
  const [things, protocols] = await Promise.all([api.things(), api.protocols()]);
  renderChannels(things?.projects || []);
  $("rail-protocols").replaceChildren(...(protocols?.protocols || []).slice(0, RAIL_PROTOCOLS).map((one) => {
    const row = railRow(one.name[0].toUpperCase() + one.name.slice(1), "", ask(`Start the ${one.name} protocol`));
    row.insertAdjacentHTML("afterbegin", '<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true"><path stroke-width="1.6" d="M6.5 4.5l9 5.5-9 5.5z"/></svg>');
    row.title = `Start “${one.name}”`;
    return row;
  }));
}

function renderChannels(projects) {
  if (!projects.length) {
    const first = make("div", "idea-card");
    const text = make("span", "idea-words");
    text.append(make("b", "", "Your first project"), make("small", "", "One place for its chats, files and tasks"));
    first.append(text, smallButton("Create", nameChannel));
    return void $("channels").replaceChildren(first);
  }
  $("channels").replaceChildren(...projects.map((project) => {
    const open = project.open;
    const row = railRow(project.name, project.items.length, () => openChannel(open ? "close" : "open", project.name));
    const dot = make("i", "channel-dot");
    dot.dataset.colour = project.id % CHANNEL_COLOURS;
    row.prepend(dot);
    row.setAttribute("aria-pressed", open);
    row.title = open ? "Close this project" : `Work in ${project.name}`;
    menuOn(row, () => [
      [open ? "Close it" : "Open it", () => row.click()],
      ["See what is in it", () => { openPanel("project"); renderProject(project); }],
    ]);
    return row;
  }));
}

async function openChannel(action, name) {
  const things = await window.pywebview.api.change_thing("project", action, null, name);
  if (things?.message) showBanner(things.message);
  renderChannels(things?.projects || []);
}

function nameChannel() {
  $("channel-name").hidden = false;
  $("channel-name").focus();
}

/* The number at "More": what waits behind it (something to connect, questions in the talk log). In
   the main window the talk log stands in History, so its questions are counted there. */
function countMore() {
  const [connect, questions] = ["bar-setup", "bar-questions"].map((id) => parseInt($(id).textContent, 10) || 0);
  const waiting = connect + (document.body.classList.contains("ink") ? 0 : questions);
  $("more-news").textContent = waiting || "";
  $("more-news").title = waiting ? "Waiting for you: something to connect, or a question in the talk log" : "";
  $("history-news").textContent = questions || "";
  $("history-news").title = questions ? "Questions waiting in the talk log" : "";
}

/* "Make": the first words of what you want, ready to finish */
const MAKES = [["Document", "Make a document about "], ["Slides", "Make slides about "], ["Table", "Make a table of "],
  ["Flashcards", "Make flashcards from "], ["Picture", "Make a picture of "], ["Do it on my screen", "Jarvis Live: "], ["Show me how", "Guide me: "]];
const MAKE_WORDS = new RegExp(`^(${MAKES.map(([, words]) => words.trim()).join("|")})\\s*`, "i");

function showMakes(open) {
  $("makes").hidden = !open;
  $("make-button").setAttribute("aria-expanded", open);
}

$("makes").append(...MAKES.map(([name, words]) => smallButton(name, () => {
  showMakes(false);
  startTyping(words + $("ask-input").value.trimStart().replace(MAKE_WORDS, ""));
})));

/* Answer one message of Jarvis: a line above the typing box says which one. */
const REPLY_CHARS = 200;
let replyingTo = "";

function replyTo(text) {
  replyingTo = text.replace(/[“”]/g, '"').replace(/\s+/g, " ").trim().slice(0, REPLY_CHARS);
  $("replying").hidden = !replyingTo;
  $("replying").querySelector(".cut").textContent = `Reply to: ${replyingTo}`;
  if (replyingTo) $("ask-input").focus();
}

/* The words to send. "yes", "stop" and commands stay as they are: they must be heard as such. */
function withReply(text) {
  const about = replyingTo;
  replyTo("");
  return about && $("confirm").hidden && text.split(/\s+/).length > 1 ? `About “${about}”: ${text}` : text;
}

/* Voice mode: up to four tasks around the hologram, each with a line of light to its part of the
   ring. holo.js looks up the names by data-job. */
const TAG_LOOKS = ["needs", "work", "ready", "paused", "next"];

function showTasksAround() {
  const shown = state?.private ? [] : deskJobs.filter((job) => TAG_LOOKS.includes(lookOf(job)))
    .sort((a, b) => TAG_LOOKS.indexOf(lookOf(a)) - TAG_LOOKS.indexOf(lookOf(b)) || b.started - a.started).slice(0, HOLO_JOBS);
  holo.show(shown.map((job) => ({ id: job.id, pct: deskPart(job), waits: lookOf(job) === "needs" })));
  const looks = JSON.stringify(shown.map((job) => [job.id, job.goal, job.status, job.reviewed, deskPart(job)]));
  if ($("stage-tags").dataset.shows === looks) return; // keep a name under the pointer
  $("stage-tags").dataset.shows = looks;
  $("stage-tags").replaceChildren(...shown.map((job) => {
    const tag = make("button", `stage-tag look-${lookOf(job)}`);
    tag.type = "button";
    tag.dataset.job = job.id;
    const part = lookOf(job) === "work" && deskPart(job) ? `, ${deskPart(job)}%` : "";
    tag.append(make("b", "cut", job.goal.split("\n")[0]), make("span", "look-ink", lookWords(job) + part));
    tag.addEventListener("click", () => openTask(job.id, true));
    return tag;
  }));
}

/* A task that starts gets its light from the hologram, a finished one gives it back. */
let lookBefore = new Map();

function flyLights() {
  const place = (id) => document.querySelector(`#desk-list [data-job="${CSS.escape(id)}"] .task-ring, .stage-tag[data-job="${CSS.escape(id)}"]`);
  for (const job of lookBefore.size ? deskJobs : []) {
    const before = lookBefore.get(job.id);
    if (!before && isOpen(job)) holo.fly(place(job.id));
    else if (before === "work" && lookOf(job) === "ready") holo.fly(place(job.id), true);
  }
  lookBefore = new Map(deskJobs.map((job) => [job.id, lookOf(job)]));
}

$("new-channel").addEventListener("click", nameChannel);
$("channel-name").addEventListener("keydown", (event) => {
  if (event.key === "Escape") event.target.blur();
  if (event.key !== "Enter") return;
  event.preventDefault();
  const name = event.target.value.trim();
  event.target.blur();
  if (name) openChannel("open", name);
});
$("channel-name").addEventListener("blur", (event) => {
  event.target.value = "";
  event.target.hidden = true;
});
$("make-button").addEventListener("click", () => {
  if (atThings()) goHome();
  showMakes($("makes").hidden);
  if (!$("makes").hidden) $("makes").firstElementChild.focus({ preventScroll: true });
});
$("replying").querySelector("button").addEventListener("click", () => replyTo(""));
$("voice-mode").addEventListener("click", () => (stageOn ? openDrawer(null, true) : setStage(true)));
for (const button of document.querySelectorAll("[data-view]")) button.addEventListener("click", () => showView(button.dataset.view));
$("more-menu").addEventListener("click", (event) => {
  if (event.target.closest(".place, .run") && !event.target.closest(".run-dots, #signal-options")) $("more-menu").hidePopover();
});
for (const id of ["bar-setup", "bar-questions"]) new MutationObserver(countMore).observe($(id), { childList: true });

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !document.body.classList.contains("ambient") || !$("scrim").hidden || !$("board").hidden) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  document.body.classList.remove("ambient");
}, true);

// The buttons of a question must stay in sight when the conversation gets smaller, and once its card has
// grown to its full size: while it comes up it is smaller, so its buttons would end up too low.
function keepQuestionInSight() {
  if (!$("confirm").hidden) $("confirm").scrollIntoView({ block: "end", behavior: "instant" });
}
new ResizeObserver(keepQuestionInSight).observe($("chat"));
$("confirm").addEventListener("animationend", keepQuestionInSight);

document.addEventListener("privacy-changed", () => {
  replyTo("");
  showTasksAround();
});
window.addEventListener("pywebviewready", () => refreshRail().catch(console.warn));
