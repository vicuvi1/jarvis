/* The Protocols page, the parts around the steps: what starts a protocol (phrases, times,
   events), the values a step can use, a protocol's History and Versions, and ready-made ones.
   protocols.js draws the steps and calls these. */

/* From the last answer of the page: tools a step can use, event sources, templates. */
let protocolInfo = { tools: {}, sources: {}, templates: [] };
/* The text field a value chip goes into: the last one the user was in. */
let protocolField = null;

const WEEK_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const CATCH_UP_CHOICES = {
  "run_late:180": "If Jarvis was asleep: run it late (up to 3 hours)",
  skip_and_tell: "If Jarvis was asleep: skip it and tell me",
  skip_silently: "If Jarvis was asleep: skip it",
};
const SOURCE_NAMES = {
  email: "A new email", calendar: "A meeting is coming", idle: "I'm away or back",
  app: "An app opens or closes", job: "A background job ends", weather: "Rain is coming",
};
const MATCH_HINTS = {
  from: "Ana or ana@example.com", from_domain: "university.ro", subject: "exam", title: "Standup",
  minutes_before: "15", state: "", name: "code", status: "done", goal: "report", kind: "rain",
};
const MATCH_CHOICES = {
  important: { "": "Important or not", true: "Only important", false: "Only not important" },
  state: { "": "Any", away: "Away", back: "Back", opened: "Opened", closed: "Closed" },
};
/* Values an event hands its steps besides the fields it can be matched on. */
const EVENT_EXTRAS = { email: ["id", "preview"], calendar: ["start"], idle: ["minutes"], weather: ["hour"] };

function protocolTriggersFrom(protocol) {
  const triggers = structuredClone(protocol?.triggers || []);
  const voice = triggers.find((trigger) => trigger.kind === "voice");
  if (voice) voice.phrases = voice.phrases.slice(1);
  else triggers.unshift({ kind: "voice", phrases: [] });
  return triggers;
}

function drawTriggers() {
  const box = $("protocol-triggers");
  const voice = editing.triggers.find((trigger) => trigger.kind === "voice");
  const phrases = make("input");
  phrases.type = "text";
  phrases.value = voice.phrases.join(", ");
  phrases.placeholder = "Other sentences that start it, like: start my day";
  phrases.setAttribute("aria-label", "Other sentences that start it");
  phrases.addEventListener("input", () => {
    voice.phrases = phrases.value.split(",").map((phrase) => phrase.trim()).filter(Boolean);
  });
  const rows = make("ul", "trigger-rows");
  rows.append(...editing.triggers.filter((trigger) => trigger.kind !== "voice").map(triggerRow));
  const addTime = smallButton("Add a time", () => {
    editing.triggers.push({ kind: "schedule", at: "08:00", days: [0, 1, 2, 3, 4, 5, 6], catch_up: "run_late:180" });
    drawTriggers();
    drawChips();
  });
  const addEvent = smallButton("Add an event", () => {
    editing.triggers.push({ kind: "event", source: "email", match: {} });
    drawTriggers();
    drawChips();
  });
  const head = make("div", "trigger-head");
  head.append(make("b", "", "What starts it"), addTime, addEvent);
  box.replaceChildren(head, phrases, rows);
}

function triggerRow(trigger) {
  const row = make("li", "trigger-row");
  const remove = crossButton("Take this out", () => {
    editing.triggers.splice(editing.triggers.indexOf(trigger), 1);
    drawTriggers();
    drawChips();
  });
  row.append(...(trigger.kind === "schedule" ? scheduleFields(trigger) : eventFields(trigger)), remove);
  return row;
}

function scheduleFields(trigger) {
  const time = make("input");
  time.type = "time";
  time.value = trigger.at;
  time.setAttribute("aria-label", "At");
  time.addEventListener("input", () => (trigger.at = time.value));
  const days = make("span", "trigger-days");
  days.append(...WEEK_DAYS.map((day, number) => {
    const label = make("label", "trigger-day");
    const box = make("input");
    box.type = "checkbox";
    box.checked = trigger.days.includes(number);
    box.addEventListener("change", () => {
      trigger.days = box.checked ? [...trigger.days, number].sort() : trigger.days.filter((one) => one !== number);
    });
    label.append(box, day);
    return label;
  }));
  return [make("span", "trigger-kind", "At"), time, days,
    choice(CATCH_UP_CHOICES, trigger.catch_up, "If Jarvis was asleep", (value) => (trigger.catch_up = value))];
}

function eventFields(trigger) {
  const names = Object.fromEntries(Object.keys(protocolInfo.sources).map((source) => [source, SOURCE_NAMES[source] || source]));
  const source = choice(names, trigger.source, "When", (value) => {
    trigger.source = value;
    trigger.match = {};
    drawTriggers();
    drawChips();
  });
  const fields = (protocolInfo.sources[trigger.source] || []).map((field) => matchField(trigger, field));
  return [make("span", "trigger-kind", "When"), source, ...fields];
}

function matchField(trigger, field) {
  const set = (value) => {
    if (value === "" || value === null) delete trigger.match[field];
    else trigger.match[field] = value;
  };
  if (MATCH_CHOICES[field]) {
    const current = field in trigger.match ? String(trigger.match[field]) : "";
    return choice(MATCH_CHOICES[field], current, field, (value) => set(field === "important" && value ? value === "true" : value));
  }
  const input = make("input");
  input.type = field === "minutes_before" ? "number" : "text";
  input.value = trigger.match[field] ?? "";
  input.placeholder = MATCH_HINTS[field] || field;
  input.title = field === "minutes_before" ? "Minutes before the meeting" : `${field.replace("_", " ")} contains`;
  input.setAttribute("aria-label", input.title);
  input.classList.add("trigger-match");
  input.addEventListener("input", () => set(field === "minutes_before" ? (input.value === "" ? "" : Number(input.value)) : input.value.trim()));
  return input;
}

