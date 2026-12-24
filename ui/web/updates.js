/* Updates: the card in Settings > General and the "What's new" panel. Python's side is
   plugins/updates (state() gives everything shown here). The text a new release says about
   itself comes from GitHub: it is only ever put in as plain text. */

const UPDATE_HOW = { updated: "Updated", reinstalled: "Installed again", "installed by hand": "Installed with the setup file", first: "First recorded" };
let updateTimer = 0;

function updateLine(update) {
  if (update.stage === "downloading") return `Downloading Jarvis ${update.latest}… ${update.percent} %`;
  if (update.stage === "installing") return `Installing Jarvis ${update.latest}. Jarvis closes and starts again.`;
  if (update.stage === "failed") return update.message;
  if (update.reply) return update.reply;
  if (update.newer && !update.has_installer) return `Jarvis ${update.latest} is out, but its installer isn't on GitHub yet.`;
  if (update.newer) return `Jarvis ${update.latest} is out (${update.size_mb} MB).`;
  if (update.latest) return "You have the newest version.";
  if (!update.checked) return "Not checked yet.";
  return `Last checked ${new Date(update.checked * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}.`;
}

function showUpdates(update) {
  clearTimeout(updateTimer);
  if (!update) {
    $("update-status").textContent = "The updates plugin is off, or Jarvis is still starting.";
    for (const id of ["update-check", "update-install", "update-force"]) $(id).disabled = true;
    return;
  }
  const busy = ["downloading", "installing"].includes(update.stage);
  $("update-version").textContent = `Jarvis ${update.version || "(version unknown)"} · build ${update.build}`;
  $("update-status").textContent = updateLine(update);
  $("update-status").classList.toggle("bad", update.stage === "failed");
  $("update-check").disabled = busy;
  $("update-install").hidden = !(update.newer && update.has_installer);
  $("update-install").disabled = busy || Boolean(update.why_not);
  $("update-force").disabled = busy || Boolean(update.why_not);
  $("update-install").title = $("update-force").title = update.why_not;
  $("update-progress").hidden = update.stage !== "downloading";
  $("update-progress").value = update.percent;
  $("update-new").hidden = !(update.newer && update.latest_notes);
  $("update-new-notes").textContent = update.latest_notes;
  if (busy) updateTimer = setTimeout(refreshUpdates, 1000);
}

async function refreshUpdates() {
  if (!window.pywebview?.api?.updates) return null;
  const update = await window.pywebview.api.updates();
  showUpdates(update);
  return update;
}

function whatsNewCard(note, fresh) {
  const card = make("section", `card whats-new-version${fresh ? " fresh" : ""}`);
  const title = make("h3", "", `Version ${note.version}`);
  title.append(make("span", "", note.date));
  const list = make("ul");
  for (const item of note.items) list.append(make("li", "", item));
  card.append(title, list);
  return card;
}

function openWhatsNew(update, onlyUnseen = false) {
  const unseen = new Set(update.unseen.map((note) => note.version));
  const notes = onlyUnseen ? update.unseen : update.notes;
  $("whats-new-title").textContent = onlyUnseen ? `Jarvis was updated to ${update.version}` : "What's new";
  $("whats-new-notes").replaceChildren(...notes.map((note) => whatsNewCard(note, unseen.has(note.version))));
  $("update-history").replaceChildren(...update.history.map((entry) => {
    const row = make("li");
    const how = UPDATE_HOW[entry.how] || entry.how;
    row.append(make("span", "", `${entry.version} · ${how}${entry.from ? ` (from ${entry.from})` : ""}`),
               make("time", "", new Date(entry.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })));
    return row;
  }));
  $("update-history-card").hidden = onlyUnseen || !update.history.length;
  openPanel("whats-new");
}

/* After an update, once: what changed. Called when Jarvis has finished starting. */
async function showUnseenUpdate() {
  if (!window.pywebview?.api?.updates) return;
  const update = await window.pywebview.api.updates();
  if (!update?.unseen.length) return;
  openWhatsNew(update, true);
  window.pywebview.api.update_notes_seen();
}

$("update-check").addEventListener("click", async () => {
  $("update-status").textContent = "Asking GitHub…";
  showUpdates(await window.pywebview.api.check_updates());
});

for (const [id, force] of [["update-install", false], ["update-force", true]]) {
  $(id).addEventListener("click", async () => {
    $("update-status").textContent = "Asking GitHub…";
    showUpdates(await window.pywebview.api.install_update(force));
  });
}

$("update-notes-open").addEventListener("click", async () => {
  const update = await refreshUpdates();
  if (update) openWhatsNew(update);
});
$("whats-new-close").addEventListener("click", closePanels);
