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
  const piper = $("tts").value === "piper";
  $("kokoro-voice").hidden = piper;
  $("piper-voice").hidden = !piper;
  $("voice-row").hidden = piper && $("language").value !== "en";
}

function showEdgeVoice() {
  const language = $("language").value;
  $("edge-voice-row").hidden = $("tts-engine").value === "kokoro" || !["en", "ro"].includes(language);
  $("edge-voice").hidden = language !== "en";
  $("edge-voice-ro").hidden = language !== "ro";
}

function chosenVoice() {
  return $("tts").value === "piper" ? $("piper-voice").value : $("kokoro-voice").value;
}

async function showProfile() {
  const profile = await window.pywebview.api.audio_profile();
  $("profile-name").textContent = profile.pair
    ? (profile.saved ? "Calibrated on " : "Using ") + profile.pair : "Waiting for audio devices";
  $("reset-profile").hidden = !profile.saved;
  $("reset-profile").dataset.pair = profile.pair;
}

async function soundCheck(calibrate, cloud = false) {
  const message = $("sound-check");
  if (calibrate && $("input-device").value !== String(state.settings.input_device ?? "")) {
    message.textContent = "Save the new microphone first, then reopen settings.";
    return;
  }
  $("cloud-sample").disabled = $("settings-save").disabled = $("preview-voice").disabled = $("calibrate").disabled = true;
  $("stop-check").hidden = false;
  message.textContent = "Preparing the selected voice...";
  try {
    const result = await window.pywebview.api.sound_check(
      $("language").value, $("tts").value, chosenVoice(), calibrate, $("pronunciations").value, cloud);
    message.textContent = result.message || result.error;
    if (calibrate) await showProfile();
  } catch {
    message.textContent = "Could not run the sound check.";
  } finally {
    $("cloud-sample").disabled = $("settings-save").disabled = $("preview-voice").disabled = $("calibrate").disabled = false;
    $("stop-check").hidden = true;
  }
}

function fillSettings() {
  for (const key of ["trust_youtube","trust_wikipedia"]) $(key).checked = state.settings[key] === true;
  $("cloud-sample").hidden = !state.cloud_sample || state.private;
  $("intelligence").value = state.settings.intelligence || "adaptive";
  $("offline-model").value = state.settings.offline_model || "";
  showNeverUpgrade(state.settings.never_upgrade || []);
  $("pronunciations").value = state.settings.pronunciations || "";
  $("graphics").value = document.body.dataset.graphics = state.settings.graphics || "balanced";
  const devices = [["", "System default"], ...state.devices.map((d) => [d.index, d.name])];
  fillSelect($("input-device"), devices, state.settings.input_device ?? "");
  fillSelect($("language"), Object.entries(state.languages), state.settings.language);
  fillSttOptions(state.settings.language, state.settings.stt);
  fillTtsOptions(state.settings.language, state.settings.tts);
  fillSelect($("kokoro-voice"), Object.entries(state.kokoro_voices), state.settings.kokoro_voice);
  fillSelect($("piper-voice"), Object.entries(state.piper_voices), state.settings.piper_voice);
  showKokoroVoice();
  fillSelect($("tts-engine"), Object.entries(state.tts_engines), state.settings.tts_engine);
  fillSelect($("speech-chunking"), Object.entries(state.speech_chunkings), state.settings.speech_chunking);
  fillSelect($("edge-voice"), Object.entries(state.edge_voices), state.settings.edge_voice);
  fillSelect($("edge-voice-ro"), Object.entries(state.edge_voices_ro), state.settings.edge_voice_ro);
  $("edge-rate").value = state.settings.edge_rate;
  $("edge-pitch").value = state.settings.edge_pitch;
  showEdgeVoice();
  fillSelect($("gain"), Object.entries(state.gain_options), state.settings.gain);
  $("custom-words").value = state.settings.custom_words;
  fillSelect($("dictation-key"), Object.entries(state.dictation_keys), state.settings.dictation_key);
  $("dictation-cleanup").checked = state.settings.dictation_cleanup;
  fillSelect($("explain-key"), Object.entries(state.dictation_keys), state.settings.explain_key);
  fillSelect($("stop-key"), Object.entries(state.dictation_keys), state.settings.stop_key);
  $("follow-up").checked = state.settings.follow_up;
  $("barge-in").checked = state.settings.barge_in;
  fillAlerts();
  $("quiet-music").checked = state.settings.quiet_music;
  fillSelect($("listen-mode"), Object.entries(state.listen_modes), state.settings.listen_mode);
  $("start-with-windows").checked = state.start_with_windows;
  fillBarPicks();
}

