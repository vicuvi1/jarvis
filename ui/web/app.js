const STATUS_TEXT = {
  loading: "Loading…",
  idle: "Idle",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  error: "Error",
  muted: "Mic muted",
};
const STATUS_NAMES = { loaded: "On", disabled: "Off", failed: "Failed", invalid: "Broken" };

const $ = (id) => document.getElementById(id);
let currentReply = null;
let held = false;
let state = null;
let lastStatus = "loading";
let muted = false;

const jarvis = {
  onEvent(event) {
    if (event.type === "status") setStatus(event.value);
    else if (event.type === "user") addUserMessage(event.text);
    else if (event.type === "assistant") addReplyText(event.text);
    else if (event.type === "assistant_end") currentReply = null;
    else if (event.type === "latency") addLatency(event);
    else if (event.type === "error") showBanner(event.message);
    else if (event.type === "muted") setMuted(event.value);
  },
};

function setStatus(value) {
  lastStatus = value;
  const shown = muted && value === "idle" ? "muted" : value;
  $("status").className = `status ${shown}`;
  $("status-text").textContent = STATUS_TEXT[shown] || shown;
  $("talk").disabled = muted || value === "loading" || value === "error";
  if (value === "listening") hideBanner();
}

function setMuted(value) {
  muted = value;
  $("mute-button").classList.toggle("muted", muted);
  $("mute-button").textContent = muted ? "🔇" : "🎙";
  $("mute-button").title = muted ? "Unmute microphone" : "Mute microphone";
  setStatus(lastStatus);
}

function showBanner(message) {
  $("banner").textContent = message;
  $("banner").hidden = false;
}

function hideBanner() {
  $("banner").hidden = true;
}

function addMessage(kind, text) {
  $("empty")?.remove();
  const element = document.createElement("div");
  element.className = `message ${kind}`;
  element.textContent = text;
  $("chat").appendChild(element);
  element.scrollIntoView({ block: "end" });
  return element;
}

function addUserMessage(text) {
  if (!text) return;
  currentReply = null;
  addMessage("user", text);
}

function addReplyText(text) {
  if (!currentReply) {
    currentReply = addMessage("jarvis", "");
    currentReply.appendChild(document.createElement("span"));
  }
  currentReply.firstChild.textContent += text;
  currentReply.scrollIntoView({ block: "end" });
}

function addLatency({ stt, llm, audio }) {
  const target = currentReply || $("chat").lastElementChild;
  if (!target) return;
  const line = document.createElement("div");
  line.className = "latency";
  const middle = llm === undefined ? "instant (no Claude)" : `first token ${llm} ms`;
  line.textContent = `transcript ${stt} ms · ${middle} · first word ${audio} ms`;
  target.appendChild(line);
}

function press() {
  if (held || $("talk").disabled) return;
  held = true;
  $("talk").classList.add("held");
  window.pywebview.api.press();
}

function release() {
  if (!held) return;
  held = false;
  $("talk").classList.remove("held");
  window.pywebview.api.release();
}

function fillSelect(select, options, selected) {
  select.innerHTML = "";
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = String(value) === String(selected);
    select.appendChild(option);
  }
}

function fillSttOptions(language, selected) {
  const options = Object.entries(state.stt_options).filter(
    ([key]) => language === "en" || !state.english_only.includes(key)
  );
  if (!options.some(([key]) => key === selected)) selected = options[0][0];
  fillSelect($("stt"), options, selected);
}

function fillSettings() {
  const devices = [["", "System default"], ...state.devices.map((d) => [d.index, d.name])];
  fillSelect($("input-device"), devices, state.settings.input_device ?? "");
  fillSelect($("language"), Object.entries(state.languages), state.settings.language);
  fillSttOptions(state.settings.language, state.settings.stt);
  fillSelect($("gain"), Object.entries(state.gain_options), state.settings.gain);
}

