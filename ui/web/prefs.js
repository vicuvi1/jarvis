/* The settings page's helpers: find any setting, what you changed, connections with a test, modes,
   the settings as a file, and the guide for the first start. The Python side is ui/settings_tools.py. */

const prefs = (action, ...args) => window.pywebview.api.prefs(action, ...args);

const renderPrefs = () => Promise.all([
  loadSection($("connections"), () => prefs("connections"), renderConnections, { what: "The list" }),
  loadSection($("changed"), () => prefs("changed"), renderChanged, { what: "Your changes" }),
  loadSection($("modes"), () => prefs("modes"), renderModes, { what: "The modes" }),
  loadSection($("voice-extras"), () => prefs("voice"), renderVoice, { what: "The voice settings" }),
  loadSection($("care-rows"), () => prefs("care"), renderCare, { what: "Your backups" }),
]);

/* Voice extras: each one is saved at once */

function extraRow(title, note, control) {
  const row = make("div", "setting");
  const text = make("span", "setting-text");
  text.append(make("span", "setting-title", title), make("span", "note", note));
  (control.matches("select, input") ? control : control.querySelector("input"))?.setAttribute("aria-label", title);
  row.append(text, control);
  return row;
}

function renderVoice(data) {
  if (!data) return;
  const { values } = data;
  const save = (key) => async (value) => {
    renderVoice(await prefs("set_voice_extra", key, value));
    state.settings[key] = value;
    settingsSaved();
  };
  const pick = (key, options) => {
    const select = make("select");
    fillSelect(select, options, values[key]);
    select.addEventListener("change", () => save(key)(select.value));
    return select;
  };
  const mine = make("span", "setting-actions");
  if (data.knows_me) mine.append(switchInput(values.only_my_voice, save("only_my_voice")), smallButton("Forget my voice", async () => renderVoice(await prefs("forget_voice"))));
  else {
    const learnIt = smallButton("Learn my voice", async () => {
      learnIt.disabled = true;
      learnIt.textContent = "Learning…";
      renderVoice(await prefs("learn_voice").catch(async () => ({ ...await prefs("voice"), error: "That didn't work. Try again." })));
    });
    mine.append(learnIt);
  }
  const learned = data.error || (data.learned ? `Learned from ${data.learned.used} recordings. One check takes ${data.learned.ms} ms on this PC. Turn it on to use it.` : "");
  $("voice-extras").replaceChildren(
    extraRow("Show my words while I speak", "Grey words appear as you talk, made on this PC. Only with Parakeet.", switchInput(values.live_words, save("live_words"))),
    extraRow("English and Romanian together", data.other_language ? "Only when the language is English or Romanian." : "Jarvis notices the language of each sentence and answers in it. Downloads another Parakeet once (about 650 MB); English is a little less exact with it.", switchInput(values.both_languages, save("both_languages"))),
    extraRow("Only my voice", learned || "Without the talk key, Jarvis reacts only to you. It learns from sentences you said with the key; the voice print stays on this PC. The key still works for everybody.", mine));
  $("key-extras").replaceChildren(
    extraRow("Read to me", "Select text in any app and press it: Jarvis reads it aloud.", pick("read_key", Object.entries(data.keys))),
    extraRow("Ask about part of the screen", "Press it, draw a box, then ask. The picture also lands on your clipboard.", pick("box_key", Object.entries(data.keys))),
    extraRow("Another talk button", "Hold it instead of Ctrl+1. Other apps no longer get it.", pick("talk_button", Object.entries(data.buttons))));
  renderDictated(data.dictated);
}

function renderDictated(pieces) {
  $("dictated").replaceChildren(...(pieces || []).map((piece, index) => {
    const row = make("div", "changed-row");
    const text = make("div");
    text.append(make("b", "", piece.text), make("small", "", shortTimeLabel(new Date(piece.ts * 1000))));
    const copy = smallButton("Copy", async () => { copy.textContent = (await prefs("retype", index)) ? "Copied" : "Try again"; });
    row.append(text, copy);
    return row;
  }));
  if (!pieces?.length) $("dictated").append(make("p", "note", "Nothing yet. Hold the dictation key in any app and speak."));
}

