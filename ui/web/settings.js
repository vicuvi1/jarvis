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

/* The one microphone choice, in every place that shows it. The one you picked is used whenever it
   is connected; until then it is Windows' default. */
function fillMicrophones(select) {
  const { favourite_mic: name, input_device: index } = state.settings;
  const same = (device) => device.name === name || device.name.startsWith(name) || name.startsWith(device.name);
  const here = state.devices.filter((device) => (name ? same(device) : device.index === index));
  const now = here.find((device) => device.index === index) || here[0];
  fillSelect(select, [["", "Windows' default"], ...state.devices.map((device) => [device.index, device.name]),
    ...(name && !now ? [["away", `${name} (not connected)`]] : [])], now ? now.index : name ? "away" : "");
  const away = select.querySelector('[value="away"]');
  if (away) away.disabled = true;
}

/* Which microphone and speakers Jarvis really uses now, and why that microphone: from the
   engine's own "audio_profile" event, so it is true also when the choice above says "System default". */
const MIC_REASONS = {
  favourite: "the microphone you picked",
  chosen: "the microphone you picked",
  default: "Windows' default microphone",
  chosen_missing: "the microphone you picked isn't connected, so Windows' default is used",
  favourite_ambiguous: "more than one microphone has the name you picked, so it wasn't used: pick one here",
  avoided_handsfree: "the earbuds' call microphone was left alone so that they keep their full sound",
  avoided_virtual: "Windows' choice is a virtual cable, which never carries your voice, so a real microphone is used",
  only_virtual: "it isn't a real microphone, but it is the only one connected: plug yours in",
};
/* The microphone the user asked for, which may not be the one in use (unplugged, two of a name) */
function showPreferredMic() {
  const settings = state.settings || {};
  const picked = (state.devices || []).find((device) => device.index === settings.input_device);
  const wanted = settings.favourite_mic || (picked ? picked.name : "Windows' default microphone");
  $("mic-preferred").textContent = `Preferred: ${wanted}.`;
  $("mic-preferred").hidden = !settings.favourite_mic && !picked; // the list says it already
}

const MIC_GAVE_UP = "The audio devices kept changing, so Jarvis stopped following them. Check your devices, then press Check or restart the voice.";
function showAudioRoute(event) {
  showPreferredMic();
  if (event.type === "mic_recovery") {
    $("audio-route").textContent = MIC_GAVE_UP;
    return;
  }
  const [mic, speakers] = (event.pair || "").split(" / ");
  const handsfree = event.bluetooth_hfp ? " The headset is in call mode (hands-free), as far as its name tells." : "";
  $("audio-route").textContent = mic
    ? `Using now. Listening with ${mic}${speakers ? `, speaking through ${speakers}` : ""}. Why this microphone: ${MIC_REASONS[event.reason] || "Windows' default microphone"}.${handsfree}`
    : "No microphone is in use right now.";
}

/* "Check my microphone": only after a tap. The level is shown as a bar and as words. */
const MIC_LEVEL_WORDS = [[-12, "very loud"], [-30, "good"], [-50, "quiet"], [-200, "almost silent"]];
function showMicLevel(event) {
  const percent = Math.max(0, Math.min(100, Math.round((event.level + 70) / 70 * 100)));
  $("mic-level-bar").style.width = `${percent}%`;
  $("mic-level").setAttribute("aria-valuenow", percent);
  $("mic-level-text").textContent = MIC_LEVEL_WORDS.find(([floor]) => event.level >= floor)[1];
  const left = Math.ceil(event.left);
  const said = `${event.message} ${left} s`;
  if ($("mic-check-result").textContent !== said) $("mic-check-result").textContent = said;
}

function micCheckDetail(detail) {
  if (!detail || detail.raw_peak === undefined) return "";
  const parts = [`loudest ${detail.raw_peak} dBFS`];
  if (detail.voice !== undefined) parts.push(`voice ${detail.voice} dBFS`, `room ${detail.noise} dBFS`, `${detail.speech_secs} s of speech`);
  parts.push(`gain ${detail.gain_db} dB`, `${detail.saturated_in} overloaded at the microphone`, `${detail.clipped} clipped by the gain`);
  return `Details: ${parts.join(", ")}.`;
}

