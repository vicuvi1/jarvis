/* The window as a whole: light or dark, the folded menu, right clicks on things, the sheet with
   all keys, and what stands around the hologram on the big screen. */

/* Theme: "dark", "light" or "windows" (as Windows has it). The big screen stays dark: the
   hologram is light on dark. The colours are in tokens.css. */
const windowsIsLight = matchMedia("(prefers-color-scheme: light)");

function showTheme() {
  const theme = layout.theme || "dark";
  document.body.classList.toggle("light", theme === "light" || (theme === "windows" && windowsIsLight.matches));
  $("theme").value = theme;
}
windowsIsLight.addEventListener("change", showTheme);

/* The menu on the left as icons only */
function foldRail(on) {
  document.body.classList.toggle("rail-folded", on);
  $("rail-fold").setAttribute("aria-pressed", on);
  $("rail-fold").title = on ? "Show the whole menu (Ctrl+B)" : "Menu as icons (Ctrl+B)";
  $("rail-fold").setAttribute("aria-label", $("rail-fold").title);
  for (const place of document.querySelectorAll(".rail .place, .rail .talk-freely")) {
    const name = place.querySelector("b#talk-freely-title")?.textContent || [...place.childNodes].filter((node) => node.nodeType === 3).map((node) => node.textContent.trim()).join("");
    if (on) place.title = name;
    else place.removeAttribute("title");
  }
}

document.addEventListener("layout-ready", () => {
  showTheme();
  foldRail(Boolean(layout.rail_folded));
  renderWidgetChoice();
});

/* Every key of the window, and the keys that work in all apps */
const KEYS = [
  ["Everywhere", () => [
    ["Ctrl+1", "Hold and talk"],
    ...[["dictation_key", "Dictate into the app in front"], ["explain_key", "Explain the selected text or the screen"], ["stop_key", "Stop Jarvis, or mute the microphone"],
      ["read_key", "Read the selected text aloud"], ["box_key", "Draw a box on the screen and ask about it"]]
      .filter(([setting]) => state?.settings?.[setting] && state.settings[setting] !== "off").map(([setting, note]) => [`Ctrl+${state.settings[setting]}`, note])]],
  ["Open", () => PLACES_KEYS.map(([key, , note]) => [key, note])],
  ["In the window", () => [
    ["Ctrl+Space", "Commands: find anything"], ["Ctrl+B", "Menu as icons"], ["F11", "Big screen"], ["Esc", "Close, or go back"], ["?", "This list"]]],
  ["In the box", () => [
    ["Enter", "Send"], ["Shift+Enter", "New line"], ["↑", "Your last question"], ["/", "Commands like /timer and /note"], ["Ctrl+V", "Paste a picture"]]],
  ["In the talk log", () => [
    ["↑ ↓", "Move"], ["Home End", "First and last row"], ["Space", "Play the recording"], ["E", "Fix the words"], ["X", "Select"], ["Shift+↓", "Select on"], ["Ctrl+A", "Select all that fit"], ["Ctrl+Z", "Undo"], ["S G B", "Star, good, bad"], ["N", "Note"], ["R", "Reviewed: done with it"], ["A", "Do the suggested next step"], ["H", "Hide that suggestion"], ["/", "Search"]]],
];
const PLACES_KEYS = [
  ["Ctrl+L", null, "Talk log"],
  ["Ctrl+J", () => toggleDesk($("desk").hidden, true), "Tasks"],
  ["Ctrl+M", () => $("things-button").click(), "My things"],
  ["Ctrl+P", () => $("protocols-button").click(), "Protocols"],
  ["Ctrl+U", () => $("about-button").click(), "About you"],
  ["Ctrl+E", () => $("everything-button").click(), "Everything I can do"],
  ["Ctrl+,", () => openSettings(), "Settings"],
  ["Ctrl+H", () => goHome(), "Start page"],
  ["Ctrl+F", () => { if (stageOn) openDrawer("menu"); foldRail(false); $("find").focus(); }, "Find something you asked"],
];

function showKeys() {
  $("keys-list").replaceChildren(...KEYS.map(([title, lines]) => {
    const group = make("section");
    group.append(make("h3", "", title), ...lines().map(([keys, note]) => {
      const line = make("p");
      const box = make("span");
      box.append(...keys.split(" ").map((key) => make("kbd", "", key)));
      line.append(box, make("span", "", note));
      return line;
    }));
    return group;
  }));
  $("keys-sheet").showModal();
}

