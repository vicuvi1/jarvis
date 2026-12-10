const STATUS_TEXT = {
  loading: "Loading…",
  idle: "Idle",
  listening: "Listening",
  thinking: "Thinking",
  speaking: "Speaking",
  error: "Error",
};

const $ = (id) => document.getElementById(id);
let currentReply = null;
let held = false;
let state = null;

const jarvis = {
  onEvent(event) {
    if (event.type === "status") setStatus(event.value);
    else if (event.type === "user") addUserMessage(event.text);
    else if (event.type === "assistant") addReplyText(event.text);
    else if (event.type === "assistant_end") currentReply = null;
    else if (event.type === "latency") addLatency(event);
    else if (event.type === "error") showBanner(event.message);
  },
};

function setStatus(value) {
  $("status").className = `status ${value}`;
  $("status-text").textContent = STATUS_TEXT[value] || value;
  $("talk").disabled = value === "loading" || value === "error";
  if (value === "listening") hideBanner();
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

$("talk").addEventListener("pointerdown", (event) => {
  $("talk").setPointerCapture(event.pointerId);
  press();
});
$("talk").addEventListener("pointerup", release);
$("talk").addEventListener("pointercancel", release);
$("settings-button").addEventListener("click", () => ($("settings").hidden = false));
$("settings-close").addEventListener("click", () => ($("settings").hidden = true));
$("settings-save").addEventListener("click", saveSettings);
$("language").addEventListener("change", () => fillSttOptions($("language").value, $("stt").value));

window.addEventListener("pywebviewready", async () => {
  state = await window.pywebview.api.ready();
  fillSettings();
  if (state.error) {
    setStatus("error");
    showBanner(state.error);
  }
});
