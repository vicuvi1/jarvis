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

  const divider = $("signal-divider");
  const width = $("signal-width");
  const side = $("signal-side");
  const chat = $("chat");
  const views = $("signal-views");
  const narrow = matchMedia("(max-width: 849px)");
  const main = document.querySelector(".main");
  const clampWidth = value => Math.max(+width.min, Math.min(+width.max, value));

  // Preserve the first visible message rather than a raw pixel offset as lines wrap.
  function rememberReading() {
    if (!chat.clientHeight || !$("confirm").hidden) return null;
    if (chat.scrollHeight - chat.clientHeight - chat.scrollTop < 4) return {bottom: true};
    const top = chat.getBoundingClientRect().top;
    const node = [...chat.children].find(item => item.getBoundingClientRect().bottom > top);
    return node && {node, offset: node.getBoundingClientRect().top - top};
  }
  function resumeReading(mark) {
    if (!mark || !chat.clientHeight || !$("confirm").hidden) return;
    if (mark.bottom) chat.scrollTo({top: chat.scrollHeight, behavior: "instant"});
    else if (mark.node.isConnected) {
      const delta = mark.node.getBoundingClientRect().top - chat.getBoundingClientRect().top;
      chat.scrollBy({top: delta - mark.offset, behavior: "instant"});
    }
  }
  function applyWidth(value, save = false) {
    width.value = clampWidth(Math.round(value));
    width.dispatchEvent(new Event("input"));
    if (save) width.dispatchEvent(new Event("change"));
  }
  function updateDivider() {
    if (!body.matches(".stage-on.chat-open") || narrow.matches) return;
    const pct = Math.round(main.offsetWidth / innerWidth * 100);
    divider.setAttribute("aria-valuenow", pct);
    divider.setAttribute("aria-valuetext", pct + "% conversation width");
    divider.setAttribute("aria-valuemin", Math.round(Math.max(+width.min, 42000 / innerWidth)));
    divider.setAttribute("aria-valuemax", Math.round(Math.min(+width.max, 100 - 39200 / innerWidth)));
  }
  new ResizeObserver(updateDivider).observe(main);
  let drag = null;
  divider.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    drag = {id: event.pointerId, mark: rememberReading()};
    divider.setPointerCapture(event.pointerId);
    body.classList.add("signal-resizing");
  });
  divider.addEventListener("pointermove", event => {
    if (event.pointerId !== drag?.id) return;
    const x = side.value === "right" ? innerWidth - event.clientX : event.clientX;
    applyWidth(100 * Math.max(420, Math.min(innerWidth - 392, x)) / innerWidth);
    resumeReading(drag.mark);
  });
  divider.addEventListener("lostpointercapture", () => {
    drag = null;
    body.classList.remove("signal-resizing");
    width.dispatchEvent(new Event("change"));
  });
  divider.addEventListener("dblclick", () => applyWidth(62, true));
  divider.addEventListener("keydown", event => {
    const sign = side.value === "right" ? -1 : 1;
    const change = (event.shiftKey ? 5 : 1) * sign;
    const current = +divider.getAttribute("aria-valuenow");
    const target = {ArrowLeft: current - change, ArrowRight: current + change,
      Home: +width.min, End: +width.max, Enter: 62}[event.key];
    if (target === undefined) return;
    event.preventDefault();
    const mark = rememberReading();
    applyWidth(target, true);
    resumeReading(mark);
  });
  $("swap-panes").addEventListener("click", () => {
    side.value = side.value === "right" ? "left" : "right";
    side.dispatchEvent(new Event("input"));
    side.dispatchEvent(new Event("change"));
  });

  let reading = null;
  function currentView() {
    if (body.classList.contains("chat-open")) {
      return body.classList.contains("conversation-only") ? "conversation" : "workspace";
    }
    return body.classList.contains("ambient") ? "ambient" : "presence";
  }
  function syncViews() {
    const selected = currentView();
    if (selected === "ambient") tickStageClock();
    for (const button of views.querySelectorAll("[data-view]")) {
      button.setAttribute("aria-pressed", button.dataset.view === selected);
    }
    $("view-name").textContent = selected === "conversation" ? "Conversation" : "Workspace";
    updateDivider();
  }
  document.addEventListener("drawer-change", syncViews);
  syncViews();

  views.addEventListener("click", async event => {
    const target = event.target.closest("[data-view]")?.dataset.view;
    if (!target) return;
    if (views.matches(":popover-open")) views.hidePopover();
    if (target === "mini") {
      if (!$("confirm").hidden) return openDrawer("chat");
      if (state?.private) return showBanner("Mini is unavailable during private chat.");
      try {
        const result = await window.pywebview.api.enter_mini();
        if (result === "settings") await openSettings("alerts");
        else if (result !== "shown") showBanner("Mini is unavailable. Your workspace is still open.");
      } catch { showBanner("Could not open Mini. Your workspace is still open."); }
      return;
    }
    if (body.classList.contains("chat-open")) reading = rememberReading();
    const inChat = target === "workspace" || target === "conversation";
    body.classList.toggle("conversation-only", target === "conversation");
    body.classList.toggle("ambient", target === "ambient");
    if (inChat && atHome() && chat.querySelector(".message,.work-card")) showHome(false);
    openDrawer(inChat ? "chat" : null);
    tickStageClock();
    requestAnimationFrame(() => {
      if (inChat) resumeReading(reading);
      if (inChat) reading = null;
      $(inChat ? "drawer-views" : "stage-views").focus({preventScroll: true});
    });
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const panel = document.querySelector("#task-picker:popover-open, #signal-views:popover-open, #signal-panel:popover-open");
    if (panel) {
      event.preventDefault();
      panel.hidePopover();
    } else if (body.classList.contains("ambient") && $("scrim").hidden && $("board").hidden) {
      event.preventDefault();
      body.classList.remove("ambient");
      syncViews();
    }
  }, true);


  for (const [button, prefix] of [["live-start", "Jarvis Live: "], ["guide-start", "Guide me: "]]) {
    $(button).addEventListener("click", () => {
      const input = $("ask-input");
      if (input.disabled || state?.private) return;
      const draft = prefix + input.value.trimStart().replace(/^(jarvis live|skydive|guide me)[:,]?\s+/i, "");
      if (draft.length <= input.maxLength) startTyping(draft);
    });
  }

  document.querySelector(".signal-actions").addEventListener("click", event => {
    const action = event.target.closest("button")?.dataset.action;
    if (action) $(action).click();
  });
})();
