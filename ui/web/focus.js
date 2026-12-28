/* Focus reuses the window's own buttons, provider list and voice state. */
$("focus-growth").addEventListener("click", () => $("growth-button").click());
$("focus-ai").addEventListener("click", () => openModels());
$("focus-settings").addEventListener("click", () => openSettings());
$("focus-model").addEventListener("click", () => {
  const choices = [...$("brain").options].map(option => [
    (option.selected ? "✓ " : "") + option.textContent,
    () => { if (!option.selected) chooseBrain(option.value); }
  ]);
  showMenu($("focus-model"), [...choices, null, ["Manage models & keys", () => openModels()]]);
});

$("show-sidebar").addEventListener("click", () => {
  hideRail(false);
  saveLayout({ rail_hidden: null });
  $("home-button").focus();
});

drawVoiceWave($("voice-wave"));

const scenePreviews = new Map();
const sceneNames = {focus: "Focus", orbit: "Orbit", dawn: "Dawn", ink: "Ink"};
$("look-switch").addEventListener("click", () => {
  const choices = Object.entries(sceneNames).map(([id, name]) => [
    (lookNow() === id ? "✓ " : "") + name, () => chooseLook(id)
  ]);
  showMenu($("look-switch"), [...choices, null, ["All appearance settings", () => openSettings("look")]]);
  const menu = $("context-menu");
  Object.keys(sceneNames).forEach((id, i) => {
    if (!scenePreviews.has(id)) {
      const preview = make("div", "scene-sample");
      preview.setAttribute("aria-hidden", "true");
      preview.dataset.art = id;
      if (id === "ink") {
        preview.textContent = "●  ─────";
      } else if (id === "focus") {
        const wave = $("voice-wave").cloneNode(true);
        wave.removeAttribute("id");
        wave.querySelector("linearGradient").id = "mini-spectrum";
        wave.querySelectorAll("g").forEach(g => g.setAttribute("stroke", "url(#mini-spectrum)"));
        preview.append(wave);
      } else {
        const canvas = document.createElement("canvas");
        drawScene(canvas, id, 360);
        preview.append(canvas);
      }
      scenePreviews.set(id, preview);
    }
    menu.children[i].prepend(scenePreviews.get(id));
  });
  const box = $("look-switch").getBoundingClientRect();
  menu.style.left = Math.max(8, Math.min(box.left, innerWidth - menu.offsetWidth - 8)) + "px";
  menu.style.top = Math.max(8, Math.min(box.bottom + 5, innerHeight - menu.offsetHeight - 8)) + "px";
});

// Keep a single copy of project and protocol controls, including keyboard handlers.
const projectMenu = $("collection-list");
const projectPlaces = [];
function setScene(scene) {
  document.body.classList.toggle("ink", scene === "ink");
  const active = scene === "orbit" || scene === "dawn";
  if (projectMenu.matches(":popover-open")) projectMenu.hidePopover();
  if (active) {
    document.body.dataset.scene = scene;
    drawScene($("voice-scene"), scene);
    if (!projectPlaces.length) {
      for (const item of document.querySelectorAll(".rail > :is(.cap,.channels,.channel-name)")) {
        const mark = document.createComment("project control");
        item.before(mark);
        projectPlaces.push([mark, item]);
        projectMenu.append(item);
      }
    }
  } else {
    delete document.body.dataset.scene;
    for (const [mark, item] of projectPlaces) mark.replaceWith(item);
    projectPlaces.length = 0;
  }
  $("look-switch").querySelector("span").textContent = active || scene === "ink" ? sceneNames[scene] : "Switch design";
  $("home-button").title = "Home (Ctrl + H)";
  for (const name of ["tasks", "make", "things", "more"]) {
    const button = $(name + "-button");
    button.title = button.getAttribute("aria-label");
  }
}
projectMenu.addEventListener("beforetoggle", event => {
  if (event.newState === "open") {
    projectMenu.style.left = Math.max(8, Math.min(innerWidth - 302, $("collections").getBoundingClientRect().left)) + "px";
  }
});
projectMenu.addEventListener("click", event => {
  if (event.target.closest(".nav")) projectMenu.hidePopover();
});

