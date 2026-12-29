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
  tool: { name: "Use a Jarvis tool" },
  say: { name: "Say", field: "text", hint: "Good morning. {plan}", long: true },
  ai: { name: "Ask Claude", field: "prompt", hint: "Make a short plan for today from {events}", long: true },
  if: { name: "If…" },
  parallel: { name: "At the same time" },
  check: { name: "Check", field: "test", hint: "plan != ''" },
  wait_until: { name: "Wait until", field: "time", hint: "17:30" },
  ask_user: { name: "Ask me", field: "question", hint: "Close the apps now?" },
  run_protocol: { name: "Run a protocol", field: "name", hint: "work" },
  start_job: { name: "Start a background job", field: "goal", hint: "Find flights to Rome under 100 euro", long: true },
};
/* Steps the Try button can do on its own; the others need the run around them. */
const TRYABLE = new Set(["open_app", "open_site", "switch", "arrange", "click", "type", "keys", "wait_window",
  "wait", "volume", "music", "n8n", "song"]);
const KEEPS_ANSWER = new Set(["tool", "ai", "ask_user", "run_protocol", "start_job"]);
const IF_IT_FAILS = { "": "If it fails: as the protocol says", stop: "If it fails: stop",
  skip: "If it fails: skip it and tell me", ask: "If it fails: ask me", "retry:1": "If it fails: try once more" };
const BUTTONS = { left: "Click", double: "Double-click", right: "Right-click" };

/* The protocol being made or changed: { id, name, steps }, or null while the list shows. */
let editing = null;

const atProtocols = () => document.body.classList.contains("at-protocols");

async function openProtocols() {
  showPage("at-protocols");
  await refreshProtocols();
}

/* After Jarvis said something, a protocol may have ended. */
async function refreshProtocols() {
  if (!atProtocols() || editing) return;
  await loadSection($("protocol-home"), () => window.pywebview.api.protocols(), (answer) => {
    if (!editing) showProtocols(answer);
  }, { what: "Your protocols" });
}

function tellProtocols(text, wrong = false) {
  $("protocol-message").textContent = text;
  $("protocol-message").classList.toggle("bad", wrong);
}

function showProtocols(answer) {
  const { protocols, error, message, running } = answer;
  rememberProtocolInfo(answer);
  drawTemplates();
  $("protocols-title").textContent = "Protocols";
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
  title.append(make("h3", "", protocol.name), make("small", "", [`Say “start ${protocol.name} protocol”`,
    ...(protocol.when || [])].join(" · ")));
  const run = make("button", "secondary small", "Run");
  run.type = "button";
  run.addEventListener("click", async () => {
    run.disabled = true;
    try {
      showProtocols(await window.pywebview.api.run_protocol(protocol.name));
    } finally {
      run.disabled = false;
    }
  });
  const copy = async () => showProtocols(await window.pywebview.api.copy_protocol(protocol.id));
  menuOn(card, () => [["Run", () => run.click()], ["Edit", () => editProtocol(protocol)], ["Copy", copy]]);
  head.append(title, run, smallButton("Edit", () => editProtocol(protocol)), smallButton("Copy", copy),
    deleteButton(`Delete the protocol ${protocol.name}`, async () => showProtocols(await window.pywebview.api.delete_protocol(protocol.id))));
  const steps = make("ol", "protocol-steps");
  steps.append(...protocol.words.map((words) => make("li", "", words)));
  card.append(head, steps);
  const next = protocol.next ? `Next: ${shortTimeLabel(new Date(protocol.next * 1000))}` : "";
  if (protocol.runs?.length) {
    const runs = make("p", "protocol-runs");
    if (next) runs.append(make("span", "", next));
    runs.append(...protocol.runs.map((one) => {
      const line = make("span", one.status === "done" ? "" : "bad", `${one.status === "done" ? "✓" : "✗"} ${shortTimeLabel(new Date(one.started * 1000))}${one.test ? " (test)" : ""}`);
      line.title = one.report || one.status;
      return line;
    }));
    card.append(runs);
  } else if (next) card.append(make("small", "protocol-last", next));
  else if (protocol.last_run) {
    card.append(make("small", "protocol-last",
      `Last time, ${shortTimeLabel(new Date(protocol.last_run * 1000))}: ${protocol.last_result}`));
  }
  return card;
}

/* Editor */

function editProtocol(protocol) {
  editing = { id: protocol?.id ?? null, name: protocol?.name || "", steps: structuredClone(protocol?.steps || []),
    triggers: protocolTriggersFrom(protocol), inputs: protocol?.inputs || {} };
  $("protocol-home").hidden = true;
  $("protocol-editor").hidden = false;
  $("protocols-title").textContent = protocol ? "Edit protocol" : "New protocol";
  $("protocol-name").value = editing.name;
  $("protocol-tab-history").disabled = $("protocol-tab-versions").disabled = editing.id === null;
  $("protocol-test").disabled = false;
  tellProtocols("");
  showNotes([]);
  showSayIt();
  forgetSection($("protocol-history"));
  forgetSection($("protocol-versions"));
  protocolTab("steps");
  drawTriggers();
  renderSteps();
  if (!editing.name) $("protocol-name").focus();
}

