/* How Jarvis shows its work: an icon and plain words for each step, the pages it found as chips, a page that
   fills while Claude writes it, and the finished file. Used by the conversation (app.js) and an open task (desk.js). */

/* "Search the web" is "Searching the web" while it runs and "Searched the web" afterwards */
const DOING = {
  Add: ["Adding", "Added"], Arrange: ["Arranging", "Arranged"], Ask: ["Asking", "Asked"], Check: ["Checking", "Checked"],
  Click: ["Clicking", "Clicked"], Close: ["Closing", "Closed"], Correct: ["Correcting", "Corrected"], Delete: ["Deleting", "Deleted"],
  Download: ["Downloading", "Downloaded"], Fill: ["Filling", "Filled"], Find: ["Finding", "Found"], Gather: ["Gathering", "Gathered"],
  Look: ["Looking", "Looked"], Make: ["Making", "Made"], Open: ["Opening", "Opened"], Place: ["Placing", "Placed"],
  Plan: ["Planning", "Planned"], Play: ["Playing", "Played"], Press: ["Pressing", "Pressed"], Read: ["Reading", "Read"],
  Remember: ["Remembering", "Remembered"], Save: ["Saving", "Saved"], Scroll: ["Scrolling", "Scrolled"], Search: ["Searching", "Searched"],
  Send: ["Sending", "Sent"], Set: ["Setting", "Set"], Show: ["Showing", "Showed"], Start: ["Starting", "Started"],
  Suggest: ["Suggesting", "Suggested"], Tick: ["Ticking", "Ticked"], Type: ["Typing", "Typed"], Use: ["Using", "Used"],
  Write: ["Writing", "Wrote"],
};

/* What a step does, by its tool, else by its words. The first that fits counts. */
const WORK_KINDS = [
  ["command", /^(coding|terminal)__/], ["web", /^hidden_browser__|open_website/], ["screen", /^(computer|screen)__|use_computer|on_screen/],
  ["write", /^documents__(make|suggest|write)|^notes__add|add_card/], ["search", /search|find/], ["calendar", /calendar|^(timers|routines|morning)__/],
  ["mail", /mail|^(inbox|telegram)__/], ["file", /^(files|documents|study)__/],
];
const WORK_ICONS = {
  search: "M9 3.5a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11ZM13 13l4 4",
  file: "M5 2.5h6.5l4 4v11H5zM11.5 2.5v4h4M7.5 10.5h5M7.5 13.5h5",
  write: "M4 16l.8-3.5 8.700-8.700 2.700 2.700-8.700 8.700zM11.5 5.800l2.700 2.700",
  web: "M10 2.5a7.5 7.5 0 1 1 0 15 7.5 7.5 0 0 1 0-15ZM2.5 10h15M10 2.5c4.5 5 4.5 10 0 15M10 2.5c-4.5 5-4.5 10 0 15",
  calendar: "M3.5 5h13v11.5h-13zM3.5 8.5h13M7 3v3.5M13 3v3.5", mail: "M3 5h14v10.5H3zM3.5 5.5l6.5 5 6.5-5",
  screen: "M5 3.5l10.5 6-4.700 1.300-2.300 4.700z", command: "M3 4h14v12H3zM6 8l2.5 2.200L6 12.5M10.5 12.5h3.5", other: "M5 10.5l3.300 3.300L15 7",
};
const STATE_ICONS = {
  running: "M10 5v5l3 2", asking: "M10 5.5v5M10 13.800v.1", error: "M6 6l8 8M14 6l-8 8", stopped: "M6 10h8",
  unknown: "M10 5.5v5M10 13.800v.1", plan: "M10 6.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7",
};
const FILE_KINDS = { docx: "Word document", pdf: "PDF", xlsx: "Spreadsheet", pptx: "Slides", svg: "Drawing", png: "Picture", md: "Text", txt: "Text", csv: "Table" };
const CHIPS_SHOWN = 4;
const TYPED_EVERY_MS = 40;
const PAGE_LINES = 9;

function stepWords(step) {
  const title = String(step.title || "");
  const [first, ...rest] = title.split(" ");
  const forms = ["running", "ok"].includes(step.status) && DOING[first];
  return forms ? [forms[step.status === "running" ? 0 : 1], ...rest].join(" ") : title;
}

function stepKind(step) {
  const tool = step.tool || "";
  const known = WORK_KINDS.find(([, words]) => words.test(tool));
  return known ? known[0] : stepAction(String(step.title || ""));
}

function stepIcon(step) {
  const icon = make("span", "step-icon");
  const path = STATE_ICONS[step.status] || WORK_ICONS[stepKind(step)] || WORK_ICONS.other;
  icon.innerHTML = `<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true"><path stroke-width="1.5" d="${path}"/></svg>`;
  return icon;
}

/* The file a step is about, without its folder, or the title of what it makes; "" when there is none */
function stepFile(step) {
  const kind = stepKind(step);
  if (!["file", "write"].includes(kind)) return "";
  const first = String(step.detail || "").split(", ")[0];
  const name = first.split(/[\\/]/).pop();
  if (/^[\p{L}\p{N}_ .()-]{1,90}\.[a-z0-9]{1,8}$/iu.test(name)) return name;
  return step.tool?.startsWith("documents__make") && first.length <= 90 ? first : "";
}