/* The words so far, while the user still talks. The real message replaces them. */
function showHearing(text) {
  const line = $("stage-heard");
  if (!$("stage").hidden) {
    line.hidden = false;
    line.replaceChildren(make("span", "hearing-words", text));
    return;
  }
  let node = document.getElementById("hearing");
  if (!node) {
    node = make("div", "message user hearing");
    node.id = "hearing";
    node.setAttribute("aria-hidden", "true");
    node.append(make("div", "bubble hearing-words"));
  }
  node.firstElementChild.textContent = text;
  if (!node.isConnected || node.nextElementSibling) addToChat(node);
  else scrollDown();
}

function endHearing() {
  document.getElementById("hearing")?.remove();
  if ($("stage-heard").querySelector(".hearing-words")) $("stage-heard").hidden = true;
}

/* Find: every labelled setting on the page, also inside folded plugins */

function settingTargets() {
  const found = [];
  const tabName = (tab) => document.querySelector(`.settings-tabs [data-tab="${tab}"]`)?.textContent.trim() || "";
  for (const box of document.querySelectorAll("#settings [data-tab] :is(.setting, .row)")) {
    if (box.closest(".settings-tabs, .plugin")) continue;
    const title = box.querySelector(".setting-title, .row-title")?.textContent.trim();
    const part = box.closest("[data-tab]");
    if (title) found.push({ node: box, title, words: box.textContent, path: [tabName(part.dataset.tab), part.querySelector("h3")?.textContent] });
  }
  // Things to do, not only fields: connecting a service is found by its name while its form is closed.
  // Only names and fixed words are searched, never what was typed into a field.
  const models = "Models & API keys";
  const about = "API key provider LLM AI model service account connect add a provider";
  found.push({ models: "", title: "Models & API keys", words: `${about} who answers reviewer`, path: ["Settings"] });
  found.push({ models: "", form: true, title: "Add a provider", words: `${about} another AI`, path: [models] });
  for (const name of Object.keys(presets)) {
    found.push({ models: name, title: `Connect ${name}`, words: `${name} ${about}${name.startsWith("Ollama") ? " local on this PC" : ""}`, path: [models] });
  }
  for (const plugin of pluginList) {
    const name = plugin.name.replaceAll("_", " ");
    found.push({ plugin: plugin.name, title: name, words: `${name} ${plugin.description}`, path: ["Plugins"] });
    for (const field of plugin.settings || []) {
      found.push({ plugin: plugin.name, field: field.key, title: field.title, words: `${name} ${field.title} ${field.description || ""}`, path: ["Plugins", name] });
    }
  }
  return found;
}

function findSettings() {
  const words = $("settings-find").value.toLowerCase().split(/\s+/).filter(Boolean);
  const list = $("settings-found");
  list.hidden = !words.length;
  if (!words.length) return;
  const fits = (text) => words.every((word) => text.toLowerCase().includes(word));
  const found = settingTargets().filter((one) => fits(`${one.words} ${one.path.join(" ")}`));
  found.sort((a, b) => fits(b.title) - fits(a.title));
  list.replaceChildren(...found.slice(0, 12).map((one) => {
    const row = make("button", "settings-hit");
    row.type = "button";
    row.setAttribute("role", "option");
    row.append(make("b", "", one.title), make("small", "", one.path.filter(Boolean).join(" › ")));
    row.addEventListener("click", () => goToSetting(one));
    return row;
  }));
  if (!found.length) list.append(make("p", "note", "No setting has these words."));
}

function goToSetting(one) {
  $("settings-found").hidden = true;
  if (one.models !== undefined) { // the keyboard is still in the search box: Back in the form returns there
    $("settings-find").value = "";
    return openModels(one.models, Boolean(one.form));
  }
  $("settings-find").value = "";
  let node = one.node;
  if (one.plugin) {
    pluginsShown = "all";
    openPlugins.add(one.plugin);
    renderPlugins();
    showSettingsTab("plugins");
    node = $(`plugin-${one.plugin}`);
    if (one.field) node = [...node.querySelectorAll(".plugin-fields label")].find((label) => label.dataset.key === one.field) || node;
  } else showSettingsTab(node.closest("[data-tab]").dataset.tab);
  for (let fold = node.closest("details"); fold; fold = fold.parentElement.closest("details")) fold.open = true;
  node.scrollIntoView({ block: "center" });
  node.classList.remove("setting-hit");
  void node.offsetWidth;
  node.classList.add("setting-hit");
  node.querySelector("input, select, button")?.focus({ preventScroll: true });
}