/* Values */

function stepsInside(list) {
  return list.flatMap((step) => [step, ...stepsInside([...(step.then || []), ...(step.else || []), ...(step.steps || [])])]);
}

function drawChips() {
  const names = new Set(["now", ...Object.keys(editing.inputs || {})]);
  for (const step of stepsInside(editing.steps)) if (step.save_as) names.add(step.save_as);
  for (const trigger of editing.triggers.filter((one) => one.kind === "event")) {
    for (const field of [...(protocolInfo.sources[trigger.source] || []), ...(EVENT_EXTRAS[trigger.source] || [])]) {
      names.add(`event_${field}`);
    }
  }
  const chips = [...names].map((name) => {
    const chip = make("button", "protocol-chip", `{${name}}`);
    chip.type = "button";
    chip.title = "Put it into the text field you were in";
    chip.addEventListener("mousedown", (event) => event.preventDefault());
    chip.addEventListener("click", () => {
      if (!protocolField || !protocolField.isConnected) return;
      protocolField.setRangeText(`{${name}}`, protocolField.selectionStart, protocolField.selectionEnd, "end");
      protocolField.dispatchEvent(new Event("input"));
      protocolField.focus();
    });
    return chip;
  });
  $("protocol-chips").replaceChildren(make("span", "note", "Values a step can use:"), ...chips);
}

/* History and Versions */

function protocolTab(which) {
  for (const name of ["steps", "history", "versions"]) {
    $(`protocol-tab-${name}`).classList.toggle("on", name === which);
    $(`protocol-tab-${name}`).setAttribute("aria-selected", String(name === which));
  }
  $("protocol-steps-tab").hidden = which !== "steps";
  $("protocol-history").hidden = which !== "history";
  $("protocol-versions").hidden = which !== "versions";
  if (which === "history") drawHistory();
  if (which === "versions") drawVersions();
}

const RUN_WORDS = { done: "Done", partial: "Partly done", failed: "Failed", cancelled: "Stopped", working: "Running" };

async function drawHistory() {
  const number = editing.id;
  await loadSection($("protocol-history"), () => window.pywebview.api.protocol_history(number), showHistory);
}

function showHistory({ runs, error }) {
  const box = $("protocol-history");
  const again = smallButton("Look again", drawHistory);
  if (error || !runs.length) {
    box.replaceChildren(make("p", "note", error || "It hasn't run yet."), again);
    return;
  }
  box.replaceChildren(again, ...runs.map((run) => {
    const card = make("details", `protocol-run ${run.status}`);
    const when = shortTimeLabel(new Date(run.started * 1000));
    const summary = make("summary");
    summary.append(make("b", "", `${RUN_WORDS[run.status] || run.status}${run.test ? " (test run)" : ""}`),
      make("span", "note", ` ${when}, started by ${run.trigger}`));
    card.append(summary, make("p", "", run.report || ""));
    if (run.would_do.length) {
      card.append(make("b", "", "It would:"));
      const would = make("ul");
      would.append(...run.would_do.map((line) => make("li", "", line)));
      card.append(would);
    }
    const steps = make("ul", "run-steps");
    steps.append(...run.steps.map((step) => make("li", step.status,
      `Step ${step.step}: ${step.status}${step.error ? `, ${step.error}` : step.result ? `, ${step.result}` : ""}`)));
    card.append(steps);
    return card;
  }));
}

async function drawVersions() {
  const number = editing.id;
  await loadSection($("protocol-versions"), () => window.pywebview.api.protocol_versions(number), showVersions);
}

function showVersions({ versions, error }) {
  const box = $("protocol-versions");
  if (error) return box.replaceChildren(make("p", "note", error));
  box.replaceChildren(...versions.map((one, index) => {
    const card = make("details", "protocol-run");
    const summary = make("summary");
    summary.append(make("b", "", `Version ${one.version}${index === 0 ? " (now)" : ""}`),
      make("span", "note", ` ${shortTimeLabel(new Date(one.saved * 1000))}${one.note ? `, ${one.note}` : ""}`));
    const steps = make("ol", "run-steps");
    steps.append(...one.words.map((words) => make("li", "", words)));
    card.append(summary, steps);
    if (index > 0) {
      card.append(smallButton("Put this version back", async () => {
        const answer = await window.pywebview.api.restore_protocol(editing.id, one.version);
        if (answer.error) return tellProtocols(answer.error, true);
        const back = answer.protocols.find((protocol) => protocol.id === editing.id);
        rememberProtocolInfo(answer);
        editProtocol(back);
        tellProtocols(answer.message);
        protocolTab("versions");
      }));
    }
    return card;
  }));
}

/* Ready-made protocols */

function rememberProtocolInfo({ tools, sources, templates }) {
  protocolInfo = { tools: tools || {}, sources: sources || {}, templates: templates || [] };
}

function drawTemplates() {
  $("protocol-ready").hidden = !protocolInfo.templates.length;
  $("protocol-templates").replaceChildren(...protocolInfo.templates.map((template) => {
    const button = make("button", "idea", template.title);
    button.type = "button";
    button.title = template.description;
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        showProtocols(await window.pywebview.api.add_protocol_template(template.key));
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }));
}
