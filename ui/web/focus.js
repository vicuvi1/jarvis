/* Focus reuses the window's own buttons, provider list and voice state. */
$("focus-growth").addEventListener("click", () => $("growth-button").click());
$("focus-ai").addEventListener("click", () => openSettings("ai"));
$("focus-settings").addEventListener("click", () => openSettings());
$("focus-model").addEventListener("click", () => {
  const choices = [...$("brain").options].map(option => [
    (option.selected ? "✓ " : "") + option.textContent,
    () => { if (!option.selected) chooseBrain(option.value); }
  ]);
  showMenu($("focus-model"), [...choices, null, ["Manage models & keys", () => openSettings("ai")]]);
});

$("show-sidebar").addEventListener("click", () => {
  hideRail(false);
  saveLayout({ rail_hidden: null });
  $("home-button").focus();
});

drawVoiceWave($("voice-wave"));

const scenePreviews = new Map();
const sceneNames = {focus: "Focus", orbit: "Orbit", dawn: "Dawn"};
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
      if (id === "focus") {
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
  $("look-switch").querySelector("span").textContent = active ? sceneNames[scene] : "Switch design";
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
    ["Talk history", () => openTalkLog()], null, ["Models & keys", () => openSettings("ai")]);
  showMenu($("orbit-add"), items);
});
