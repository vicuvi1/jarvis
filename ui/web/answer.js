/* Draws an answer: the sentence Jarvis says, and under it the written part, which is Markdown
   (headings, lists, tables, code, quotes, links, bold) and diagrams. */

const WRITTEN_STARTS = /(?:^|\n)[ \t]*(?:-{3,}[ \t]*(?:\n|$)|(?=\||#{1,6} |```|[-*•] |\d{1,2}\. ))/;
const TABLE_LINE = /^\s*\|.*\|\s*$/;
const TABLE_RULE = /^\s*\|[\s:|-]+\|\s*$/;
const LIST_ITEM = /^(\s*)(?:[-*•]|(\d+)\.)\s+(.*)$/;
const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s<>"]*[^\s<>".,;:!?)\]])/;

/* The same rule as core/replies.py: spoken first, then a line with --- and the written part. */
function splitReply(text) {
  const start = text.match(WRITTEN_STARTS);
  if (!start) return { spoken: text, written: "" };
  return { spoken: text.slice(0, start.index), written: text.slice(start.index + start[0].length) };
}

/* The last line of a written part can offer next steps: "Next: Book it | Compare hotels". The
   same rule as in core/replies.py. The window makes buttons of them (chat.js). */
const NEXT_STEPS = /\n+[ \t]*Next: *([^\n]+?)[ \t]*\s*$/;

function plainReply(text) {
  return splitReply(text).written.trim() ? text.replace(NEXT_STEPS, "") : text;
}

function renderReply(box, text) {
  const steps = splitReply(text).written.trim() ? text.match(NEXT_STEPS) : null;
  const { spoken, written } = splitReply(steps ? text.slice(0, steps.index) : text);
  box.replaceChildren();
  if (spoken.trim()) box.append(markdown(make("div", "spoken"), spoken));
  if (written.trim()) box.append(markdown(make("div", "written"), written));
  box.classList.toggle("has-written", Boolean(written.trim()));
  if (!steps || typeof askNextStep !== "function") return;
  const row = make("div", "next-steps");
  row.append(...steps[1].split("|").map((step) => step.trim()).filter(Boolean).slice(0, 3).map((step) => {
    const button = make("button", "idea", step);
    button.type = "button";
    button.addEventListener("click", () => askNextStep(step));
    return button;
  }));
  box.append(row);
}

function markdown(box, text) {
  const lines = text.split("\n");
  let lists = [];
  let paragraph = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) {
      paragraph = null;
      continue;
    }
    const item = line.match(LIST_ITEM);
    if (item) {
      addListItem(box, lists, item);
      paragraph = null;
      continue;
    }
    if (line.trim().startsWith("```")) {
      const language = line.trim().slice(3).trim().toLowerCase();
      const code = [];
      while (++i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i]);
      const inside = line.length - line.trimStart().length;
      const indented = /^\s/.test(line) && lists.length;
      (indented ? lists.at(-1).node.lastElementChild : box).append(block(language, code.map((one) => one.replace(new RegExp(`^\\s{0,${inside}}`), "")).join("\n")));
      if (!indented) lists = [];
      paragraph = null;
      continue;
    }
    if (/^\s/.test(line) && lists.length) {
      lists.at(-1).node.lastElementChild.append(addInline(make("p"), line.trim()));
      continue;
    }
    lists = [];
    if (TABLE_LINE.test(line) && TABLE_RULE.test(lines[i + 1] || "")) {
      const rows = [line];
      for (i += 2; i < lines.length && TABLE_LINE.test(lines[i]); i++) rows.push(lines[i]);
      i--;
      box.append(table(rows));
      paragraph = null;
      continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    const quote = line.match(/^>\s?(.*)$/);
    if (heading) box.append(addInline(make("h4"), heading[2].replace(/\*\*/g, "")));
    else if (quote) box.append(addInline(make("blockquote"), quote[1]));
    else if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) box.append(make("hr"));
    else if (paragraph) addInline(paragraph, `\n${line}`);
    else box.append(paragraph = addInline(make("p"), line));
    if (heading || quote) paragraph = null;
  }
  return box;
}

