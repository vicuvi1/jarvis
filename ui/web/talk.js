/* The talk log: every turn in a table. The rows, filters and counts come from core/talk_log.py
   through talk(action, ...); this file only draws them and says what the user clicked. */

const HOW = { key: "Talk key", voice: "Voice", typed: "Typed", button: "Confirmation button", phone: "Phone", jarvis: "Jarvis on its own" };
const ACTION_STATUS = {
  ok: "done", error: "failed", running: "didn't finish", "asked for a yes": "asked you first",
};
/* key: [title, width, has a filter menu, shown at first] */
const TALK_COLUMNS = {
  time: ["Time", "68px", false, true], you: ["You", "minmax(180px, 2fr)", false, true],
  jarvis: ["Jarvis", "minmax(160px, 2.4fr)", false, true], by: ["Answered by", "128px", true, true],
  speed: ["Speed", "132px", false, true], cost: ["Cost", "62px", false, true],
  problem: ["Problem", "minmax(90px, 150px)", true, true],
  next: ["Next step", "minmax(130px, 1.4fr)", false, true], mark: ["Mark", "76px", false, true], note: ["Your note", "minmax(120px, 1.2fr)", false, true], how: ["How", "84px", true, false],
  plugin: ["Plugin", "96px", true, false], mic: ["Microphone", "130px", false, false],
};
/* These make room when the table is narrow, unless the user chose the columns: the details show them too. */
const TALK_SPARE = ["next", "mark", "note"];
const BIGGEST_FIRST = ["speed", "cost", "mark"]; // what a first click on these titles shows
const TALK_FLAGS = {
  open: "Open mistakes", wrong: "Went wrong", slow: "Slow", tool: "Used a tool", yes: "Asked for a yes", recording: "Has a recording",
  typed: "Typed", starred: "Starred", note: "With your mark",
};
const SPEED_SCALE_MS = 3000;
const TALK_PAGE = 100; // how many more turns each time
const SLOW_MS = 2500;
const STRIP_DAYS = 35;

const talk = (action, ...args) => window.pywebview.api.talk(action, ...args);
let talkQuery = {};
let talkRows = [];
let talkInfo = {};
let talkTitles = {};
let talkLook = { columns: null, grouped: false, views: [] };
let talkMore = false;
let talkAsked = 0;
let talkChosen = null;
let talkOpenGroups = new Set();
let talkTimer = 0;
const talkPicked = new Set();
let talkSound = null; // {id, player}
const talkDrafts = new Map(); // turn id -> words the user typed for it but did not teach yet

const talkOpen = () => !$("talk-log").hidden;
const shownColumns = () => (talkLook.columns || Object.keys(TALK_COLUMNS).filter((key) => TALK_COLUMNS[key][3]))
  .filter((key) => TALK_COLUMNS[key]);
const talkTurn = (id) => talkRows.find((turn) => turn.id === id);
const saidIn = (turn) => (turn.text_kept === 0 ? "(words not kept)" : turn.text || "(no words understood)");
/* Turns that were no request of their own (NOBODY in core/talk_log.py: the same words) */
const WHO = { joined: "part of the next sentence", echo: "ignored: my own voice", noise: "ignored: only a noise", phone: "done by your phone" };
const isInstant = (turn) => (turn.answered_by || "").startsWith("instant") || ["stop", "quiet", "backchannel"].includes(turn.answered_by);
const costOf = (turn) => (turn.dollars != null ? `$${turn.dollars.toFixed(turn.dollars < 0.01 ? 4 : 3)}` : isInstant(turn) ? "free" : "–");
const dayOf = (ts) => {
  const date = new Date(ts * 1000);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
};
const dateOfDay = (day) => new Date(`${day}T12:00:00`);

function talkNote(text, ...buttons) {
  $("talk-note").replaceChildren(text, ...buttons.flatMap((button) => [" ", button]));
}

/* find: {text, ts} of a message in the chat, to open its turn */
async function openTalkLog(find = null) {
  $("questions-note").textContent = $("mistakes-note").textContent = "";
  talkNote("");
  openPanel("talk-log");
  showTalkTab("turns");
  window.pywebview.api.talk_log().then((data) => data && showTalkLog(data)).catch(console.warn);
  const id = find?.text ? await talk("find", find.text, find.ts) : null;
  if (find?.text && !id) talkNote("That message isn't in the talk log any more.");
  if (id) {
    talkQuery = { day: dayOf(find.ts) };
    $("talk-find").value = "";
  }
  await loadTalk();
  loadSection($("questions-body"), () => window.pywebview.api.questions(), (questions) => renderQuestions(questions || [])); // the table comes first
  while (id && !talkTurn(id) && talkMore && await loadMoreTalk());
  if (id && talkTurn(id)) chooseTurn(id);
  $("turns").focus({ preventScroll: true });
}

function showTalkTab(name) {
  for (const tab of document.querySelectorAll("[data-talk]")) tab.setAttribute("aria-selected", tab.dataset.talk === name);
  for (const view of document.querySelectorAll("[data-talk-view]")) view.hidden = view.dataset.talkView !== name;
  if (name === "words") loadSection($("talk-words-body"), () => talk("words"), renderWrongWords);
  if (name === "insights") loadSection($("talk-insights-body"), () => talk("insights"), renderInsights);
}

function countOnTab(name, count) {
  document.querySelector(`[data-talk="${name}"] b`).textContent = count || "";
}

/* Loading: the first page brings the counts, scrolling down brings older turns */

/* keep: the same rows again, in the same place, with fresh counts (after changing many of them) */
async function loadTalk(keep = false) {
  talkAsked += 1;
  const query = keep ? { ...talkQuery, size: talkRows.length } : talkQuery;
  await loadSection($("talk-split"), () => talk("page", query), (answer) => showTalkPage(answer, keep), { what: "The talk log" });
}

function showTalkPage(answer, keep) {
  talkRows = answer.turns;
  talkMore = answer.more;
  talkInfo = answer;
  talkTitles = answer.titles || {};
  talkLook = { ...talkLook, ...(answer.look || {}) };
  countOnTab("turns", answer.total);
  countOnTab("mistakes", answer.open);
  renderTalkWeek(answer.week);
  $("talk-instead").textContent = Object.entries(answer.words || {}).filter(([word, instead]) => !instead.includes(word))
    .map(([word, instead]) => `Nothing says “${word}”. Showing ${instead.map((one) => `“${one}”`).join(", ")}.`).join(" ");
  renderTalkFilters();
  renderProblemKinds();
  renderTalkTable();
  if (!keep) $("turns").scrollTop = 0;
  if (talkChosen && !talkTurn(talkChosen)) chooseTurn(null);
  else if (keep && !$("talk-detail").hidden) renderTalkDetail(talkTurn(talkChosen));
}

/* True once older turns are in the table */
async function loadMoreTalk() {
  if (!talkMore || !talkRows.length) return false;
  const asked = talkAsked;
  talkMore = false;
  // A change can move a row of a sorted list, so that one is read again from the top.
  const sorted = Boolean(talkQuery.sort);
  let answer;
  try {
    answer = await talk("page", { ...talkQuery, ...(sorted ? { size: talkRows.length + TALK_PAGE } : { after: talkRows.at(-1).id }) });
  } catch (error) {
    console.warn(error);
    talkMore = asked === talkAsked;
    talkNote("Older turns didn't load.", smallButton("Try again", loadMoreTalk));
    return false;
  }
  if (asked !== talkAsked) return false;
  talkRows = sorted ? answer.turns : [...talkRows, ...answer.turns];
  talkMore = answer.more;
  Object.assign(talkTitles, answer.titles);
  talkLines = linesOfTable();
  drawLines();
  if (talkChosen && !talkTurn(talkChosen)) chooseTurn(null);
  return true;
}

/* A turn just ended: show it, unless the user is reading further down or typing. */
function talkLogChanged() {
  clearTimeout(talkTimer);
  talkTimer = setTimeout(() => {
    const busy = document.activeElement?.closest("#talk-log :is(input, textarea)") || talkPicked.size || talkSound;
    if (talkOpen() && !busy && !talkQuery.day && $("turns").scrollTop < 40) loadTalk();
  }, 1200);
}

