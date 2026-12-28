/* The window as a whole: light or dark, the hidden menu, and the sheet with all keys. */

/* Theme: "dark", "light" or "windows" (as Windows has it). The full screen stays dark: the
   hologram is light on dark. The colours are in tokens.css. */
const windowsIsLight = matchMedia("(prefers-color-scheme: light)");

function showTheme() {
  const theme = layout.theme || (document.body.matches(".focus:not(.ink,[data-scene=orbit])") ? "light" : "dark");
  document.body.classList.toggle("light", theme === "light" || (theme === "windows" && windowsIsLight.matches));
  $("theme").value = theme;
}

/* The accent: mint, gold, sky or violet (accents.css), chosen in Settings or in Appearance */
const accentPicks = () => [...$("accent").children, ...$("accent-picks").children];

function showAccent() {
  const accent = document.documentElement.dataset.accent = layout.accent || ({orbit: "sky", dawn: "gold"}[document.body.dataset.scene] || (document.body.classList.contains("focus") ? "violet" : "mint"));
  for (const pick of accentPicks()) pick.setAttribute("aria-pressed", pick.dataset.pick === accent);
  stayAwake(); // the hologram draws itself again
}

function pickAccent(accent) {
  saveLayout({ accent });
  showAccent();
}
windowsIsLight.addEventListener("change", showTheme);

/* The menu on the left goes away for more room, and comes back */
function hideRail(on) {
  document.body.classList.toggle("rail-hidden", on);
}

document.addEventListener("layout-ready", () => {
  showTheme();
  showAccent();
  hideRail(Boolean(layout.rail_hidden));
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
    ["Ctrl+K", "Search: find anything, or give a command (also Ctrl+Space)"], ["Ctrl+B", "Hide or show the menu"], ["Ctrl+Shift+S", "Toggle simple chat"], ["F11", "Full screen with voice mode"], ["Esc", "Close, or go back"], ["?", "This list"]]],
  ["In the box", () => [
    ["Enter", "Send"], ["Shift+Enter", "New line"], ["↑", "Your last question"], ["/", "Commands like /timer and /note"], ["Ctrl+V", "Paste a picture"]]],
  ["In the talk log", () => [
    ["↑ ↓", "Move"], ["Home End", "First and last row"], ["Space", "Play the recording"], ["E", "Fix the words"], ["X", "Select"], ["Shift+↓", "Select on"], ["Ctrl+A", "Select all that fit"], ["Ctrl+Z", "Undo"], ["S G B", "Star, good, bad"], ["N", "Note"], ["R", "Reviewed: done with it"], ["A", "Do the suggested next step"], ["H", "Hide that suggestion"], ["/", "Search"]]],
];
const PLACES_KEYS = [
  ["Ctrl+L", null, "Talk log"],
  ["Ctrl+G", () => $("growth-button").click(), "Growth"],
  ["Ctrl+J", () => toggleDesk($("desk").hidden, true), "Tasks"],
  ["Ctrl+M", () => $("things-button").click(), "Library"],
  ["Ctrl+P", () => $("protocols-button").click(), "Protocols"],
  ["Ctrl+U", () => $("about-button").click(), "About you"],
  ["Ctrl+E", () => $("everything-button").click(), "Everything I can do"],
  ["Ctrl+,", () => openSettings(), "Settings"],
  ["Ctrl+H", () => goHome(), "Start page"],
  ["Ctrl+F", () => {
    openDrawer("chat");
    if (document.body.classList.contains("ink")) openHistoryPage();
    else if (!simpleOn()) $("more-menu").showPopover();
    $("find").focus();
  }, "Find something you asked"],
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
  if (key === "Ctrl+B") {
    hideRail(!document.body.classList.contains("rail-hidden"));
    saveLayout({ rail_hidden: document.body.classList.contains("rail-hidden") || null });
  } else {
    if (!["Ctrl+,", "Ctrl+U"].includes(key)) closePanels();
    if (stageOn && ["Ctrl+M", "Ctrl+P", "Ctrl+E", "Ctrl+H", "Ctrl+G"].includes(key)) openDrawer("chat");
    place[1]();
  }
});

/* The last lines Jarvis said stay on voice mode, fading, above the new one. */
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
for (const pick of accentPicks()) pick.addEventListener("click", () => pickAccent(pick.dataset.pick));
$("keys-button").addEventListener("click", showKeys);
$("keys-close").addEventListener("click", () => $("keys-sheet").close());
$("keys-sheet").addEventListener("click", (event) => { if (event.target === $("keys-sheet")) $("keys-sheet").close(); });
document.addEventListener("privacy-changed", () => {
  $("stage-earlier").replaceChildren();
});
