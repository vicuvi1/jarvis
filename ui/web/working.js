/* What Jarvis makes, while it makes it: a page that fills while Claude writes it, and the finished file. Used by
   the conversation (app.js) and an open task (desk.js); the steps themselves are in steps.js. */

const FILE_KINDS = { docx: "Word document", pdf: "PDF", xlsx: "Spreadsheet", pptx: "Slides", svg: "Drawing", png: "Picture", md: "Text", txt: "Text", csv: "Table" };
const TYPED_EVERY_MS = 40;
const PAGE_LINES = 9;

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