function setTalkQuery(changes) {
  talkQuery = { ...talkQuery, ...changes };
  loadTalk();
}

function toggleIn(list, value) {
  return list?.includes(value) ? list.filter((one) => one !== value) : [...(list || []), value];
}

const percent = (share) => `${Math.round(share * 100)}%`;

function renderTalkWeek(week) {
  const parts = [make("b", "", String(week.turns)), week.turns === 1 ? " turn this week" : " turns this week"];
  if (week.misheard != null) {
    parts.push(" · ", make("b", "", percent(week.misheard)), " heard wrong");
    if (week.misheard_before != null) parts.push(` (${percent(week.misheard_before)} the week before)`);
  }
  if (week.voice_ms != null) parts.push(" · half of the answers started within ", make("b", "", `${(week.voice_ms / 1000).toFixed(1)} s`));
  $("talk-week").replaceChildren(...parts);
}

/* Filters */

function renderTalkFilters() {
  const chosen = talkQuery.flags || [];
  const chips = Object.entries(TALK_FLAGS).filter(([key]) => talkInfo.flags[key] || chosen.includes(key))
    .map(([key, title]) => filterButton(`${title} ${talkInfo.flags[key]}`, chosen.includes(key),
      () => setTalkQuery({ flags: toggleIn(chosen, key) })));
  const narrowed = Object.entries(talkQuery).some(([key, value]) => !["sort", "down"].includes(key) && (Array.isArray(value) ? value.length : value));
  chips.unshift(filterButton(`Everything ${talkInfo.total}`, !narrowed, clearTalkQuery));
  if (talkQuery.day) {
    chips.push(filterButton(`From ${dayLabel(dateOfDay(talkQuery.day))} ×`, true, () => setTalkQuery({ day: null })));
  }
  $("talk-flags").replaceChildren(...chips);
  $("talk-views").replaceChildren(...talkLook.views.map((view) => {
    const chip = make("span", "talk-view-chip");
    chip.append(filterButton(view.name, JSON.stringify(view.query) === JSON.stringify(cleanQuery()), () => {
      talkQuery = structuredClone(view.query);
      talkLook.columns = view.columns;
      $("talk-find").value = talkQuery.text || "";
      saveLook().then(loadTalk);
    }), crossButton(`Delete the view ${view.name}`, () => {
      talkLook.views = talkLook.views.filter((one) => one !== view);
      saveLook().then(renderTalkFilters);
    }));
    return chip;
  }));
  $("talk-group").setAttribute("aria-pressed", talkLook.grouped);
  renderTalkStrip();
}

function clearTalkQuery() {
  talkQuery = {};
  $("talk-find").value = $("talk-day").value = "";
  loadTalk();
}

/* What is really set, without empty parts and the day: what a saved view keeps */
function cleanQuery() {
  return Object.fromEntries(Object.entries(talkQuery).filter(([key, value]) =>
    key !== "day" && (Array.isArray(value) ? value.length : value)));
}

const saveLook = () => talk("save_look", talkLook);

function renderTalkStrip() {
  const bars = [];
  const day = new Date();
  day.setHours(12, 0, 0, 0);
  const counts = talkInfo.days;
  const most = Math.max(1, ...Object.values(counts).map((one) => one.turns));
  for (let back = STRIP_DAYS - 1; back >= 0; back--) {
    const date = new Date(day);
    date.setDate(day.getDate() - back);
    const key = dayOf(date / 1000);
    const one = counts[key] || { turns: 0, bad: 0 };
    const bar = make("button");
    bar.type = "button";
    bar.title = `${dayLabel(date)}: ${some(one.turns, "turn", "turns")}${one.bad ? `, ${one.bad} went wrong` : ""}`;
    bar.setAttribute("aria-label", bar.title);
    if (key === talkQuery.day) bar.setAttribute("aria-current", "date");
    const good = make("i"), bad = make("i", "bad");
    good.style.height = `${Math.max(one.turns ? 3 : 1, (one.turns - one.bad) / most * 30)}px`;
    bad.style.height = `${one.bad / most * 30}px`;
    bar.append(good, bad);
    bar.disabled = !one.turns;
    bar.addEventListener("click", () => setTalkQuery({ day: key }));
    bars.push(bar);
  }
  $("talk-strip").replaceChildren(...bars);
}

function openMenu(menu, button) {
  menu.showPopover({ source: button });
  const box = button.getBoundingClientRect();
  const below = box.bottom + 6 + menu.offsetHeight < innerHeight;
  menu.style.top = `${Math.max(12, below ? box.bottom + 6 : box.top - menu.offsetHeight - 6)}px`;
  menu.style.left = `${Math.max(12, Math.min(box.left, innerWidth - menu.offsetWidth - 12))}px`;
}

function tickLine(text, count, checked, change) {
  const label = make("label");
  const box = make("input");
  box.type = "checkbox";
  box.checked = checked;
  box.addEventListener("change", () => change(box.checked));
  label.append(box, make("span", "", text), make("span", "", count));
  return label;
}

function openColumnMenu(column, button) {
  const fill = () => {
    const chosen = talkQuery[column] || [];
    const lines = talkInfo.menus[column].map(([value, count]) => tickLine(value, String(count), chosen.includes(value), async () => {
      talkQuery = { ...talkQuery, [column]: toggleIn(chosen, value) };
      await loadTalk();
      fill();
    }));
    $("talk-menu").replaceChildren(...(lines.length ? lines : [make("p", "note", "Nothing to choose from.")]));
    if (chosen.length) {
      const all = make("button", "talk-choice", "Show all");
      all.type = "button";
      all.addEventListener("click", () => { $("talk-menu").hidePopover(); setTalkQuery({ [column]: [] }); });
      $("talk-menu").prepend(all);
    }
  };
  fill();
  openMenu($("talk-menu"), button);
}

function renderColumnChoice() {
  const shown = shownColumns();
  const order = [...shown, ...Object.keys(TALK_COLUMNS).filter((key) => !shown.includes(key))];
  const change = async (columns) => {
    talkLook.columns = columns;
    renderTalkTable();
    renderColumnChoice();
    await saveLook();
  };
  $("talk-columns").replaceChildren(...order.map((key) => {
    const line = make("div", "talk-column");
    const place = shown.indexOf(key);
    line.append(tickLine(TALK_COLUMNS[key][0], "", place >= 0, (on) => change(on ? [...shown, key] : shown.filter((one) => one !== key))));
    if (place >= 0) {
      for (const [sign, step, name] of [["↑", -1, "earlier"], ["↓", 1, "later"]]) {
        const button = make("button", "", sign);
        button.type = "button";
        button.setAttribute("aria-label", `Move ${TALK_COLUMNS[key][0]} ${name}`);
        button.disabled = !shown[place + step];
        button.addEventListener("click", () => {
          const moved = shown.filter((one) => one !== key);
          moved.splice(place + step, 0, key);
          change(moved);
        });
        line.append(button);
      }
    }
    return line;
  }));
}

/* The table */

/* Only the lines near the screen are drawn, so the table stays quick however many turns are open.
   talkLines has every line (a day, a conversation, a turn) with its place; talkDrawn has the drawn
   ones. The heights are the ones in talk.css. */
const LINE_HEIGHT = { day: 38, conversation: 32, turn: 32, empty: 90 };
const SPARE_PX = 600; // drawn above and below the screen, so that scrolling never shows a gap
let talkLines = [];
const talkDrawn = new Map(); // key of a line -> its node

const sortedMixed = () => Boolean(talkQuery.sort) && talkQuery.sort !== "time"; // days and conversations are mixed then

