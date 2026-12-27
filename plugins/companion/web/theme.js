/* Runs before the page is drawn, so it never shows in the wrong colours first: the theme and text size
   chosen in Settings (kept on this phone), or else the phone's own light or dark. */

const GROUND = { light: "#fdfdff", dark: "#13141c" }; // --bg in app.css, for the phone's status bar
const chosenLook = { scene: localStorage.getItem("jarvis-scene") || "focus", theme: localStorage.getItem("jarvis-theme") || "auto", size: localStorage.getItem("jarvis-text") || "normal" };
const phoneIsDark = matchMedia("(prefers-color-scheme: dark)");

function applyLook() {
  const theme = chosenLook.theme === "auto" ? (phoneIsDark.matches ? "dark" : "light") : chosenLook.theme;
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.scene = chosenLook.scene;
  const canvas = document.getElementById("voice-scene");
  if (canvas && typeof drawScene === "function") drawScene(canvas, chosenLook.scene);
  document.documentElement.dataset.size = chosenLook.size;
  document.querySelector('meta[name="theme-color"]').content = GROUND[theme];
  tellApp({ do: "look", dark: theme === "dark" }); // the Android app colours the phone's own bars (in-app.js)
}

function setLook(name, choice) {
  chosenLook[name] = choice;
  localStorage.setItem(name === "size" ? "jarvis-text" : "jarvis-" + name, choice);
  applyLook();
}

applyLook();
phoneIsDark.addEventListener("change", applyLook);
