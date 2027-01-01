/* What every part of the phone app uses: asking the PC, small helpers, what lies over the page (the
   menu, the sheets), the PIN, the places, notifications and Settings. The device token stays in this
   browser's storage; every API call sends it. */

const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("jarvis-token") || "";
let state = null;

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function button(text, action, className = "") {
  const node = make("button", className, text);
  node.type = "button";
  node.onclick = action;
  return node;
}

/* A button that is only an icon; its name is for screen readers. */
function iconButton(name, label, action, className = "") {
  const node = button("", action, className);
  node.setAttribute("aria-label", label);
  node.append(icon(name));
  return node;
}

function toggle(name, on, action) {
  const node = button("", action, "switch");
  node.setAttribute("role", "switch");
  node.setAttribute("aria-checked", String(on));
  node.setAttribute("aria-label", name);
  return node;
}

/* answer.js opens links through the desktop app; here they open in the phone's browser. */
window.pywebview = { api: { open_link: (url) => window.open(url, "_blank", "noopener") } };

/* A tick in the hand when something was sent, started or answered. Phones that can't just don't. */
const tick = () => navigator.vibrate?.(12);

/* done: what to say when it worked, for a button that doesn't show it itself. */
async function copyText(text, done = "") {
  try {
    await navigator.clipboard.writeText(text);
    toast(done);
    return true;
  } catch {
    toast("This browser didn't let me copy it.", true);
    return false;
  }
}

/* answer.js puts one on every block of code. */
function copyButton(text) {
  const node = button("Copy", async () => {
    if (!(await copyText(text()))) return;
    node.textContent = "Copied";
    setTimeout(() => (node.textContent = "Copy"), 2000);
  });
  return node;
}

class Refused extends Error {}

const ANSWER_MS = 45000;

/* wait: how long the PC gets. A PC that fell asleep doesn't refuse, it just never answers. */
async function request(path, { wait = ANSWER_MS, signal, headers, ...options } = {}) {
  let response;
  const ending = new AbortController();
  const timer = setTimeout(() => ending.abort(), wait);
  if (signal?.aborted) ending.abort();
  signal?.addEventListener("abort", () => ending.abort(), { once: true });
  try {
    response = await fetch(path, { ...options, signal: ending.signal, headers: { Authorization: `Bearer ${token}`, ...headers } });
  } catch {
    throw new Error("I can't reach your PC now.");
  } finally {
    clearTimeout(timer);
  }
  if (response.status === 401) {
    forget();
    throw new Error("This phone isn't connected any more.");
  }
  if (response.ok) return response;
  const data = await response.json().catch(() => ({}));
  const problem = new Refused(data.error || "Something went wrong.");
  problem.needPin = Boolean(data.need_pin);
  problem.status = response.status;
  throw problem;
}

const api = async (path, options) => (await request(path, options)).json();
const post = (path, data, options) => request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data), ...options });

/* Who reads an answer out is the PC's decision, never this page's. With its sound comes "pc"; without it
   "phone" (the user allowed the phone's own built-in voice at the PC) or "text": then it is only shown.
   No word from the PC (no connection, a sound that didn't play) is "text" too. */
const LANGUAGE_NAMES = { en: "English", ro: "Romanian" };
const saidBy = (answer) => ({ voice: answer.headers.get("X-Jarvis-Voice") || "text", language: answer.headers.get("X-Jarvis-Language") || "" });

function voiceLabel(voice, language) {
  if (voice !== "pc" && voice !== "phone") return "Text only";
  return `${voice === "pc" ? "PC" : "Phone"} voice${LANGUAGE_NAMES[language] ? ` · ${LANGUAGE_NAMES[language]}` : ""}`;
}

/* A voice that is on this phone itself and speaks the language. null when it has none, or doesn't say
   whether a voice is its own: a browser's usual voice may send the words away, so it is never used. */
async function ownVoice(language) {
  if (!window.speechSynthesis || !LANGUAGE_NAMES[language]) return null;
  let voices = speechSynthesis.getVoices();
  if (!voices.length) { // a phone may list them a moment later
    await new Promise((done) => {
      speechSynthesis.addEventListener("voiceschanged", done, { once: true });
      setTimeout(done, 1000);
    });
    voices = speechSynthesis.getVoices();
  }
  return voices.find((voice) => voice.localService === true && voice.lang.toLowerCase().startsWith(language)) || null;
}