function linesOfTable() {
  const lines = [];
  let top = 0, day = null, group = null;
  const add = (kind, turn, draw, more = "") => {
    lines.push({ key: `${kind} ${turn?.id} ${more}`, turn: kind === "turn" ? turn : null, top, height: LINE_HEIGHT[kind], draw });
    top += LINE_HEIGHT[kind];
  };
  for (const [place, turn] of talkRows.entries()) {
    if (sortedMixed()) {
      add("turn", turn, () => talkRow(turn));
      continue;
    }
    const itsDay = dayOf(turn.ts);
    if (itsDay !== day) {
      day = itsDay;
      group = null;
      add("day", turn, () => talkDay(itsDay));
    }
    if (talkLook.grouped && turn.conversation && turn.conversation !== group) {
      let size = 0;
      while (talkRows[place + size]?.conversation === turn.conversation && dayOf(talkRows[place + size].ts) === day) size++;
      add("conversation", turn, () => talkConversation(turn, size), size);
    }
    group = turn.conversation;
    if (talkLook.grouped && group && !talkOpenGroups.has(`${group} ${day}`)) continue;
    add("turn", turn, () => talkRow(turn));
  }
  if (!talkRows.length) {
    add("empty", null, () => make("p", "talk-empty", talkInfo.total ? "Nothing fits these filters." : "Nothing logged yet. Say something to Jarvis and it shows up here."));
  }
  return lines;
}

const beingTyped = (node) => Boolean(node?.querySelector("input[type=text]"));

function drawLines() {
  const table = $("turns"), box = $("talk-lines");
  const from = table.scrollTop - SPARE_PX, to = table.scrollTop + table.clientHeight + SPARE_PX;
  const near = talkLines.filter((line) => (line.top + line.height > from && line.top < to) || beingTyped(talkDrawn.get(line.key)));
  const keys = new Set(near.map((line) => line.key));
  for (const [key, node] of talkDrawn) {
    if (keys.has(key)) continue;
    talkDrawn.delete(key);
    node.remove();
  }
  const last = talkLines.at(-1);
  box.style.height = `${last ? last.top + last.height : 0}px`;
  let place = box.firstChild;
  for (const line of near) {
    let node = talkDrawn.get(line.key);
    if (!node) {
      node = line.draw();
      talkDrawn.set(line.key, node);
    }
    node.style.top = `${line.top}px`;
    if (node === place) place = place.nextSibling;
    else box.insertBefore(node, place);
  }
}

function renderTalkTable() {
  const table = $("turns");
  const columns = shownColumns();
  const widths = (keys) => keys.map((key) => (key === "time" && sortedMixed() ? "118px" : TALK_COLUMNS[key][1])).join(" ");
  table.style.setProperty("--talk-columns", widths(columns));
  table.style.setProperty("--talk-few", widths(columns.filter((key) => talkLook.columns || !TALK_SPARE.includes(key))));
  table.classList.toggle("chosen-columns", Boolean(talkLook.columns));
  table.classList.toggle("shows-marks", ["mark", "note"].every((key) => columns.includes(key)));
  table.querySelector(".talk-head")?.remove();
  table.prepend(talkHead(columns));
  table.setAttribute("aria-rowcount", (talkInfo.found || 0) + 1);
  for (const [key, node] of talkDrawn) {
    if (beingTyped(node)) continue;
    talkDrawn.delete(key);
    node.remove();
  }
  talkLines = linesOfTable();
  drawLines();
  renderPicked();
}

function talkHead(columns) {
  const head = make("div", "talk-row talk-head");
  head.setAttribute("role", "row");
  head.append(make("span"), ...columns.map((key) => {
    const [title, , menu] = TALK_COLUMNS[key];
    const cell = make("span", TALK_SPARE.includes(key) ? "spare" : "");
    cell.setAttribute("role", "columnheader");
    const sorting = talkQuery.sort === key;
    if (sorting) cell.setAttribute("aria-sort", talkQuery.down ? "descending" : "ascending");
    const name = make("button", sorting ? "on" : "", `${title}${sorting ? (talkQuery.down ? " ↓" : " ↑") : ""}`);
    name.type = "button";
    name.dataset.sort = key;
    name.title = key === "time" ? "Oldest or newest first" : "Sort";
    name.addEventListener("click", () => sortBy(key));
    cell.append(name);
    if (!menu) return cell;
    const chosen = talkQuery[key]?.length;
    const button = make("button", chosen ? "talk-filter on" : "talk-filter", `${chosen ? `(${chosen}) ` : ""}▾`);
    button.type = "button";
    button.title = `Filter: ${title}`;
    button.setAttribute("aria-label", button.title);
    button.addEventListener("click", () => openColumnMenu(key, document.querySelector(`.talk-head [data-column="${key}"]`)));
    button.dataset.column = key;
    cell.append(button);
    return cell;
  }));
  return head;
}

/* A click on a title sorts, the next one turns it round, the third goes back to the newest first. */
function sortBy(key) {
  const first = BIGGEST_FIRST.includes(key);
  const down = Boolean(talkQuery.down);
  if (talkQuery.sort !== key) setTalkQuery({ sort: key, down: first });
  else if (key !== "time" && down === first) setTalkQuery({ down: !first });
  else setTalkQuery({ sort: undefined, down: undefined });
}

function talkDay(day) {
  const one = talkInfo.days[day] || { turns: 0, bad: 0 };
  const line = make("div", "talk-day");
  line.append(make("b", "", dayLabel(dateOfDay(day))),
    make("span", "", `${some(one.turns, "turn", "turns")}${one.bad ? ` · ${one.bad} went wrong` : ""}`));
  return line;
}

function talkConversation(turn, size) {
  const key = `${turn.conversation} ${dayOf(turn.ts)}`;
  const open = talkOpenGroups.has(key);
  const button = make("button", "talk-conversation");
  button.type = "button";
  button.setAttribute("aria-expanded", open);
  button.append(open ? "▾" : "▸", make("b", "", talkTitles[turn.conversation] || "Conversation"), make("span", "", some(size, "turn", "turns")));
  button.addEventListener("click", () => {
    if (open) talkOpenGroups.delete(key);
    else talkOpenGroups.add(key);
    renderTalkTable();
  });
  return button;
}

/* "Brașov" -> "brasov", letter for letter, so a place in one is the same place in the other */
const withoutAccents = (text) => text.replace(/[^\x00-\x7f]/g, (letter) => letter.normalize("NFD")[0]).toLowerCase();

/* The words that were searched for, marked */
function marked(text, className) {
  const cell = make("span", className);
  const words = Object.values(talkInfo.words || {}).flat().map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) cell.textContent = text;
  else {
    let at = 0;
    withoutAccents(text).split(new RegExp(`(${words.join("|")})`)).forEach((part, index) => {
      const piece = text.slice(at, at += part.length);
      cell.append(index % 2 ? make("mark", "", piece) : piece);
    });
  }
  return cell;
}

function speedCell(turn) {
  const cell = make("span", "talk-speed");
  if (turn.audio_ms == null) return cell;
  const heard = turn.stt_ms || 0, thought = Math.max(heard, turn.llm_ms || heard);
  const bar = make("span");
  for (const part of [heard, thought - heard, turn.audio_ms - thought]) {
    const piece = make("i");
    piece.style.width = `${Math.max(0, part) / Math.max(SPEED_SCALE_MS, turn.audio_ms) * 100}%`;
    bar.append(piece);
  }
  cell.title = `Hearing you ${ms(turn.stt_ms)}, thinking ${turn.llm_ms == null ? "none" : ms(thought - heard)}, starting to speak ${ms(turn.audio_ms - thought)}`;
  cell.classList.toggle("slow", turn.audio_ms > SLOW_MS || turn.problems.some((problem) => problem.kind === "Slow"));
  cell.append(bar, make("b", "", `${(turn.audio_ms / 1000).toFixed(1)} s`));
  return cell;
}

