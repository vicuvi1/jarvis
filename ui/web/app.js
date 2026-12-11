const STATUS_TEXT = {
  loading: "Starting up…",
  idle: "Ready",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  error: "Needs attention",
  muted: "Microphone muted",
};
const PUSH_TO_TALK_HINT = "Hold to talk · <kbd>Ctrl</kbd> + <kbd>1</kbd>";
const WAKE_WORD_HINT = "Say “Hey Jarvis” · or hold <kbd>Ctrl</kbd> + <kbd>1</kbd>";
const HINTS = {
  loading: "Loading voice models…",
  idle: PUSH_TO_TALK_HINT,
  listening: "Listening… release to send",
  thinking: "Thinking…",
  speaking: "Press to interrupt",
  error: "Fix the problem above, then restart Jarvis",
  muted: "Microphone is muted",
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
    else if (event.type === "assistant_end") {
      currentReply = null;
      refreshTimers();
    }
    else if (event.type === "latency") addLatency(event);
    else if (event.type === "error") showBanner(event.message);
    else if (event.type === "muted") setMuted(event.value);
  },
};

function setStatus(value) {
  lastStatus = value;
  const shown = muted && value === "idle" ? "muted" : value;
  document.body.dataset.state = shown;
  $("status-text").textContent = STATUS_TEXT[shown] || shown;
  const wakeWord = state?.settings.listen_mode === "wake_word";
  $("hint").innerHTML = shown === "idle" && wakeWord ? WAKE_WORD_HINT : HINTS[shown] || "";
  $("talk").disabled = muted || value === "loading" || value === "error";
  $("ask-input").disabled = $("ask-send").disabled = value === "loading" || value === "error";
  if (value === "listening") hideBanner();
}

function setMuted(value) {
  muted = value;
  $("mute-button").classList.toggle("muted", muted);
  $("mute-button").title = muted ? "Unmute microphone" : "Mute microphone";
  setStatus(lastStatus);
}

function greet() {
  const hour = new Date().getHours();
  $("greeting").textContent = hour < 5 ? "Up late?" : hour < 12 ? "Good morning"
    : hour < 18 ? "Good afternoon" : "Good evening";
}

function showBanner(message) {
  $("banner").textContent = message;
  $("banner").hidden = false;
}

function hideBanner() {
  $("banner").hidden = true;
}

function scrollDown() {
  $("chat").scrollTop = $("chat").scrollHeight;
}

function timeLabel(date) {
  const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  return `${date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}, ${time}`;
}

function addMessage(kind, text, date = new Date()) {
  $("empty")?.remove();
  const message = element("div", `message ${kind}`);
  message.append(element("div", "bubble", text));
  const meta = element("div", "meta");
  meta.append(element("span", "", timeLabel(date)));
  message.append(meta);
  $("chat").appendChild(message);
  scrollDown();
  return message;
}

function addUserMessage(text) {
  if (!text) return;
  currentReply = null;
  addMessage("user", text);
}

function addReplyText(text) {
  if (!currentReply) currentReply = addMessage("jarvis", "");
  currentReply.querySelector(".bubble").textContent += text;
  scrollDown();
}

function addLatency({ stt, llm, audio }) {
  const replies = $("chat").querySelectorAll(".message.jarvis");
  const target = currentReply || replies[replies.length - 1];
  if (!target) return;
  const meta = target.querySelector(".meta");
  if (llm === undefined) meta.append(element("span", "chip instant", "⚡ instant"));
  meta.append(element("span", "chip", `heard in ${(stt / 1000).toFixed(1)} s`));
  meta.append(element("span", "chip", `spoke in ${(audio / 1000).toFixed(1)} s`));
  scrollDown();
}

function showHistory(history) {
  if (!history.length) return;
  for (const item of history) {
    const message = addMessage(item.role === "user" ? "user" : "jarvis", item.text, new Date(item.ts * 1000));
    message.classList.add("earlier");
  }
  $("chat").append(element("div", "divider", "Earlier"));
  $("chat").insertBefore($("chat").lastChild, $("chat").firstChild);
  $("chat").append(element("div", "divider", "Now"));
  scrollDown();
}

function sendTyped(event) {
  event.preventDefault();
  const text = $("ask-input").value.trim();
  if (!text || $("ask-input").disabled) return;
  $("ask-input").value = "";
  hideBanner();
  window.pywebview.api.send_text(text);
}

let timers = [];

