/* Runs before the page is drawn, so it never shows in the wrong colours first: the theme and text size
   chosen in Settings (kept on this phone), or else the phone's own light or dark. */

const GROUND = { light: "#f7f4ec", dark: "#1f1e1b" }; // --bg in app.css, for the phone's status bar
const chosenLook = { theme: localStorage.getItem("jarvis-theme") || "auto", size: localStorage.getItem("jarvis-text") || "normal" };
const phoneIsDark = matchMedia("(prefers-color-scheme: dark)");

function applyLook() {
  const theme = chosenLook.theme === "auto" ? (phoneIsDark.matches ? "dark" : "light") : chosenLook.theme;
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.size = chosenLook.size;
  document.querySelector('meta[name="theme-color"]').content = GROUND[theme];
  tellApp({ do: "look", dark: theme === "dark" }); // the Android app colours the phone's own bars (in-app.js)
}

function setLook(name, choice) {
  chosenLook[name] = choice;
  localStorage.setItem(name === "theme" ? "jarvis-theme" : "jarvis-text", choice);
  applyLook();
}

applyLook();
phoneIsDark.addEventListener("change", applyLook);