/* Connections */

const CONNECTION_GROUPS = [["trouble", "Needs attention"], ["works", "Works"], ["untried", "Ready, not used yet"],
  ["missing", "Not connected"], ["off", "Switched off"]];

function renderConnections(connections) {
  const all = connections || [];
  const count = (state) => all.filter((one) => one.state === state).length;
  $("connections-count").textContent = [[count("works"), "work"], [count("trouble"), "need attention"], [count("untried"), "not used yet"],
    [count("missing"), "not connected"], [count("off"), "switched off"]].filter(([many]) => many).map((part) => part.join(" ")).join(" · ");
  $("connections").replaceChildren(...CONNECTION_GROUPS.filter(([state]) => count(state)).flatMap(([state, title]) =>
    [make("h4", "connections-group", title), ...all.filter((one) => one.state === state).map(connectionRow)]));
}

function connectionRow(one) {
  const row = make("div", `connection ${one.state}`);
  const text = make("div");
  text.append(make("b", "", one.name), make("small", "", one.note));
  const answer = make("span", "connection-state", one.text);
  row.append(text, answer);
  if (one.test) row.append(smallButton("Test", (event) => testConnection(one, row, answer, event?.target)));
  if (one.state === "trouble" || !one.test && one.state !== "works" && one.state !== "untried")
    row.append(smallButton({ off: "Turn on", missing: "Set up" }[one.state] || "Open", () => setUpConnection(one)));
  row.connection = one;
  return row;
}

async function testConnection(one, row, answer, button) {
  if (button) button.disabled = true;
  answer.textContent = "Trying…";
  const result = await prefs("test", one.key).catch(console.warn);
  answer.textContent = result?.text || "It didn't answer.";
  row.classList.toggle("good", !!result?.ok);
  row.classList.toggle("bad", !result?.ok);
  if (button) button.disabled = false;
}

/* One after the other. Phone notifications are left out: that test sends one. */
async function testAllConnections() {
  const button = $("connections-test");
  button.disabled = true;
  for (const row of document.querySelectorAll("#connections .connection")) {
    const one = row.connection;
    if (one.test && one.key !== "phone" && row.isConnected) await testConnection(one, row, row.querySelector(".connection-state"));
  }
  button.disabled = false;
  await loadSection($("connections"), () => prefs("connections"), renderConnections, { what: "The list" });
}
$("connections-test").addEventListener("click", testAllConnections);

function setUpConnection(one) {
  if (one.key === "companion" && one.state !== "off") return openYourPhone();
  if (["claude", "google", "todo", "weather"].includes(one.key) && one.state !== "off") return openConnect(one.key);
  goToSetting({ plugin: one.key, title: one.name });
}

/* What you changed */

function settingTitle(one) {
  const input = one.plugin ? null : document.getElementById(one.key.replaceAll("_", "-"));
  return input?.closest(".setting, .row")?.querySelector(".setting-title, .row-title")?.textContent || one.title;
}

const shownValue = (value) => (value === true ? "on" : value === false ? "off" : value == null || value === "" ? "nothing"
  : typeof value === "object" ? (Array.isArray(value) ? value.join(", ") : "your own") : String(value).slice(0, 60));

function renderChanged(changed) {
  $("changed").replaceChildren(...(changed || []).map((one) => {
    const row = make("div", "changed-row");
    const text = make("div");
    text.append(make("b", "", settingTitle(one)), make("small", "", `${one.plugin ? `${one.plugin.replaceAll("_", " ")} · ` : ""}${shownValue(one.value)}, was ${shownValue(one.default)}`));
    row.append(text, smallButton("Reset", async () => {
      renderChanged(await prefs("reset", one.plugin, one.key));
      state = { ...state, settings: { ...state.settings, ...(one.plugin ? {} : { [one.key]: one.default }) } };
      fillSettings();
      renderPlugins(await window.pywebview.api.plugins());
    }));
    return row;
  }));
  if (!changed?.length) $("changed").append(make("p", "note", "Everything is as it came."));
}