const TALK_CELLS = {
  time: (turn) => {
    const date = new Date(turn.ts * 1000);
    const day = talkQuery.sort && talkQuery.sort !== "time" ? `${date.toLocaleDateString([], { day: "numeric", month: "short" })}, ` : "";
    return make("span", "time", day + date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  },
  you: (turn) => {
    const draft = talkDrafts.get(turn.id);
    const cell = draft == null ? marked(saidIn(turn), "you") : make("span", "you draft", draft);
    if (draft != null) cell.prepend(make("i", "", "Not saved:"));
    const signs = [turn.starred && "★", turn.rating === 1 && "👍", turn.rating === -1 && "👎", turn.note && "✎"].filter(Boolean);
    if (signs.length) cell.prepend(make("i", "signs", signs.join(" ")));
    cell.title = draft ?? saidIn(turn);
    if (turn.text) cell.addEventListener("dblclick", () => editWords(turn.id));
    return cell;
  },
  jarvis: (turn) => marked(turn.reply ? turn.reply.split(/\n\s*---\s*\n/)[0] : turn.text_kept === 0 ? "" : "(no answer)", "jarvis"),
  by: (turn) => make("span", "", isInstant(turn) && turn.answered_by.startsWith("instant") ? "Instant command" : WHO[turn.answered_by] || turn.answered_by || "nobody"),
  speed: speedCell,
  cost: (turn) => make("span", "number", costOf(turn)),
  problem: (turn) => {
    const kinds = [...new Set(turn.problems.map((one) => one.kind))].join(", ");
    return make("span", turn.reviewed ? "problem reviewed" : "problem", kinds && turn.reviewed ? `✓ ${kinds}` : kinds);
  },
  next: (turn) => {
    const cell = make("span", "spare next-step");
    if (turn.next) cell.append(...stepButtons(turn));
    return cell;
  },
  mark: (turn) => {
    const cell = make("span", "spare marks");
    for (const [sign, mark, on] of [["★", "star", turn.starred], ["👍", "good", turn.rating === 1], ["👎", "bad", turn.rating === -1]]) {
      const button = make("button", "", sign);
      button.type = "button";
      button.tabIndex = -1;
      button.dataset.mark = mark;
      button.setAttribute("aria-pressed", Boolean(on));
      button.setAttribute("aria-label", mark);
      cell.append(button);
    }
    return cell;
  },
  note: (turn) => Object.assign(make("span", "spare my-note", turn.note || ""), { title: turn.note || "" }),
  how: (turn) => make("span", "", HOW[turn.how] || turn.how),
  plugin: (turn) => make("span", "", [...new Set([...turn.actions.filter((one) => one.name.includes("__")).map((one) => one.name.split("__")[0]),
    ...((turn.answered_by || "").startsWith("instant: ") ? [turn.answered_by.slice(9)] : [])])].join(", ")),
  mic: (turn) => make("span", "", turn.mic || ""),
};

function talkRow(turn) {
  const row = make("div", "talk-row");
  row.classList.toggle("picked", talkPicked.has(turn.id));
  row.classList.toggle("inside", Boolean(talkLook.grouped && turn.conversation && !sortedMixed()));
  row.dataset.turn = turn.id;
  row.setAttribute("role", "row");
  row.setAttribute("aria-selected", turn.id === talkChosen);
  const pick = make("span", "talk-pick");
  const box = make("input");
  box.type = "checkbox";
  box.tabIndex = -1;
  box.checked = talkPicked.has(turn.id);
  box.setAttribute("aria-label", `Select “${saidIn(turn)}”`);
  box.addEventListener("click", (event) => { event.stopPropagation(); pickTurn(turn.id, event.shiftKey); });
  pick.append(box);
  if (turn.recording) {
    const playing = talkSound?.id === turn.id;
    const play = make("button", playing ? "talk-play on" : "talk-play", playing ? "❚❚" : "▶");
    play.type = "button";
    play.tabIndex = -1;
    play.setAttribute("aria-label", "Play the recording");
    play.addEventListener("click", (event) => { event.stopPropagation(); playTurn(turn.id); });
    pick.append(play);
  }
  row.append(pick, ...shownColumns().map((key) => {
    const cell = TALK_CELLS[key](turn);
    cell.setAttribute("role", "gridcell");
    return cell;
  }));
  row.addEventListener("click", (event) => {
    if (event.target.closest("input, .next-step button")) return;
    const mark = event.target.closest("[data-mark]")?.dataset.mark;
    if (event.ctrlKey || event.shiftKey) pickTurn(turn.id, event.shiftKey);
    else if (mark === "star") starTurns([turn.id]);
    else if (mark) rateTurns([turn.id], mark === "good" ? 1 : -1);
    else if (event.target.closest(".my-note")) editNote(turn.id);
    else chooseTurn(turn.id);
  });
  return row;
}

const rowOf = (id) => document.querySelector(`.talk-row[data-turn="${id}"]`);

const lineOf = (id) => talkLines.find((line) => line.turn?.id === id);

function redrawTurn(id) {
  const line = lineOf(id), row = line && talkDrawn.get(line.key);
  if (!row || beingTyped(row)) return; // never under the user's typing
  talkDrawn.delete(line.key);
  row.remove();
  drawLines();
}

/* Scrolls until this turn is on the screen (and drawn), with the title of its day when that is right above it. */
function showTurn(id) {
  const line = lineOf(id), table = $("turns");
  if (!line) return;
  const above = talkLines[talkLines.indexOf(line) - 1];
  const top = above && !above.turn ? above.top : line.top;
  const height = table.clientHeight - LINE_HEIGHT.turn; // under the column titles
  if (top < table.scrollTop) table.scrollTop = top;
  else if (line.top + line.height > table.scrollTop + height) table.scrollTop = line.top + line.height - height;
  drawLines();
}

/* The chosen turn, with its details beside the table */

function highlightTurn(id) {
  rowOf(talkChosen)?.setAttribute("aria-selected", "false");
  talkChosen = id;
  rowOf(id)?.setAttribute("aria-selected", "true");
}

function chooseTurn(id) {
  highlightTurn(id);
  const turn = talkTurn(id);
  $("talk-detail").hidden = !turn;
  if (!turn) return;
  if (!lineOf(id) && turn.conversation) {
    talkOpenGroups.add(`${turn.conversation} ${dayOf(turn.ts)}`);
    renderTalkTable();
  }
  showTurn(id);
  renderTalkDetail(turn);
}

/* The turns in the table from top to bottom, also those that aren't drawn; not the ones in a closed conversation */
const rowIds = () => talkLines.filter((line) => line.turn).map((line) => line.turn.id);

/* step: how many rows down (or up, below 0). extend: with Shift, the rows on the way are selected. */
function moveChosen(step, extend = false) {
  const rows = rowIds();
  const place = rows.indexOf(talkChosen);
  const next = place < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, place + step));
  if (!rows.length) return;
  if (extend) extendPicked(rows, Math.max(place, 0), next);
  else talkRange = null;
  chooseTurn(rows[next]);
  if (rows.length - next < 8) loadMoreTalk();
}

const rowsOnScreen = () => Math.max(1, Math.floor($("turns").clientHeight / LINE_HEIGHT.turn) - 2);

/* Closes the details, and keeps the row: the arrow keys go on from there. */
function closeTalkDetail() {
  $("talk-detail").hidden = true;
  $("turns").focus({ preventScroll: true });
}

function detailRow(label, value, className) {
  const row = make("div", "turn-detail");
  row.append(make("span", "turn-label", label), make("span", className || "", value));
  return row;
}

function handledBy(turn) {
  const who = turn.answered_by;
  if (!who) return "nobody";
  if (who.startsWith("instant: ")) return `instant command (${who.slice(9)}), no AI`;
  return { stop: "stopped talking", quiet: "stayed quiet", confirmed: "you said yes", declined: "you said no" }[who] || who;
}

function pressedButton(text, pressed, title, action) {
  const button = smallButton(text, action);
  button.setAttribute("aria-pressed", Boolean(pressed));
  button.title = title;
  button.setAttribute("aria-label", title);
  return button;
}

