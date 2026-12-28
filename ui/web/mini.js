/* The small window: the newest sentence and its answer. Nothing is kept here. */
const $ = (id) => document.getElementById(id);
const STATES = { idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking", error: "Offline" };
const WORDS = { listening: "I'm listening…", thinking: "Thinking…" };
let answer = "";
let asking = false;
let asked = null; // which question the buttons answer

const mini = {
  onEvent(event) {
    if (event.type === "arrive") {
      document.body.dataset.motion = event.still ? "still" : "auto";
      document.documentElement.dataset.accent = event.accent || "mint";
      document.body.classList.toggle("light", event.theme === "light" ||
        (event.theme === "windows" && matchMedia("(prefers-color-scheme: light)").matches));
      document.body.classList.remove("arriving");
      if (!event.still && !asking) {
        void document.body.offsetWidth;
        document.body.classList.add("arriving");
      }
      return;
    }
    if (event.type === "facts") {
      timers = event.timers;
      return showFacts();
    }
    if (event.type === "privacy") jobs.clear();
    if (event.type === "work" && event.work.kind === "background") {
      jobs.set(event.work.id, event.work);
      return showFacts();
    }
    if (event.type === "reset") {
      $("heard").textContent = "";
      ask(null);
    } else if (event.type === "status") setStatus(event.value);
    else if (event.type === "user") {
      $("heard").textContent = `“${event.text}”`;
      newAnswer();
    }
    else if (event.type === "assistant") {
      answer += event.text;
      if (!asking) say(splitReply(answer).spoken.trim() || "It's in the window.");
    }
    else if (event.type === "assistant_end") answer += " ";
    else if (["overheard", "stranger"].includes(event.type) && !asking) say("Not for me, I think.");
    else if (event.type === "ignored" && event.why === "playing") $("heard").textContent = "Something is playing: say “Jarvis” first.";
    else if (event.type === "confirm") ask(event.prompt, event.preview, event.id);
    else if (event.type === "work" && event.work.kind === "now") showStep(event.work);
  },
};

/* Running timers and background tasks, in a few words at the bottom */
let timers = [];
const jobs = new Map();
const OPEN = ["queued", "working", "waiting", "needs_you", "paused", "verifying"];

function showFacts() {
  const now = Date.now() / 1000;
  const parts = timers.filter((timer) => timer.due > now).map((timer) => {
    const left = Math.round(timer.due - now);
    return `${timer.label} ${left >= 3600 ? `${Math.floor(left / 3600)} h ${Math.floor(left % 3600 / 60)} min` : `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`}`;
  });
  const open = [...jobs.values()].filter((job) => OPEN.includes(job.status));
  const plan = open.length === 1 && open[0].plan?.length ? open[0].plan : null;
  if (open.length) parts.push(plan ? `Task: ${plan.filter((item) => item.done).length} of ${plan.length} steps` : `${open.length} ${open.length === 1 ? "task" : "tasks"} going`);
  $("facts").textContent = parts.join(" · ");
}
setInterval(() => { if (!document.hidden && timers.length) showFacts(); }, 1000);

function setStatus(value) {
  document.body.dataset.state = value;
  if (!asking) $("status").textContent = STATES[value] || "Ready";
  $("stop").hidden = asking || !["thinking", "speaking"].includes(value);
  if (value === "listening") {
    $("heard").textContent = "";
    newAnswer();
  }
  if (WORDS[value] && !answer.trim() && !asking) say(WORDS[value]);
}

function newAnswer() {
  answer = "";
  if (!asking) say("");
}

/* The text without the Markdown signs. The box shows its last lines. */
function say(text) {
  const line = document.createElement("span");
  line.textContent = text.replace(/\*\*|`|^#+ /gm, "").trim();
  $("said").replaceChildren(line);
  $("said").scrollTop = asking ? 0 : $("said").scrollHeight;
}

function showStep(work) {
  const step = work.steps.findLast((one) => one.status === "running");
  if (step && !asking && !answer.trim()) say([step.title, step.detail].filter(Boolean).join(": "));
}

/* When there is more to see (a whole email), the yes is given in the big window. */
function ask(prompt, preview, id) {
  asking = Boolean(prompt);
  asked = id;
  document.body.classList.toggle("asking", asking);
  $("buttons").hidden = !asking;
  $("yes").hidden = Boolean(preview);
  $("look").hidden = !preview;
  if (asking) {
    $("status").textContent = "Approval needed";
    $("stop").hidden = true;
    say(prompt.replace(/ Say yes or no\.$/, ""));
    if ($("said").scrollHeight > $("said").clientHeight) {
      $("yes").hidden = true;
      $("look").hidden = false;
      $("said").textContent = "Open Jarvis to review the full request before deciding.";
    }
  } else {
    say("");
    answer = "";
    setStatus(document.body.dataset.state);
  }
}

$("yes").addEventListener("click", () => window.pywebview.api.answer(asked, true));
$("no").addEventListener("click", () => window.pywebview.api.answer(asked, false));
$("stop").addEventListener("click", () => window.pywebview.api.stop());
for (const id of ["open", "look", "expand"]) $(id).addEventListener("click", () => window.pywebview.api.open());
$("dismiss").addEventListener("click", () => window.pywebview.api.dismiss());