function formatLeft(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

function renderTimers() {
  const now = Date.now() / 1000;
  timers = timers.filter((timer) => timer.due > now - 2);
  $("timers").hidden = !timers.length;
  $("timers").innerHTML = "";
  for (const timer of timers) {
    const left = timer.due - now;
    const pill = element("div", `timer ${timer.kind === "timer" && left < 60 ? "soon" : ""}`);
    pill.title = timer.label;
    pill.append(element("span", "", timer.kind === "timer" ? "⏱" : "🔔"));
    pill.append(element("span", "timer-label", timer.label));
    const when = timer.kind === "timer" || left < 3600
      ? formatLeft(left) : timeLabel(new Date(timer.due * 1000));
    pill.append(element("span", "timer-time", when));
    const cancel = element("button", "", "×");
    cancel.title = "Cancel";
    cancel.setAttribute("aria-label", `Cancel ${timer.label}`);
    cancel.addEventListener("click", async () => {
      timers = await window.pywebview.api.cancel_timer(timer.id);
      renderTimers();
    });
    pill.append(cancel);
    $("timers").append(pill);
  }
}

async function refreshTimers() {
  if (!window.pywebview?.api) return;
  timers = await window.pywebview.api.timers();
  renderTimers();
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

function fillTtsOptions(language, selected) {
  const options = Object.entries(state.tts_options).filter(
    ([key]) => language === "en" || !state.english_only_tts.includes(key)
  );
  if (!options.some(([key]) => key === selected)) selected = options[0][0];
  fillSelect($("tts"), options, selected);
  showKokoroVoice();
}

function showKokoroVoice() {
  $("kokoro-voice-row").hidden = $("tts").value !== "kokoro";
}

function fillSettings() {
  const devices = [["", "System default"], ...state.devices.map((d) => [d.index, d.name])];
  fillSelect($("input-device"), devices, state.settings.input_device ?? "");
  fillSelect($("language"), Object.entries(state.languages), state.settings.language);
  fillSttOptions(state.settings.language, state.settings.stt);
  fillTtsOptions(state.settings.language, state.settings.tts);
  fillSelect($("kokoro-voice"), Object.entries(state.kokoro_voices), state.settings.kokoro_voice);
  fillSelect($("gain"), Object.entries(state.gain_options), state.settings.gain);
  fillSelect($("listen-mode"), Object.entries(state.listen_modes), state.settings.listen_mode);
  $("start-with-windows").checked = state.start_with_windows;
}

async function saveSettings() {
  const device = $("input-device").value;
  state.settings = await window.pywebview.api.save_settings({
    input_device: device === "" ? null : Number(device),
    language: $("language").value,
    stt: $("stt").value,
    tts: $("tts").value,
    kokoro_voice: $("kokoro-voice").value,
    gain: $("gain").value,
    listen_mode: $("listen-mode").value,
  });
  setStatus(lastStatus);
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
  renderMcpServers(await window.pywebview.api.mcp_servers());
}

function renderMcpServers(servers) {
  $("mcp-servers").innerHTML = "";
  for (const server of servers) $("mcp-servers").appendChild(mcpCard(server));
}

function mcpCard(server) {
  const card = element("div", "card plugin");
  const top = element("div", "plugin-top");
  const badge = element("span", `badge ${server.status}`, STATUS_NAMES[server.status] || server.status);
  top.append(element("span", "plugin-name", server.title), badge);
  const toggle = switchInput(server.enabled, async (checked) => {
    badge.textContent = checked ? "Starting…" : "Stopping…";
    const result = await window.pywebview.api.set_mcp_enabled(server.name, checked);
    renderMcpServers(result.servers);
  });
  toggle.title = "Turn on or off";
  top.append(toggle);
  card.append(top, element("p", "plugin-description", server.description));
  if (server.error) card.append(element("p", "plugin-problem", server.error));
  if (server.tools.length) {
    card.append(element("p", "plugin-description", `Tools: ${server.tools.join(", ")}`));
  }
  return card;
}

function renderPlugins(plugins) {
  $("plugins").innerHTML = "";
  for (const plugin of plugins) $("plugins").appendChild(pluginCard(plugin));
}

function switchInput(checked, onChange) {
  const wrapper = element("span", "switch");
  const input = element("input");
  input.type = "checkbox";
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  wrapper.append(input, element("span", "track"));
  return wrapper;
}

function pluginCard(plugin) {
  const card = element("div", "card plugin");
  const top = element("div", "plugin-top");
  top.append(element("span", "plugin-name", plugin.name));
  if (plugin.version) top.append(element("span", "plugin-version", `v${plugin.version}`));
  top.append(element("span", `badge ${plugin.status}`, STATUS_NAMES[plugin.status] || plugin.status));
  if (plugin.enabled !== undefined) {
    const toggle = switchInput(plugin.enabled, async (checked) => {
      const result = await window.pywebview.api.set_plugin_enabled(plugin.name, checked);
      renderPlugins(result.plugins);
    });
    toggle.title = "Turn on or off";
    top.append(toggle);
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
  if (!rows.length) {
    const cell = element("td", "empty-row", "Nothing yet");
    cell.colSpan = 5;
    body.append(element("tr"));
    body.lastChild.append(cell);
  }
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
  $("avg-stt").textContent = ms(avg.stt);
  $("avg-llm").textContent = ms(avg.llm);
  $("avg-audio").textContent = ms(avg.audio);
  $("latency-average").textContent = avg.turns
    ? `Averages over the last ${avg.turns} answers, counted from when you release the talk key.`
    : "No answers yet. Ask something first.";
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
$("ask").addEventListener("submit", sendTyped);
$("start-with-windows").addEventListener("change", async (event) => {
  event.target.checked = await window.pywebview.api.set_start_with_windows(event.target.checked);
});
$("language").addEventListener("change", () => {
  fillSttOptions($("language").value, $("stt").value);
  fillTtsOptions($("language").value, $("tts").value);
});
$("tts").addEventListener("change", showKokoroVoice);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    $("settings").hidden = true;
    $("activity").hidden = true;
  }
});
greet();

window.addEventListener("pywebviewready", async () => {
  state = await window.pywebview.api.ready();
  showHistory(state.history);
  fillSettings();
  refreshTimers();
  setInterval(renderTimers, 1000);
  setInterval(refreshTimers, 5000);
  setMuted(state.muted);
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
  }
});
