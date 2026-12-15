// Keep a single composer, including its draft, selections and native event handlers.
(() => {
  const body = document.body;
  const form = $("ask");
  const home = $("signal-compose");
  const stack = document.querySelector(".signal-stack");
  const anchor = document.createComment("Workspace composer");
  form.before(anchor);

  function syncComposer() {
    const onStage = body.matches(".stage-on:not(.chat-open, .board-open)");
    if (onStage === (form.parentNode === home)) return;
    const focus = form.contains(document.activeElement) && document.activeElement;
    if (onStage) home.append(form);
    else anchor.after(form);
    showAskBox();
    if (focus) focus.focus({preventScroll: true});
  }

  // The chat height changes when the composer moves or the window shrinks.
  new ResizeObserver(() => {
    if (!body.matches(".stage-on.chat-open") || $("confirm").hidden) return;
    $("confirm").scrollIntoView({block: "nearest", behavior: "instant"});
  }).observe($("chat"));
  new MutationObserver(syncComposer).observe(body, {attributeFilter: ["class"]});
  syncComposer();
  function positionCore() {
    if (!stack.offsetHeight) return;
    const space = Math.max(0, stack.offsetTop - 68);
    body.style.setProperty("--signal-y", (68 + space / 2) + "px");
    body.style.setProperty("--signal-size", Math.round(space * 1.09) + "px");
  }
  new ResizeObserver(positionCore).observe(stack);
  window.addEventListener("resize", positionCore);

  for (const key of ["tint", "motion", "width"]) {
    const control = $("signal-" + key);
    const name = "jarvis.signal." + key;
    const apply = () => {
      if (key === "width") body.style.setProperty("--workspace", control.value + "vw");
      else body.dataset[key] = control.value;
    };
    try {
      const saved = localStorage.getItem(name);
      if (saved && (control.type === "range" ||
          Array.from(control.options).some(option => option.value === saved))) control.value = saved;
    } catch { /* The embedded browser may disable local storage. */ }
    apply();
    control.addEventListener("input", apply);
    control.addEventListener("change", () => {
      try { localStorage.setItem(name, control.value); } catch { /* Session only. */ }
    });
  }

  document.querySelector(".signal-actions").addEventListener("click", event => {
    const action = event.target.closest("button")?.dataset.action;
    if (action) $(action).click();
  });
})();
