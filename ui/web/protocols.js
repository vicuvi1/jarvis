/* The Protocols page: the list, and the editor where you put steps in a row. */

const STEP_KINDS = {
  open_app: { name: "Open app", field: "name", hint: "Visual Studio Code" },
  open_site: { name: "Open website", field: "url", hint: "github.com" },
  switch: { name: "Switch to window", field: "name", hint: "Chrome" },
  arrange: { name: "Arrange window", field: "how", choices: {
    left: "Left half", right: "Right half", maximize: "Maximize", minimize: "Minimize", restore: "Normal size" } },
  click: { name: "Click a spot" },
  type: { name: "Type text", field: "text", hint: "What to type. Never a password.", long: true },
  keys: { name: "Press keys", field: "keys", hint: "ctrl+s" },
  wait_window: { name: "Wait for window", field: "name", hint: "Spotify" },
  wait: { name: "Wait", field: "seconds", hint: "2", unit: "seconds" },
  volume: { name: "Volume", field: "level", hint: "20", unit: "out of 100" },
  music: { name: "Music", field: "action", choices: {
    play: "Play", pause: "Pause", next: "Next song", previous: "Previous song" } },
  n8n: { name: "Run n8n workflow" },
  song: { name: "Play a song", field: "query", hint: "lofi beats" },
};
const BUTTONS = { left: "Click", double: "Double-click", right: "Right-click" };

/* The protocol being made or changed: { id, name, steps }, or null while the list shows. */
let editing = null;

const atProtocols = () => document.body.classList.contains("at-protocols");

async function openProtocols() {
  closePanels();
  usedAt = Date.now();
  document.body.classList.remove("at-home", "at-everything");
  document.body.classList.add("at-things", "at-protocols");
  renderRuns();
  if (!editing) showProtocols(await window.pywebview.api.protocols());
}

/* After Jarvis said something, a protocol may have ended. */
async function refreshProtocols() {
  if (atProtocols() && !editing) showProtocols(await window.pywebview.api.protocols());
}

function tellProtocols(text, wrong = false) {
  $("protocol-message").textContent = text;
  $("protocol-message").classList.toggle("bad", wrong);
}

function showProtocols({ protocols, error, message, running }) {
  editing = null;
  $("protocol-editor").hidden = true;
  $("protocol-home").hidden = false;
  tellProtocols(error || (running ? "Running. Move the mouse or press Esc to stop it." : message), Boolean(error));
  $("protocol-empty").hidden = protocols.length > 0;
  $("protocol-example").hidden = protocols.length > 0;
  $("protocol-list").replaceChildren(...protocols.map(protocolCard));
}

function protocolCard(protocol) {
  const card = make("article", "protocol-card");
  const head = make("div", "protocol-head");
  const title = make("div", "protocol-title");
  title.append(make("h3", "", protocol.name), make("small", "", `Say “start ${protocol.name} protocol”`));
  const run = make("button", "primary small", "Run");
  run.type = "button";
  run.addEventListener("click", async () => {
    run.disabled = true;
    showProtocols(await window.pywebview.api.run_protocol(protocol.name));
  });
  head.append(title, run, smallButton("Edit", () => editProtocol(protocol)),
    deleteButton(`Delete the protocol ${protocol.name}`, async () => showProtocols(await window.pywebview.api.delete_protocol(protocol.id))));
  const steps = make("ol", "protocol-steps");
  steps.append(...protocol.words.map((words) => make("li", "", words)));
  card.append(head, steps);
  if (protocol.last_run) {
    card.append(make("small", "protocol-last",
      `Last time, ${shortTimeLabel(new Date(protocol.last_run * 1000))}: ${protocol.last_result}`));
  }
  return card;
}

/* Editor */

function editProtocol(protocol) {
  editing = { id: protocol?.id ?? null, name: protocol?.name || "", steps: structuredClone(protocol?.steps || []) };
  $("protocol-home").hidden = true;
  $("protocol-editor").hidden = false;
  $("protocol-name").value = editing.name;
  tellProtocols("");
  showNotes([]);
  showSayIt();
  renderSteps();
  if (!editing.name) $("protocol-name").focus();
}