/* lists: the open lists, from the outer one to the innermost, with how far each is indented. */
function addListItem(box, lists, [, space, number, text]) {
  const indent = space.replace(/\t/g, "    ").length;
  while (lists.length > 1 && indent < lists.at(-1).indent) lists.pop();
  const tag = number ? "ol" : "ul";
  const deeper = lists.length && indent >= lists.at(-1).indent + 2;
  if (!lists.length || deeper || lists.at(-1).node.localName !== tag) {
    const node = make(tag);
    if (number) node.start = Number(number);
    if (lists.length && !deeper) lists.pop();
    (lists.length ? lists.at(-1).node.lastElementChild : box).append(node);
    lists.push({ node, indent });
  }
  const done = text.match(/^\[([ xX])\]\s+(.*)$/);
  const li = addInline(make("li", done ? `box${done[1] === " " ? "" : " done"}` : ""), done ? done[2] : text);
  lists.at(-1).node.append(li);
}

function block(language, code) {
  const arrows = language === "diagram" ? diagramArrows(code) : [];
  return arrows.length ? diagram(arrows) : codeBlock(code, language);
}

function copyButton(getText) {
  const button = make("button", "copy-code", "Copy");
  button.type = "button";
  button.addEventListener("click", async () => {
    const text = String(getText() || "");
    try {
      if (window.pywebview?.api?.copy_text) await window.pywebview.api.copy_text(text);
      else if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy"; }, 1400);
    } catch {
      button.textContent = "Copy failed";
      setTimeout(() => { button.textContent = "Copy"; }, 1400);
    }
  });
  return button;
}

function codeBlock(code, language = "") {
  const node = make("div", "code-block");
  const head = make("div", "code-head");
  head.append(make("span", "", language || "text"), copyButton(() => code));
  node.append(head, make("pre", "", code));
  return node;
}

function table(rows) {
  const node = make("table");
  rows.forEach((row, index) => {
    const tr = make("tr");
    const cells = row.trim().slice(1, -1).split(/(?<!\\)\|/);
    tr.append(...cells.map((cell) => addInline(make(index ? "td" : "th"), cell.trim().replace(/\\\|/g, "|"))));
    node.append(tr);
  });
  const scroller = make("div", "table");
  scroller.append(node);
  return scroller;
}

/* Opens in the browser. The real address is in the tooltip. */
function link(text, url) {
  const node = make("a", "", text);
  node.href = url;
  node.title = url;
  node.addEventListener("click", (event) => {
    event.preventDefault();
    window.pywebview.api.open_link(url);
  });
  return node;
}