function renderTalkDetail(turn) {
  const spokenTurn = turn.text && ["key", "voice"].includes(turn.how);
  const head = make("div", "talk-detail-head");
  head.append(make("h3", "", saidIn(turn)), crossButton("Close the details", closeTalkDetail));
  const buttons = make("div", "filters");
  buttons.append(
    pressedButton("★ Star", turn.starred, "Star: keeps the recording (S)", () => starTurns([turn.id])),
    pressedButton("👍", turn.rating === 1, "Good: keep it like this (G)", () => rateTurns([turn.id], 1)),
    pressedButton("👎", turn.rating === -1, "Bad: into the report (B)", () => rateTurns([turn.id], -1)),
    ...(turn.problems.length ? [pressedButton("Reviewed", turn.reviewed, "Reviewed: you are done with this one (R)", () => reviewTurns([turn.id]))] : []),
    smallButton("Copy for Claude", async () => talkNote(await talk("copy", [turn.id]) ? "Copied. Paste it to Claude." : "Windows didn't let Jarvis use the clipboard. Try again.")));
  if (turn.text) buttons.append(smallButton("Ask it again", () => askFromTalk(turn.text)));
  if (turn.conversation) {
    buttons.append(smallButton("Open conversation", () => {
      closePanels();
      if (stageOn) openDrawer("chat");
      openConversation(turn.conversation, turn.text);
    }));
  }
  if (talkInfo.undo?.turn === turn.id) {
    const undoIt = smallButton("Undo", () => { undoIt.remove(); ask("Undo that")(); });
    undoIt.title = `Then ${talkInfo.undo.what}`;
    buttons.append(undoIt);
  }
  const audio = make("div", "turn-audio");
  const nodes = [head, buttons, ...turn.problems.map((problem) => make("p", "plugin-problem", `${problem.kind}: ${problem.text}`))];
  if (turn.next) {
    const step = make("div", "next-step");
    step.append(...stepButtons(turn));
    const row = detailRow("Next step", "");
    row.lastChild.replaceChildren(step);
    nodes.push(row);
  }
  nodes.push(audio);
  if (["key", "voice"].includes(turn.how)) {
    nodes.push(detailRow("Heard", turn.heard || "nothing"));
    if (turn.text && turn.text !== turn.heard) nodes.push(detailRow("Corrected to", turn.text));
  }
  if (spokenTurn) nodes.push(teachForm(turn));
  nodes.push(detailRow("Answered by", handledBy(turn)));
  for (const action of turn.actions) {
    const args = Object.entries(action.args || {}).map(([key, value]) => `${key}: ${typeof value === "object" ? JSON.stringify(value) : value}`).join(", ");
    const name = action.name === "confirmed" ? "Confirmed" : action.name.replace("__", " → ").replaceAll("_", " ");
    const detail = action.name === "confirmed" ? action.status === "ok" ? "" : action.detail : args;
    nodes.push(detailRow("Action", `${name}${detail ? ` (${detail})` : ""}: ${ACTION_STATUS[action.status] || action.status}`,
      action.status === "error" ? "bad-text" : ""));
  }
  nodes.push(detailRow("Said", turn.reply || "nothing"));
  if (turn.audio_ms != null) {
    nodes.push(detailRow("Speed", `words after ${ms(turn.stt_ms)}, ${turn.llm_ms == null ? "" : `answer after ${ms(turn.llm_ms)}, `}voice after ${ms(turn.audio_ms)}`));
  }
  nodes.push(detailRow("Cost", costOf(turn)), detailRow("When", `${timeLabel(new Date(turn.ts * 1000))}, ${HOW[turn.how] || turn.how}`));
  if (turn.mic) nodes.push(detailRow("Microphone", turn.mic));
  nodes.push(noteField(turn));
  const remove = twoClicks("Delete this turn", "Delete the words and the recording?", () => deleteTurns([turn.id]));
  nodes.push(remove);
  $("talk-detail").replaceChildren(...nodes);
  $("talk-detail").scrollTop = 0;
  if (turn.recording) showRecording(audio, turn);
}

/* The first click asks, the second one does it. */
function twoClicks(text, question, action) {
  const button = smallButton(text, () => {
    if (button.dataset.sure) return action();
    button.dataset.sure = "yes";
    button.textContent = question;
    setTimeout(() => { delete button.dataset.sure; button.textContent = text; }, 4000);
  });
  return button;
}

function noteField(turn) {
  const label = make("label", "", "What should have happened? It goes into the report.");
  const field = make("textarea");
  field.id = "talk-turn-note";
  field.maxLength = 500;
  field.value = turn.note || "";
  field.addEventListener("change", () => saveNote(turn, field.value));
  field.addEventListener("keydown", (event) => { // as in the note's cell: saved, and on to the next row
    if (event.key !== "Enter" || event.shiftKey) return;
    event.preventDefault();
    saveNote(turn, field.value);
    moveChosen(1);
    $("talk-turn-note").focus();
  });
  label.append(field);
  return label;
}

async function saveNote(turn, text) {
  text = text.trim();
  if (text === (turn.note || "")) return;
  turn.note = text;
  await talk("note", [turn.id], text);
  redrawTurn(turn.id);
  const field = $("talk-turn-note");
  if (field && turn.id === talkChosen && field !== document.activeElement) field.value = text;
  talkNote(text ? "Noted for the report." : "Note removed.", undoButton());
}

/* Typing in the note's own cell: Enter saves and goes to the next row, Shift+Enter to the one before,
   Esc leaves the note as it was, and clicking away saves it. */
function editNote(id) {
  showTurn(id);
  const turn = talkTurn(id), cell = rowOf(id)?.querySelector(".my-note");
  if (!turn || !cell || cell.querySelector("input")) return;
  if ($("talk-detail").hidden) highlightTurn(id);
  else chooseTurn(id);
  const input = make("input");
  input.type = "text";
  input.maxLength = 500;
  input.value = turn.note || "";
  input.setAttribute("aria-label", `Your note on “${saidIn(turn)}”`);
  let over = false;
  const close = (save) => {
    if (over) return;
    over = true;
    const text = input.value;
    input.remove();
    redrawTurn(id);
    if (save) saveNote(turn, text);
  };
  input.addEventListener("keydown", (event) => {
    event.stopPropagation();
    if (!["Enter", "Escape"].includes(event.key)) return;
    event.preventDefault();
    close(event.key === "Enter");
    $("turns").focus({ preventScroll: true });
    if (event.key === "Escape") return;
    const rows = rowIds(), next = rows.indexOf(id) + (event.shiftKey ? -1 : 1);
    if (rows[next]) editNote(rows[next]);
    if (rows.length - next < 8) loadMoreTalk();
  });
  input.addEventListener("blur", () => close(true));
  cell.replaceChildren(input);
  input.focus();
}

/* What S, G, B and N are about: the selected turns, or else the chosen one */
const theseTurns = () => (talkPicked.size ? [...talkPicked] : talkChosen ? [talkChosen] : []);

/* After a change: one turn is drawn again, for several the whole table with its counts */
async function turnsChanged(ids, text) {
  if (ids.length > 1) {
    await loadTalk(true);
    talkNote(text, undoButton());
  } else {
    redrawTurn(ids[0]);
    if (ids[0] === talkChosen) renderTalkDetail(talkTurn(ids[0]));
  }
}

/* Pressed again it takes the star or mark away, but only when all of them have it. */
async function starTurns(ids) {
  if (!ids.length) return;
  const turns = ids.map(talkTurn).filter(Boolean);
  const on = turns.length < ids.length || !turns.every((turn) => turn.starred);
  for (const turn of turns) turn.starred = on ? 1 : null;
  await talk("star", ids, on);
  await turnsChanged(ids, on ? `Starred ${ids.length} turns.` : `Took the star off ${ids.length} turns.`);
}

async function rateTurns(ids, rating) {
  if (!ids.length) return;
  const turns = ids.map(talkTurn).filter(Boolean);
  const mark = turns.length === ids.length && turns.every((turn) => turn.rating === rating) ? null : rating;
  for (const turn of turns) turn.rating = mark;
  await talk("rate", ids, mark);
  await turnsChanged(ids, mark ? `Marked ${ids.length} turns as ${mark > 0 ? "good" : "bad"}.` : `Took the mark off ${ids.length} turns.`);
}

/* The user is done with what went wrong in these turns, or opens them again when all were done. */
async function reviewTurns(ids) {
  const turns = ids.map(talkTurn).filter(Boolean);
  if (!ids.length) return;
  if (ids.length === turns.length && !turns.some((turn) => turn.problems.length)) return talkNote("Nothing went wrong there.");
  const done = turns.length < ids.length || turns.some((turn) => turn.problems.length && !turn.reviewed);
  await talk("reviewed", ids, done);
  await loadAndGoOn(ids);
  const what = ids.length > 1 ? `${ids.length} turns` : "The turn";
  talkNote(done ? `${what} marked as reviewed. ${talkInfo.open} still open.` : `${what} open again.`, undoButton());
}