function forget() {
  token = "";
  tellApp({ do: "forget" });
  localStorage.removeItem("jarvis-token");
  clearGrowth();
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close();
  $("app").hidden = true;
  $("pair").hidden = false;
  dropRecording();
  stopCall();
  pushNow().then((made) => made?.unsubscribe()).catch(() => {});
  showPairing();
}

let toastTimer = 0;
function toast(text, bad = false, ms = 4500) {
  if (!text) return;
  clearTimeout(toastTimer);
  $("toast").textContent = text;
  $("toast").classList.toggle("bad", bad);
  $("toast").hidden = false;
  // Above an open dialog too, where the browser knows popovers
  if ($("toast").showPopover) {
    if ($("toast").matches(":popover-open")) $("toast").hidePopover();
    $("toast").showPopover();
  }
  toastTimer = setTimeout(endToast, ms);
}

function endToast() {
  clearTimeout(toastTimer);
  if ($("toast").showPopover && $("toast").matches(":popover-open")) $("toast").hidePopover();
  $("toast").hidden = true;
}
$("toast").onclick = endToast;

/* What lies over the page: the menu, the sheets and the call. Each is a <dialog>, so the page behind
   rests and Escape closes it. A tap beside it closes it too, and so does the phone's back gesture:
   while anything is open (also a place other than the chat) the history has one step more. */

const LEAVE_MS = 180;
const still = matchMedia("(prefers-reduced-motion: reduce)");
let ownStepBack = false; // we took our step out of the history ourselves

function openLayer(dialog) {
  dialog.classList.remove("leaving"); // opened again while it still went away: it stays
  if (dialog.open) return;
  dialog.showModal();
  followHistory();
}

function closeLayer(dialog, answer) {
  if (!dialog.open || dialog.classList.contains("leaving")) return;
  if (still.matches) return dialog.close(answer);
  dialog.classList.add("leaving");
  setTimeout(() => {
    if (!dialog.classList.contains("leaving")) return;
    dialog.classList.remove("leaving");
    if (dialog.open) dialog.close(answer);
  }, LEAVE_MS);
}

const topLayer = () => [...document.querySelectorAll("dialog[open]")].pop();
const somethingOpen = () => Boolean(topLayer()) || tab !== "chat";

function followHistory() {
  if (somethingOpen() && !history.state?.over) history.pushState({ over: true }, "");
  else if (!somethingOpen() && history.state?.over && !ownStepBack) {
    ownStepBack = true;
    history.back();
  }
}

addEventListener("popstate", () => {
  if (history.state?.over) return;
  if (ownStepBack) ownStepBack = false;
  else if (topLayer()) closeLayer(topLayer());
  else if (tab !== "chat") openTab("chat");
  if (somethingOpen()) history.pushState({ over: true }, "");
});

function beside(dialog, event) {
  const box = dialog.getBoundingClientRect();
  return event.target === dialog && (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom);
}

for (const dialog of document.querySelectorAll("dialog")) {
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    closeLayer(dialog);
  });
  dialog.addEventListener("click", (event) => beside(dialog, event) && closeLayer(dialog));
  dialog.addEventListener("close", followHistory);
}

/* A finger that moves far enough one way: left closes the menu, down closes a sheet. */
function onSwipe(node, way, action, from = () => true) {
  let began = null;
  node.addEventListener("touchstart", (event) => {
    began = event.touches.length === 1 && from(event.touches[0]) ? event.touches[0] : null;
  }, { passive: true });
  node.addEventListener("touchend", (event) => {
    if (!began) return;
    const [across, down] = [event.changedTouches[0].clientX - began.clientX, event.changedTouches[0].clientY - began.clientY];
    began = null;
    const [far, off] = way === "down" ? [down, Math.abs(across)] : [way === "left" ? -across : across, Math.abs(down)];
    if (far > 56 && far > off * 1.5) action();
  }, { passive: true });
}
for (const sheet of document.querySelectorAll(".sheet")) {
  onSwipe(sheet, "down", () => closeLayer(sheet), (finger) => finger.clientY - sheet.getBoundingClientRect().top < 48);
}