function addInline(node, text) {
  for (const part of text.split(INLINE)) {
    const named = part.match(/^\[([^\]]+)\]\((https?:[^)]+)\)$/);
    if (named) node.append(link(named[1], named[2]));
    else if (/^https?:\/\//.test(part)) node.append(link(part, part));
    else if (/^\*\*[^*]+\*\*$/.test(part)) node.append(addInline(make("strong"), part.slice(2, -2)));
    else if (/^`[^`]+`$/.test(part)) node.append(make("code", "", part.slice(1, -1)));
    else if (/^\*[^*\s][^*]*\*$/.test(part)) node.append(make("em", "", part.slice(1, -1)));
    else if (part) node.append(part);
  }
  return node;
}

/* Diagrams: one arrow on each line, "Kettle -> Cup: hot water". */

const BOX = { width: 158, height: 54, beside: 26, below: 56 };

/* [{from, to, label}]. Lines that aren't arrows are left out; two between the same boxes
   become one. */
function diagramArrows(code) {
  const arrows = [];
  for (const line of code.split("\n")) {
    const names = line.split(/\s*[-=–]+>\s*|\s*→\s*/).map((name) => name.trim());
    if (names.length < 2 || names.some((name) => !name)) continue;
    const [, last, label] = names.at(-1).match(/^(.*?)(?::\s+(.*))?$/);
    names[names.length - 1] = last;
    for (let i = 1; i < names.length; i++) {
      const [from, to] = [names[i - 1], names[i]];
      const words = i === names.length - 1 ? label || "" : "";
      const same = arrows.find((arrow) => arrow.from === from && arrow.to === to);
      if (same) same.label = [same.label, words].filter(Boolean).join(", ");
      else arrows.push({ from, to, label: words });
    }
  }
  return arrows;
}

/* Each box goes one row below the lowest box that points to it. An arrow that goes back up
   (a loop) doesn't count for that. */
function diagramRows(arrows) {
  const names = [...new Set(arrows.flatMap(({ from, to }) => [from, to]))];
  const row = new Map();
  const place = (name, depth, above) => {
    if (above.includes(name) || (row.get(name) ?? -1) >= depth) return;
    row.set(name, depth);
    for (const { from, to } of arrows) if (from === name) place(to, depth + 1, [...above, name]);
  };
  const starts = names.filter((name) => !arrows.some(({ from, to }) => to === name && from !== name));
  for (const name of starts.length ? starts : names.slice(0, 1)) place(name, 0, []);
  for (const name of names) if (!row.has(name)) place(name, 0, []);
  const rows = [];
  for (const name of names) (rows[row.get(name)] ||= []).push(name);
  return rows;
}

function diagram(arrows) {
  const rows = diagramRows(arrows);
  const sideways = rows.length <= 4 && rows.every((row) => row.length === 1);
  const widest = Math.max(...rows.map((row) => row.length));
  const step = BOX.width + BOX.beside;
  const across = sideways ? rows.length * (BOX.width + BOX.below) - BOX.below : widest * step - BOX.beside;
  const down = sideways ? BOX.height : rows.length * (BOX.height + BOX.below) - BOX.below;
  const at = new Map();
  rows.forEach((row, level) => row.forEach((name, index) => at.set(name, sideways
    ? { x: level * (BOX.width + BOX.below), y: 0, level }
    : { x: (across - (row.length * step - BOX.beside)) / 2 + index * step, y: level * (BOX.height + BOX.below), level })));

  const drawn = arrows.filter(({ from, to }) => from !== to);
  const around = drawn.filter(({ from, to }) => at.get(to).level - at.get(from).level !== 1).length;
  const side = sideways ? 0 : around && 34 + around * 16;
  const under = sideways ? around && 24 + around * 16 : 0;
  const svg = svgNode("svg", { viewBox: `-3 -3 ${across + side + 6} ${down + under + 6}`, role: "img",
    "aria-label": arrows.map(({ from, to, label }) => `${from} to ${to}${label && `: ${label}`}`).join(". ") });
  svg.style.width = `${across + side + 6}px`;
  let outside = 0;
  for (const { from, to, label } of drawn) {
    const a = at.get(from);
    const b = at.get(to);
    let path, middle;
    if (b.level - a.level === 1 && sideways) {
      const y = BOX.height / 2;
      path = `M${a.x + BOX.width} ${y}H${b.x - 7}`;
      middle = [(a.x + BOX.width + b.x) / 2, y - 8];
    } else if (b.level - a.level === 1) {
      const [x1, y1, x2, y2] = [a.x + BOX.width / 2, a.y + BOX.height, b.x + BOX.width / 2, b.y - 7];
      path = `M${x1} ${y1}C${x1} ${y1 + 26} ${x2} ${y2 - 26} ${x2} ${y2}`;
      middle = [(x1 + x2 * 2) / 3, y1 + BOX.below * 0.6];
    } else if (sideways) {
      const low = BOX.height + 18 + outside++ * 16;
      const [x1, x2] = [a.x + BOX.width / 2, b.x + BOX.width / 2];
      path = `M${x1} ${BOX.height}V${low}H${x2}V${BOX.height + 7}`;
      middle = [(x1 + x2) / 2, low - 5];
    } else {
      const far = across + 18 + outside++ * 16;
      const [y1, y2] = [a.y + BOX.height / 2, b.y + BOX.height / 2];
      path = `M${a.x + BOX.width} ${y1}H${far}V${y2}H${b.x + BOX.width + 7}`;
      middle = [far, (y1 + y2) / 2];
    }
    svg.append(svgNode("path", { class: "arrow", d: path }), arrowHead(path, b, a, sideways));
    if (label) {
      const text = svgNode("text", { x: middle[0], y: middle[1] });
      text.textContent = label;
      svg.append(text);
    }
  }
  for (const [name, { x, y }] of at) {
    const holder = svgNode("foreignObject", { x, y, width: BOX.width, height: BOX.height });
    const box = make("div", "diagram-box", name);
    box.title = name;
    holder.append(box);
    svg.append(holder);
  }
  const node = make("div", "diagram");
  node.append(svg);
  return node;
}

/* A small triangle where the arrow ends: it points down, right, up or left. */
function arrowHead(path, to, from, sideways) {
  const next = to.level - from.level === 1;
  let turn, x, y;
  if (sideways) [turn, x, y] = next ? [0, to.x, BOX.height / 2] : [270, to.x + BOX.width / 2, BOX.height];
  else [turn, x, y] = next ? [90, to.x + BOX.width / 2, to.y] : [180, to.x + BOX.width, to.y + BOX.height / 2];
  return svgNode("path", { class: "arrow-head", d: "M-9 -5L-1 0L-9 5Z", transform: `translate(${x} ${y}) rotate(${turn})` });
}

function svgNode(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}