/* The pages a search found, by their site; the title is in the tip */
function sourceChips(step) {
  const pages = [];
  for (const source of step.sources || []) {
    let url;
    try { url = new URL(source.url); } catch { continue; }
    if (["http:", "https:"].includes(url.protocol) && !url.username && !url.password) pages.push({ url, title: source.title });
  }
  if (!pages.length) return null;
  const box = make("div", "step-sources");
  box.append(...pages.map(({ url, title }, index) => {
    const host = url.hostname.replace(/^www\./, "");
    const chip = make("button", "step-source");
    chip.type = "button";
    chip.title = [title, url.href].filter(Boolean).join("\n");
    chip.hidden = index >= CHIPS_SHOWN;
    chip.append(make("i", "", host[0].toUpperCase()), make("b", "", host));
    chip.onclick = () => window.pywebview.api.open_link(url.href);
    return chip;
  }));
  if (pages.length > CHIPS_SHOWN) {
    const more = make("button", "step-more", `${pages.length - CHIPS_SHOWN} more`);
    more.type = "button";
    more.onclick = () => {
      for (const chip of box.children) chip.hidden = false;
      more.remove();
      box.children[CHIPS_SHOWN].focus();
    };
    box.append(more);
  }
  return box;
}

/* What is being written right now, by job ("now" for the conversation) */
const beingWritten = new Map();

function onDraft(job, draft) {
  let page = beingWritten.get(job);
  if (!draft) {
    // The step itself follows in a moment: until then the page stays, so nothing jumps.
    if (page) page.leaves ||= setTimeout(() => endDraft(job), 1500);
    return;
  }
  if (!page) {
    page = { card: make("section", "draft-page"), name: make("span", "ink-file"), count: make("small"), words: make("b"), paper: make("div", "draft-paper"), seen: 0 };
    const head = make("div", "draft-head");
    head.append(make("i", "work-dot"), page.words, page.name, page.count);
    page.card.append(head, page.paper);
    page.card.setAttribute("aria-label", "What Jarvis is writing");
    beingWritten.set(job, page);
  }
  clearTimeout(page.leaves);
  page.leaves = 0;
  page.draft = draft;
  page.words.textContent = stepWords({ title: draft.title, status: "running" });
  page.name.textContent = draft.name;
  page.name.hidden = !draft.name;
  page.count.textContent = some(draft.words, "word", "words");
  page.card.classList.toggle("code", /drawing|^coding__/.test(draft.tool));
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches || document.body.dataset.motion === "still";
  if (still) page.seen = draft.chars;
  page.timer ||= setInterval(() => typeOn(page), TYPED_EVERY_MS);
  typeOn(page);
  if (job === "now" && !page.card.isConnected) addToChat(page.card);
  if (job !== "now") document.dispatchEvent(new CustomEvent("draft-changed", { detail: job }));
}

/* A new look comes four times a second; in between the words keep coming, so it reads like writing. */
function typeOn(page) {
  const { text, chars } = page.draft;
  const before = chars - text.length; // only the end of a long text is here
  page.seen = Math.min(chars, Math.max(page.seen, before) + Math.max(2, Math.ceil((chars - Math.max(page.seen, before)) / 6)));
  const shown = text.slice(0, page.seen - before);
  if (shown === page.shown) return;
  page.shown = shown;
  const lines = shown.split("\n").filter((line) => line.trim()).slice(-PAGE_LINES).map((line) => {
    const heading = /^#{1,6}\s+/.test(line);
    const clean = line.replace(/^#{1,6}\s+/, "").replace(/^\s*[-*]\s+/, "• ").replace(/\*\*/g, "");
    return make("p", heading ? "draft-title" : "", clean);
  });
  lines.at(-1)?.append(make("i", "draft-caret"));
  page.paper.replaceChildren(...lines);
}

function endDraft(job) {
  const page = beingWritten.get(job);
  if (!page) return;
  clearInterval(page.timer);
  clearTimeout(page.leaves);
  page.card.remove();
  beingWritten.delete(job);
}

/* Only for the conversation: a background task shows its files in its own tabs. */
function showMade(file) {
  if (!works.now?.steps.some((step) => step.status === "running" && step.tool?.startsWith("documents__make"))) return;
  addToChat(madeCard(file));
  currentReply = null;
}

/* The file Jarvis just made, under the steps: a click opens it, the mouse over it shows what is in it */
function madeCard(file) {
  const ending = file.name.split(".").pop().toLowerCase();
  const card = make("button", "made-card");
  card.type = "button";
  const words = make("span", "made-words");
  words.append(make("b", "", file.name), make("small", "", FILE_KINDS[ending] || ending.toUpperCase()));
  card.append(make("i", `made-kind ${ending}`, ending === "docx" ? "W" : ending === "xlsx" ? "X" : ending === "pptx" ? "P" : ending.toUpperCase().slice(0, 3)),
    words, make("span", "made-open", "Open"));
  card.addEventListener("click", async () => {
    const problem = await window.pywebview.api.open_made_file(file.id);
    if (problem) showBanner(problem);
  });
  showOnHover(card, `made-${file.id}-${file.made}`, () => window.pywebview.api.file_preview(file.id));
  return card;
}
