/* Local navigation only. Never interpret search text as a tool invocation. */
(() => {
  const dialog = $("command-palette");
  const input = $("command-query");
  const list = $("command-list");
  const status = $("command-status");
  let choices = [], index = 0, generation = 0, timer, origin, projects;
  const VIEWS = [["conversation", "Conversation", "Chat, tasks and files"], ["voice", "Voice mode", "Only you and Jarvis"],
    ["ambient", "Big clock", "The time, and Jarvis"], ["mini", "Mini Jarvis", "A small window over other apps"]];
  const blocked = () => !$("confirm").hidden || !$("scrim").hidden ||
    !$("sunrise").hidden || !$("board").hidden || $("result-studio").open || document.body.dataset.state === "loading";

  function dismiss() {
    ++generation;
    clearTimeout(timer);
    choices = [];
    input.value = status.textContent = "";
    list.replaceChildren();
    input.removeAttribute("aria-activedescendant");
    input.setAttribute("aria-expanded", "false");
    dialog.close();
    origin?.focus({preventScroll:true});
    origin = projects = null;
  }
  document.addEventListener("result-clear", dismiss);
  document.addEventListener("command-dismiss", dismiss);

  function open() {
    if (blocked() || dialog.open) return;
    origin = document.activeElement;
    document.querySelectorAll(":popover-open").forEach(p => p.hidePopover());
    input.placeholder = state?.private ? "Find a view in private chat" : "Search views, actions, conversations and files";
    dialog.showModal();
    input.setAttribute("aria-expanded", "true");
    input.focus();
    search();
  }

  function select(next) {
    if (!choices.length) return;
    choices[index]?.row.setAttribute("aria-selected", "false");
    index = (next + choices.length) % choices.length;
    const row = choices[index].row;
    row.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", row.id);
    row.scrollIntoView({block:"nearest"});
  }

  async function run(i) {
    const choice = choices[i];
    if (!dialog.open || !choice || blocked() || (state?.private && !choice.safe)) return;
    dismiss();
    try { await choice.action(); }
    catch { showBanner("Couldn’t open that item. Try again."); }
  }

  function symbol(group) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("d", {
      Files: "M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4",
      Conversations: "M4 4h16v13H9l-5 4z M8 9h8 M8 13h5",
      Actions: "M5 19 18 6 M7 6h11v11",
      Views: "M4 5h16v14H4z M9 5v14",
      Tasks: "M3 6l2 2 4-4 M12 6h9 M3 16l2 2 4-4 M12 16h9"
    }[group]);
    svg.append(path);
    return svg;
  }

  function search() {
    const token = ++generation;
    clearTimeout(timer);
    const query = input.value.trim();
    const terms = query.toLowerCase().split(/\s+/);
    const matches = text => terms.every(term => text.toLowerCase().includes(term));
    const personal = state && !state.private;
    const current = () => dialog.open && generation === token && state && !state.private;
    choices = [];
    index = 0;
    list.replaceChildren();
    list.scrollTop = 0;
    input.removeAttribute("aria-activedescendant");
    function add(group, title, note, action, safe = false) {
      if (choices.at(-1)?.group !== group) {
        const heading = make("div", "command-group", group);
        heading.setAttribute("role", "presentation");
        list.append(heading);
      }
      const i = choices.length;
      const row = make("div", "command-row");
      row.id = "command-option-" + i;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", "false");
      const glyph = symbol(group);
      glyph.setAttribute("aria-hidden", "true");
      row.append(glyph, make("span", "command-name", title), make("small", "", note));
      row.title = title + " · " + note;
      row.onmousedown = event => event.preventDefault();
      row.onclick = () => run(i);
      choices.push({row, group, action, safe});
      list.append(row);
      if (!i) select(0);
    }
    for (const [name, title, note] of VIEWS) {
      if ((!personal && name === "mini") || !matches(title + " " + note)) continue;
      add("Views", title, note, () => showView(name), name !== "mini");
    }
    if (personal) {
      for (const [id, title, note] of [
        ["pick-file", "Attach a file", "Choose from this device"],
        ["things-button", "Library", "My things, projects and saved items"],
        ["growth-button", "Growth", "Review ideas and recurring issues"],
        ["focus-ai", "Models & API keys", "Choose or add a provider"],
        ["activity-button", "Activity", "Review recent work"],
        ["settings-button", "Settings", "Jarvis preferences"]
      ]) {
        if (matches(title + " " + note)) add("Actions", title, note, () => $(id).click());
      }
      if (query && matches("OpenRouter")) add("Actions", "OpenRouter", "Connect an API key", openRouterSettings);
      for (const job of [...backgroundJobs.values()].reverse()) {
        if (matches(job.goal)) add("Tasks", job.goal, TASK_STATUS[job.status] || job.status, () => openTask(job.id, true));
      }
    }
    const report = (suffix = "") => {
      status.textContent = (choices.length ? choices.length + (choices.length === 1 ? " match" : " matches") : "No matches") + suffix;
    };
    if (!personal) return report(" · Views only");
    const seen = new Set();
    function conversation(id, text, sentence) {
      if (seen.has(id)) return;
      seen.add(id);
      add("Conversations", text, "Open chat", () => {
        if (stageOn) openDrawer("chat");
        return openConversation(id, sentence);
      });
    }
    for (const item of conversations.filter(c => matches(c.title)).slice(0, query ? 12 : 3)) {
      conversation(item.id, item.title);
    }
    if (!query) return report();
    status.textContent = "Searching…";
    timer = setTimeout(async () => {
      if (!current()) return;
      const api = window.pywebview.api;
      const [history, things] = await Promise.allSettled([
        Promise.resolve().then(() => api.find_requests(query)),
        projects ||= Promise.resolve().then(() => api.things())
      ]);
      if (!current()) return;
      for (const item of history.value || []) conversation(item.conversation, item.text, item.text);
      for (const project of things.value?.projects || []) {
        const files = project.items.filter(item => item.kind === "file").reverse();
        files.forEach((file, position) => {
          if (!matches(file.title)) return;
          add("Files", file.title, project.name, () => {
            openPanel("project");
            renderProject(project);
            const entry = $("project-files").querySelectorAll(".memory-text")[position];
            entry.tabIndex = -1;
            entry.focus();
            entry.scrollIntoView({block:"center"});
          });
        });
      }
      report(history.status === "rejected" || things.status === "rejected" ? " · Some results unavailable" : "");
    }, 160);
  }

  document.querySelectorAll("[data-commands]").forEach(button => button.addEventListener("click", event => {
    event.stopPropagation();
    open();
  }));
  $("command-close").onclick = dismiss;
  dialog.addEventListener("cancel", event => { event.preventDefault(); dismiss(); });
  dialog.addEventListener("click", event => { if (event.target === dialog) dismiss(); });
  input.oninput = search;
  document.addEventListener("keydown", event => {
    if (event.isComposing || event.keyCode === 229) return;
    if (event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey && ["Space", "KeyK"].includes(event.code)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (!event.repeat) dialog.open ? dismiss() : open();
      return;
    }
    if (!dialog.open) return;
    event.stopImmediatePropagation();
    if (event.key === "Escape") { event.preventDefault(); dismiss(); return; }
    if (event.target !== input || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey) return;
    const moves = {ArrowDown:index+1, ArrowUp:index-1, Home:0, End:choices.length-1};
    if (Object.hasOwn(moves, event.key)) {
      event.preventDefault();
      select(moves[event.key]);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (!event.repeat) run(index);
    }
  }, true);
})();
