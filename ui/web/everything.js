/* The "Everything I can do" page: every place in the window, the keys, and every plugin with
   its commands (a click runs it) and features (a click asks Jarvis how to use it). */

const EVERYTHING_PLACES = [
  ["home-button", "Start page", "What Jarvis can do for you now"],
  ["talk-freely", "Let's talk", "Talk freely, no key and no “Jarvis”"],
  ["stage-button", "Big screen", "The whole screen for Jarvis (F11)"],
  ["mute-button", "Mute", "Turn the microphone off or on"],
  ["things-button", "Library", "Notes, to-dos, projects, timers, protocols"],
  ["protocols-button", "Protocols", "Your own lists of steps, run with one sentence"],
  ["about-button", "About you", "What Jarvis remembers about you"],
  ["your-phone-button", "Your phone", "Connect your phone, see which ones are connected"],
  ["activity-button", "Activity", "Background jobs and what they did"],
  ["talk-log-button", "Talk log", "Every turn, what was heard, what went wrong"],
  ["spending-button", "Spent today", "What the AI cost, and your daily limit"],
  ["local-only-open", "Local question", "Private typed question with Ollama on this PC"],
  ["privacy-button", "Private chat", "A chat that is not kept and uses no tools"],
  ["settings-button", "Settings", "Voice, keys, plugins and connections"],
];

let everythingData = [];

async function openEverything() {
  showPage("at-everything");
  renderEverythingPlaces();
  await loadSection($("everything-list"), () => window.pywebview.api.everything(), (plugins) => {
    everythingData = plugins;
    renderEverything();
  }, { what: "The list of commands" });
}

function everythingTile(title, note, action) {
  const tile = make("button", "everything-tile");
  tile.type = "button";
  tile.append(make("b", "", title), make("small", "", note));
  tile.addEventListener("click", action);
  return tile;
}

function everythingGroup(title, tiles) {
  const tileBox = make("div", "everything-tiles");
  tileBox.append(...tiles);
  return [make("h3", "", title), tileBox];
}

function renderEverythingPlaces() {
  const places = EVERYTHING_PLACES.map(([id, title, note]) => everythingTile(title, note, () => $(id).click()));
  const keys = [everythingTile("Ctrl+1", "Hold it and talk", () => startTyping(""))];
  const dictation = state?.settings?.dictation_key;
  if (dictation && dictation !== "off") {
    keys.push(everythingTile(`Ctrl+${dictation}`, "Dictation: Jarvis types what you say", () => openSettings()));
  }
  const explain = state?.settings?.explain_key;
  if (explain && explain !== "off") {
    keys.push(everythingTile(`Ctrl+${explain}`, "Explain the selected text or the screen",
      ask("Explain what is on my screen.")));
  }
  keys.push(everythingTile("F11", "Big screen on or off", () => $("stage-button").click()));
  $("everything-places").replaceChildren(...everythingGroup("Places", places), ...everythingGroup("Keys", keys));
}

function everythingFits(words, ...texts) {
  return !words || texts.join(" ").toLowerCase().includes(words);
}

function renderEverything() {
  const words = $("everything-find").value.trim().toLowerCase();
  $("everything-places").hidden = Boolean(words);
  const cards = [];
  for (const plugin of everythingData) {
    const whole = everythingFits(words, plugin.title, plugin.description);
    const commands = plugin.commands.filter((text) => whole || everythingFits(words, text));
    const features = plugin.features.filter((feature) => whole || everythingFits(words, feature.title, feature.text));
    if (!whole && !commands.length && !features.length) continue;
    cards.push(everythingCard(plugin, commands, features));
  }
  if (!cards.length) cards.push(make("p", "note", "Nothing found. Try another word, or just ask Jarvis."));
  $("everything-list").replaceChildren(...cards);
}

/* A long description shows its first sentences, whole, and the rest after "More". */
const SHORT_DESCRIPTION = 200;

function foldedText(text, most = SHORT_DESCRIPTION) {
  const box = make("p");
  const sentences = text.match(/[^.!?]+(?:[.!?]+(?=\s|$)|[.!?])*|[.!?]+/g) || [text];
  let first = "";
  while (sentences.length && (!first || first.length + sentences[0].length <= most)) first += sentences.shift();
  const rest = sentences.join("").trim();
  box.append(first.trim());
  if (rest) {
    const more = make("button", "everything-more", "More");
    more.type = "button";
    more.addEventListener("click", () => more.replaceWith(rest));
    box.append(" ", more);
  }
  return box;
}

function everythingCard(plugin, commands, features) {
  const card = make("div", plugin.on ? "thing-card" : "thing-card off");
  card.append(make("h3", "", plugin.title), foldedText(plugin.description));
  if (!plugin.on) {
    const label = plugin.enabled ? "Failed to start. Turn on again" : "Off. Turn on";
    card.append(smallButton(label, async () => {
      await window.pywebview.api.set_plugin_enabled(plugin.name, true);
      everythingData = await window.pywebview.api.everything();
      renderEverything();
    }));
    return card;
  }
  if (commands.length) {
    const chips = make("div", "everything-chips");
    chips.append(...commands.map((text) => {
      const chip = make("button", "idea", text);
      chip.type = "button";
      chip.title = "Do it now";
      chip.addEventListener("click", ask(text));
      return chip;
    }));
    card.append(make("span", "everything-label", "Say or click"), chips);
  }
  if (features.length) {
    const list = make("ul", "everything-features");
    list.append(...features.map((feature) => {
      const title = make("b", "", feature.title);
      if (feature.asks) title.append(make("i", "", "asks first"));
      const tile = make("button", "everything-tile");
      tile.type = "button";
      tile.title = "Ask Jarvis how to use it";
      tile.append(title, make("small", "", feature.text));
      tile.addEventListener("click", ask(`Don't do anything yet. In two sentences, tell me what "${feature.title}" `
        + `(${plugin.title}) can do for me, and give me two short things I can say to use it.`));
      const row = make("li");
      row.append(tile);
      return row;
    }));
    card.append(make("span", "everything-label", "Ask for it"), list);
  }
  return card;
}

$("everything-button").addEventListener("click", openEverything);
$("everything-find").addEventListener("input", renderEverything);