/* Modes */

const MODE_NAMES = { normal: "Normal", work: "Work", study: "Study", night: "Night" };

function renderModes(data) {
  if (!data) return;
  $("mode-now").replaceChildren(...Object.entries(MODE_NAMES).map(([name, title]) =>
    filterButton(title, name === (data.now || "normal"), async () => renderModes(await prefs("switch_mode", name)))));
  // One table: what each mode changes, next to each other
  const table = make("table", "modes-table"), head = make("tr"), body = make("tbody");
  const names = Object.keys(data.modes);
  head.append(make("td"), ...names.map((name) => {
    const cell = make("th", "", MODE_NAMES[name]);
    cell.scope = "col";
    return cell;
  }));
  const save = (name) => async (changes) => {
    renderModes(await prefs("save_mode", name, { ...data.modes[name], ...changes }));
    settingsSaved();
  };
  const line = (title, control) => {
    const row = make("tr"), label = make("th", "", title);
    label.scope = "row";
    row.append(label, ...names.map((name) => {
      const cell = make("td"), node = control(data.modes[name], save(name));
      (node.matches("select, input") ? node : node.querySelector("input")).setAttribute("aria-label", `${MODE_NAMES[name]}: ${title}`);
      cell.append(node);
      return cell;
    }));
    body.append(row);
  };
  const pick = (key, options) => (mode, change) => {
    const select = make("select");
    fillSelect(select, options, mode[key]);
    select.addEventListener("change", () => change({ [key]: key === "volume" ? Number(select.value) : select.value }));
    return select;
  };
  const announcements = [["all", "All"], ["timers", "Timers only"], ["off", "None"]];
  line("Do not disturb", (mode, change) => switchInput(mode.quiet, (on) => change({ quiet: on })));
  line("Short answers", (mode, change) => switchInput(mode.short, (on) => change({ short: on })));
  line("Spoken announcements", pick("alerts_voice", announcements));
  line("Windows notifications", pick("alerts_desktop", announcements));
  line("Jarvis's voice", pick("volume", [[100, "Normal"], [80, "A little quieter"], [60, "Quieter"], [35, "Very quiet"]]));
  line("Start the protocol", (mode, change) => {
    const input = make("input");
    input.type = "text";
    input.placeholder = "None";
    input.value = mode.protocol;
    input.addEventListener("change", () => change({ protocol: input.value }));
    return input;
  });
  const top = make("thead");
  top.append(head);
  table.append(top, body);
  $("modes").replaceChildren(table);
}

/* The first start: five short steps, each of which can be skipped */