async function saveSettings() {
  const device = $("input-device").value;
  state.settings = await window.pywebview.api.save_settings({
    input_device: device === "" ? null : Number(device),
    language: $("language").value,
    stt: $("stt").value,
    gain: $("gain").value,
  });
  $("settings").hidden = true;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function openSettings() {
  $("settings").hidden = false;
  renderPlugins(await window.pywebview.api.plugins());
}

function renderPlugins(plugins) {
  $("plugins").innerHTML = "";
  for (const plugin of plugins) $("plugins").appendChild(pluginCard(plugin));
}

function pluginCard(plugin) {
  const card = element("div", "plugin");
  const top = element("div", "plugin-top");
  top.append(element("span", "plugin-name", plugin.name));
  if (plugin.version) top.append(element("span", "plugin-version", `v${plugin.version}`));
  top.append(element("span", "plugin-version", STATUS_NAMES[plugin.status] || plugin.status));
  if (plugin.enabled !== undefined) {
    const toggle = element("input");
    toggle.type = "checkbox";
    toggle.checked = plugin.enabled;
    toggle.title = "Turn on or off";
    toggle.addEventListener("change", async () => {
      const result = await window.pywebview.api.set_plugin_enabled(plugin.name, toggle.checked);
      renderPlugins(result.plugins);
    });
    const label = element("label", "switch");
    label.append(toggle);
    top.append(label);
  }
  card.append(top);
  if (plugin.description) card.append(element("p", "plugin-description", plugin.description));
  if (plugin.error) card.append(element("p", "plugin-problem", plugin.error));
  if (plugin.permissions?.length) {
    card.append(element("p", "plugin-description", `Permissions: ${plugin.permissions.join(", ")}`));
  }
  for (const field of plugin.settings || []) card.append(settingField(plugin.name, field));
  return card;
}

function settingField(pluginName, field) {
  const label = element("label", field.type === "boolean" ? "checkbox" : "", field.title);
  let input;
  if (field.enum) {
    input = element("select");
    fillSelect(input, field.enum.map((value) => [value, value]), field.value);
  } else {
    input = element("input");
    input.type = field.type === "boolean" ? "checkbox"
      : field.secret ? "password"
      : field.type === "string" ? "text" : "number";
    if (field.type === "boolean") input.checked = field.value;
    else if (field.secret) input.placeholder = field.value ? "Saved (type to replace)" : "Not set";
    else input.value = field.value ?? "";
    if (field.min !== undefined) input.min = field.min;
    if (field.max !== undefined) input.max = field.max;
    if (field.type === "number") input.step = "any";
  }
  if (field.type === "boolean") label.prepend(input);
  else label.append(input);
  if (field.description) label.title = field.description;
  const error = element("span", "field-error");
  label.append(error);
  input.addEventListener("change", async () => {
    let value = input.value;
    if (field.type === "boolean") value = input.checked;
    else if (field.type === "number" || field.type === "integer") value = Number(value);
    const result = await window.pywebview.api.set_plugin_setting(pluginName, field.key, value);
    error.textContent = result.error || "";
    if (field.secret && !result.error) {
      input.value = "";
      input.placeholder = value ? "Saved (type to replace)" : "Not set";
    }
  });
  return label;
}

const ms = (value) => (value == null ? "–" : `${Math.round(value)} ms`);
const clock = (ts) => new Date(ts * 1000).toLocaleTimeString();

function fillTable(body, rows) {
  body.innerHTML = "";
  for (const cells of rows) {
    const row = element("tr");
    for (const [text, className] of cells) row.append(element("td", className, text));
    body.append(row);
  }
}

async function openActivity() {
  $("activity").hidden = false;
  const data = await window.pywebview.api.activity();
  const avg = data.average;
  $("latency-average").textContent = avg.turns
    ? `Average of the last ${avg.turns} answers: transcript ${ms(avg.stt)} · first token ${ms(avg.llm)} · first word ${ms(avg.audio)}`
    : "No answers yet.";
  fillTable($("latency-rows"), data.latency.map((row) => [
    [clock(row.ts)], [row.stt], [ms(row.stt_ms)],
    [row.llm_ms == null ? "instant" : ms(row.llm_ms)], [ms(row.audio_ms)],
  ]));
  fillTable($("tool-rows"), data.tool_calls.map((row) => [
    [clock(row.ts)], [`${row.plugin}__${row.tool}`],
    [row.status, row.status === "ok" ? "ok" : "bad"],
  ]));
}

$("talk").addEventListener("pointerdown", (event) => {
  $("talk").setPointerCapture(event.pointerId);
  press();
});
$("talk").addEventListener("pointerup", release);
$("talk").addEventListener("pointercancel", release);
$("settings-button").addEventListener("click", openSettings);
$("activity-button").addEventListener("click", openActivity);
$("activity-close").addEventListener("click", () => ($("activity").hidden = true));
$("mute-button").addEventListener("click", () => window.pywebview.api.toggle_mute());
$("settings-close").addEventListener("click", () => ($("settings").hidden = true));
$("settings-save").addEventListener("click", saveSettings);
$("language").addEventListener("change", () => fillSttOptions($("language").value, $("stt").value));

window.addEventListener("pywebviewready", async () => {
  state = await window.pywebview.api.ready();
  fillSettings();
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
  }
});