function showSayIt() {
  const name = $("protocol-name").value.trim().toLowerCase().replace(/\s*protocol\s*/g, " ").trim();
  $("protocol-say").textContent = name ? `You start it with “start ${name} protocol”.` : "One or two words, like work or movie night.";
}

function addStep(kind) {
  const { field, choices } = STEP_KINDS[kind];
  const step = { do: kind };
  if (field) step[field] = choices ? Object.keys(choices)[0] : "";
  if (kind === "click") Object.assign(step, { spot: null, label: "", button: "left" });
  if (kind === "n8n") Object.assign(step, { name: "", url: "", text: "" });
  editing.steps.push(step);
  renderSteps();
  const row = $("protocol-edit-steps").lastElementChild;
  row.scrollIntoView({ block: "nearest" });
  row.querySelector("input, textarea, .step-pick")?.focus();
}

function renderSteps() {
  const { steps } = editing;
  $("protocol-edit-steps").replaceChildren(...steps.map(protocolStepRow));
}

function moveStep(index, by) {
  const { steps } = editing;
  [steps[index], steps[index + by]] = [steps[index + by], steps[index]];
  renderSteps();
  $("protocol-edit-steps").children[index + by].querySelector(by < 0 ? ".step-up" : ".step-down").focus();
}

function arrowButton(index, by, className, label) {
  const button = crossButton(label, () => moveStep(index, by));
  button.textContent = by < 0 ? "↑" : "↓";
  button.classList.add(className);
  button.disabled = !editing.steps[index + by];
  return button;
}

function protocolStepRow(step, index) {
  const kind = STEP_KINDS[step.do];
  const row = make("li", "protocol-step");
  const body = make("div", "step-body");
  const result = make("small", "step-result");
  body.append(make("b", "step-kind", kind.name), stepFields(step, kind, result), result);

  const ask = make("label", "step-ask");
  const box = make("input");
  box.type = "checkbox";
  box.checked = Boolean(step.ask);
  box.addEventListener("change", () => (step.ask = box.checked));
  ask.append(box, "Ask me first");
  ask.title = "Jarvis asks for a yes before this step. It always does before Send, Delete or Pay.";

  const test = smallButton("Try", async () => {
    test.disabled = true;
    result.className = "step-result";
    result.textContent = "Trying…";
    const { error } = await window.pywebview.api.try_protocol_step(step);
    result.classList.add(error ? "bad" : "good");
    result.textContent = error || "Worked.";
    test.disabled = false;
  });
  const tools = make("div", "step-tools");
  tools.append(ask, test, arrowButton(index, -1, "step-up", "Move up"), arrowButton(index, 1, "step-down", "Move down"),
    crossButton("Take this step out", () => {
      editing.steps.splice(index, 1);
      renderSteps();
    }));
  row.append(make("span", "step-number", index + 1), body, tools);
  return row;
}

function choice(choices, value, label, change) {
  const select = make("select");
  select.setAttribute("aria-label", label);
  select.append(...Object.entries(choices).map(([key, text]) => new Option(text, key, false, key === value)));
  select.addEventListener("change", () => change(select.value));
  return select;
}

function stepFields(step, kind, result) {
  if (step.do === "click") return clickFields(step, result);
  return step.do === "n8n" ? n8nFields(step) : stepField(step, kind);
}

function n8nFields(step) {
  const holder = make("div", "step-fields stacked");
  for (const [field, label, hint] of [
    ["name", "Name", "What it does, like: Add a row to my sheet"],
    ["url", "Address", "The Production URL from the Webhook node in n8n"],
    ["text", "Text to send", "Optional. The workflow gets it as “text”"],
  ]) {
    const input = make("input");
    input.type = "text";
    input.value = step[field] || "";
    input.placeholder = hint;
    input.maxLength = field === "name" ? 60 : field === "url" ? 1000 : 2000;
    input.setAttribute("aria-label", `${label} of the workflow`);
    input.addEventListener("input", () => (step[field] = input.value));
    holder.append(input);
  }
  holder.append(make("span", "note", "In n8n, set the Webhook node to POST and publish the workflow."));
  return holder;
}