let guideStep = 0;
const GUIDE = [
  ["Connect Claude", () => {
    const connected = !state.error;
    const box = [make("p", "", "Jarvis thinks with Claude. It needs your own API key from Anthropic; the questions cost a fraction of a cent each.")];
    if (connected) return [...box, make("p", "good-text", "Your key is there. Go on.")];
    const form = make("form", "inline-form");
    const input = make("input");
    input.type = "password";
    input.placeholder = "sk-ant-…";
    input.setAttribute("aria-label", "Claude API key");
    const save = make("button", "primary small", "Save");
    save.type = "submit";
    const note = make("p", "note");
    form.append(input, save);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      save.disabled = true;
      note.textContent = "Checking with Claude…";
      const result = await window.pywebview.api.connect_claude(input.value.trim());
      input.value = "";
      save.disabled = false;
      note.textContent = result?.error || "It works.";
      if (!result?.error) { state.error = null; hideBanner(); }
    });
    return [...box, form, note, smallButton("Get a key", () => window.pywebview.api.open_setup_page("claude"))];
  }],
  ["Can Jarvis hear you?", () => {
    const pick = make("select");
    fillMicrophones(pick);
    pick.setAttribute("aria-label", "Microphone");
    pick.addEventListener("change", () => quickSetting("input_device", pick.value === "" ? null : Number(pick.value)));
    const meter = make("div", "guide-meter");
    meter.append(make("i"));
    const heard = make("p", "guide-heard", "Hold Ctrl+1, say “What time is it?”, and let go.");
    heard.id = "guide-heard";
    return [make("p", "", "Pick your microphone and try it."), pick, meter, heard];
  }],
  ["How do you want to talk?", () => listenChoice()],
  ["Pick a voice", () => {
    const [field, voices] = state.settings.language === "ro" ? ["edge_voice_ro", state.edge_voices_ro] : ["edge_voice", state.edge_voices];
    const list = make("div", "filters");
    const note = make("p", "note");
    note.setAttribute("role", "status");
    const draw = () => list.replaceChildren(...Object.entries(voices).slice(0, 10).map(
      ([key, name]) => filterButton(name, key === state.settings[field], async () => {
        state.settings[field] = key;
        draw();
        note.textContent = "One moment…";
        await prefs("set_voice", key);
        note.textContent = (await prefs("room", "play", "edge", { draft: {}, text: "" })).error || "";
      })));
    draw();
    return [make("p", "", "Click one to hear it. The last one you click is Jarvis's voice."), list, note,
      make("p", "note", "More voices, your own keys and every knob are in Settings, Voice room.")];
  }],
  ["Try three things", () => {
    const list = make("div", "guide-try");
    list.append(...["What time is it?", "Set a timer for 5 minutes", "What can you do for me?"].map((text) => {
      const button = make("button", "idea", text);
      button.type = "button";
      button.addEventListener("click", () => { endGuide(); showHome(false); ask(text)(); });
      return button;
    }));
    return [make("p", "", "Hold Ctrl+1 and say one of these, or click it:"), list,
      make("p", "note", "Press “?” any time to see all keys. This guide stays in Settings, General.")];
  }],
];

/* The two ways of listening, as two buttons: nothing listens without the key before one is picked */
function listenChoice(after = () => {}) {
  const list = make("div", "filters");
  const draw = (chosen) => list.replaceChildren(...[["push_to_talk", "Hold Ctrl+1 to talk"], ["wake_word", "Listen for “Jarvis”"]].map(([mode, name]) => filterButton(name, mode === chosen, async () => {
    draw(mode);
    state.settings.listen_mode = (await prefs("listen", mode)) || mode;
    state.listen_review = false;
    after();
  })));
  draw(state.listen_review ? "" : state.settings.listen_mode);
  const now = state.settings.listen_mode === "wake_word" ? "Now: Jarvis listens for its name." : "Now: Jarvis hears you only while you hold Ctrl+1.";
  return [make("p", "", "Hold the key and Jarvis hears only what you say meanwhile. Or let it listen all the time for a sentence that starts with “Jarvis”: the microphone is then always on, and what is said near it is checked on this PC for the name. Ctrl+1 and Mute work either way."),
    list, make("p", "note", now)];
}

/* Asked once of a profile that never picked a way of listening itself */
function openListenReview() {
  $("first-start-title").textContent = "How Jarvis listens";
  $("first-start-body").replaceChildren(...listenChoice(() => $("first-start").close()));
  $("first-start-place").textContent = "";
  $("first-start-back").hidden = true;
  $("first-start-next").textContent = "Keep it";
  $("first-start").dataset.review = "1";
  if (!$("first-start").open) $("first-start").showModal();
}

function endListenReview() {
  delete $("first-start").dataset.review;
  if (state.listen_review) prefs("listen");
  state.listen_review = false;
  if ($("first-start").open) $("first-start").close();
}

function openGuide() {
  delete $("first-start").dataset.review;
  guideStep = 0;
  drawGuide();
  if (!$("first-start").open) $("first-start").showModal();
}