async function saveSettings() {
  const device = $("input-device").value;
  state.settings = await window.pywebview.api.save_settings({
    input_device: device === "" ? null : Number(device),
    language: $("language").value,
    stt: $("stt").value,
    trust_youtube: $("trust_youtube").checked,
    trust_wikipedia: $("trust_wikipedia").checked,
    intelligence: $("intelligence").value,
    pronunciations: $("pronunciations").value,
    graphics: $("graphics").value,
    tts: $("tts").value,
    kokoro_voice: $("kokoro-voice").value,
    piper_voice: $("piper-voice").value,
    tts_engine: $("tts-engine").value,
    speech_chunking: $("speech-chunking").value,
    edge_voice: $("edge-voice").value,
    edge_voice_ro: $("edge-voice-ro").value,
    edge_rate: $("edge-rate").value,
    edge_pitch: $("edge-pitch").value,
    gain: $("gain").value,
    custom_words: $("custom-words").value,
    dictation_key: $("dictation-key").value,
    dictation_cleanup: $("dictation-cleanup").checked,
    explain_key: $("explain-key").value,
    stop_key: $("stop-key").value,
    follow_up: $("follow-up").checked,
    barge_in: $("barge-in").checked,
    quiet_music: $("quiet-music").checked,
    listen_mode: $("listen-mode").value,
  });
  document.body.dataset.graphics = state.settings.graphics;
  fillBarPicks();
  setStatus(lastStatus);
  closePanels();
}

/* A side panel takes the keyboard when it opens and gives it back to what opened it. It is
   not a modal dialog, so focus is not trapped in it. */
let panelOpener = null;

function openPanel(id) {
  const active = document.activeElement;
  if (!active?.closest(".panel")) panelOpener = active?.closest("#more-menu") ? $("more-button") : active;
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = panel.id !== id));
  $("scrim").hidden = false;
  $(id).querySelector("button, input, select, textarea, [href]")?.focus({preventScroll: true});
}

function closePanels() {
  if (!$("stop-check").hidden) window.pywebview.api.stop_sound_check();
  stopTurnSound();
  const active = document.activeElement;
  if (talkOpen()) active?.blur(); // a note that is being typed is saved when it loses the keyboard
  const hadFocus = !active || active === document.body || Boolean(active.closest(".panel"));
  const wasOpen = !$("scrim").hidden;
  document.querySelectorAll(".panel").forEach((panel) => (panel.hidden = true));
  $("scrim").hidden = true;
  if (wasOpen && hadFocus && panelOpener?.isConnected) panelOpener.focus({preventScroll: true});
  if (wasOpen) panelOpener = null;
}

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function filterButton(text, pressed, onClick) {
  const button = make("button", "filter", text);
  button.type = "button";
  button.setAttribute("aria-pressed", pressed);
  button.addEventListener("click", onClick);
  return button;
}