function showSayIt() {
  const name = $("protocol-name").value.trim().toLowerCase().replace(/\s*protocol\s*/g, " ").trim();
  $("protocol-say").textContent = name ? `You start it with “start ${name} protocol”.` : "One or two words, like work or movie night.";
}

function newStep(kind) {
  const { field, choices } = STEP_KINDS[kind];
  const step = { do: kind };
  if (field) step[field] = choices ? Object.keys(choices)[0] : "";
  if (kind === "click") Object.assign(step, { spot: null, label: "", button: "left" });
  if (kind === "n8n") Object.assign(step, { name: "", url: "", text: "" });
  if (kind === "tool") Object.assign(step, { tool: Object.keys(protocolInfo.tools)[0] || "", args: {} });
  if (kind === "ai") step.max_cost = 0.05;
  if (kind === "if") Object.assign(step, { test: "", then: [], else: [] });
  if (kind === "parallel") step.steps = [];
  if (kind === "check") step.else = "stop";
  return step;
}

function addStep(kind, list = editing.steps) {
  const step = newStep(kind);
  list.push(step);
  renderSteps();
  const row = [...document.querySelectorAll(".protocol-step")].find((one) => one.stepData === step);
  row?.scrollIntoView({ block: "nearest" });
  row?.querySelector("input, textarea, .step-pick")?.focus();
}

function renderSteps() {
  $("protocol-edit-steps").replaceChildren(...editing.steps.map((step, index) => protocolStepRow(step, index, editing.steps, "")));
  drawChips();
}

function moveStep(list, index, by) {
  [list[index], list[index + by]] = [list[index + by], list[index]];
  renderSteps();
}

/* A step is dragged by its grip to another place in its own list. */
let draggedStep = null;

function dragStep(row, step, list) {
  const grip = make("span", "step-grip", "⋮⋮");
  grip.title = "Drag to another place";
  grip.setAttribute("aria-hidden", "true");
  grip.addEventListener("pointerdown", () => (row.draggable = true));
  row.prepend(grip);
  row.addEventListener("dragstart", (event) => {
    event.stopPropagation();
    draggedStep = { row, step, list };
    row.classList.add("dragged");
  });
  row.addEventListener("dragover", (event) => {
    if (!draggedStep || draggedStep.list !== list || draggedStep.row === row) return;
    event.preventDefault();
    event.stopPropagation();
    const box = row.getBoundingClientRect();
    row[event.clientY < box.top + box.height / 2 ? "before" : "after"](draggedStep.row);
  });
  row.addEventListener("dragend", (event) => {
    event.stopPropagation();
    const order = [...row.parentElement.children].map((one) => one.stepData);
    list.splice(0, list.length, ...order);
    draggedStep = null;
    renderSteps();
  });
}

function arrowButton(list, index, by, className, label) {
  const button = crossButton(label, () => moveStep(list, index, by));
  button.textContent = by < 0 ? "↑" : "↓";
  button.classList.add(className);
  button.disabled = !list[index + by];
  return button;
}

/* The steps inside an "if" or a parallel block, indented, with their own way to add one. */
function innerSteps(title, list, prefix, kinds) {
  const holder = make("div", "step-branch");
  const rows = make("ol", "steps-edit nested");
  rows.append(...list.map((step, index) => protocolStepRow(step, index, list, prefix)));
  const add = choice({ "": "Add a step here…", ...Object.fromEntries(kinds.map((kind) => [kind, STEP_KINDS[kind].name])) },
    "", `Add a step to ${title}`, (kind) => kind && addStep(kind, list));
  holder.append(make("b", "step-branch-title", title), rows, add);
  return holder;
}

function protocolStepRow(step, index, list, prefix) {
  const kind = STEP_KINDS[step.do] || { name: step.do };
  const label = `${prefix}${index + 1}`;
  const row = make("li", "protocol-step");
  row.stepData = step;
  const body = make("div", "step-body");
  const result = make("small", "step-result");
  body.append(make("b", "step-kind", kind.name), stepFields(step, kind, result), result);
  if (step.do === "if") {
    const inside = Object.keys(STEP_KINDS).filter((one) => one !== "parallel" || prefix.split(".").length < 3);
    body.append(innerSteps("Then", step.then, `${label}.`, inside),
      innerSteps("Otherwise", step.else || (step.else = []), `${label}.`, inside));
  }
  if (step.do === "parallel") body.append(innerSteps("At the same time", step.steps, `${label}.`, ["tool", "ai"]));
  if (step.do !== "if" && step.do !== "parallel") body.append(stepExtras(step));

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
  test.hidden = !TRYABLE.has(step.do);
  const tools = make("div", "step-tools");
  tools.append(ask, test, arrowButton(list, index, -1, "step-up", "Move up"), arrowButton(list, index, 1, "step-down", "Move down"),
    crossButton("Take this step out", () => {
      list.splice(index, 1);
      renderSteps();
    }));
  row.append(make("span", "step-number", label), body, tools);
  if (list.length > 1) dragStep(row, step, list);
  return row;
}