/* The PIN, or null when the user cancels. */
function askPin(question, wrong = "") {
  return new Promise((resolve) => {
    $("pin-question").textContent = question;
    $("pin-wrong").textContent = wrong;
    $("pin-answer").value = "";
    $("pin-dialog").returnValue = "";
    $("pin-dialog").onclose = () => resolve($("pin-dialog").returnValue === "ok" ? $("pin-answer").value : null);
    openLayer($("pin-dialog"));
    $("pin-answer").focus();
  });
}
// Enter on the keyboard means OK, not the first button of the form
$("pin-answer").onkeydown = (event) => {
  if (event.key !== "Enter") return;
  event.preventDefault();
  $("pin-dialog").close("ok");
};

/* A yes or no before something that can't be taken back. */
function askSure(question, more, yes) {
  return new Promise((resolve) => {
    $("sure-question").textContent = question;
    $("sure-more").textContent = more;
    $("sure-yes").textContent = yes;
    $("sure").returnValue = "";
    $("sure").onclose = () => resolve($("sure").returnValue === "yes");
    openLayer($("sure"));
  });
}
$("sure-no").onclick = () => closeLayer($("sure"));
$("sure-yes").onclick = () => $("sure").close("yes");

/* One thing done at the PC. Some need the PIN first (the PC decides which); one right PIN is enough for
   five minutes. Returns the answer, or null when it didn't happen (then the user has been told). */
async function control(action, args = {}, question = "") {
  let pin = "";
  for (;;) {
    try {
      const response = await post(`/api/control/${action}`, { args, pin });
      return response.headers.get("Content-Type").startsWith("image/") ? response.blob() : response.json();
    } catch (error) {
      if (!error.needPin) {
        toast(error.message, true);
        return null;
      }
      pin = await askPin(question || "Enter your PIN", pin ? error.message : "");
      if (pin === null) return null;
    }
  }
}

/* Places. The chat is where the app opens; the others are reached from the menu. A notification or a
   link can name one ("?tab=tasks"); "home" is the chat, as it was called before. */

const PLACES = { chat: "", tasks: "Tasks", control: "Control", files: "Files", search: "Search", settings: "Settings" };
let tab = "chat";

function openTab(name) {
  if (name === "home") name = "chat";
  if (!(name in PLACES)) return;
  tab = name;
  for (const page of document.querySelectorAll("#app > .place")) page.hidden = page.id !== `tab-${name}`;
  showWhere();
  followHistory();
  if (name === "chat") $("chat").scrollTop = $("chat").scrollHeight;
  if (name === "settings") showSettings();
  if (token) refreshTab();
}

/* The bar and the menu say where you are. */
function showWhere() {
  const talking = tab === "chat";
  $("place-title").textContent = talking ? chatTitle() : PLACES[tab];
  $("place-close").hidden = talking;
  $("new-chat").hidden = !talking;
  $("new-chat").classList.toggle("away", !$("start").hidden);
  for (const one of document.querySelectorAll("#drawer [data-tab]")) {
    if (one.dataset.tab === tab) one.setAttribute("aria-current", "page");
    else one.removeAttribute("aria-current");
  }
}

function showMenu() {
  drawRecents();
  $("drawer-device").textContent = state?.device || "This phone";
  openLayer($("drawer"));
}
$("menu-button").onclick = showMenu;
$("drawer-close").onclick = () => closeLayer($("drawer"));
$("place-close").onclick = () => openTab("chat");
for (const one of document.querySelectorAll("#drawer [data-tab]")) {
  one.onclick = () => {
    closeLayer($("drawer"));
    openTab(one.dataset.tab);
  };
}
onSwipe($("drawer"), "left", () => closeLayer($("drawer")));
onSwipe($("app"), "right", showMenu, (finger) => finger.clientX < 28);

/* Notifications, through the browser maker's push service; only this phone can read them. */

// The Android app's window has no push service of its own
const canPush = () => !inApp && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const installed = () => inApp || matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const onIphone = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

/* Android's browser tells when Jarvis can be installed; one tap then does it. A browser that never tells
   (Firefox) gets the words in Settings. */
let installer = null;

function showInstall() {
  $("install").hidden = !installer || installed() || localStorage.getItem("jarvis-install") === "later";
}

addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installer = event;
  showInstall();
});
addEventListener("appinstalled", () => {
  installer = null;
  showInstall();
  toast("Installed. Open Jarvis from your home screen from now on.");
});
$("install-now").onclick = () => {
  installer?.prompt();
  installer = null; // the browser allows one question; it sends a new event when it may ask again
  showInstall();
};
$("install-later").onclick = () => {
  localStorage.setItem("jarvis-install", "later");
  showInstall();
};