async function refreshPerformance() {
  const { rows, cuts, gaps, weeks, start } = await window.pywebview.api.performance();
  const measures = [
    ["turns", "Requests"], ["ms", "Average to audio", " ms"], ["instant", "Instant replies", "%"],
    ["missed", "Missed speech"], ["cuts", "False interruptions"], ["success", "Tool success", "%"],
    ["errors", "Request errors"], ["background", "Background errors"],
  ];
  fillTable($("reliability"), measures.map(([field, label, unit = ""]) => [
    [label], ...weeks.map(week => [week[field] == null ? "n/a" : String(week[field]) + unit]),
  ]));
  const mean = (values) => values.reduce((sum, value) => sum + value, 0) / values.length;
  const samples = (key) => rows.map((row) => row[key]).filter(Number.isFinite);
  const total = mean(samples("total"));
  const stages = [
    ["endpoint", "End of speech to release"],
    ["stt", "Speech recognition"],
    ["model", "Model request to first text"],
    ["tts", "Speech synthesis"],
    ["output", "Audio ready to device write"],
  ];
  const fromRelease = rows.filter((row) => row.basis === "release_to_write").length;
  $("performance-summary").textContent = rows.length
    ? `Estimated average to output · ${ms(total)} across ${rows.length} recent voice replies` +
      (fromRelease ? ` (${fromRelease} counted from the end of the turn: end of speech not known)` : "")
    : "No new measurements yet. Ask a question by voice, then refresh.";
  $("performance-bars").replaceChildren(...stages.flatMap(([key, label]) => {
    const values = samples(key);
    if (!values.length) return [];
    const average = mean(values);
    return [barRow(label, ms(average), Math.min(1, average / Math.max(1, total)),
      `${values.length} samples`)];
  }));
  const cpu = rows.length ? `Jarvis CPU during startup of replies · ${mean(samples("cpu")).toFixed(1)}%. ` : "";
  $("performance-health").textContent = cpu +
    startLine(start) + `Last 24 hours · ${cuts} speech interruptions · ${gaps} output gaps over 150 ms, including possible pauses.`;
}


/* How long the last start took, from opening Jarvis and from the window being there */
function startLine(start) {
  if (!start?.ready) return "";
  return `Last start · window after ${start.window} s, then ${start.ready} s until Mic ready ` +
    `(plugins ${start.plugins ?? 0} s, speech recognition ${start.ears} s, voice ${start.voice} s, partly at the same time). `;
}

