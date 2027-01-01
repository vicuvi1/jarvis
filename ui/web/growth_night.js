/* The night shift (plugins/growth/night.py): an AI the owner chose reads Jarvis's own code while they sleep.
   This page sets it up, shows what it is doing, and shows each finding like a code review: before and after,
   side by side. A key goes to Python once and never comes back; code from a model only goes into text nodes. */
(() => {
  const room = $("growth"), ROOM = "jarvis-growth-room";
  const open = () => document.body.classList.contains("at-growth") && room.dataset.room === "night" && !state?.private;
  const LIVE_MS = 2500, QUIET_MS = 30000;
  const KINDS = { bug: "Bug", speed: "Faster", simpler: "Simpler", window: "Easier to use" }; // night_text.py
  let shift = null, timer = 0, newest = 0, service = "", choosing = false, listed = "";

  const hour = (number) => `${String(number).padStart(2, "0")}:00`;
  const counted = (number, one, more) => `${number.toLocaleString()} ${number === 1 ? one : more}`;
  const dollars = (amount) => (amount == null ? "—" : amount && amount < 0.01 ? "under 1 cent" : `$${amount.toFixed(2)}`);

  function button(label, run, main = false) {
    const made = make("button", main ? "primary" : "idea", label);
    made.type = "button";
    made.onclick = run;
    return made;
  }

  /* One request. A newer one wins; what went wrong is said, and what was drawn stays. */
  async function ask(action, value = null) {
    const id = ++newest;
    clearTimeout(timer);
    $("growth-error").textContent = "";
    let answer = null;
    try {
      answer = await window.pywebview.api.growth(action, value);
      if (answer?.error) $("growth-error").textContent = answer.error;
      if (id === newest && answer?.night && open()) draw(answer.night);
    } catch {
      $("growth-error").textContent = "Couldn’t reach Growth. Open it again.";
    }
    if (id === newest && open()) timer = setTimeout(look, shift?.now ? LIVE_MS : QUIET_MS);
    return answer?.error ? null : answer;
  }

  /* Looks again by itself, but never under the user's hands. */
  function look() {
    if (!open()) return;
    if (document.hidden || $("night").querySelector(":focus:is(input:not([type=checkbox]), select)")) timer = setTimeout(look, LIVE_MS);
    else ask("night");
  }

  function draw(night) {
    shift = night;
    drawTop();
    drawServices();
    drawFinds();
    drawAreas();
    drawChanged();
    drawNights();
  }

  /* What happens now, in one sentence, and the one button */

  function drawTop() {
    const { now, ai, cannot } = shift;
    const who = ai ? `${ai.name} · ${ai.model}` : "";
    $("night-title").textContent = now ? "Working on itself" : cannot ? "Let Jarvis improve itself while you sleep" :
      shift.on ? `Works tonight from ${hour(shift.start)} to ${hour(shift.until)}` : "Ready to work";
    $("night-words").textContent = now ? `${who} · ${counted(now.parts, "part", "parts")} read, ${now.found} found · ${now.dollars == null ? counted(now.requests, "request", "requests") : dollars(now.dollars)}` :
      cannot && !ai ? "It reads its own code, looks for bugs and things to improve, and shows you each change before and after. Choose the AI that does it." :
      cannot || shift.words || `With ${who}. Nothing is changed without you.`;
    $("night-go").hidden = Boolean(cannot) && !now;
    $("night-go").textContent = now ? "Stop" : "Start now";
    $("night-go").classList.toggle("primary", !now);
    $("night-go").classList.toggle("idea", Boolean(now));
    $("night-live").hidden = !now;
    if (now) {
      $("night-reading").classList.toggle("waits", Boolean(now.waits) || !now.reading);
      $("night-reading").textContent = now.waits ? `Waiting: ${now.waits}` : now.reading ? `Reading ${now.reading}` : "Choosing what to read next";
      $("night-trail").replaceChildren(...(now.trail || []).map((part) => {
        const line = make("li", part.found ? "found" : "");
        line.append(make("code", "", part.path), make("span", "", `lines ${part.line}–${part.line + part.lines - 1}`),
          make("span", "", part.found ? `${part.found} found` : "nothing wrong"));
        return line;
      }));
    }
    $("night-plan").hidden = !ai;
    if ($("night-plan").querySelector(":focus:is(select, [type=number])")) return; // being changed right now
    $("night-start").value = shift.start;
    $("night-until").value = shift.until;
    $("night-dollars").value = shift.dollars;
    $("night-dollars").parentElement.hidden = !ai?.priced;
    $("night-on").checked = shift.on;
    $("night-fix").checked = shift.fix;
    $("night-fix-row").hidden = !shift.checkout;
  }

  /* Who does it: a service, its key, a model */

  function drawServices() {
    const { ai } = shift;
    const wide = choosing || !ai;
    $("night-ai-title").textContent = ai && !choosing ? `Works with ${ai.name}` : "Choose the AI";
    $("night-change").hidden = !ai;
    $("night-change").textContent = choosing ? "Done" : "Change";
    $("night-change").setAttribute("aria-expanded", String(choosing));
    $("night-services").hidden = !wide;
    if (wide) {
      $("night-services").replaceChildren(...shift.services.map((one) => {
        const tile = button("", () => pick(one));
        tile.className = "night-service";
        tile.setAttribute("aria-pressed", String(one.name === service));
        tile.append(make("strong", "", one.name),
          make("span", one.connected ? "on" : "", one.connected ? "Connected" : one.local ? "Runs on this PC" : "Needs your key"));
        return tile;
      }));
    } else $("night-key").hidden = true;
    $("night-model-row").hidden = !ai || (choosing && !$("night-key").hidden);
    if (ai && listed !== `${ai.name} ${ai.model}`) fillModels([ai.model]);
  }

  function fillModels(names) {
    const { ai } = shift;
    listed = `${ai.name} ${ai.model}`;
    $("night-model").replaceChildren(...[...new Set([ai.model, ...names])].map((name) => {
      const option = make("option", "", name);
      option.value = name;
      return option;
    }));
    $("night-model").value = ai.model;
  }

  function pick(one) {
    service = one.name;
    $("night-ai-said").textContent = "";
    if (one.connected || one.local) return connect(one.name, "");
    $("night-key").hidden = false;
    $("night-key-how").textContent = `1. Make a key on ${one.name}’s page. 2. Paste it here. Jarvis checks it and picks a good model; you can change both any time.`;
    $("night-get").hidden = !one.page;
    $("night-get").onclick = () => window.pywebview.api.open_link(one.page);
    drawServices();
    $("night-key-field").focus();
  }

  async function connect(name, key) {
    $("night-ai-said").textContent = key ? "Checking the key…" : "Connecting…";
    $("night-connect").disabled = true;
    const answer = await ask("night_connect", { service: name, key });
    $("night-connect").disabled = false;
    $("night-ai-said").textContent = answer ? `${name} is connected.` : "";
    if (!answer) return;
    choosing = false;
    service = "";
    $("night-key").hidden = true;
    drawServices();
  }

  /* What it found, like in a code review */

  const NOT_THERE = { text: "", number: "" };

  /* Both versions line by line: the same lines stand next to each other (longest common part). */
  function sideBySide(before, after, first) {
    const [old, now] = [before.split("\n"), after.split("\n")];
    const same = Array.from({ length: old.length + 1 }, () => new Array(now.length + 1).fill(0));
    for (let i = old.length - 1; i >= 0; i -= 1) {
      for (let j = now.length - 1; j >= 0; j -= 1) {
        same[i][j] = old[i] === now[j] ? same[i + 1][j + 1] + 1 : Math.max(same[i + 1][j], same[i][j + 1]);
      }
    }
    const rows = [];
    let [i, j, gone, come] = [0, 0, [], []];
    const flush = () => {
      for (let at = 0; at < Math.max(gone.length, come.length); at += 1) rows.push({ old: gone[at] || NOT_THERE, now: come[at] || NOT_THERE, changed: true });
      [gone, come] = [[], []];
    };
    while (i < old.length || j < now.length) {
      if (i < old.length && j < now.length && old[i] === now[j]) {
        flush();
        rows.push({ old: { text: old[i], number: first + i }, now: { text: now[j], number: first + j }, changed: false });
        i += 1;
        j += 1;
      } else if (j >= now.length || (i < old.length && same[i + 1][j] >= same[i][j + 1])) {
        gone.push({ text: old[i], number: first + i });
        i += 1;
      } else {
        come.push({ text: now[j], number: first + j });
        j += 1;
      }
    }
    flush();
    return rows;
  }

  function diff(find) {
    const table = make("table", "night-diff");
    const widths = make("colgroup");
    for (const kind of ["number", "code", "number", "code"]) widths.append(make("col", kind));
    const lines = `${find.before}\n${find.after}`.split("\n").filter((line) => line.trim());
    const indent = Math.min(...lines.map((line) => line.length - line.trimStart().length)); // what all lines share says nothing
    const head = make("tr");
    for (const title of ["Before", "After"]) {
      const cell = make("th", "", title);
      cell.scope = "col";
      cell.colSpan = 2;
      head.append(cell);
    }
    const body = make("tbody");
    for (const row of sideBySide(find.before, find.after, find.line || 1)) {
      const line = make("tr");
      for (const [side, kind] of [[row.old, "gone"], [row.now, "new"]]) {
        const name = !row.changed ? "" : side === NOT_THERE ? "none" : kind;
        line.append(make("td", `number ${name}`, String(side.number)), make("td", `code ${name}`, side.text.slice(indent)));
      }
      body.append(line);
    }
    const top = make("thead");
    top.append(head);
    table.append(widths, top, body);
    const box = make("div", "night-diff-box");
    box.tabIndex = 0;
    box.setAttribute("role", "region");
    box.setAttribute("aria-label", "The change, before and after");
    box.append(table);
    return box;
  }

  function findCard(find) {
    const card = make("article", "night-find");
    const title = make("h4", "", find.title);
    const head = make("div", "night-find-head");
    head.append(make("span", `night-kind ${find.kind}`, KINDS[find.kind]), title);
    const tools = make("div", "growth-choices");
    tools.append(button("Copy for Claude", () => copy(find.id)),
      button("Done", () => decide(find, "done")), button("Not a problem", () => decide(find, "no")));
    if (find.commit_) tools.append(make("span", "", `Written on ${shift.branch}`));
    card.append(head, make("code", "night-where", `${find.path}:${find.line || 1}`), make("p", "", find.why), diff(find), tools);
    return card;
  }

  let shownFinds = "";
  function drawFinds() {
    const { finds, counts } = shift;
    const open = counts.open || 0;
    $("night-finds-card").hidden = !shift.ai && !open;
    $("night-finds-title").textContent = open ? counted(open, "thing to fix", "things to fix") : "Nothing to fix right now";
    $("night-copy-all").hidden = open < 2;
    const now = JSON.stringify(finds);
    if (now === shownFinds) return; // drawing again would close what the user reads
    shownFinds = now;
    const more = make("details", "night-more");
    more.append(make("summary", "", `${finds.length - 5} more`));
    finds.slice(5).forEach((find) => more.append(findCard(find)));
    $("night-finds").replaceChildren(...finds.slice(0, 5).map(findCard), ...(finds.length > 5 ? [more] : []));
    if (!open) $("night-finds").append(make("p", "", shift.nights.length ? "Everything found so far is done or put away." : "After the first night you see here what it found, with the code before and after."));
  }

  async function decide(find, to) {
    await ask("night_decide", { id: find.id, state: to });
    $("night-ai-said").textContent = "";
  }

  async function copy(id) {
    const answer = await ask("night_copy", id ? { id } : {});
    if (!answer?.text) return;
    const done = await window.pywebview.api.copy_text(answer.text);
    $("growth-error").textContent = done ? "" : "Windows didn’t let Jarvis use the clipboard.";
    if (done) toastCopied();
  }

  function toastCopied() {
    $("night-copied")?.remove();
    const said = make("p", "", "Copied. Paste it into Claude Code.");
    said.id = "night-copied";
    said.setAttribute("role", "status");
    $("night-finds").before(said);
    setTimeout(() => said.remove(), 5000);
  }

  /* The tables */

  function drawAreas() {
    $("night-progress").hidden = !shift.all;
    $("night-progress-words").textContent = `${shift.read.toLocaleString()} of ${counted(shift.all, "part", "parts")}`;
    $("night-areas").tBodies[0].replaceChildren(...shift.areas.map((area) => {
      const row = make("tr");
      const read = make("td");
      const bar = make("progress");
      bar.max = area.all;
      bar.value = area.read;
      bar.setAttribute("aria-label", `${area.name}: ${area.read} of ${area.all} read`);
      read.append(bar, make("span", "", `${Math.round(100 * area.read / area.all)}%`));
      const name = make("th", "", area.name);
      name.scope = "row";
      row.append(name, read, make("td", area.open ? "open" : "", String(area.open)), make("td", area.done ? "done" : "", String(area.done)));
      return row;
    }));
  }

  let shownChanged = "";
  function drawChanged() {
    $("night-changed-card").hidden = !shift.changed.length;
    const now = JSON.stringify(shift.changed);
    if (now === shownChanged) return;
    shownChanged = now;
    $("night-changed").replaceChildren(...shift.changed.map((find) => {
      const one = make("details", "night-change-row");
      const line = make("summary");
      line.append(make("span", "night-day", new Date(find.decided * 1000).toLocaleDateString([], { day: "numeric", month: "short" })),
        make("strong", "", find.title), make("code", "", find.path));
      one.append(line, make("p", "", find.why), diff(find));
      return one;
    }));
  }

  function drawNights() {
    $("night-nights-card").hidden = !shift.nights.length;
    $("night-nights").tBodies[0].replaceChildren(...shift.nights.map((night) => {
      const row = make("tr");
      const day = make("th", "", new Date(night.started * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }));
      day.scope = "row";
      row.append(day, make("td", "", String(night.parts)), make("td", night.found ? "open" : "", String(night.found)),
        make("td", "", dollars(night.dollars)), make("td", "", night.why));
      return row;
    }));
  }

  /* The room: this page, or everything that was here before */

  function enter(name) {
    room.dataset.room = name;
    localStorage.setItem(ROOM, name);
    for (const tab of $("growth-rooms").children) tab.setAttribute("aria-selected", String(tab.dataset.room === name));
    if (name === "night") ask("night");
    else clearTimeout(timer);
  }

  const save = (value) => ask("night_set", value);
  for (const list of ["night-start", "night-until"]) {
    $(list).append(...Array.from({ length: 24 }, (_, number) => new Option(hour(number), number)));
    $(list).onchange = () => save({ [list.slice(6)]: Number($(list).value) });
  }
  $("night-dollars").onchange = () => save({ cents: Math.round(($("night-dollars").valueAsNumber || 0) * 100) });
  $("night-on").onchange = () => save({ on_: $("night-on").checked });
  $("night-fix").onchange = () => save({ fix: $("night-fix").checked });
  $("night-go").onclick = () => ask(shift?.now ? "night_stop" : "night_start");
  $("night-copy-all").onclick = () => copy();
  $("night-change").onclick = () => {
    choosing = !choosing;
    if (!choosing) $("night-key").hidden = true;
    drawServices();
  };
  $("night-key").onsubmit = (event) => {
    event.preventDefault();
    const key = $("night-key-field").value.trim();
    $("night-key-field").value = ""; // it stays nowhere in the page
    if (key) connect(service, key);
  };
  $("night-model").onchange = () => ask("night_model", { model: $("night-model").value });
  $("night-model").onfocus = async () => {
    if ($("night-model").options.length > 1) return;
    const answer = await ask("night_models");
    if (answer?.models) fillModels(answer.models);
  };
  for (const tab of $("growth-rooms").children) tab.onclick = () => enter(tab.dataset.room);
  $("growth-button").addEventListener("click", () => enter(localStorage.getItem(ROOM) === "details" ? "details" : "night"));
  document.addEventListener("privacy-changed", () => {
    clearTimeout(timer);
    if (open()) ask("night");
  });
  room.dataset.room = "night";
})();
