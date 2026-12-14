"use strict";
const el = id => document.getElementById(id);
const states = {idle:"Ready", running:"In progress", done:"Verified", partial:"Partially completed",
  failed:"Failed", cancelled:"Cancelled"};
let timer, current, pending = Promise.resolve();

function render(s) {
  const running = s.status === "running", retry = s.status === "partial";
  const focused = document.activeElement;
  current = s;
  document.body.dataset.state = running ? "thinking" : "idle";
  el("badge").dataset.status = s.status;
  el("badge").textContent = states[s.status];
  el("note").textContent = s.note;
  el("count").textContent = s.read + " / 18";
  el("due").textContent = s.due ? s.due.replace("T", " · ") : "16:00";
  const done = [s.read === 18, s.read === 18, !!s.file, !!s.reminder];
  document.querySelectorAll("li").forEach((li,i) => {
    li.className = done[i] ? "checked" : i !== done.indexOf(false) ? "" :
      running ? "active" : retry || s.status === "failed" ? "blocked" : "";
  });
  el("primary").disabled = false;
  el("primary").hidden = running;
  el("primary").textContent = retry ? "Retry reminder" : s.status === "idle" ? "Start briefing" : "New briefing";
  el("option").hidden = running || retry;
  el("scope").hidden = !running || !!s.file;
  el("scope").textContent = s.include ? "Exclude university" : "Include university";
  el("stop").hidden = !running && !retry;
  el("open").hidden = !s.file;
  el("empty").hidden = !!s.sources.length;
  el("items").replaceChildren(...s.sources.map(m => {
    const card = document.createElement("article");
    const title = document.createElement("b"), action = document.createElement("p");
    const source = document.createElement("span");
    title.textContent = m.subject;
    action.textContent = m.action;
    source.textContent = m.sender + " · " + m.id;
    card.append(title, action, source);
    return card;
  }));
  el("receipt").textContent = s.file ? "Checked · " + s.file.split(/[\\/]/).pop().slice(0, 20) + "….docx" : "";
  el("open").title = s.file;
  if (focused.hidden) (running ? el("stop") : el("primary")).focus();
}

function message(text) {
  const p = document.createElement("p");
  p.textContent = text;
  el("chat").append(p);
  el("chat").scrollTop = el("chat").scrollHeight;
}

function command(action, text = "") {
  pending = pending.then(async () => {
    if (action === "start") {
      el("chat").replaceChildren();
      el("primary").disabled = true;
      el("note").textContent = "Starting inbox review…";
    }
    const s = await window.pywebview.api.command(action, text, el("fail").checked);
    if (action === "start") el("fail").checked = false;
    render(s);
    if (s.reply) message("Jarvis · " + s.reply);
    if (action !== "ask") {
      clearTimeout(timer);
      if (s.status === "running") timer = setTimeout(() => command("step"), action === "start" ? 250 : 950);
    }
  }).catch(() => {
    clearTimeout(timer);
    el("note").textContent = "Lost connection to the offline workspace. Reopen it to continue.";
    el("badge").textContent = "Disconnected";
  });
  return pending;
}
el("primary").onclick = () => command(current.status === "partial" ? "retry" : "start");
el("stop").onclick = () => command("stop");
el("scope").onclick = () => ask((current.include ? "Exclude" : "Include") + " university messages");
el("open").onclick = async () => {
  try { if (await window.pywebview.api.open_document()) return; } catch {}
  message("Jarvis · Could not open " + current.file);
};
function ask(text) {
  message("You · " + text);
  command("ask", text);
}
document.querySelector("form").onsubmit = event => {
  event.preventDefault();
  const text = el("ask").value.trim();
  if (text) ask(text);
  el("ask").value = "";
};
window.addEventListener("pywebviewready", () => command("state"), {once:true});
