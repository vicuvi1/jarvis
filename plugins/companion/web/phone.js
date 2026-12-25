/* What every page of the phone app uses: asking the PC, small helpers, the PIN, the tabs and
   notifications. The device token stays in this browser's storage; every API call sends it. */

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

function toggle(name, on, action) {
  const node = button("", action, "switch");
  node.setAttribute("role", "switch");
  node.setAttribute("aria-checked", String(on));
  node.setAttribute("aria-label", name);
  return node;
}

/* answer.js opens links through the desktop app; here they open in the phone's browser. */
window.pywebview = { api: { open_link: (url) => window.open(url, "_blank", "noopener") } };

class Refused extends Error {}

const ANSWER_MS = 45000;

/* wait: how long the PC gets. A PC that fell asleep doesn't refuse, it just never answers. */
async function request(path, { wait = ANSWER_MS, signal, headers, ...options } = {}) {
  let response;
  const ending = new AbortController();
  const timer = signal ? 0 : setTimeout(() => ending.abort(), wait);
  try {
    response = await fetch(path, { ...options, signal: signal || ending.signal, headers: { Authorization: `Bearer ${token}`, ...headers } });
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
const post = (path, data) => request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

function forget() {
  token = "";
  localStorage.removeItem("jarvis-token");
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

/* The PIN, or null when the user cancels. */
function askPin(question, wrong = "") {
  return new Promise((resolve) => {
    $("pin-question").textContent = question;
    $("pin-wrong").textContent = wrong;
    $("pin-answer").value = "";
    $("pin-dialog").returnValue = "";
    $("pin-dialog").onclose = () => resolve($("pin-dialog").returnValue === "ok" ? $("pin-answer").value : null);
    $("pin-dialog").showModal();
    $("pin-answer").focus();
  });
}
// Enter on the keyboard means OK, not the first button of the form
$("pin-answer").onkeydown = (event) => {
  if (event.key !== "Enter") return;
  event.preventDefault();
  $("pin-dialog").close("ok");
};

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

/* Tabs */

const TABS = ["home", "chat", "control", "tasks", "files"];
let tab = "home";

function openTab(name) {
  if (!TABS.includes(name)) return;
  tab = name;
  for (const one of document.querySelectorAll("nav button")) {
    if (one.dataset.tab === name) one.setAttribute("aria-current", "page");
    else one.removeAttribute("aria-current");
  }
  for (const page of document.querySelectorAll("#app > .tab")) page.hidden = page.id !== `tab-${name}`;
  if (name === "chat") $("chat").scrollTop = $("chat").scrollHeight;
  else if (token) refreshTab();
}

/* Notifications, through the browser maker's push service; only this phone can read them. */

const canPush = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const installed = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
const onIphone = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

/* Android's browser tells when Jarvis can be installed; one tap then does it. A browser that never tells
   (Firefox) gets the words in Options. */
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

async function showOptions() {
  $("push-switch").setAttribute("aria-checked", String(Boolean(await pushNow())));
  $("push-switch").disabled = !canPush();
  if (!canPush()) $("push-note").textContent = "On an iPhone, add Jarvis to the Home Screen first and open it from there.";
  $("install-note").hidden = installed();
  $("options").showModal();
}

async function switchPush() {
  const turnOn = $("push-switch").getAttribute("aria-checked") !== "true";
  $("push-switch").disabled = true;
  try {
    // Asked first: an iPhone only shows its question right after the tap
    if (turnOn && await Notification.requestPermission() !== "granted") throw new Error("Allow notifications for Jarvis in your phone's settings.");
    if (turnOn) await makePush();
    else {
      await request("/api/push", { method: "DELETE" });
      await (await pushNow())?.unsubscribe();
    }
  } catch (error) {
    toast(error.message || "That didn't work.", true);
  }
  $("push-switch").disabled = false;
  $("push-switch").setAttribute("aria-checked", String(Boolean(await pushNow())));
}

$("options-button").onclick = showOptions;
$("options-close").onclick = () => $("options").close();
$("push-switch").onclick = switchPush;
$("disconnect").onclick = async () => {
  if (!confirm("Disconnect this phone from Jarvis? You need a new code from the PC to connect it again.")) return;
  try {
    await request("/api/device", { method: "DELETE" });
    forget();
  } catch (error) {
    toast(error.message, true);
  }
};
for (const one of document.querySelectorAll("nav button")) one.onclick = () => openTab(one.dataset.tab);