async function checkMicrophone() {
  const running = (on) => {
    $("mic-check").hidden = on;
    $("mic-check-cancel").hidden = $("mic-level").hidden = $("mic-level-text").hidden = !on;
  };
  running(true);
  $("mic-check-other").hidden = $("mic-check-detail").hidden = true;
  $("mic-check-result").textContent = "Starting…";
  let result;
  try {
    result = await window.pywebview.api.microphone_check() || { error: "The microphone check didn't finish. Try again." };
  } catch {
    result = { error: "The microphone check didn't finish. Try again." };
  }
  running(false);
  $("mic-level-bar").style.width = "0";
  $("mic-check-result").textContent = result.error || `${result.message} ${result.next}`;
  $("mic-check").textContent = "Try again";
  $("mic-check-other").hidden = !result.result || ["ok", "stopped"].includes(result.result);
  const detail = micCheckDetail(result.detail);
  $("mic-check-detail").textContent = detail;
  $("mic-check-detail").hidden = !detail;
}

/* Where the words Jarvis says go with the saved settings, and what differs from the choice */
async function showVoiceRoute() {
  let lines = [];
  try {
    lines = await window.pywebview.api.prefs("voice_route");
  } catch {
    return;  // the line that says nothing was saved is enough
  }
  $("voice-route").replaceChildren(...(lines || []).map((line) => {
    const row = document.createElement("p");
    row.textContent = line;
    return row;
  }));
}

