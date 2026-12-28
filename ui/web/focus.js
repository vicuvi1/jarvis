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
    ["Open tasks", () => { if ($("desk").hidden) $("tasks-button").click(); }],
    ["Review Growth", () => $("focus-growth").click()],
    ["Models & keys", () => openModels()]
  ]);
};

const heroDot = document.querySelector("#hero .ink-face");
const heroTalk = $("talk");
const heroBox = $("hero");
function pokeHeroDot() {
  if (!heroDot) return;
  heroDot.classList.remove("ink-poke");
  void heroDot.offsetWidth;
  heroDot.classList.add("ink-poke");
  setTimeout(() => heroDot.classList.remove("ink-poke"), 600);
}
if (heroTalk && heroDot) {
  heroTalk.addEventListener("pointerdown", pokeHeroDot);
}
if (heroBox && heroDot) {
  document.addEventListener("pointermove", (event) => {
    if (!document.body.classList.contains("ink") || !document.body.classList.contains("at-home")) return;
    const rect = heroDot.getBoundingClientRect();
    if (!rect.width) return;
    const dx = Math.max(-1, Math.min(1, (event.clientX - (rect.left + rect.width / 2)) / 260));
    const dy = Math.max(-1, Math.min(1, (event.clientY - (rect.top + rect.height / 2)) / 220));
    heroDot.style.setProperty("--eye-x", (dx * 6).toFixed(1) + "%");
    heroDot.style.setProperty("--eye-y", (dy * 5).toFixed(1) + "%");
  }, { passive: true });
}
