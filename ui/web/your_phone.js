/* The panel "Your phone": the steps to connect one, the QR code, and the phones that are connected.
   Python's side is plugins/companion panel(), which gives everything shown here. */

const PHONE_STEPS = [
  { key: "install", title: "Tailscale on this PC", text: "A free private network between your own devices.", link: ["Get Tailscale", "https://tailscale.com/download/windows"] },
  { key: "sign_in", title: "Sign in to Tailscale", text: "Click its icon next to the clock and sign in." },
  { key: "https", title: "Allow a secure address", text: "On the DNS page of your Tailscale account, turn on MagicDNS and HTTPS Certificates. This PC's Tailscale name then appears in the public list of certificates.",
    link: ["Open that page", "https://login.tailscale.com/admin/dns"] },
  { key: "ready", title: "Tailscale on your phone", text: "Your phone needs it too: scan the first code to get it, sign in with the same account and turn it on. Then show Jarvis's own code." },
];
let phoneTimer = 0;

const CODE_MS = 5 * 60000;
let phoneCodeUntil = 0;

const askPhone = async (...args) => window.pywebview?.api?.phone ? window.pywebview.api.phone(...args) : null;

function phoneButton(text, className, action) {
  const button = make("button", className, text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function phoneStep(step, place, now) {
  const item = make("li", place < now ? "done" : place === now ? "now" : "");
  item.append(make("span", "", step.title));
  if (place !== now) return item;
  const buttons = make("div", "buttons");
  if (step.link) buttons.append(phoneButton(step.link[0], "secondary", () => window.pywebview.api.open_link(step.link[1])));
  if (step.key === "ready") buttons.append(phoneButton("Get Tailscale on the phone", "secondary", () => phoneDo("", "app")),
    phoneButton("Show Jarvis's code", "primary", () => phoneDo("Making a code…", "pair")));
  else buttons.append(phoneButton("Check again", "primary", () => phoneDo("Asking Tailscale. This can take a minute…", "check")));
  item.append(make("small", "", step.text), buttons);
  return item;
}

function showPhoneCode(panel) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  svg.setAttribute("viewBox", `0 0 ${panel.qr.size} ${panel.qr.size}`);
  svg.setAttribute("shape-rendering", "crispEdges");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "QR code for your phone's camera");
  path.setAttribute("d", panel.qr.path);
  svg.append(path);
  const words = make("p", "", panel.get ? "Scan this with your phone's camera to get Tailscale. Or open" : "Scan this with your phone's camera. Or open");
  words.append(make("br"), panel.get || panel.url);
  if (panel.code) words.append(make("br"), "and enter", make("b", "", `${panel.code.slice(0, 3)} ${panel.code.slice(3)}`), "It works once, for 5 minutes.");
  phoneCodeUntil = panel.code ? Date.now() + CODE_MS : Infinity;
  $("phone-code").replaceChildren(svg, words);
  $("phone-code").hidden = false;
}

function phoneRow(phone) {
  const row = make("div", "phone-row");
  const words = make("div");
  const seen = new Date(phone.seen * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  words.append(make("b", "", phone.name), make("small", "", `Last used ${seen}. Notifications ${phone.push ? "on" : "off"}.`));
  row.append(words, phoneButton("Disconnect", "secondary", () => phoneDo("", "unpair", phone.id)));
  return row;
}

function showPhone(panel) {
  clearTimeout(phoneTimer);
  if (!panel) {
    $("phone-steps").replaceChildren();
    $("phone-status").textContent = "The companion plugin is off, or Jarvis is still starting.";
    return;
  }
  const now = PHONE_STEPS.findIndex((step) => step.key === panel.step);
  $("phone-steps").replaceChildren(...PHONE_STEPS.map((step, place) => phoneStep(step, place, now)));
  // Something else is wrong (own certificate files, the port): then the steps don't help, the words do
  $("phone-steps").hidden = now < 0;
  $("phone-status").textContent = panel.said || (now < 0 ? panel.text : "");
  const before = $("phone-list").childElementCount;
  $("phone-list").replaceChildren(...panel.phones.map(phoneRow));
  $("phone-list-card").hidden = $("phone-calls-card").hidden = !panel.phones.length;
  showCalls(panel);
  if (panel.qr) showPhoneCode(panel);
  else if (panel.phones.length > before) $("phone-code").hidden = true; // it has been used
  else if (!$("phone-code").hidden && Date.now() > phoneCodeUntil) {
    $("phone-code").hidden = true;
    $("phone-status").textContent = "That code is over. Show a new one when your phone is ready.";
  }
  const waits = !$("phone-code").hidden || panel.ringing;
  if (!$("your-phone").hidden && waits) phoneTimer = setTimeout(refreshPhone, panel.ringing ? 1000 : 3000);
}

const RANG = { answered: "You answered.", declined: "You declined.", missed: "Nobody answered. I left a note on the phone." };
const CHECK_MARKS = new Map([[true, ["good", "✓", "Works"]], [false, ["bad", "✕", "Doesn't work"]], [null, ["", "?", "Not sure"]]]);

/* Whether the phone rings now or how that ended, and after "Check the calls" what was found. */
function showCalls(panel) {
  const planned = panel.planned?.[0] ? `I'll call you at ${new Date(panel.planned[0] * 1000).toLocaleTimeString([], { timeStyle: "short" })}.` : "";
  $("phone-rang").textContent = panel.ringing ? "Your phone is ringing…" : panel.call_said || RANG[panel.rang] || planned;
  $("phone-call").disabled = Boolean(panel.ringing);
  if (!panel.calls) return;
  $("phone-checks").replaceChildren(...panel.calls.map((check) => {
    const [mood, mark, means] = CHECK_MARKS.get(check.ok);
    const item = make("li", mood);
    const sign = make("i", "", mark);
    sign.setAttribute("aria-label", means);
    sign.setAttribute("role", "img");
    item.append(sign, make("span", "", check.text));
    if (check.fix) item.append(phoneButton("Let my devices in", "primary", () => phoneDo("Windows asks you now…", check.fix)));
    return item;
  }));
}

const refreshPhone = () => loadSection($("your-phone-body"), () => askPhone(), showPhone);

async function phoneDo(words, action, id = null) {
  clearTimeout(phoneTimer);
  const status = $(["call", "calls", "unblock"].includes(action) ? "phone-rang" : "phone-status");
  if (words) status.textContent = words;
  for (const button of $("your-phone").querySelectorAll(".panel-body button")) button.disabled = true;
  try {
    showPhone(await askPhone(action, id));
  } catch (error) {
    console.warn(error);
    await refreshPhone(); // the buttons work again
    status.textContent = "That didn't work. Try again.";
  }
  for (const button of ["phone-test", "phone-check-calls"]) $(button).disabled = false;
}

async function openYourPhone() {
  $("phone-code").hidden = true;
  $("phone-list").replaceChildren();
  $("phone-checks").replaceChildren();
  openPanel("your-phone");
  await refreshPhone();
}

$("your-phone-button").addEventListener("click", openYourPhone);
$("your-phone-close").addEventListener("click", closePanels);
$("phone-test").addEventListener("click", () => phoneDo("Sending…", "test"));
$("phone-call").addEventListener("click", () => phoneDo("Calling your phone…", "call"));
$("phone-check-calls").addEventListener("click", () => phoneDo("Trying each part. This takes a few seconds…", "calls"));