function stepField(step, { name, field, hint, choices, long, unit }) {
  const holder = make("div", "step-fields");
  if (choices) {
    holder.append(choice(choices, step[field], name, (value) => (step[field] = value)));
    return holder;
  }
  const input = make(long ? "textarea" : "input");
  if (long) input.rows = 2;
  else input.type = unit ? "number" : "text";
  input.value = step[field];
  input.placeholder = hint;
  input.maxLength = long ? 2000 : 1000;
  input.setAttribute("aria-label", name);
  input.addEventListener("input", () => (step[field] = input.value));
  holder.append(input);
  if (unit) {
    input.classList.add("step-number-field");
    holder.append(make("span", "note", unit));
  }
  return holder;
}

function clickFields(step, result) {
  const holder = make("div", "step-fields");
  const pick = smallButton(step.spot ? "Choose again" : "Choose the spot", async () => {
    result.className = "step-result";
    result.textContent = "Go to the app, point at the spot and press Ctrl. Esc cancels.";
    const { spot, error } = await window.pywebview.api.pick_protocol_spot();
    if (!spot) {
      result.classList.add("bad");
      result.textContent = error;
      return;
    }
    step.label = spot.label || step.label;
    step.spot = spot;
    renderSteps();
    if (!step.label) $("protocol-edit-steps").children[editing.steps.indexOf(step)].querySelector("input[type=text]").focus();
  });
  pick.classList.add("step-pick");
  if (!step.spot) {
    holder.append(pick, make("span", "note", "Open the app first. Then point at the spot and press Ctrl."));
    return holder;
  }
  const label = make("input");
  label.type = "text";
  label.maxLength = 60;
  label.value = step.label;
  label.placeholder = "What is it? Like: Save button";
  label.setAttribute("aria-label", "What you click on");
  label.addEventListener("input", () => (step.label = label.value));
  holder.append(choice(BUTTONS, step.button, "Kind of click", (value) => (step.button = value)), label,
    make("span", "note", `in ${step.spot.title}`), pick);
  return holder;
}

function showNotes(notes) {
  $("protocol-notes").replaceChildren(...notes.map((note) => make("li", "", note)));
}

async function recordSteps() {
  $("protocol-record").disabled = true;
  $("protocol-record").classList.add("on");
  $("protocol-record").textContent = "Recording…";
  tellProtocols("");
  const { steps, notes, error } = await window.pywebview.api.record_protocol();
  $("protocol-record").disabled = false;
  $("protocol-record").classList.remove("on");
  $("protocol-record").textContent = "Record what I do";
  if (!editing) return;
  editing.steps.push(...steps);
  renderSteps();
  showNotes(notes);
  if (error) tellProtocols(error, true);
  else tellProtocols(`${steps.length} ${steps.length === 1 ? "step" : "steps"} recorded. Check them, then save.`);
}

async function saveProtocol() {
  const answer = await window.pywebview.api.save_protocol(editing.id, $("protocol-name").value, editing.steps);
  if (answer.error) return tellProtocols(answer.error, true);
  showProtocols({ ...answer, message: "Saved." });
}

async function leaveEditor() {
  editing = null;
  showProtocols(await window.pywebview.api.protocols());
}

$("protocols-button").addEventListener("click", openProtocols);
$("new-protocol").addEventListener("click", () => editProtocol(null));
$("protocol-example").addEventListener("click", () => editProtocol({ name: "work", steps: [
  { do: "open_app", name: "Visual Studio Code" }, { do: "arrange", how: "left" },
  { do: "open_site", url: "github.com" }, { do: "volume", level: 20 }] }));
$("protocol-name").addEventListener("input", showSayIt);
$("protocol-record").addEventListener("click", recordSteps);
$("protocol-save").addEventListener("click", saveProtocol);
$("protocol-cancel").addEventListener("click", leaveEditor);
$("protocol-add").append(...Object.entries(STEP_KINDS).map(([kind, { name }]) => {
  const button = make("button", "idea", name);
  button.type = "button";
  button.addEventListener("click", () => addStep(kind));
  return button;
}));
