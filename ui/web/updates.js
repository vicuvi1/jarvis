/* Updates: the button in the menu, the row in Settings > General, and the panel with what happens
   during an update and exactly what changed in every version. Python's side is plugins/updates
   (state() gives everything shown here; "all" adds the versions). What a newer version says about
   itself comes from GitHub: it is only ever put in as plain text. */

const UPDATE_HOW = { updated: "Updated", reinstalled: "Installed again", "installed by hand": "Installed with the setup file", first: "First recorded", "went back": "Went back", failed: "Didn't finish", "put back": "Didn't start, old one put back" };
const UPDATE_STEPS = [["downloading", "Download"], ["checking", "Check the file"], ["unpacking", "Unpack it"], ["trying", "Try the new version"], ["saving", "Save a copy of your data"], ["waiting", "Wait for a quiet moment"], ["installing", "Install and start again"]];
let updateTimer = 0, updateRequest = 0, updateShown = 0;
let updateNow = null;
let versionList = [];

function updateTime(seconds) {
  return new Date(seconds * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function updateLine(update) {
  if (update.stage === "downloading") {
    if (!update.done_mb) return `Getting Jarvis ${update.target}…`;
    const left = update.left_secs > 90 ? `about ${Math.round(update.left_secs / 60)} min left` : `about ${Math.max(1, update.left_secs)} s left`;
    return `${update.done_mb} of ${update.size_mb} MB${update.speed_mb ? ` · ${update.speed_mb} MB/s · ${left}` : ""}`;
  }
  if (update.stage === "checking") return "Checking that the file is the one GitHub lists…";
  if (update.stage === "unpacking") return "Unpacking the new version. You can go on using Jarvis.";
  if (update.stage === "trying") return "Trying whether the new version starts on this PC…";
  if (update.stage === "saving") return "Saving a copy of your data first…";
  if (update.stage === "waiting") return update.in_the_way ? `Ready. Waiting for ${update.in_the_way} to end.` : "Ready. Waiting for a quiet moment.";
  if (update.stage === "installing") return `Installing Jarvis ${update.target}. Jarvis closes and starts again in ${update.quick ? "a few seconds" : "about a minute"}.`;
  if (update.stage === "failed") return update.message;
  if (update.reply) return update.reply;
  if (update.newer && !update.has_installer) return `Jarvis ${update.latest} is out, but its installer isn't on GitHub yet.`;
  if (update.newer && update.ready) return `Jarvis ${update.latest} is ready. Installing it takes a few seconds.`;
  if (update.newer) return `Jarvis ${update.latest} is out (${update.size_mb} MB).`;
  if (update.latest) return `You have the newest version. Last checked ${updateTime(update.checked)}.`;
  return update.checked ? `Last checked ${updateTime(update.checked)}.` : "Not checked yet.";
}

/* The button in the menu: only there when there is something to do or to follow. */
function showUpdateButton(update) {
  const can = update && !update.why_not;
  const text = !can ? "" : update.busy ? (update.stage === "downloading" ? `Updating… ${update.percent} %` : "Updating…")
    : update.stage === "failed" ? "Update didn't finish" : update.newer && update.has_installer ? `Update to ${update.latest}` : "";
  $("rail-update").hidden = !text;
  $("rail-update-text").textContent = text;
  $("rail-update").classList.toggle("bad", update?.stage === "failed" && !update.busy);
}

function showUpdateSteps(update) {
  const at = UPDATE_STEPS.findIndex(([stage]) => stage === update.stage);
  const preparing = update.getting_ready && !update.busy;
  const active = (preparing || update.busy) && at >= 0;
  const count = preparing ? 4 : UPDATE_STEPS.length;
  $("update-phase").textContent = active ? (preparing ? "Preparing update" : "Updating Jarvis")
    : update.stage === "failed" ? "Update interrupted" : update.newer ? "Update available" : "Installed version";
  $("update-fraction").textContent = active ? `Step ${at + 1} of ${count}${at === 0 ? " · " + update.percent + "%" : ""}` : "";
  const guide = $("update-guide");
  guide.textContent = preparing ? "You can keep working. Choose Install when ready to allow a restart."
    : update.busy ? (update.stage === "installing" ? "" : "Jarvis will restart after installation.")
    : update.why_not || "";
  guide.hidden = !guide.textContent;
  const steps = $("update-steps");
  steps.hidden = !active;
  const key = `${count}-${at}`;
  if (!active || steps.dataset.key === key) return;
  steps.dataset.key = key;
  steps.replaceChildren(...UPDATE_STEPS.slice(0, count).map(([, name], number) => {
    const step = make("li", number < at ? "done" : number === at ? "now" : "", name);
    if (number === at) step.setAttribute("aria-current", "step");
    return step;
  }));
}

function showUpdates(update) {
  clearTimeout(updateTimer);
  updateNow = update;
  showUpdateButton(update);
  if (!update) {
    $("update-phase").textContent = "Updates unavailable";
    $("update-fraction").textContent = "";
    for (const id of ["update-progress", "update-steps", "update-guide", "update-log"]) $(id).hidden = true;
    $("update-status").textContent = $("update-line").textContent = "The updates plugin is off, or Jarvis is still starting.";
    for (const node of document.querySelectorAll("[data-update]")) node.disabled = true;
    return;
  }
  const { busy, stage } = update, failed = stage === "failed";
  $("ink-updates").querySelector("small").textContent = update.version || "";
  $("update-version").textContent = `Jarvis ${update.version || "(version unknown)"} · build ${update.build}`;
  $("update-from").textContent = update.version || "?";
  const to = busy || update.getting_ready ? update.target : update.newer ? update.latest : "";
  $("update-arrow").toggleAttribute("hidden", !to); // a drawing has no .hidden
  $("update-to").hidden = !to;
  $("update-to").textContent = to;
  for (const line of [$("update-status"), $("update-line")]) {
    line.textContent = updateLine(update);
    line.classList.toggle("bad", failed);
  }
  for (const node of document.querySelectorAll("[data-update]")) {
    const action = node.dataset.update;
    const installs = ["install", "reinstall", "back"].includes(action);
    node.disabled = installs && Boolean(update.why_not) || busy && (installs || action === "check");
    if (installs) node.title = update.why_not;
    if (action === "install") node.hidden = busy || !(update.newer && update.has_installer);
    if (action === "install") node.textContent = failed ? "Try again" : update.getting_ready ? "Install when ready" : "Update now";
    if (action === "stop") node.hidden = !(busy || update.getting_ready) || stage === "installing";
    if (action === "now") node.hidden = stage !== "waiting";
    if (action === "check") node.hidden = busy;
  }
  $("update-back-row").hidden = !update.back;
  $("update-back").textContent = `Go back to ${update.back}`;
  $("update-progress").hidden = stage !== "downloading";
  $("update-progress").value = update.percent;
  $("update-log").hidden = !update.log;
  $("update-log-text").textContent = update.log;
  showUpdateSteps(update);
  if (busy || update.getting_ready) lookAgainAtUpdate(1000);
}

/* While a download runs. One look that fails must not leave the bar standing still. */
function lookAgainAtUpdate(ms) {
  clearTimeout(updateTimer);
  updateTimer = setTimeout(() => refreshUpdates().catch((error) => {
    console.warn(error);
    lookAgainAtUpdate(3000);
  }), ms);
}

async function refreshUpdates(action = "") {
  if (!window.pywebview?.api?.updates) return null;
  const request = ++updateRequest;
  const update = await window.pywebview.api.updates(action);
  // A poll started before a Stop or Install can arrive after its reply.
  if (request > updateShown) {
    updateShown = request;
    showUpdates(update);
  }
  return update;
}

/* "Phone App 2.0: search all…" → the first words stand out; "Fixed: …" gets its own mark. */
function changeItem(text) {
  const item = make("li");
  const [, lead, rest] = text.match(/^([^:.]{3,90}): (.+)$/s) || [];
  if (lead === "Fixed" || lead === "Also fixed") item.append(make("em", "", "Fixed"), rest[0].toUpperCase() + rest.slice(1));
  else if (lead) item.append(make("strong", "", lead), rest[0].toUpperCase() + rest.slice(1));
  else item.textContent = text;
  return item;
}

function commitLine(change) {
  const item = make("li");
  item.append(make("span", "", change.title));
  const facts = [change.where, `${change.files} ${change.files === 1 ? "file" : "files"}`, `+${change.plus} −${change.minus}`, change.when, change.id];
  item.append(make("small", "", facts.filter(Boolean).join(" · ")));
  if (change.more) item.append(make("p", "", change.more));
  return item;
}

function versionMark(entry, unseen) {
  if (entry.state === "newer") return "New for you";
  if (unseen) return "Just installed";
  if (entry.state === "current") return "You have this";
  return entry.installed ? `Installed ${new Date(entry.installed * 1000).toLocaleDateString([], { day: "numeric", month: "short" })}` : "";
}

function versionCard(entry, unseen, open, searching) {
  const card = make("details", `card version ${unseen ? "newer" : entry.state}`);
  card.open = open;
  const head = make("summary");
  head.append(make("b", "", entry.version), make("time", "", entry.date));
  const mark = versionMark(entry, unseen);
  if (mark) head.append(make("span", "mark", mark));
  card.append(head);
  function fill() {
    const list = make("ul", "whats-new-items");
    list.append(...entry.items.map(changeItem));
    card.append(list);
    if (entry.changes.length) {
      const exact = make("details", "every-change");
      exact.open = searching && !entry.items.length;
      const commits = make("ol");
      commits.append(...entry.changes.map(commitLine));
      exact.append(make("summary", "", `${searching ? "Changes found" : "Every change"} (${entry.changes.length})`), commits);
      card.append(exact);
    }
  }
  if (open) fill();
  else card.addEventListener("toggle", fill, { once: true });
  return card;
}

/* The versions with these words in them, and in those only the lines that have them. */
function findChanges(versions, words) {
  if (!words) return versions;
  const has = (...texts) => texts.join(" ").toLowerCase().includes(words);
  return versions.map((entry) => has(entry.version) ? entry : {
    ...entry, items: entry.items.filter((item) => has(item)),
    changes: entry.changes.filter((change) => has(change.title, change.where, change.more, change.id)),
  }).filter((entry) => entry.items.length || entry.changes.length);
}

function drawUpdateVersions() {
  const words = $("update-find").value.trim().toLowerCase();
  const found = findChanges(versionList, words), unseen = new Set(updateNow?.unseen);
  const newer = versionList.filter((entry) => entry.state === "newer");
  $("update-count").textContent = words ? (found.length ? `Found in ${found.length} ${found.length === 1 ? "version" : "versions"}.` : "Nothing found.")
    : newer.length ? `${newer.length} ${newer.length === 1 ? "version is" : "versions are"} newer than yours.`
    : `All ${versionList.length} versions, newest first.`;
  $("whats-new-notes").replaceChildren(...found.map((entry) => {
    const fresh = unseen.has(entry.version);
    return versionCard(entry, fresh, Boolean(words) || fresh || entry.state !== "older", Boolean(words));
  }));
}

async function openUpdates() {
  openPanel("whats-new");
  $("whats-new-title").textContent = "Updates";
  await loadSection($("whats-new-body"), () => refreshUpdates("all"), showAllUpdates);
}

function showAllUpdates(update) {
  if (!update) return;
  versionList = update.versions;
  $("whats-new-title").textContent = update.unseen.length ? `Jarvis was updated to ${update.version}` : "Updates";
  $("update-find").value = "";
  drawUpdateVersions();
  $("update-history").replaceChildren(...update.history.map((entry) => {
    const row = make("li", ["failed", "put back"].includes(entry.how) ? "bad" : "");
    row.append(make("span", "", `${entry.version} · ${UPDATE_HOW[entry.how] || entry.how}${entry.from ? ` (from ${entry.from})` : ""}`),
               make("time", "", updateTime(entry.at)));
    return row;
  }));
  $("update-history-card").hidden = !update.history.length;
  if (update.unseen.length) window.pywebview.api.update_notes_seen();
}

/* When Jarvis has finished starting: the button in the menu and, once after an update, what changed. */
async function showUnseenUpdate() {
  const update = await refreshUpdates();
  if (update?.unseen.length) openUpdates();
}

/* Python says something about updates changed (event "update"). */
function onUpdateEvent(event) {
  if (event.open) openUpdates();
  else refreshUpdates();
}

for (const button of document.querySelectorAll("[data-update]")) {
  button.addEventListener("click", async () => {
    const action = button.dataset.update;
    if (["check", "install", "reinstall", "back"].includes(action)) $("update-status").textContent = $("update-line").textContent = "Asking GitHub…";
    button.disabled = true;
    let update;
    try {
      update = await refreshUpdates(action);
    } catch (error) {
      console.warn(error);
      button.disabled = false;
      $("update-status").textContent = $("update-line").textContent = "That didn't work. Try again.";
      return;
    }
    if (update && $("whats-new").hidden && update.busy) openUpdates();
    else if (update && action === "check" && !$("whats-new").hidden) {
      versionList = (await window.pywebview.api.updates("all"))?.versions || [];
      drawUpdateVersions();
    }
  });
}

$("rail-update").addEventListener("click", openUpdates);
$("update-notes-open").addEventListener("click", openUpdates);
$("update-find").addEventListener("input", drawUpdateVersions);
$("whats-new-close").addEventListener("click", closePanels);