/* When only the open ones are shown, the turns that are done leave the list: go on with the next. */
async function loadAndGoOn(ids) {
  const rows = rowIds(), detail = !$("talk-detail").hidden;
  const next = rows.slice(rows.indexOf(talkChosen) + 1).find((id) => !ids.includes(id));
  await loadTalk(true);
  if (talkChosen || !talkTurn(next)) return;
  if (detail) chooseTurn(next);
  else highlightTurn(next);
}

/* The suggested next step of a turn that went wrong (core/next_step.py) */
function stepButtons(turn) {
  const accept = make("button", "step-accept", turn.next.text), hide = make("button", "step-hide", "✕");
  accept.title = `${turn.next.text} (A)`;
  hide.title = "Hide this suggestion (H)";
  hide.setAttribute("aria-label", hide.title);
  accept.addEventListener("click", () => acceptStep(turn.id));
  hide.addEventListener("click", () => hideSteps([turn.id]));
  for (const button of [accept, hide]) {
    button.type = "button";
    button.tabIndex = -1;
  }
  return [accept, hide];
}

async function acceptStep(id) {
  const turn = talkTurn(id);
  if (!turn?.next) return talkNote("There is no suggestion here.");
  if (turn.next.kind === "ask") return askFromTalk(turn.text);
  if (turn.next.kind === "note") {
    showTurn(id);
    if (rowOf(id)?.querySelector(".my-note")?.offsetWidth) return editNote(id);
    if (id !== talkChosen || $("talk-detail").hidden) chooseTurn(id);
    return $("talk-turn-note").focus();
  }
  const { text, error } = await talk("accept", id, turn.next.kind);
  await loadAndGoOn([id]);
  if (error) talkNote(error);
  else talkNote(text, undoButton());
}

async function hideSteps(ids) {
  ids = ids.filter((id) => !talkTurn(id) || talkTurn(id).next);
  if (!ids.length) return talkNote("There is no suggestion here.");
  await talk("hide_step", ids);
  await loadTalk(true);
  talkNote(ids.length > 1 ? `Hid ${ids.length} suggestions.` : "Suggestion hidden.", undoButton());
}

/* Ctrl+Z: the last star, mark, note, correction or deletion, then the one before it */
async function takeBack() {
  const undone = await talk("take_back");
  if (!undone) return talkNote("There is nothing to take back.");
  await loadTalk(true);
  $("mistakes-note").textContent = "";
  talkNote(`Took back ${undone.what}.`); // before the scrolling: a new line there makes the table shorter
  showTurn(undone.ids[0]);
}

const undoButton = () => Object.assign(smallButton("Undo", takeBack), { title: "Ctrl+Z" });

function noteTurns() {
  if (!talkPicked.size) showTurn(talkChosen);
  const cell = rowOf(talkChosen)?.querySelector(".my-note");
  if (talkPicked.size) $("talk-note-form").showPopover();
  else if (cell?.offsetWidth) editNote(talkChosen);
  else $("talk-turn-note")?.focus();
}

async function deleteTurns(ids) {
  const count = await talk("delete", ids);
  for (const id of ids) {
    talkPicked.delete(id);
    talkDrafts.delete(id);
  }
  closeTalkDetail();
  await loadTalk(true);
  talkNote(`Deleted the words and recordings of ${some(count, "turn", "turns")}. The conversation itself and older backups still have the text. For a minute you can take it back:`, undoButton());
}

/* Fixing the words teaches the correction; then the right sentence can be sent. */

function askFromTalk(text) {
  closePanels();
  ask(text)();
}

async function teachWords(turn, meant) {
  const { learned, error } = await talk("teach", turn.text, meant);
  if (error) return { error };
  countOnTab("words", "");
  talkDrafts.delete(turn.id);
  return { text: `Learned. From now on: ${correctionText(learned)}` };
}

/* Typing is kept until it is taught or thrown away, whatever the user clicks in between. */
function keepWords(turn, text) {
  if (text.trim() && text.trim() !== turn.text) talkDrafts.set(turn.id, text);
  else talkDrafts.delete(turn.id);
  const other = turn.id === talkChosen && document.querySelector("#talk-detail .teach input");
  if (other && other !== document.activeElement) other.value = text;
}

function offerWords(turn) {
  const meant = talkDrafts.get(turn.id);
  if (meant == null) return;
  const over = (...answer) => {
    redrawTurn(turn.id);
    if (turn.id === talkChosen) renderTalkDetail(turn);
    talkNote(...answer);
  };
  talkNote(`Not saved yet: “${meant}”`, smallButton("Teach it", async () => {
    const answer = await teachWords(turn, meant);
    over(answer.error || answer.text);
  }), smallButton("Throw away", () => {
    talkDrafts.delete(turn.id);
    over("Your change is gone.");
  }));
}

function teachForm(turn) {
  const form = make("form", "teach");
  form.autocomplete = "off";
  const line = make("div", "inline-form");
  const input = make("input");
  input.type = "text";
  input.value = talkDrafts.get(turn.id) ?? turn.text;
  input.setAttribute("aria-label", "What you really said");
  input.addEventListener("input", () => keepWords(turn, input.value));
  input.addEventListener("change", () => redrawTurn(turn.id));
  const button = make("button", "secondary small", "Teach");
  button.type = "submit";
  const note = make("p", "note", "Heard wrong? Change the words to what you really said.");
  line.append(input, button);
  form.append(line, note);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const answer = await teachWords(turn, input.value);
    note.classList.toggle("bad-text", Boolean(answer.error));
    note.replaceChildren(answer.error || answer.text);
    redrawTurn(turn.id);
    if (!answer.error) note.append(" ", smallButton("Ask it again", () => askFromTalk(input.value)));
  });
  return form;
}

function editWords(id) {
  showTurn(id);
  const turn = talkTurn(id), cell = rowOf(id)?.querySelector(".you");
  if (!turn?.text || !cell || cell.querySelector("input")) return;
  const input = make("input");
  input.type = "text";
  input.value = talkDrafts.get(id) ?? turn.text;
  input.setAttribute("aria-label", "What you really said");
  input.addEventListener("input", () => keepWords(turn, input.value));
  let over = false;
  const close = () => {
    if (over) return;
    over = true;
    input.remove();
    redrawTurn(id);
  };
  const back = () => {
    close();
    $("turns").focus({ preventScroll: true });
  };
  input.addEventListener("keydown", async (event) => {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      keepWords(turn, turn.text);
      back();
    }
    if (event.key !== "Enter") return;
    const meant = input.value.trim();
    const answer = await teachWords(turn, meant);
    if (answer.error) return talkNote(answer.error);
    back();
    talkNote(answer.text, smallButton("Ask it again", () => askFromTalk(meant)), undoButton());
  });
  input.addEventListener("blur", () => {
    if (over) return;
    close();
    offerWords(turn);
  });
  cell.replaceChildren(input);
  input.focus();
  input.select();
}

/* Recordings: one plays at a time, then the next one down the table */

async function playTurn(id) {
  if (talkSound?.id === id) return stopTurnSound();
  stopTurnSound();
  const recording = await window.pywebview.api.recording(id);
  if (!recording || !talkOpen()) return;
  const player = new Audio(recording.src);
  talkSound = { id, player };
  player.addEventListener("ended", () => {
    const rows = rowIds().filter((one) => talkTurn(one).recording);
    const next = rows[rows.indexOf(id) + 1];
    stopTurnSound();
    if (next && talkOpen()) playTurn(next);
  });
  chooseTurn(id);
  redrawTurn(id);
  player.play().catch(stopTurnSound);
}

function stopTurnSound() {
  if (!talkSound) return;
  const { id, player } = talkSound;
  talkSound = null;
  player.pause();
  redrawTurn(id);
  document.dispatchEvent(new Event("turn-sound"));
}