/* A newer Android app. It came with Jarvis on the PC; a tap lets the app fetch it there, and Android
   puts it in the place of the old one (android/, AppUpdate.kt). */
let ownApp = ""; // the version of the app this page runs in; "" in a browser and in the first app
let updating = false;
let atAndroid = false; // the app has the update and Android is putting it in, or asks first

function newer(one, other) {
  const [a, b] = [one, other].map((version) => version.split(".").map(Number));
  const at = a.findIndex((number, i) => number !== b[i]);
  return at >= 0 && a[at] > b[at];
}

const appUpdate = () => Boolean(ownApp && state?.app && newer(state.app, ownApp));

function showAppUpdate() {
  const there = appUpdate();
  $("app-update").hidden = !(updating || (there && localStorage.getItem("jarvis-app-later") !== state.app));
  $("app-update").querySelector(".answers").hidden = updating;
  if (!updating) {
    $("app-update-title").textContent = "New update ready";
    $("app-update-words").textContent = there ? `Jarvis ${state.app} for this phone.` : "";
  }
  $("app-option").hidden = !ownApp;
  $("app-option-words").textContent = there ? `You have ${ownApp}. ${state.app} is ready.` : `Version ${ownApp}, the newest one for your PC.`;
  $("app-option-now").hidden = !there;
  $("app-option-now").disabled = updating;
}

function updateApp() {
  updateGoesOn({ percent: 0 });
  tellApp({ do: "update" });
}

/* From the app: how far it is, or that it is over without an update, and why ("" when the user said no). */
function updateGoesOn({ percent, over, problem }) {
  updating = !over;
  atAndroid = updating && percent === 100;
  $("app-update-title").textContent = "Updating Jarvis…";
  $("app-update-words").textContent = percent < 100 ? `Getting it from your PC, ${percent} %` : "Jarvis closes when it is done. If Android asks, tap Update.";
  showAppUpdate();
  if (problem) toast(problem, true);
}

$("app-update-now").onclick = $("app-option-now").onclick = updateApp;
$("app-update-later").onclick = () => { // it stays in Settings, and the next version asks again
  localStorage.setItem("jarvis-app-later", state.app);
  showAppUpdate();
};
// Back from Android's settings without an update: the button is there again
document.addEventListener("visibilitychange", () => !document.hidden && atAndroid && updateGoesOn({ over: true }));
if (inApp) addEventListener("DOMContentLoaded", async () => {
  ownApp = await appVersion();
  showAppUpdate();
  waitInApp();
});

/* The Android app rings and shows notes also while it is closed, once the user allowed it: the start asks
   ("jarvis-rings": "on", "off" for "not now" and switched off, nothing before). */
const RINGS = "jarvis-rings";
const canRing = () => appCan.includes("ring");
let appRings = false;

async function waitInApp() {
  if (!token || !canRing()) return;
  if (localStorage.getItem(RINGS) === "on") appRings = await appWaits(true);
  $("let-ring").hidden = Boolean(localStorage.getItem(RINGS));
}

async function letRing(on) {
  appRings = await appWaits(on, on);
  localStorage.setItem(RINGS, on && appRings ? "on" : "off");
  $("let-ring").hidden = true;
  if (on && !appRings) throw new Error("Allow notifications for Jarvis in your phone's settings.");
}

$("let-ring-yes").onclick = () => letRing(true).catch((error) => toast(error.message, true));
$("let-ring-later").onclick = () => letRing(false);

async function pushNow() {
  if (!canPush()) return null;
  const worker = await navigator.serviceWorker.getRegistration();
  return worker ? worker.pushManager.getSubscription() : null;
}

function keyBytes(text) {
  const plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (letter) => letter.charCodeAt(0));
}

async function makePush() {
  const worker = await navigator.serviceWorker.ready;
  const made = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(state.push_key) });
  try {
    await post("/api/push", made.toJSON());
  } catch (error) {
    await made.unsubscribe();
    throw error;
  }
}