function showEdgeVoice() {
  const language = $("language").value;
  $("edge-voice-row").hidden = $("edge-how").hidden = !voiceOrder.includes("edge") || !["en", "ro"].includes(language);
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

/* A preview speaks with what the fields show and saves nothing; only calibrating saves first. */
const PREVIEW_BUTTONS = ["cloud-sample", "preview-voice", "preview-backup", "calibrate", "cartesia-preview"];
const DRAFT_KEYS = ["voice_order", "edge_voice", "edge_voice_ro", "edge_rate", "edge_pitch", "speech_chunking", "cartesia_voice", "cartesia_voice_ro"];
/* order: hear these voices instead of the ones in the user's order; message: where it says what happened */
async function soundCheck(calibrate, cloud = false, backup = false, order = null, message = $("sound-check")) {
  if (calibrate) await saveSettings();
  for (const id of PREVIEW_BUTTONS) $(id).disabled = true;
  $("stop-check").hidden = false;
  message.textContent = backup ? "Preparing the backup voice..." : "Preparing the selected voice...";
  const draft = Object.fromEntries(DRAFT_KEYS.map((key) => [key, SAVED_BY_ITSELF[key][1]($(SAVED_BY_ITSELF[key][0]))]));
  if (order) draft.voice_order = order;
  try {
    const result = await window.pywebview.api.sound_check(
      $("language").value, $("tts").value, chosenVoice(), calibrate, $("pronunciations").value, cloud, draft, backup);
    message.textContent = result.message || result.error;
    if (calibrate) await showProfile();
  } catch {
    message.textContent = "Could not run the sound check.";
  } finally {
    for (const id of PREVIEW_BUTTONS) $(id).disabled = false;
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
  fillMicrophones($("input-device"));
  showPreferredMic();
  fillSelect($("language"), Object.entries(state.languages), state.settings.language);
  fillSttOptions(state.settings.language, state.settings.stt);
  fillTtsOptions(state.settings.language, state.settings.tts);
  fillSelect($("kokoro-voice"), Object.entries(state.kokoro_voices), state.settings.kokoro_voice);
  fillSelect($("piper-voice"), Object.entries(state.piper_voices), state.settings.piper_voice);
  showKokoroVoice();
  if (state.settings.voice_order?.length) state.voice_order = state.settings.voice_order;
  showVoiceOrder(state.voice_order);
  fillCartesiaVoices();
  showVoiceRoute();
  fillSelect($("speech-chunking"), Object.entries(state.speech_chunkings), state.settings.speech_chunking);
  fillSelect($("edge-voice"), Object.entries(state.edge_voices), state.settings.edge_voice);
  fillSelect($("edge-voice-ro"), Object.entries(state.edge_voices_ro), state.settings.edge_voice_ro);
  $("edge-rate").value = parseInt(state.settings.edge_rate) || 0;
  $("edge-pitch").value = parseInt(state.settings.edge_pitch) || 0;
  showVoiceSliders();
  showEdgeVoice();
  showBasicVoice();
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
  $("confirm-simple").checked = Boolean(state.settings.confirm_simple);
  fillSelect($("listen-mode"), Object.entries(state.listen_modes), state.settings.listen_mode);
  $("start-with-windows").checked = state.start_with_windows;
  fillBarPicks();
}

/* Basics names the voice; choosing another one has its own page, where you can hear it. */
function showBasicVoice() {
  const list = state.settings.language === "ro" ? $("edge-voice-ro") : $("edge-voice");
  $("basic-voice-now").textContent = voiceOrder[0] !== "edge" || $("edge-voice-row").hidden ? state.voice_places[voiceOrder[0]].name
    : list.selectedOptions[0]?.textContent || "";
}

const signed = (number, unit) => `${number < 0 ? "-" : "+"}${Math.abs(number)}${unit}`;

function showVoiceSliders() {
  const words = (value, less, more) => (Number(value) ? `${Math.abs(value)}${value < 0 ? less : more}` : "Normal");
  $("edge-rate-now").textContent = words($("edge-rate").value, "% slower", "% faster");
  $("edge-pitch-now").textContent = words($("edge-pitch").value, " lower", " higher");
}

/* Each of these saves itself: setting -> [its control on the page, how to read it] */
const picked = (node) => node.value, ticked = (node) => node.checked;
const SAVED_BY_ITSELF = {
  input_device: ["input-device", (node) => (node.value === "" ? null : Number(node.value))],
  language: ["language", picked], stt: ["stt", picked], gain: ["gain", picked], listen_mode: ["listen-mode", picked],
  trust_youtube: ["trust_youtube", ticked], trust_wikipedia: ["trust_wikipedia", ticked],
  intelligence: ["intelligence", picked], graphics: ["graphics", picked],
  voice_order: ["voice-order", () => voiceOrder], cartesia_voice: ["cartesia-voice", picked], cartesia_voice_ro: ["cartesia-voice-ro", picked],
  edge_voice: ["edge-voice", picked], edge_voice_ro: ["edge-voice-ro", picked],
  edge_rate: ["edge-rate", (node) => signed(node.value, "%")], edge_pitch: ["edge-pitch", (node) => signed(node.value, "Hz")],
  tts: ["tts", picked], kokoro_voice: ["kokoro-voice", picked], piper_voice: ["piper-voice", picked],
  speech_chunking: ["speech-chunking", picked], pronunciations: ["pronunciations", picked], custom_words: ["custom-words", picked],
  dictation_key: ["dictation-key", picked], dictation_cleanup: ["dictation-cleanup", ticked],
  explain_key: ["explain-key", picked], stop_key: ["stop-key", picked],
  follow_up: ["follow-up", ticked], barge_in: ["barge-in", ticked], quiet_music: ["quiet-music", ticked],
  confirm_simple: ["confirm-simple", ticked],
};
const SAVE_AFTER_MS = 700; // a few changes in a row restart the voice once
let waitingToSave = {};
let saveTimer = null;

function saveSoon(...keys) {
  for (const key of keys) {
    const [id, value] = SAVED_BY_ITSELF[key];
    waitingToSave[key] = value($(id));
  }
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveSettings, SAVE_AFTER_MS);
}

async function saveSettings() {
  clearTimeout(saveTimer);
  const values = waitingToSave;
  waitingToSave = {};
  if (!Object.keys(values).length) return;
  try {
    state.settings = await window.pywebview.api.save_settings(values);
  } catch {
    fillSettings();
    return settingsSaved("Couldn't save that change. Try again.", true);
  }
  document.body.dataset.graphics = state.settings.graphics;
  fillBarPicks();
  fillMicrophones($("input-device"));
  showPreferredMic();
  setStatus(lastStatus);
  settingsSaved();
  showVoiceRoute();
  showBasicVoice();
}

/* The line at the bottom of the settings. voiceRestarts: true while the voice engine starts again. */
let voiceRestarts = false;
function settingsSaved(text = "Saved.", failed = false) {
  if (voiceRestarts && !failed) text = "Saved. Jarvis gets ready again, which takes a few seconds.";
  $("settings-saved").textContent = text;
  $("settings-saved").classList.toggle("failed", failed);
}

function settingsStatus(value) {
  if ($("settings").hidden || voiceRestarts === (value === "loading")) return;
  voiceRestarts = value === "loading";
  settingsSaved(voiceRestarts ? undefined : "Saved. Jarvis is ready again.");
}

for (const [key, [id]] of Object.entries(SAVED_BY_ITSELF)) document.getElementById(id).addEventListener("change", () => saveSoon(key));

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
  if (talkOpen() || active?.closest("#settings")) active.blur(); // what is being typed is saved when it loses the keyboard
  saveSettings();
  $("provider-key").value = "";
  $("claude-key").value = "";
  const hadFocus = !active || active === document.body || Boolean(active.closest(".panel"));
  const wasOpen = !$("scrim").hidden;
  forgetTypedKeys();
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

const refreshPerformance = () => loadSection($("speed-cards"), () => window.pywebview.api.performance(), renderPerformance,
  { what: "The measurements" });

function renderPerformance({ rows, cuts, gaps, weeks, start, endings }) {
  $("reliability-card").hidden = !weeks.some((week) => week.turns); // a table of "n/a" tells nothing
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
    startLine(start) + `Last 24 hours · ${cuts} speech interruptions · ${gaps} output gaps over 150 ms, including possible pauses.` + endingsLine(endings);
}

/* How the last turns ended (since Jarvis started): only counts, never what was said */
const ENDINGS = {
  key: "by letting the key go", smart_turn: "after a short pause", silence: "after a long silence",
  hesitation_wait: "after waiting for a hesitation", no_speech: "with nothing said", limit: "at the longest length",
  not_my_voice: "as another voice", cancelled: "by Mute",
};
function endingsLine(endings) {
  const parts = Object.entries(endings || {}).map(([why, count]) => `${count} ${ENDINGS[why] || why}`);
  return parts.length ? ` Turns ended: ${parts.join(", ")}.` : "";
}


/* The largest measured part of the recent answers, one line per kind of reply */
const showWhySlow = () => loadSection($("why-slow-answer"), () => window.pywebview.api.why_slow(),
  (lines) => $("why-slow-answer").replaceChildren(...lines.map((line) => make("p", "", line))), { what: "The answer" });


/* How long the last start took, from opening Jarvis and from the window being there */
function startLine(start) {
  if (!start?.ready) return "";
  return `Last start · window after ${start.window} s, then ${start.ready} s until Mic ready ` +
    `(plugins ${start.plugins ?? 0} s, speech recognition ${start.ears} s, voice ${start.voice} s, partly at the same time). `;
}

function showSettingsTab(tab) {
  document.querySelector(".settings-footer").hidden = tab === "speed";
  for (const button of document.querySelectorAll(".settings-tabs [data-tab]")) {
    if (button.dataset.tab === tab) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  for (const part of document.querySelectorAll(".settings-body > [data-tab]")) part.hidden = part.dataset.tab !== tab;
  if (tab !== "models") forgetTypedKeys();
  $("settings-body").scrollTop = 0;
}

async function openSettings(tab = "basics") {
  openPanel("settings");
  showSettingsTab(tab);
  $("settings-find").focus({ preventScroll: true });
  voiceRestarts = false;
  settingsSaved("Settings save automatically unless a Save button is shown.");
  showProfile().catch(console.warn);
  refreshUpdates().catch(console.warn);
  // Side by side, each with its own word when it is late: one part that fails never empties the others
  const { corrections, providers, mcp_servers } = window.pywebview.api;
  await Promise.all([
    loadSettingValues(), loadMicrophones(), refreshPerformance(), loadPlugins(), renderPrefs(), renderModelExtras(),
    loadSection($("corrections"), () => corrections(), renderCorrections, { what: "What you taught Jarvis" }),
    loadSection($("cartesia-more"), () => prefs("cartesia"), showCartesia, { what: "Cartesia's voice" }),
    loadSection($("providers"), () => providers(), renderProviders, { what: "Your services" }),
    loadSection($("mcp-servers"), () => mcp_servers(), renderMcpServers, { what: "The tool servers" }),
  ]);
}

/* A voice command or the phone may have changed something since the page was filled */
async function loadSettingValues() {
  try {
    state.settings = await prefs("values") || state.settings;
  } catch (error) {
    console.warn(error);
    settingsSaved("Your newest settings didn't load. Close this page and open it again.", true);
  }
  fillSettings();
}

/* Earbuds may have come or gone */
async function loadMicrophones() {
  state.devices = await prefs("microphones").catch(console.warn) || state.devices;
  fillMicrophones($("input-device"));
  showPreferredMic();
  fillBarPicks();
}

/* The sentences to try are only extra: without them the list still shows */
const loadPlugins = () => loadSection($("plugins"), async () => {
  const [plugins, sentences] = await Promise.all([window.pywebview.api.plugins(), prefs("sentences").catch(console.warn)]);
  pluginSentences = sentences || {};
  return plugins;
}, renderPlugins, { what: "The plugins" });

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

/* What a plugin is for. A new one belongs in one of these (a test checks). */
const PLUGIN_GROUPS = {
  "Your day": ["briefing", "focus", "goals", "google", "habits", "inbox", "journal", "morning", "study", "timers", "timetable", "todo"],
  "What Jarvis knows": ["knowledge", "memory", "mistakes", "notes", "notion", "people", "projects"],
  "Finding out": ["clock", "money", "prices", "quick", "second_opinion", "spend", "weather", "web"],
  "Getting work done": ["capture", "clipboard", "coding", "documents", "files", "gemini", "hidden_browser", "meetings", "protocols", "routines", "screen", "selection", "tasks"],
  "Phone and calls": ["calls", "companion", "phone", "telegram"],
  "This PC and your home": ["devices", "lights", "media", "pc_health", "system", "windows"],
  "Jarvis itself": ["conversation", "growth", "housekeeping", "interpreter", "modes", "personality", "selfcheck", "stage", "undo", "updates", "watchers"],
};

/* These work without being asked, so nothing is written down about their use */
const WORKS_BY_ITSELF = [...PLUGIN_GROUPS["Jarvis itself"], "companion", "knowledge", "morning", "phone", "protocols", "routines", "telegram"];
const notUsedYet = (plugin) => plugin.used === 0 && !plugin.error && (Boolean(plugin.needs) || !WORKS_BY_ITSELF.includes(plugin.name));
let unusedOpen = false;

function unusedPlugins(plugins, rows) {
  const fold = make("details", "plugins-unused");
  fold.id = "plugins-unused";
  fold.open = unusedOpen;
  fold.addEventListener("toggle", () => { unusedOpen = fold.open; });
  fold.append(make("summary", "", `Not used lately (${plugins.length})`),
    make("p", "note", "Nothing was switched off: the ones that are on work as soon as you ask."), ...rows);
  return fold;
}

function pluginGroups(plugins) {
  const rest = new Set(plugins);
  const groups = Object.entries(PLUGIN_GROUPS).map(([title, names]) => {
    const inside = plugins.filter((plugin) => names.includes(plugin.name));
    inside.forEach((plugin) => rest.delete(plugin));
    return [title, inside];
  });
  return [...groups, ["More", [...rest]]].filter(([, inside]) => inside.length);
}

function renderPlugins(plugins = pluginList) {
  pluginList = plugins;
  $("plugin-kinds").replaceChildren(...Object.entries(PLUGIN_KINDS).map(([key, [title, fits]]) =>
    filterButton(`${title} ${plugins.filter(fits).length}`, key === pluginsShown, () => {
      pluginsShown = key;
      renderPlugins();
    })));
  const sorted = plugins.filter(PLUGIN_KINDS[pluginsShown][1]).sort((a, b) => a.name.localeCompare(b.name));
  // The long list folds what you never used, once there is something you did use
  const unused = pluginsShown === "all" && plugins.some((plugin) => plugin.used) ? sorted.filter(notUsedYet) : [];
  const rows = (some) => pluginGroups(some).flatMap(([title, inside]) => [make("h4", "plugins-group", title), ...inside.map(pluginCard)]);
  $("plugins").replaceChildren(...rows(sorted.filter((plugin) => !unused.includes(plugin))));
  if (unused.length) $("plugins").append(unusedPlugins(unused, rows(unused)));
  if (!sorted.length) $("plugins").append(make("p", "note", pluginsShown === "needs" ? "Nothing needs you. Every plugin that is on is ready." : "None."));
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
  if (plugin.name === "memory" && plugin.enabled) card.append(vaultRow());
  const inside = make("div", "plugin-fields");
  inside.append(...(plugin.settings || []).map((field) => settingField(plugin.name, field)));
  if (plugin.settings?.length) card.append(inside);
  const small = [plugin.version && `Version ${plugin.version}`, plugin.permissions?.length && `Permissions: ${plugin.permissions.join(", ")}`].filter(Boolean);
  if (small.length) card.append(make("p", "note", small.join(" · ")));
  return card;
}

/* One click for the notes: the vault is searched, Jarvis gets its own folder in it, and lines
   marked #jarvis are offered as memories. The two settings it fills are shown below it. */
function vaultRow() {
  const row = make("div", "plugin-try");
  const button = make("button", "secondary small", "Choose your Obsidian vault…");
  button.type = "button";
  button.addEventListener("click", async () => {
    const chosen = await prefs("choose_vault");
    if (chosen.error) return settingsSaved(chosen.error, true);
    if (!chosen.vault) return;
    const show = (plugin, key, text) => {
      const field = pluginList.find((one) => one.name === plugin)?.settings?.find((one) => one.key === key);
      if (field) field.value = text;
    };
    show("knowledge", "vault_folder", chosen.vault);
    show("memory", "folder", chosen.folder);
    renderPlugins();
    settingsSaved(`Jarvis now works in ${chosen.folder}.`);
  });
  row.append(button, make("small", "", "Jarvis makes its own folder \"Jarvis\" in it, searches your notes, and asks about lines you mark with #jarvis."));
  return row;
}

/* "gemini-pro" -> "Gemini pro", "claude-haiku-5-5" -> "Claude Haiku 5.5" */
function choiceName(value) {
  const model = /^claude-(\w+)-(\d+)-(\d+)$/.exec(value);
  if (model) return `Claude ${model[1][0].toUpperCase()}${model[1].slice(1)} ${model[2]}.${model[3]}`;
  const text = String(value).replaceAll(/[-_]/g, " ");
  return text[0].toUpperCase() + text.slice(1);
}

function settingField(pluginName, field) {
  const label = make("label", "setting");
  label.dataset.key = field.key;
  const text = make("span", "setting-text");
  const error = make("span", "field-error");
  text.append(make("span", "setting-title", field.title), make("span", "note", field.description || ""), error);
  let input;
  if (field.type === "boolean") {
    const toggle = switchInput(field.value, () => {});
    input = toggle.querySelector("input");
    label.append(text, toggle);
  } else {
    if (field.enum) {
      input = make("select");
      fillSelect(input, field.enum.map((value) => [value, choiceName(value)]), field.value);
    } else {
      input = make("input");
      input.type = field.secret ? "password" : field.type === "string" ? "text" : "number";
      if (field.secret) input.placeholder = field.value ? "Saved (type to replace)" : "Not set";
      else input.value = field.value ?? "";
      if (field.min !== undefined) input.min = field.min;
      if (field.max !== undefined) input.max = field.max;
      if (field.type === "number") input.step = "any";
    }
    label.append(text, input);
  }
  input.setAttribute("aria-label", field.title);
  input.addEventListener("change", async () => {
    let value = input.value;
    if (field.type === "boolean") value = input.checked;
    else if (field.type === "number" || field.type === "integer") value = Number(value);
    const result = await window.pywebview.api.set_plugin_setting(pluginName, field.key, value);
    error.textContent = result.error || "";
    if (result.error) return settingsSaved("That wasn't saved.", true);
    settingsSaved();
    refreshDashboard();
    field.value = field.secret ? Boolean(value) : value;
    if (field.secret) {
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
  $("phone-own-voice").checked = !!prefs.phone_own_voice;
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
    settingsSaved();
  } catch {
    settingsSaved("Couldn't save that change. Try again.", true);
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
document.getElementById("phone-own-voice").onchange = () => saveAlert("phone_own_voice", $("phone-own-voice").checked);
for (const c of document.querySelectorAll("[data-alert]")) c.onchange = () =>
  saveAlert(c.dataset.alert, c.id === "mini_seconds" ? Number(c.value) : c.value);