async function showRecording(box, turn) {
  const recording = await window.pywebview.api.recording(turn.id);
  if (!recording || !box.isConnected || box.childNodes.length) return;
  const wave = make("div", "wave");
  for (const peak of recording.peaks) {
    const bar = make("i");
    bar.style.height = `${Math.max(4, Math.round(peak * 100))}%`;
    wave.append(bar);
  }
  const other = smallButton("What would the other hear?", async () => {
    other.disabled = true;
    other.textContent = "Listening again…";
    const { heard, error } = await talk("compare", turn.id);
    other.remove();
    box.after(...(error ? [make("p", "note bad-text", error)] : Object.entries(heard).map(([name, words]) => detailRow(name, words || "nothing"))));
  });
  const play = smallButton("Play", () => playTurn(turn.id));
  const draw = () => {
    if (!box.isConnected) return;
    const playing = talkSound?.id === turn.id;
    play.textContent = playing ? "Pause" : "Play";
    const player = talkSound?.player;
    const played = playing && player.duration ? player.currentTime / player.duration * wave.children.length : 0;
    [...wave.children].forEach((bar, index) => bar.classList.toggle("played", index < played));
    if (playing) requestAnimationFrame(draw);
  };
  play.addEventListener("click", () => setTimeout(draw, 150));
  document.addEventListener("turn-sound", draw);
  box.append(play, wave, other);
  draw();
}

/* Selecting several */

let lastPicked = null;
let talkRange = null; // {from, before}: the row where Shift+arrows began, and what was selected then

function pickTurn(id, upTo = false) {
  const rows = rowIds();
  if (upTo && lastPicked && rows.includes(lastPicked)) {
    const [from, to] = [rows.indexOf(lastPicked), rows.indexOf(id)].sort((a, b) => a - b);
    for (const one of rows.slice(from, to + 1)) talkPicked.add(one);
  } else if (!talkPicked.delete(id)) talkPicked.add(id);
  lastPicked = id;
  talkRange = null;
  drawPicks();
}

/* Shift and a moving key: everything between where it began and here, plus what was selected before */
function extendPicked(rows, from, to) {
  talkRange ??= { from: rows[from], before: [...talkPicked] };
  const ends = [rows.indexOf(talkRange.from), to].sort((a, b) => a - b);
  talkPicked.clear();
  for (const id of [...talkRange.before, ...rows.slice(ends[0], ends[1] + 1)]) talkPicked.add(id);
  drawPicks();
}

/* Ctrl+A: every turn that fits the filters, also those further down that aren't loaded yet */
async function pickAll() {
  for (const id of await talk("ids", talkQuery)) talkPicked.add(id);
  talkRange = null;
  drawPicks();
}

function drawPicks() {
  for (const row of document.querySelectorAll(".talk-row[data-turn]")) {
    const on = talkPicked.has(Number(row.dataset.turn));
    if (on === row.classList.contains("picked")) continue;
    row.classList.toggle("picked", on);
    row.querySelector(".talk-pick input").checked = on;
  }
  renderPicked();
}

const pickedTurns = () => talkRows.filter((turn) => talkPicked.has(turn.id));

let talkSumsAsked = 0;

async function renderPicked() {
  const count = talkPicked.size, asked = ++talkSumsAsked;
  $("talk-picked").hidden = !count;
  $("turns").classList.toggle("picking", count > 0);
  if (!count) return;
  $("talk-sums").textContent = `${count} selected`;
  const sums = await talk("sums", [...talkPicked]);
  if (asked !== talkSumsAsked || !sums) return;
  const parts = [`${count} selected`];
  if (sums.average_ms != null) parts.push(`average ${(sums.average_ms / 1000).toFixed(1)} s`);
  parts.push(`$${sums.dollars.toFixed(3)}`);
  $("talk-sums").textContent = parts.join(" · ");
}

function clearPicked() {
  talkPicked.clear();
  talkRange = null;
  $("talk-question").value = "";
  drawPicks();
}

/* Claude and a protocol take a handful of turns, not a whole filter. */
const MOST_ASKED = 20;
function tooManyPicked(what) {
  if (talkPicked.size <= MOST_ASKED) return false;
  talkNote(`Select at most ${MOST_ASKED} turns to ${what}.`);
  return true;
}

function protocolFromTurns() {
  if (tooManyPicked("make a protocol")) return;
  const steps = pickedTurns().reverse().map((turn) => turn.text).filter(Boolean);
  if (!steps.length) return;
  const name = $("talk-question").value.trim();
  clearPicked();
  askFromTalk(`Make a protocol${name ? ` called "${name}"` : ""} that does these, one after another: ${steps.map((step, index) => `${index + 1}. ${step}`).join(" ")}`);
}

/* The other tabs */