function drawGuide() {
  const [title, body] = GUIDE[guideStep];
  $("first-start-title").textContent = title;
  $("first-start-body").replaceChildren(...body());
  if (guideStep === 0) {
    const group = make("div", "guide-try");
    for (const look of ["ink", "simple"]) {
      const button = smallButton(look === "ink" ? "The whole window" : "Only the chat", () => {
        chooseLook(look);
        drawGuide();
        $("first-start-body").querySelector('[aria-pressed="true"]')?.focus();
      });
      button.setAttribute("aria-pressed", String(lookNow() === look));
      group.append(button);
    }
    $("first-start-body").append(make("p", "note", "Choose your window. You can change it later in Settings, Basics."), group);
  }
  $("first-start-place").textContent = `${guideStep + 1} of ${GUIDE.length}`;
  $("first-start-back").hidden = guideStep === 0;
  $("first-start-next").textContent = guideStep === GUIDE.length - 1 ? "Done" : "Next";
}

function endGuide() {
  $("first-start").close();
  if (state.listen_review) prefs("listen");
  state.listen_review = false;
  prefs("guide_done");
}

/* What Jarvis heard while the guide asks for it */
function guideHeard(text) {
  if ($("first-start").open && $("guide-heard")) $("guide-heard").textContent = `I heard: “${text}”`;
}

$("settings-find").addEventListener("input", findSettings);
$("settings-find").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault(); // else the same Enter also presses whatever the result gives the keyboard to
    $("settings-found").querySelector("button")?.click();
  }
  if (event.key === "Escape" && $("settings-find").value) {
    event.preventDefault();
    $("settings-find").value = "";
    findSettings();
  }
});
$("prefs-export").addEventListener("click", async () => {
  const saved = await prefs("export");
  $("prefs-note").textContent = saved.error || `Saved as ${saved.name} in ${saved.folder}.`;
});
$("prefs-import").addEventListener("click", async () => {
  const result = await prefs("import_file");
  if (!result || !("count" in result || result.error)) return;
  $("prefs-note").textContent = result.error || (result.count ? `${some(result.count, "setting", "settings")} taken over.` : "Everything in it was already like that.");
  if (result.count) openSettings("data").then(() => settingsSaved());
});
$("guide-open").addEventListener("click", () => { closePanels(); openGuide(); });
$("first-start-next").addEventListener("click", () => {
  if ($("first-start").dataset.review) return endListenReview();
  if (guideStep === GUIDE.length - 1) return endGuide();
  guideStep += 1;
  drawGuide();
});
$("first-start-back").addEventListener("click", () => { guideStep -= 1; drawGuide(); });
const closeFirstStart = () => ($("first-start").dataset.review ? endListenReview() : endGuide());
$("first-start-close").addEventListener("click", closeFirstStart);
$("first-start").addEventListener("cancel", (event) => { event.preventDefault(); closeFirstStart(); });
document.addEventListener("layout-ready", () => {
  if (state.settings.guide_done === false) openGuide();
  else if (state.listen_review) openListenReview();
});

/* Kinds of question the user keeps with Haiku (a click on an answer's cost) */
const HAIKU_KINDS = { deep: "careful reasoning", research: "research" };

function showNeverUpgrade(kinds) {
  state.settings.never_upgrade = kinds;
  $("never-upgrade").hidden = !kinds.length;
  $("never-upgrade-kinds").textContent = `You said: never a bigger model for ${kinds.map((kind) => HAIKU_KINDS[kind]).join(" and ")}.`;
}

$("never-upgrade-clear").addEventListener("click", async () => {
  let kinds = [];
  for (const kind of Object.keys(HAIKU_KINDS)) kinds = await prefs("keep_haiku", kind, false);
  showNeverUpgrade(kinds);
});

$("offline-try").addEventListener("click", async () => {
  $("offline-try").disabled = true;
  $("offline-note").textContent = "Trying it…";
  const tried = await prefs("set_offline_model", $("offline-model").value);
  $("offline-note").textContent = tried.message;
  $("offline-try").disabled = false;
});

/* Backups in Google Drive, and a second PC through a shared folder */

function folderField(title, value, suggested, save) {
  const box = make("span", "setting-actions folder-field");
  const input = make("input");
  input.type = "text";
  input.value = value;
  input.placeholder = suggested || "G:\\My Drive\\Jarvis";
  input.setAttribute("aria-label", title);
  input.addEventListener("change", () => save(input.value));
  box.append(input);
  if (!value && suggested) box.append(smallButton("Use Google Drive or OneDrive", () => save(suggested)));
  return box;
}