/* Notifications are on here, but the PC lost this phone's address or has a new key: put it right. */
async function healPush() {
  const made = await pushNow();
  if (!made) return;
  const key = made.options?.applicationServerKey;
  const sameKey = !key || String(new Uint8Array(key)) === String(keyBytes(state.push_key));
  if (sameKey && state.push) return;
  if (sameKey) await post("/api/push", made.toJSON());
  else {
    await made.unsubscribe();
    await makePush();
  }
}

async function switchPush() {
  const turnOn = $("push-switch").getAttribute("aria-checked") !== "true";
  $("push-switch").disabled = true;
  try {
    if (inApp) await letRing(turnOn);
    // Asked first: an iPhone only shows its question right after the tap
    else if (turnOn && await Notification.requestPermission() !== "granted") throw new Error("Allow notifications for Jarvis in your phone's settings.");
    if (inApp) return;
    if (turnOn) await makePush();
    else {
      await request("/api/push", { method: "DELETE" });
      await (await pushNow())?.unsubscribe();
    }
  } catch (error) {
    toast(error.message || "That didn't work.", true);
  } finally {
    $("push-switch").disabled = false;
    $("push-switch").setAttribute("aria-checked", String(inApp ? appRings : Boolean(await pushNow())));
  }
}

/* Settings. What is chosen here is kept on this phone only (theme.js reads the look before the page
   is drawn); the PC decides everything about what this phone may do. */

const kept = (name) => localStorage.getItem(name) !== "off"; // a switch that is on until it is turned off

function choices(group, name) {
  for (const one of group.querySelectorAll("button")) {
    one.setAttribute("aria-pressed", String(one.dataset[name] === chosenLook[name]));
    one.onclick = () => {
      setLook(name, one.dataset[name]);
      choices(group, name);
    };
  }
}

function keptSwitch(node, name) {
  node.setAttribute("aria-checked", String(kept(name)));
  node.onclick = () => {
    localStorage.setItem(name, kept(name) ? "off" : "on");
    node.setAttribute("aria-checked", String(kept(name)));
  };
}

async function showSettings() {
  choices($("theme-choice"), "theme");
  choices($("scene-choice"), "scene");
  choices($("size-choice"), "size");
  keptSwitch($("enter-switch"), "jarvis-enter-sends");
  keptSwitch($("share-switch"), "jarvis-share-state");
  $("fact-name").textContent = state?.device || "…";
  $("fact-pc").textContent = location.hostname;
  $("fact-approve").textContent = !state ? "…" : state.can_approve ? "Allowed, with your PIN" : "Only at the PC";
  $("push-switch").disabled = !(canPush() || canRing());
  if (!canPush() && !canRing()) $("push-note").textContent = inApp ? "Update the Jarvis app first." : "On an iPhone, add Jarvis to the Home Screen first and open it from there.";
  $("install-note").hidden = installed();
  $("push-switch").setAttribute("aria-checked", String(inApp ? appRings : Boolean(await pushNow())));
}

function bridgeTemplate() {
  const url = `${location.origin}/api/phone/state`;
  return [
    "Jarvis Phone Bridge (iOS Shortcuts / Android MacroDroid)",
    `POST ${url}`,
    `Header: Authorization: Bearer ${token}`,
    "Header: Content-Type: application/json",
    'Body: {"battery": 85, "charging": true, "network": "wifi", "place": "Home"}',
    "",
    "iOS Shortcuts: Add 'Get Battery Level' -> 'Get Contents of URL' (POST JSON) -> run on Personal Automation (Charger / Arrive / Leave).",
    "Android MacroDroid: Trigger (Battery Change / Wi-Fi Change) -> Action 'HTTP Request' (POST JSON) with the URL and Authorization header above.",
  ].join("\n");
}

$("push-switch").onclick = switchPush;
if ($("copy-token")) $("copy-token").onclick = () => copyText(token, "Copied automation token.");
if ($("copy-bridge")) $("copy-bridge").onclick = () => copyText(bridgeTemplate(), "Copied iOS / Android setup.");
$("disconnect").onclick = async () => {
  if (!(await askSure("Disconnect this phone from Jarvis?", "You need a new code from the PC to connect it again.", "Disconnect"))) return;
  try {
    await request("/api/device", { method: "DELETE" });
    forget();
  } catch (error) {
    toast(error.message, true);
  }
};

drawVoiceWave($("voice-wave"), 22);
drawScene($("voice-scene"), chosenLook.scene);
