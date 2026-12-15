// Display settings only. Drafts and conversation data never enter a preset.
(() => {
  const panel = $("signal-panel");
  const status = $("studio-status");
  const select = $("studio-presets");
  const controls = [...panel.querySelectorAll("[id^='signal-']")];
  const read = () => Object.fromEntries(controls.map(item => [item.id.slice(7), item.value]));
  const defaults = read();
  const looks = {
    Signal: {},
    Iris: {tint:"violet", geometry:"helix", strength:"115", speed:"90", backdrop:"violet"},
    Glacier: {tint:"ice", geometry:"facets", detail:"rich", brightness:"110", backdrop:"slate"},
    Quiet: {tint:"mint", detail:"fine", strength:"20", speed:"45", brightness:"75", backdrop:"ink"},
  };
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const storageKey = "jarvis.signal.studio";
  let presets = [], saving = Promise.resolve(), revision = 0;

  function normalize(values) {
    const result = {...defaults};
    for (const item of controls) {
      const key = item.id.slice(7), value = values?.[key];
      if (typeof value !== "string") continue;
      if (item.type === "range") {
        if (+value >= +item.min && +value <= +item.max) result[key] = value;
      } else if ([...item.options].some(option => option.value === value)) result[key] = value;
    }
    return result;
  }

  function motionPolicy() {
    const minimal = document.body.dataset.graphics === "minimal";
    const still = $("signal-motion").value === "still";
    $("signal-speed").disabled = $("signal-strength").disabled = reduced.matches || minimal || still;
    $("studio-motion-note").textContent = reduced.matches ? "Reduced motion is on in system settings."
      : minimal ? "Minimal graphics keeps the core still."
      : still ? "Motion is paused. Status labels stay live."
      : "Approval, success and error colors stay distinct.";
  }

  function update() {
    const values = read();
    for (const [key, value] of Object.entries(values)) {
      if (key === "width") document.body.style.setProperty("--workspace", value + "vw");
      else if (document.body.dataset[key] !== value) document.body.dataset[key] = value;
      const output = panel.querySelector('output[for="signal-' + key + '"]');
      if (output) output.value = value + "%";
    }
    for (const button of panel.querySelectorAll("[data-look]")) {
      const look = {...defaults, ...looks[button.dataset.look]};
      const matches = Object.keys(look).every(key =>
        ["side", "width", "density", "motion"].includes(key) || values[key] === look[key]);
      button.setAttribute("aria-pressed", String(matches));
    }
    motionPolicy();
  }

  function apply(values) {
    for (const [key,value] of Object.entries(normalize(values))) $("signal-" + key).value = value;
    update();
  }

  function save(message = "Changes saved") {
    const snapshot = {current:read(), presets:[...presets]};
    const stamp = ++revision;
    let cached = false;
    try {
      localStorage.setItem(storageKey, JSON.stringify(snapshot));
      cached = true;
    } catch { /* Jarvis's settings store can still be used. */ }
    const api = window.pywebview?.api;
    if (!api?.save_appearance) {
      status.textContent = cached ? message : "Session only";
      return;
    }
    status.textContent = "Saving…";
    // Serialize bridge calls so rapid slider changes cannot persist out of order.
    saving = saving.then(async () => {
      if (stamp !== revision) return;
      try {
        const ok = await api.save_appearance(snapshot);
        if (stamp === revision) status.textContent = ok ? message : "Could not save settings";
      } catch { if (stamp === revision) status.textContent = "Could not save settings"; }
    });
  }

  function list(selected = "") {
    select.replaceChildren(new Option("My presets", ""));
    presets.forEach(item => select.add(new Option(item.name, item.name)));
    select.value = selected;
    $("studio-saved").hidden = !presets.length;
    $("studio-delete").disabled = !selected;
  }

  function restore(data) {
    if (!data?.current || !Array.isArray(data.presets)) return;
    presets = data.presets.filter(item => typeof item?.name === "string" && item.name.trim())
      .map(item => ({name:item.name, values:normalize(item.values)}));
    list();
    apply(data.current);
  }

  for (const item of controls) {
    item.addEventListener("input", () => { update(); list(); });
    item.addEventListener("change", () => { update(); save(); });
  }
  for (const button of panel.querySelectorAll("[data-look]")) button.onclick = () => {
    const {side,width,density,motion} = read();
    apply({...looks[button.dataset.look], side,width,density,motion});
    list();
    save();
  };
  for (const button of panel.querySelectorAll("[data-studio]")) button.onclick = () => {
    for (const tab of panel.querySelectorAll("[data-studio]")) {
      const active = tab === button;
      tab.setAttribute("aria-pressed", String(active));
      $("studio-" + tab.dataset.studio).hidden = !active;
    }
  };
  $("studio-save").onsubmit = event => {
    event.preventDefault();
    const input = $("studio-name"), name = input.value.trim();
    if (!name) return input.focus();
    if (presets.some(item => item.name.toLowerCase() === name.toLowerCase())) {
      status.textContent = "Choose a different name.";
      return;
    }
    presets.push({name, values:read()});
    input.value = "";
    list(name);
    save("Preset saved");
  };
  select.onchange = () => {
    const item = presets.find(preset => preset.name === select.value);
    $("studio-delete").disabled = !item;
    if (item) { apply(item.values); save("Preset loaded"); }
  };
  $("studio-delete").onclick = () => {
    if (!select.value || !window.confirm("Delete preset “" + select.value + "”?")) return;
    presets = presets.filter(item => item.name !== select.value);
    list();
    save("Preset removed");
  };
  $("studio-reset").onclick = () => { apply(defaults); list(); save("Defaults restored"); };
  document.addEventListener("appearance-ready", event => {
    if (revision) return;
    if (event.detail?.current) restore(event.detail);
    else save();
  });
  reduced.addEventListener("change", motionPolicy);
  new MutationObserver(motionPolicy).observe(document.body, {attributeFilter:["data-graphics"]});
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
    if (saved) restore(saved);
    else apply(Object.fromEntries(Object.keys(defaults).map(key => [key, localStorage.getItem("jarvis.signal." + key)])));
  } catch { apply(defaults); }
  update();
})();
