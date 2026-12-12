/* The small window: the newest sentence and its answer. Nothing is kept here. */
const $ = (id) => document.getElementById(id);
const FACES = { idle: "idle", listening: "listen", thinking: "think", speaking: "speak", error: "deaf" };
const WORDS = { listening: "I'm listening…", thinking: "Thinking…" };
let answer = "";
let asking = false;

const mini = {
  onEvent(event) {
    if (event.type === "status") setStatus(event.value);
    else if (event.type === "user") {
      $("heard").textContent = `“${event.text}”`;
      newAnswer();
    }
    else if (event.type === "assistant") {
      answer += event.text;
      if (!asking) say(splitReply(answer).spoken.trim() || "It's in the window.");
    }
    else if (event.type === "assistant_end") answer += " ";
    else if (event.type === "overheard") say("Not for me, I think.");
    else if (event.type === "confirm") ask(event.prompt, event.preview);
    else if (event.type === "work" && event.work.kind === "now") showStep(event.work);
  },
};

function setStatus(value) {
  document.body.dataset.state = value;
  if (!asking) document.body.dataset.face = FACES[value] || "idle";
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
}

function showStep(work) {
  const step = work.steps.findLast((one) => one.status === "running");
  if (step && !asking && !answer.trim()) say([step.title, step.detail].filter(Boolean).join(": "));
}

/* When there is more to see (a whole email), the yes is given in the big window. */
function ask(prompt, preview) {
  asking = Boolean(prompt);
  document.body.classList.toggle("asking", asking);
  $("buttons").hidden = !asking;
  $("yes").hidden = Boolean(preview);
  $("look").hidden = !preview;
  if (asking) {
    document.body.dataset.face = "ask";
    $("stop").hidden = true;
    say(prompt.replace(/ Say yes or no\.$/, ""));
  } else {
    answer = "";
    setStatus(document.body.dataset.state);
  }
}

$("yes").addEventListener("click", () => window.pywebview.api.answer(true));
$("no").addEventListener("click", () => window.pywebview.api.answer(false));
$("stop").addEventListener("click", () => window.pywebview.api.stop());
for (const id of ["open", "look"]) $(id).addEventListener("click", () => window.pywebview.api.open());