function showSettingsTab(tab) {
  document.querySelector(".settings-footer").hidden = ["alerts", "speed"].includes(tab);
  for (const button of document.querySelectorAll(".settings-tabs [data-tab]")) {
    if (button.dataset.tab === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const part of document.querySelectorAll(".settings-body > [data-tab]")) part.hidden = part.dataset.tab !== tab;
  $("settings-body").scrollTop = 0;
}

async function openSettings(tab = "general") {
  openPanel("settings");
  showSettingsTab(tab);
  showProfile();
  refreshPerformance();
  refreshUpdates();
  renderCorrections(await window.pywebview.api.corrections());
  renderProviders(await window.pywebview.api.providers());
  pluginSentences = await prefs("sentences") || {};
  renderPlugins(await window.pywebview.api.plugins());
  renderPrefs();
  renderMcpServers(await window.pywebview.api.mcp_servers());
}

function renderMcpServers(servers) {
  $("mcp-servers").innerHTML = "";
  for (const server of servers) $("mcp-servers").appendChild(mcpCard(server));
}

function mcpCard(server) {
  const card = make("div", "card plugin");
  const top = make("div", "plugin-top");
  const badge = make("span", `badge ${server.status}`, STATUS_NAMES[server.status] || server.status);
  top.append(make("span", "plugin-name", server.title), badge);
  const toggle = switchInput(server.enabled, async (checked) => {
    badge.textContent = checked ? "Starting…" : "Stopping…";
    const result = await window.pywebview.api.set_mcp_enabled(server.name, checked);
    renderMcpServers(result.servers);
  });
  toggle.title = "Turn on or off";
  top.append(toggle);
  card.append(top, make("p", "plugin-description", server.description));
  if (server.error) card.append(make("p", "plugin-problem", server.error));
  if (server.tools.length) {
    card.append(make("p", "plugin-description", `Tools: ${server.tools.join(", ")}`));
  }
  return card;
}

/* One line for each plugin; the chips show only those that are on, off or need something. */
let pluginsShown = "all";
let pluginList = [];
let pluginSentences = {};
const PLUGIN_KINDS = {
  all: ["All", () => true], on: ["On", (plugin) => plugin.enabled && !plugin.needs], off: ["Off", (plugin) => !plugin.enabled],
  needs: ["Needs something", (plugin) => Boolean(plugin.needs || plugin.error)],
};

function renderPlugins(plugins = pluginList) {
  pluginList = plugins;
  $("plugin-kinds").replaceChildren(...Object.entries(PLUGIN_KINDS).map(([key, [title, fits]]) =>
    filterButton(`${title} ${plugins.filter(fits).length}`, key === pluginsShown, () => {
      pluginsShown = key;
      renderPlugins();
    })));
  const sorted = plugins.filter(PLUGIN_KINDS[pluginsShown][1]).sort((a, b) => a.name.localeCompare(b.name));
  $("plugins").replaceChildren(...sorted.map(pluginCard));
}

function switchInput(checked, onChange) {
  const wrapper = make("span", "switch");
  const input = make("input");
  input.type = "checkbox";
  input.checked = checked;
  input.addEventListener("change", () => onChange(input.checked));
  wrapper.append(input, make("span", "track"));
  return wrapper;
}

/* One line for each plugin. Opened, it shows what it does, two sentences to try and its settings;
   it stays open when the list redraws. */
const openPlugins = new Set();

function pluginCard(plugin) {
  const card = make("details", "card plugin plugin-line");
  card.id = `plugin-${plugin.name}`;
  card.open = openPlugins.has(plugin.name);
  card.addEventListener("toggle", () => openPlugins[card.open ? "add" : "delete"](plugin.name));
  const top = make("summary", "plugin-top");
  top.append(make("span", "plugin-name", plugin.name.replaceAll("_", " ")));
  // The switch already says on or off
  if (!["loaded", "disabled"].includes(plugin.status)) {
    top.append(make("span", `badge ${plugin.status}`, STATUS_NAMES[plugin.status] || plugin.status));
  }
  top.append(plugin.needs ? make("span", "plugin-short plugin-needs", plugin.needs) : make("span", "plugin-short", plugin.description || ""));
  if (plugin.enabled !== undefined) {
    const toggle = switchInput(plugin.enabled, async (checked) => {
      const result = await window.pywebview.api.set_plugin_enabled(plugin.name, checked);
      renderPlugins(result.plugins);
    });
    toggle.title = "Turn on or off";
    toggle.querySelector("input").setAttribute("aria-label", `${plugin.name} on or off`);
    top.append(toggle);
  }
  card.append(top);
  if (plugin.error) card.append(make("p", "plugin-problem", plugin.error));
  if (plugin.description) card.append(make("p", "plugin-description", plugin.description));
  const sentences = plugin.enabled ? pluginSentences[plugin.name] : null;
  if (sentences?.length) {
    const row = make("div", "plugin-try");
    row.append(make("small", "", "Try it:"), ...sentences.map((text) => {
      const button = make("button", "idea", text);
      button.type = "button";
      button.addEventListener("click", () => { closePanels(); ask(text)(); });
      return button;
    }));
    card.append(row);
  }
  const inside = make("div", "plugin-fields");
  inside.append(...(plugin.settings || []).map((field) => settingField(plugin.name, field)));
  if (plugin.settings?.length) card.append(inside);
  const small = [plugin.version && `Version ${plugin.version}`, plugin.permissions?.length && `Permissions: ${plugin.permissions.join(", ")}`].filter(Boolean);
  if (small.length) card.append(make("p", "note", small.join(" · ")));
  return card;
}

function settingField(pluginName, field) {
  const label = make("label", field.type === "boolean" ? "checkbox" : "", field.title);
  label.dataset.key = field.key;
  let input;
  if (field.enum) {
    input = make("select");
    fillSelect(input, field.enum.map((value) => [value, value]), field.value);
  } else {
    input = make("input");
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
  const error = make("span", "field-error");
  label.append(error);
  input.addEventListener("change", async () => {
    let value = input.value;
    if (field.type === "boolean") value = input.checked;
    else if (field.type === "number" || field.type === "integer") value = Number(value);
    const result = await window.pywebview.api.set_plugin_setting(pluginName, field.key, value);
    error.textContent = result.error || "";
    if (!result.error) refreshDashboard();
    if (field.secret && !result.error) {
      input.value = "";
      input.placeholder = value ? "Saved (type to replace)" : "Not set";
    }
  });
  return label;
}

let quietTimer;
const ALL_ALERT_KINDS = ["timer", "reminder", "alarm", "job_done", "approval", "email", "calendar", "error", "other"];
function phoneAlertKinds(value) {
  if (Array.isArray(value)) return value;
  return {all: ALL_ALERT_KINDS, timers: ["timer", "reminder", "alarm"], off: []}[value] || [];
}

function fillAlerts() {
  const prefs = state.settings;
  $("quiet-full-screen").checked = prefs.quiet_full_screen !== false;
  $("mini-window").checked = prefs.mini_window;
  for (const input of document.querySelectorAll("[data-alert]")) {
    input.value = prefs[input.dataset.alert];
    input.disabled = input.dataset.alert.startsWith("mini_") && !prefs.mini_window;
  }
  const phoneKinds = phoneAlertKinds(prefs.alerts_phone);
  for (const box of document.querySelectorAll("#alerts_phone input")) box.checked = phoneKinds.includes(box.value);
  $("speak-phone").checked = !!prefs.speak_phone_questions;
  clearTimeout(quietTimer);
  const until = prefs.alerts_until * 1000;
  const paused = until > Date.now();
  $("quiet-state").textContent = paused ? "Paused until " + new Date(until).toLocaleTimeString([], {
    hour:"2-digit", minute:"2-digit"
  }) : "Pause announcements";
  for (const b of document.querySelectorAll("[data-pause]")) b.hidden = (b.dataset.pause === "0") !== paused;
  for (const b of document.querySelectorAll(".alerts-shortcut")) {
    b.classList.toggle("paused", paused);
    b.dataset.name = paused ? $("quiet-state").textContent : "Alerts";
  }
  if (paused) quietTimer = setTimeout(fillAlerts, until - Date.now() + 100);
}

async function saveAlert(key, value) {
  const controls = document.querySelectorAll(".alert-card :is(button,select,input)");
  controls.forEach(c => c.disabled = true);
  try {
    state.settings[key] = await window.pywebview.api.set_alert(key, value);
    $("alert-feedback").textContent = "Saved";
  } catch {
    $("alert-feedback").textContent = "Couldn’t save this change. Try again.";
  } finally {
    controls.forEach(c => c.disabled = false);
    fillAlerts();
  }
}

for (const b of document.querySelectorAll(".alerts-shortcut")) b.onclick = () => {
  if (!state) return;
  openPanel("settings");
  showSettingsTab("alerts");
  fillAlerts();
};
for (const b of document.querySelectorAll("[data-pause]")) b.onclick = () => saveAlert("alerts_until", Number(b.dataset.pause));
for (const box of document.querySelectorAll("#alerts_phone input")) box.onchange = () =>
  saveAlert("alerts_phone", [...document.querySelectorAll("#alerts_phone input:checked")].map(b => b.value));
document.getElementById("speak-phone").onchange = () => saveAlert("speak_phone_questions", $("speak-phone").checked);
for (const c of document.querySelectorAll("[data-alert]")) c.onchange = () =>
  saveAlert(c.dataset.alert, c.id === "mini_seconds" ? Number(c.value) : c.value);
