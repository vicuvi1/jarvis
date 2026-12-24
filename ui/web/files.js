/* The files of a task, in the panel on the right. A Word or text file is a page you can work on:
   click a line to change it or to tell Jarvis about it. What Jarvis would like to change stands in
   the page as the old and the new words, and nothing in the file changes until you press Keep.
   The Python side is plugins/documents/lines.py; the page only knows files by their id. */

let fileShown = null; // {id, name}
let fileLines = [];
let lineOpen = null; // the number of the line you are editing
let aboutText = "";

function closeFile() {
  fileShown = null;
  lineOpen = null;
  $("desk-file").replaceChildren();
}

async function showFile(file) {
  if (fileShown?.id === file.id && lineOpen !== null) return; // never take away what you are typing
  fileShown = file;
  const found = await window.pywebview.api.file("read", file.id);
  if (fileShown?.id !== file.id || lineOpen !== null) return;
  drawFile(found || { kind: "none", error: "That file isn't there any more." });
}

function drawFile(found) {
  const box = $("desk-file");
  const looks = JSON.stringify(found);
  if (box.dataset.shows === looks && box.childElementCount && lineOpen === null) return;
  box.dataset.shows = looks;
  fileLines = found.lines || [];
  const changes = found.changes || [];
  const place = box.querySelector(".file-body")?.scrollTop || 0;
  const bar = make("div", "file-bar");
  const editable = Boolean(found.lines);
  bar.append(make("span", "", found.error || (changes.length ? `${some(changes.length, "change", "changes")} to check. ` : "") + (editable ? "Click a line to edit it." : "")));
  if (changes.length) bar.append(smallButton("Undo", () => fileDo("undo_all")), keepButton("Keep", () => fileDo("keep_all")));
  else {
    if (found.can_undo) bar.append(smallButton("Undo", () => fileDo("take_back")));
    bar.append(smallButton("Open", openShownFile));
  }
  const body = make("div", "file-body");
  if (editable) body.append(filePage(changes));
  else if (found.kind === "table") body.append(fileTable(found.rows));
  else if (previewContent(found)) body.append(previewContent(found));
  else body.append(make("p", "note", found.error ? "" : "This kind of file opens in its own app."));
  if (body.firstElementChild?.matches("video")) body.firstElementChild.controls = true;
  box.replaceChildren(bar, body);
  body.scrollTop = place;
}

function keepButton(text, action) {
  const button = make("button", "keep", text);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

/* The lines, each change of Jarvis right where it belongs */
function filePage(changes) {
  const page = make("div", "file-page");
  fileLines.forEach((line, at) => {
    const change = changes.find((one) => one.line === at);
    if (change) return void page.append(changeCard(change));
    if (lineOpen === at) return void page.append(lineEditor(line, at));
    if (line.kind === "fixed") return void page.append(make("div", "file-line fixed", line.text)); // a table row or a link: only to read
    const row = make("button", `file-line ${line.kind}`, line.text || " ");
    row.type = "button";
    row.dataset.line = at;
    row.addEventListener("click", () => editLine(at));
    page.append(row);
  });
  return page;
}

function changeCard(change) {
  const card = make("div", "file-change");
  card.append(make("del", "", change.old), make("ins", "", change.new));
  const end = make("div", "change-end");
  end.append(make("span", "", change.why || ""), smallButton("Undo", () => fileDo("undo", change.id)), keepButton("Keep", () => fileDo("keep", change.id)));
  card.append(end);
  return card;
}

function editLine(at) {
  lineOpen = at;
  drawFile({ ...JSON.parse($("desk-file").dataset.shows), editing: at });
  const area = $("desk-file").querySelector("textarea");
  area.focus();
  area.setSelectionRange(area.value.length, area.value.length);
}

function lineEditor(line, at) {
  const box = make("div", "line-edit");
  const area = make("textarea", "");
  area.value = line.text;
  area.setAttribute("aria-label", "Change this line");
  const close = () => {
    lineOpen = null;
    showFile(fileShown);
  };
  const save = async () => {
    const text = area.value.trim();
    lineOpen = null;
    if (text === line.text) return close();
    await fileDo("write", at, line.text, text);
  };
  area.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      save();
    }
  });
  const end = make("div", "change-end");
  const tell = smallButton("Tell Jarvis about it", () => {
    aboutLine(line.text);
    close();
    $("desk-input").focus();
  });
  end.append(tell, make("span", ""), smallButton("Cancel", close), keepButton("Save", save));
  box.append(area, end);
  return box;
}

function fileTable(rows) {
  const table = make("table", "file-table");
  table.append(...rows.map((row, at) => {
    const line = make("tr");
    line.append(...row.map((cell) => make(at ? "td" : "th", "", cell)));
    return line;
  }));
  const box = make("div", "table");
  box.append(table);
  return box;
}

/* One action on the open file. The answer is the file as it is now, with what went wrong. */
async function fileDo(action, ...args) {
  const file = fileShown;
  const found = await window.pywebview.api.file(action, file.id, ...args);
  if (fileShown?.id !== file.id) return;
  if (found?.problem) $("desk-error").textContent = found.problem;
  drawFile(found);
}

async function openShownFile() {
  const problem = await window.pywebview.api.open_made_file(fileShown.id);
  if (problem) $("desk-error").textContent = problem;
}

/* The line you point at goes along with your next message to the task. */
function aboutLine(text) {
  aboutText = text || "";
  $("desk-about").hidden = !aboutText;
  $("desk-about").querySelector(".cut").textContent = `About: ${aboutText}`;
}

const withLine = (text) => (aboutText ? `In “${fileShown?.name}”, the line “${aboutText}”: ${text}` : text);

$("desk-about").querySelector("button").addEventListener("click", () => aboutLine(null));