function renderCare(data) {
  if (!data) return;
  const { backup, sync } = data;
  const during = async (action, ...args) => renderCare(await prefs(action, ...args));
  const copied = backup.last ? `Last copy: ${shortTimeLabel(new Date(backup.last * 1000))}.` : "No copy there yet; the next daily backup makes one.";
  const rows = [extraRow("Copy backups to", data.error || (backup.copy ? copied : "A folder Google Drive or OneDrive keeps online. A backup has your memories, notes and conversations in it, not your keys."),
    folderField("Copy backups to", backup.copy, backup.suggested[0], (folder) => during("backup_copy", folder)))];
  rows.push(extraRow("Second PC", sync.error || sync.message || "Choose the same shared folder on both PCs. Settings and protocols go over only when you click. Your API keys can stay the same by themselves, below.",
    folderField("Folder for the second PC", sync.folder, sync.suggested[0], (folder) => during("sync_folder", folder))));
  if (sync.folder) {
    const send = make("span", "setting-actions");
    send.append(smallButton("Save this PC's settings there", () => during("sync_send")));
    rows.push(extraRow(sync.pc, "This PC. Click it after you changed something you want on the other one.", send));
    for (const other of sync.others) {
      const take = smallButton("Take over", () => (take.dataset.sure ? during("sync_take", other.pc) : (take.dataset.sure = "1", take.textContent = "Replace my settings?")));
      const box = make("span", "setting-actions");
      box.append(take);
      rows.push(extraRow(other.pc, `Saved ${shortTimeLabel(new Date(other.when * 1000))}. Protocols you already have stay as they are.`, box));
    }
    rows.push(keysRow(data.keys, during));
  }
  $("care-rows").replaceChildren(...rows);
}

const KEYS_TITLE = "The same keys on all my PCs";
$("keys-everywhere").addEventListener("click", () => {
  showSettingsTab("data");
  const row = [...$("care-rows").children].find((one) => one.textContent.startsWith(KEYS_TITLE)) || $("care-rows").lastElementChild;
  row?.scrollIntoView({ block: "center" });
  row?.querySelector("input, button")?.focus();
});

/* The same API keys on all PCs (ui/key_sync.py). The password is typed once on each PC and only goes to Python. */
function keysRow(keys, during) {
  const title = KEYS_TITLE;
  const others = keys.others.map((one) => one.pc).join(" and ");
  if (keys.on) {
    const buttons = make("span", "setting-actions");
    const closed = keys.others.filter((one) => !one.opens).map((one) => one.pc).join(" and ");
    buttons.append(smallButton("Compare now", () => during("key_sync", "now")), smallButton("Switch off", () => during("key_sync", "off")));
    return extraRow(title, keys.error || (closed ? `${closed} uses another password. Switch it off there, then on again with the password from here.`
      : `On. ${keys.count} ${keys.count === 1 ? "key" : "keys"}${others ? `, shared with ${others}` : ". Switch it on at your other PC too, with the same password"}. A key you add, change or remove follows within a minute or two.`), buttons);
  }
  const form = make("form", "setting-actions folder-field");
  const field = make("input");
  field.type = "text";
  field.autocomplete = "off";
  field.spellcheck = false;
  field.placeholder = others ? `The password from ${others}` : "A password for them";
  const on = make("button", "primary small", "Switch on");
  form.append(field);
  if (!others) form.append(smallButton("Make one", () => { field.value = keys.suggested; field.select(); }));
  form.append(on);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    on.disabled = true;
    during("key_sync", "on", field.value);
  });
  return extraRow(title, keys.error || (others ? `${others} shares its keys here. Type the password you chose there, and this PC has them too.`
    : "Your API keys, in the shared folder and locked with a password you choose. Write it down: your other PC asks for it once. Your phone needs no keys."), form);
}

/* Keys came from another PC while Settings are open */
function keysCame() {
  if ($("settings").hidden) return;
  prefs("care").then(renderCare).catch(console.warn);
  window.pywebview.api.providers().then(renderProviders).catch(console.warn);
}