document.addEventListener("keydown", (event) => {
  if (event.repeat || event.defaultPrevented || document.querySelector("dialog[open]")) return;
  if (event.key === "?" && !event.target.closest("input, textarea, select")) {
    event.preventDefault();
    return showKeys();
  }
  if (!event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
  const key = `Ctrl+${event.key.length === 1 ? event.key.toUpperCase() : event.key}`;
  const place = PLACES_KEYS.find(([one, action]) => one === key && action);
  if (key !== "Ctrl+B" && !place) return;
  event.preventDefault();
  if (key === "Ctrl+B") $("rail-fold").click();
  else {
    if (!["Ctrl+,", "Ctrl+U"].includes(key)) closePanels();
    if (stageOn && ["Ctrl+M", "Ctrl+P", "Ctrl+E", "Ctrl+H"].includes(key)) openDrawer("chat");
    place[1]();
  }
});

/* Around the hologram: small cards on the left, only while nothing else is open there */
const WIDGETS = {
  next: ["Next in your calendar", (data) => {
    const coming = (data.google?.events || []).filter((event) => minutesUntil(event.time) >= 0);
    return coming.length ? [coming[0].title, `${coming[0].time}, ${inWords(minutesUntil(coming[0].time))}`, ask("What's on my calendar today?")] : null;
  }],
  todos: ["To do today", (data) => (data.todos?.length ? [data.todos[0], data.todos.length > 1 ? `and ${data.todos.length - 1} more` : "", ask("What do I have to do today?")] : null)],
  mail: ["New email", (data) => (data.google?.emails?.length
    ? [some(data.google.emails.length, "email", "emails"), data.google.emails.map((email) => email.sender).slice(0, 3).join(", "), ask("Read me my new emails")] : null)],
  weather: ["Weather", (data) => (data.weather && !data.weather.error
    ? [`${data.weather.temp}° ${data.weather.now}`, `Tomorrow: ${data.weather.tomorrow}`, ask("What's the weather tomorrow?")] : null)],
  playing: ["Playing", () => (playing ? [playing.title, playing.artist, () => window.pywebview.api.control_player("pause").then(renderPlayer)] : null)],
  spent: ["AI today", (data) => (data.today?.spent ? [groupCost(data.today.spent), data.today.limit ? `of ${money(data.today.limit)}` : "", openSpending] : null)],
};
const FIRST_WIDGETS = ["next", "todos", "playing"];
let widgetData = null;

function renderWidgets(data = widgetData) {
  widgetData = data;
  const box = $("stage-widgets");
  if (!data || state?.private) return box.replaceChildren();
  const cards = (layout.widgets || FIRST_WIDGETS).filter((name) => WIDGETS[name]).map((name) => {
    const [title, read] = WIDGETS[name];
    const found = read(data);
    if (!found) return null;
    const card = make("button", "stage-widget");
    card.type = "button";
    card.append(make("small", "", title), make("b", "", found[0]));
    if (found[1]) card.append(make("span", "", found[1]));
    card.addEventListener("click", found[2]);
    return card;
  });
  box.replaceChildren(...cards.filter(Boolean));
}

function renderWidgetChoice() {
  const chosen = layout.widgets || FIRST_WIDGETS;
  $("widget-choice").replaceChildren(...Object.entries(WIDGETS).map(([name, [title]]) =>
    filterButton(title, chosen.includes(name), () => {
      saveLayout({ widgets: toggleIn(layout.widgets || FIRST_WIDGETS, name) });
      renderWidgetChoice();
      renderWidgets();
    })));
}

/* The last lines Jarvis said stay on the big screen, fading, above the new one. */
const EARLIER_LINES = 2;

function keepStageLine() {
  const text = $("stage-said").textContent.trim();
  if (!text || state?.private || $("stage-said").dataset.who !== "Jarvis") return;
  const box = $("stage-earlier");
  if (box.lastChild?.textContent === text) return;
  box.append(make("p", "", text));
  while (box.children.length > EARLIER_LINES) box.firstChild.remove();
}

$("theme").addEventListener("change", (event) => {
  saveLayout({ theme: event.target.value });
  showTheme();
});
$("rail-fold").addEventListener("click", () => {
  const on = !document.body.classList.contains("rail-folded");
  foldRail(on);
  saveLayout({ rail_folded: on || null });
});
$("keys-button").addEventListener("click", showKeys);
$("keys-close").addEventListener("click", () => $("keys-sheet").close());
$("keys-sheet").addEventListener("click", (event) => { if (event.target === $("keys-sheet")) $("keys-sheet").close(); });
document.addEventListener("privacy-changed", () => {
  $("stage-earlier").replaceChildren();
  renderWidgets();
});