$("orbit-add").addEventListener("click", () => {
  const items = [["Images and files", () => $("pick-file").click()]];
  if (!$("ask-input").value) items.push(["Commands  /", () => {
    startTyping("/");
    showSlash();
  }]);
  items.push(["Search everything", () => document.querySelector(".rail [data-commands]").click()],
    ["Talk history", () => openTalkLog()], null, ["Models & keys", () => openModels()]);
  showMenu($("orbit-add"), items);
});

$("ink-history").onclick = () => openTalkLog();
$("ink-voice").onclick = () => $("voice-mode").click();
$("ink-actions").onclick = () => {
  showMenu($("ink-actions"), [
    ["Type a message", () => {
      if (!$("ask-input").getClientRects().length) $("home-button").click();
      $("ask-input").focus();
    }],
    ["Voice mode", () => $("ink-voice").click()],
    ["Search everything", () => document.querySelector(".rail [data-commands]").click()],
    ["What did you just do?", () => showRecent()],
    ["Open tasks", () => { if ($("desk").hidden) $("tasks-button").click(); }],
    ["Review Growth", () => $("focus-growth").click()],
    ["Models & keys", () => openModels()]
  ]);
};

/* "What did you just do?": the last thing Jarvis finished, as the PC recorded it (ui/recent.py). */
async function showRecent() {
  const card = $("recent-card");
  const found = state?.private ? null : await window.pywebview.api.recent().catch(() => null);
  const none = !found || found.none;
  $("recent-title").textContent = none ? "No recorded activity" : found.title;
  $("recent-when").hidden = $("recent-result").hidden = none;
  if (!none) {
    const date = new Date(found.when * 1000);
    const day = date.toDateString() === new Date().toDateString() ? "Today" : date.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    $("recent-when").textContent = `${day}, ${date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
    $("recent-when").dateTime = date.toISOString();
    $("recent-result").textContent = found.result;
  }
  const open = none ? null : found.open;
  $("recent-open").hidden = !open;
  if (open) {
    $("recent-open").textContent = open.kind === "task" ? "Open the task" : "See it in Growth";
    $("recent-open").onclick = () => {
      card.hidePopover();
      if (open.kind === "growth") return document.dispatchEvent(new CustomEvent("growth-receipt", { detail: open.id }));
      openTask(String(open.id), true);
    };
  }
  card.showPopover();
  const box = $("ink-actions").getBoundingClientRect();
  card.style.left = Math.max(8, Math.min(box.left, innerWidth - card.offsetWidth - 8)) + "px";
  card.style.top = Math.max(8, Math.min(box.bottom + 5, innerHeight - card.offsetHeight - 8)) + "px";
  (open ? $("recent-open") : $("recent-close")).focus();
}
$("recent-close").onclick = () => $("recent-card").hidePopover();
$("recent-card").addEventListener("toggle", event => { if (event.newState === "closed") $("ink-actions").focus(); });

/* Dot answers the talk button's own gesture. It is a picture: it never takes the pointer and
   never starts or ends a recording. A quick tap or the keyboard: a blink. A hold: it leans in. */
const heroDot = document.querySelector("#hero .ink-face");
let dotDownAt = 0;
function dotBlinks() {
  heroDot.classList.remove("ink-poke");
  void heroDot.offsetWidth;
  heroDot.classList.add("ink-poke");
  setTimeout(() => heroDot.classList.remove("ink-poke"), 600);
}
const dotHeld = on => heroDot.classList.toggle("ink-held", on);
const heroTalk = $("talk");
/* The owner pokes Dot, that is: presses the talk button it lies under. Dot leans in; the blink comes on a quick release. */
function pokeHeroDot(event) {
  if (event.button || heroTalk.disabled) return;  // a muted Dot is not pressed
  dotDownAt = Date.now();
  dotHeld(true);
}
heroTalk.addEventListener("pointerdown", pokeHeroDot);
$("talk").addEventListener("pointerup", () => {
  if (heroDot.classList.contains("ink-held") && Date.now() - dotDownAt <= TOO_SHORT_MS) dotBlinks();
  dotHeld(false);
});
for (const gone of ["pointercancel", "lostpointercapture", "blur"]) $("talk").addEventListener(gone, () => dotHeld(false));
$("talk").addEventListener("click", event => { if (event.detail === 0 && !$("talk").disabled) dotBlinks(); });
window.addEventListener("blur", () => dotHeld(false));
document.addEventListener("keydown", event => { if (event.key === "Escape") dotHeld(false); });