/* Under each step: a name to keep its answer under, and what to do when it fails. */
function stepExtras(step) {
  const holder = make("div", "step-fields step-extras");
  if (KEEPS_ANSWER.has(step.do)) {
    const keep = make("input");
    keep.type = "text";
    keep.value = step.save_as || "";
    keep.placeholder = "Keep the answer as, like: plan";
    keep.maxLength = 30;
    keep.setAttribute("aria-label", "Keep the answer as");
    keep.addEventListener("input", () => {
      if (keep.value.trim()) step.save_as = keep.value.trim();
      else delete step.save_as;
    });
    keep.addEventListener("change", drawChips);
    holder.append(keep);
  }
  holder.append(choice(IF_IT_FAILS, step.on_error || "", "If it fails", (value) => {
    if (value) step.on_error = value;
    else delete step.on_error;
  }));
  return holder;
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
  if (step.do === "tool") return toolFields(step);
  if (step.do === "if") return stepField(step, { name: "If", field: "test", hint: "contains(mail, 'exam')" });
  if (step.do === "parallel") return make("span", "note", "Only tools and Claude can do things at the same time.");
  const fields = step.do === "n8n" ? n8nFields(step) : stepField(step, kind);
  if (step.do === "ai") {
    const cost = make("input");
    cost.type = "number";
    cost.step = "0.01";
    cost.value = step.max_cost ?? 0.05;
    cost.classList.add("step-number-field");
    cost.setAttribute("aria-label", "At most this many dollars");
    cost.addEventListener("input", () => (step.max_cost = Number(cost.value)));
    fields.append(make("span", "note", "at most $"), cost);
  }
  if (step.do === "check") {
    fields.append(choice({ stop: "If not: stop", tell: "If not: go on and tell me" }, step.else, "If the check fails",
      (value) => (step.else = value)));
  }
  return fields;
}

function toolFields(step) {
  const holder = make("div", "step-fields stacked");
  const names = { ...protocolInfo.tools };
  if (step.tool && !names[step.tool]) names[step.tool] = `${step.tool} (not loaded now)`;
  const args = make("textarea");
  args.rows = 2;
  args.value = JSON.stringify(step.args || {});
  args.setAttribute("aria-label", "The tool's details, as JSON");
  const wrong = make("small", "step-result bad");
  args.addEventListener("input", () => {
    try {
      const parsed = JSON.parse(args.value || "{}");
      if (typeof parsed !== "object" || Array.isArray(parsed) || parsed === null) throw new Error();
      step.args = parsed;
      wrong.textContent = "";
    } catch {
      wrong.textContent = "Not valid JSON yet; the last valid details are kept.";
    }
  });
  holder.append(choice(names, step.tool, "Which tool", (value) => (step.tool = value)), args, wrong);
  return holder;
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
  const answer = await window.pywebview.api.save_protocol(editing.id, $("protocol-name").value, editing.steps, editing.triggers);
  if (answer.error) return tellProtocols(answer.error, true);
  showProtocols({ ...answer, message: "Saved." });
}

/* Save, then run it with only the reads for real. Its History shows what it would do. */
async function testProtocol() {
  const saved = await window.pywebview.api.save_protocol(editing.id, $("protocol-name").value, editing.steps, editing.triggers);
  if (saved.error) return tellProtocols(saved.error, true);
  const name = $("protocol-name").value;
  const protocol = saved.protocols.find((one) => one.id === editing.id)
    || saved.protocols.find((one) => one.name === name.trim().toLowerCase().replace(/\s*protocol\s*/g, " ").trim());
  if (!protocol) return tellProtocols("Saved, but I can't find it to test.", true);
  editProtocol(protocol);
  const answer = await window.pywebview.api.test_protocol(protocol.name);
  tellProtocols(answer.error || `${answer.message} Nothing outward happens; History shows what it would do.`, Boolean(answer.error));
  setTimeout(() => editing?.id === protocol.id && protocolTab("history"), 1500);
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
$("protocol-test").addEventListener("click", testProtocol);
$("protocol-tab-steps").addEventListener("click", () => protocolTab("steps"));
$("protocol-tab-history").addEventListener("click", () => protocolTab("history"));
$("protocol-tab-versions").addEventListener("click", () => protocolTab("versions"));
$("protocol-editor").addEventListener("focusin", (event) => {
  if (event.target.matches("input[type=text], textarea")) protocolField = event.target;
});
$("protocol-cancel").addEventListener("click", leaveEditor);
$("protocol-add").append(...Object.entries(STEP_KINDS).map(([kind, { name }]) => {
  const button = make("button", "idea", name);
  button.type = "button";
  button.addEventListener("click", () => addStep(kind));
  return button;
}));