/* Errors of the program itself: they are in "Copy report" too, with the details a fix needs. */
async function renderInnerProblems() {
  const found = await talk("problems") || [];
  $("inner-problems-summary").textContent = found.length
    ? "Errors, failed actions and warnings since your last review. They are part of the report." : "Nothing new went wrong.";
  $("inner-problems").replaceChildren(...found.map((problem) => {
    const line = make("li", "note");
    const times = problem.times === 1 ? "once" : `${problem.times} times`;
    const last = new Date(problem.last * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    line.append(make("strong", "", { error: "Error", action: "Failed action", warning: "Warning" }[problem.kind]),
      ` in ${problem.place}, ${times}, last ${last}${problem.came_back ? ", came back after your review" : ""}`,
      make("div", "", problem.what));
    line.style.overflowWrap = "anywhere";
    return line;
  }));
}

function renderProblemKinds() {
  renderInnerProblems();
  const kinds = talkInfo.open_kinds, open = talkInfo.open;
  $("problem-summary").textContent = open ? `${some(open, "turn", "turns")} may have gone wrong, and you haven't reviewed ${open === 1 ? "it" : "them"} yet. Click a kind to see them.` : "Nothing open.";
  const most = Math.max(1, ...kinds.map(([, count]) => count));
  $("problem-kinds").replaceChildren(...kinds.map(([kind, count]) => {
    const row = barRow(kind, String(count), count / most, "");
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.style.cursor = "pointer";
    const show = () => {
      showTalkTab("turns");
      $("talk-find").value = "";
      talkQuery = { problem: [kind], flags: ["open"] };
      loadTalk();
    };
    row.addEventListener("click", show);
    row.addEventListener("keydown", (event) => { if (event.key === "Enter") show(); });
    return row;
  }));
}

function renderWrongWords(words) {
  $("talk-words").replaceChildren(...(words || []).map((word) => {
    const row = make("li", "memory");
    row.append(make("span", "memory-text", `“${word.meant}” was heard as “${word.heard}” ${word.times === 1 ? "once" : `${word.times} times`}${word.taught ? ", put right since you taught it" : ""}`));
    if (!word.taught) {
      row.append(smallButton("Teach it", async () => {
        const { error, learned } = await talk("teach", word.sentence, word.said);
        $("talk-words-note").textContent = error || `Learned: ${correctionText(learned)}`;
        renderWrongWords(await talk("words"));
      }));
    }
    if (!word.known) {
      row.append(smallButton("Add to my words", async () => {
        renderWrongWords(await talk("add_word", word.meant));
        $("talk-words-note").textContent = `“${word.meant}” is in your words now.`;
      }));
    }
    return row;
  }));
  if (!words?.length) $("talk-words").append(make("li", "note", "Nothing yet. Jarvis finds them when you say something again or correct it."));
}

function renderInsights(data) {
  if (!data) return;
  $("talk-asked").replaceChildren(...data.asked.map((one) => {
    const row = make("li", "memory");
    row.append(make("span", "memory-text", one.text), make("small", "", `${one.times}× · ${one.by}`),
      smallButton("Show", () => {
        showTalkTab("turns");
        $("talk-find").value = one.text;
        setTalkQuery({ text: one.text, day: null });
      }));
    return row;
  }));
  if (!data.asked.length) $("talk-asked").append(make("li", "note", "Nothing you asked three times yet."));
  $("instant-card").hidden = !(data.ideas?.length || data.instant?.length);
  const change = (action, said) => () => talk(action, said).then(renderInsights);
  $("talk-instant").replaceChildren(...(data.ideas || []).map((one) => {
    const row = make("li", "memory");
    row.append(make("span", "memory-text", one.said), make("small", "", `${one.times}×`), smallButton("Make instant", change("make_instant", one.said)));
    return row;
  }), ...(data.instant || []).map((said) => {
    const row = make("li", "memory");
    row.append(make("span", "memory-text", said), make("small", "", "Instant"), smallButton("Undo", change("drop_instant", said)));
    return row;
  }));
  const most = Math.max(1, ...data.hours);
  $("talk-hours").replaceChildren(...data.hours.map((count, hour) => {
    const bar = make("span");
    bar.title = `${hour}:00: ${some(count, "turn", "turns")}`;
    const fill = make("i");
    fill.style.height = `${count / most * 82}%`;
    bar.append(fill, hour % 6 ? "\u00a0" : String(hour));
    return bar;
  }));
  $("talk-mics").replaceChildren(...data.mics.map((one) => barRow(one.mic, `${percent(one.misheard)} heard wrong`, one.misheard, some(one.turns, "turn", "turns"))));
  if (!data.mics.length) $("talk-mics").append(make("p", "note", "Jarvis notes the microphone of each turn from now on."));
  $("speed-card").hidden = !data.speeds.length;
  const slowest = Math.max(...data.speeds.map((speed) => speed.ms));
  $("speeds").replaceChildren(...data.speeds.map((speed) => barRow(speed.name, `${(speed.ms / 1000).toFixed(1)} s`, speed.ms / slowest, some(speed.turns, "answer", "answers"))));
}

/* Clicks and keys */

for (const tab of document.querySelectorAll("[data-talk]")) tab.addEventListener("click", () => showTalkTab(tab.dataset.talk));
$("talk-log-button").addEventListener("click", () => openTalkLog());
$("talk-log-close").addEventListener("click", closePanels);
let talkFindTimer = 0;
$("talk-find").addEventListener("input", () => {
  clearTimeout(talkFindTimer);
  talkFindTimer = setTimeout(() => setTalkQuery({ text: $("talk-find").value.trim() }), 180);
});
$("talk-day").addEventListener("change", async () => {
  const text = $("talk-day").value.trim();
  const day = text ? await talk("day", text) : null;
  if (text && !day) return talkNote("Type a day like “yesterday”, “last friday” or “12 dec”.");
  talkNote("");
  setTalkQuery({ day });
});
$("talk-group").addEventListener("click", () => {
  talkLook.grouped = !talkLook.grouped;
  $("talk-group").setAttribute("aria-pressed", talkLook.grouped);
  renderTalkTable();
  saveLook();
});
for (const id of ["talk-columns", "talk-view-form", "talk-export", "talk-note-form"]) {
  $(id).addEventListener("beforetoggle", (event) => {
    if (event.newState === "open" && id === "talk-columns") renderColumnChoice();
  });
  $(id).addEventListener("toggle", (event) => {
    if (event.newState === "open") openMenu($(id), document.querySelector(`[popovertarget="${id}"]`));
  });
}
$("talk-view-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("talk-view-name").value.trim();
  if (!name) return;
  talkLook.views = [...talkLook.views.filter((view) => view.name !== name), { name, query: cleanQuery(), columns: shownColumns() }];
  $("talk-view-name").value = "";
  $("talk-view-form").hidePopover();
  await saveLook();
  renderTalkFilters();
});
$("talk-note-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const ids = [...talkPicked], note = $("talk-many-note").value.trim();
  if (!note || !ids.length) return;
  $("talk-many-note").value = "";
  $("talk-note-form").hidePopover();
  await talk("add_note", ids, note);
  await loadTalk(true);
  talkNote(`Added the note to ${some(ids.length, "turn", "turns")}.`, undoButton());
});
for (const button of document.querySelectorAll("[data-export]")) {
  button.addEventListener("click", async () => {
    $("talk-export").hidePopover();
    const saved = await talk("export", talkQuery, button.dataset.export);
    talkNote(saved.error || `Saved ${some(saved.turns, "turn", "turns")} as ${saved.name} in ${saved.folder}.`);
  });
}
$("talk-ask").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (tooManyPicked("ask about them")) return;
  const problem = await talk("ask", [...talkPicked], $("talk-question").value);
  if (problem) return talkNote(problem);
  clearPicked();
  closePanels();
});
$("talk-star").addEventListener("click", () => starTurns([...talkPicked]));
$("talk-good").addEventListener("click", () => rateTurns([...talkPicked], 1));
$("talk-bad").addEventListener("click", () => rateTurns([...talkPicked], -1));
$("talk-protocol").addEventListener("click", protocolFromTurns);
$("talk-copy").addEventListener("click", async () => talkNote(await talk("copy", [...talkPicked]) ? "Copied. Paste it to Claude." : "Windows didn't let Jarvis use the clipboard. Try again."));
$("talk-reviewed").addEventListener("click", () => reviewTurns([...talkPicked]));
$("review-mistakes").addEventListener("click", async () => {
  await talk("reviewed", null);
  await loadTalk(true);
  $("mistakes-note").replaceChildren("All marked as reviewed. ", undoButton());
});
$("talk-unpick").addEventListener("click", clearPicked);
$("talk-delete").replaceWith(Object.assign(twoClicks("Delete…", "Delete words and recordings?", () => deleteTurns([...talkPicked])), { id: "talk-delete" }));
new ResizeObserver(drawLines).observe($("turns"));
$("turns").addEventListener("scroll", () => {
  const table = $("turns");
  drawLines();
  if (table.scrollHeight - table.scrollTop - table.clientHeight < 600) loadMoreTalk();
}, { passive: true });

const MOVE_KEYS = {
  ArrowDown: () => 1, ArrowUp: () => -1, PageDown: rowsOnScreen, PageUp: () => -rowsOnScreen(),
  Home: () => -Infinity, End: () => Infinity,
};
const TALK_KEYS = {
  " ": () => talkTurn(talkChosen)?.recording && playTurn(talkChosen),
  e: () => editWords(talkChosen), x: () => talkChosen && pickTurn(talkChosen), s: () => starTurns(theseTurns()),
  g: () => rateTurns(theseTurns(), 1), b: () => rateTurns(theseTurns(), -1), n: noteTurns, r: () => reviewTurns(theseTurns()),
  a: () => acceptStep(talkChosen), h: () => hideSteps(theseTurns()), "/": () => $("talk-find").focus(),
};

/* What a key does here, or nothing when it isn't for the table */
function talkKey(event) {
  const typing = event.target.closest?.("input:not([type=checkbox]), textarea, select");
  if (event.key === "Escape") return !typing?.closest(".talk-row") && talkStepBack(typing);
  if (typing?.id === "talk-find" && ["ArrowDown", "Enter"].includes(event.key)) {
    return () => { $("turns").focus({ preventScroll: true }); moveChosen(0); };
  }
  if (typing) return null;
  if (event.ctrlKey) return event.shiftKey ? null : { a: pickAll, z: takeBack }[event.key.toLowerCase()];
  if (event.key === " " && event.target.closest?.("button")) return null;
  const reading = event.target.closest?.("#talk-detail") && !event.key.startsWith("Arrow");
  if (event.key in MOVE_KEYS) return reading ? null : () => moveChosen(MOVE_KEYS[event.key](), event.shiftKey);
  return TALK_KEYS[event.key];
}

/* Esc goes back one step: out of a field, then the selection, then the details, then the log. */
function talkStepBack(typing) {
  if (typing) {
    return () => {
      if (typing.id === "talk-find" && typing.value) { typing.value = ""; setTalkQuery({ text: "" }); }
      $("turns").focus({ preventScroll: true });
    };
  }
  if (talkPicked.size) return clearPicked;
  return $("talk-detail").hidden ? null : closeTalkDetail;
}

/* Before anything else hears the key: Ctrl+A would select the text of the whole page. */
document.addEventListener("keydown", (event) => {
  if (!talkOpen() || document.querySelector("[data-talk-view=turns]").hidden) return;
  if (event.altKey || event.metaKey || document.querySelector("dialog[open], :popover-open")) return;
  const action = talkKey(event);
  if (!action) return;
  event.preventDefault();
  action();
}, true);
/* Ctrl+L opens it from anywhere in the window, and again (or Esc) goes back. */
document.addEventListener("keydown", (event) => {
  if (!event.ctrlKey || event.shiftKey || event.altKey || event.key.toLowerCase() !== "l" || event.repeat) return;
  if (state?.private || document.querySelector("dialog[open]")) return;
  event.preventDefault();
  if (talkOpen()) closePanels();
  else openTalkLog();
});
