// Session-only drafts. No editor content is put into browser storage or HTML strings.
(() => {
  const dialog = $("result-studio");
  const form = $("result-form");
  const paper = $("result-paper");
  const action = $("result-action");
  const info = $("result-info");
  const body = $("result-body");
  const title = $("result-title");
  const modes = [...dialog.querySelectorAll("[data-result]")];
  const fields = ["title", "to", "body", "start", "end", "location"];
  const drafts = new Map();
  const formats = {
    document: [["word", "Word document"], ["pdf", "PDF document"]],
    email: [["draft", "Gmail draft"], ["send", "Send email"]],
    event: [["event", "Google Calendar"]],
  };
  let current, mode, mediaIndex = 0, images = [], busy = false;

  function remember() {
    if (!current || !formats[mode]) return;
    const draft = {action: action.value};
    for (const key of fields) draft[key] = $("result-" + key).value;
    current[mode] = draft;
    current.last = mode;
  }

  function preview() {
    if (!formats[mode]) return;
    paper.replaceChildren();
    if (mode === "email") paper.append(make("small", "", "To  " + ($("result-to").value || "—")));
    paper.append(make("h2", "", title.value || "Untitled"));
    if (mode === "document") {
      paper.append(markdown(make("div", "bubble"), body.value));
    } else if (mode === "email") {
      paper.append(make("p", "result-plain", body.value));
    } else {
      const start = $("result-start").value, end = $("result-end").value;
      const format = value => new Date(value).toLocaleString([], {dateStyle:"medium", timeStyle:"short"});
      paper.append(make("p", "result-event", start && end ? format(start) + " — " + format(end) : "Choose a time"),
        make("p", "", $("result-location").value));
      if (start && end && end > start) {
        const minutes = Math.round((new Date(end) - new Date(start)) / 60000);
        paper.append(make("small", "", minutes + " minutes · local time"));
      }
    }
    info.textContent = state?.private ? "Private chat · copy only" : "Session draft · review before approval";
    $("result-review").textContent = {send:"Review send", draft:"Review draft", word:"Review export",
      pdf:"Review export", event:"Review event"}[action.value];
  }

  function comparisons() {
    const options = [...$("chat").querySelectorAll(".message.jarvis:not(.media), .work-result")]
      .map(node => node.raw || node.textContent).filter(text => text?.trim() && text !== current.original);
    const left = make("article", "bubble"), right = make("article", "bubble");
    const select = make("select");
    select.setAttribute("aria-label", "Compare with");
    select.append(new Option("My edited draft", "draft"));
    options.forEach((text, i) => select.append(new Option(text.trim().slice(0, 70), i)));
    if (options.length) select.value = String(options.length - 1);
    left.append(make("small", "", "Original result"), markdown(make("div"), current.seed));
    const content = make("div");
    const update = () => {
      const text = select.value === "draft" ? current.document?.body ?? current.seed : options[+select.value];
      content.replaceChildren(markdown(make("div"), text));
    };
    select.onchange = update;
    right.append(select, content);
    update();
    paper.append(left, right);
    info.textContent = "Compare results from this conversation";
  }

  function diffView() {
    const value = current.seed;
    const blocks = [...value.matchAll(/\x60{3}(?:diff|patch)\s*\n([\s\S]*?)\x60{3}/gi)];
    const patch = blocks.length ? blocks.map(match => match[1]).join("\n") : value;
    const pre = make("pre", "result-patch");
    let added = 0, removed = 0;
    for (const line of patch.split("\n")) {
      let kind = "";
      if (/^(diff --git |@@|--- |\+\+\+ )/.test(line)) kind = "file";
      else if (line.startsWith("+")) { kind = "added"; added++; }
      else if (line.startsWith("-")) { kind = "removed"; removed++; }
      pre.append(make("span", kind, line + "\n"));
    }
    paper.append(pre);
    info.textContent = "+" + added + "  −" + removed + " · review only";
  }

  function gallery() {
    const photo = images[mediaIndex];
    const hero = make("img");
    hero.src = photo.src;
    hero.alt = photo.alt;
    const strip = make("div", "result-strip");
    images.forEach((image, index) => {
      const button = make("button");
      button.type = "button";
      button.setAttribute("aria-pressed", String(index === mediaIndex));
      button.append(image.cloneNode());
      button.onclick = () => { mediaIndex = index; show("gallery"); };
      strip.append(button);
    });
    paper.append(hero, strip);
    info.textContent = (mediaIndex + 1) + " / " + images.length + " · " + photo.alt;
  }

  function show(next) {
    remember();
    mode = dialog.dataset.mode = next;
    for (const button of modes) {
      button.setAttribute("aria-pressed", String(button.dataset.result === mode));
      button.hidden = mode === "gallery" ? button.dataset.result !== "gallery" :
        button.dataset.result === "gallery" || (button.dataset.result === "diff" && !current.patch);
    }
    const editing = Boolean(formats[mode]);
    $("result-editor").hidden = !editing;
    $("result-review").hidden = action.hidden = !editing || Boolean(state?.private);
    $("result-copy").hidden = mode === "compare" || mode === "gallery";
    $("result-heading").textContent = editing ? "Edit result" : {compare:"Compare results", diff:"Code changes", gallery:"Images"}[mode];
    paper.replaceChildren();
    paper.scrollTop = 0;
    if (mode === "compare") return comparisons();
    if (mode === "diff") return diffView();
    if (mode === "gallery") return gallery();

    const email = mode === "email", event = mode === "event";
    $("result-title-label").textContent = email ? "Subject" : event ? "Event title" : "Title";
    $("result-recipient").hidden = !email;
    $("result-dates").hidden = !event;
    $("result-text").hidden = event;
    $("result-to").disabled = !email;
    $("result-to").required = email;
    body.disabled = event;
    body.required = !event;
    for (const id of ["result-start", "result-end"]) $(id).required = event;
    const draft = current[mode] || {title: current.title, body: current.seed.replace(/^# [^\n]+\n+/, "")};
    for (const key of fields) $("result-" + key).value = draft[key] || "";
    action.replaceChildren(...formats[mode].map(([value,label]) => new Option(label, value)));
    if (draft.action) action.value = draft.action;
    preview();
  }

  function open(node, text, photo) {
    if (!text.trim() && !photo) return;
    images = [...$("chat").querySelectorAll(".media-card img")];
    mediaIndex = images.indexOf(photo);
    const position = [...$("chat").querySelectorAll(".message.jarvis")].indexOf(node);
    const key = position >= 0 && openId != null
      ? JSON.stringify([openId, position, text]) : (node.dataset.resultKey ||= crypto.randomUUID());
    if (!drafts.has(key)) {
      const {written} = splitReply(text);
      const seed = (written.trim() || text).trim();
      const heading = seed.match(/^# ([^\n]+)\n/);
      drafts.set(key, {original: text, seed, title: heading?.[1] || "",
        patch: /(?:\x60{3}(?:diff|patch)\b|^diff --git |^@@ )/im.test(seed)});
    }
    current = drafts.get(key);
    mode = null;
    show(photo ? "gallery" : current.last || (current.patch ? "diff" : "document"));
    dialog.showModal();
  }

  for (const button of modes) button.onclick = () => show(button.dataset.result);
  form.addEventListener("input", preview);
  dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  $("result-close").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { remember(); current = null; images = []; });
  dialog.addEventListener("keydown", event => {
    event.stopPropagation();
    if (event.key === "Enter" && event.target.matches("input")) event.preventDefault();
    if (mode === "gallery" && ["ArrowLeft","ArrowRight"].includes(event.key)) {
      mediaIndex = (mediaIndex + images.length + (event.key === "ArrowLeft" ? -1 : 1)) % images.length;
      show("gallery");
    }
  });
  $("result-copy").onclick = async () => {
    const text = mode === "diff" || mode === "event" ? paper.innerText : body.value;
    info.textContent = await window.pywebview.api.copy_text(text) ? "Copied" : "Could not copy";
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (busy || state?.private || !formats[mode] || event.submitter !== $("result-review")) return;
    remember();
    const draft = current[mode];
    busy = true;
    for (const item of dialog.querySelectorAll("button, input, textarea, select")) {
      if (!item.disabled) { item.disabled = true; item.dataset.locked = "true"; }
    }
    try {
      const response = await window.pywebview.api.review_result(draft.action, draft);
      if (response.error) { info.textContent = response.error; return; }
      dialog.close();
    } catch {
      info.textContent = "Review unavailable. Check pending approvals before retrying.";
    } finally {
      busy = false;
      for (const item of dialog.querySelectorAll("[data-locked]")) {
        item.disabled = false;
        delete item.dataset.locked;
      }
    }
  };

  document.addEventListener("result-open", ({detail}) => open(detail.node, detail.text, detail.photo));
  document.addEventListener("result-clear", () => {
    current = null;
    if (dialog.open) dialog.close();
    images = [];
    drafts.clear();
    form.reset();
    paper.replaceChildren();
  });
})();
