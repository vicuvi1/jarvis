/* The companion page: chat, tasks, approvals and files, talking to Jarvis on the PC.
   The device token stays in this browser's storage; every API call sends it. */

const $ = (id) => document.getElementById(id);
let token = localStorage.getItem("jarvis-token") || "";
let state = null;
const waiting = new Map();
const early = new Map();

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

/* answer.js opens links through the desktop app; here they open in the phone's browser. */
window.pywebview = { api: { open_link: (url) => window.open(url, "_blank", "noopener") } };

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options, headers: { Authorization: `Bearer ${token}`, ...(options.headers || {}) },
  });
  if (response.status === 401) {
    forget();
    throw new Error("Not paired");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong");
  return data;
}

function forget() {
  token = "";
  localStorage.removeItem("jarvis-token");
  $("app").hidden = true;
  $("pair").hidden = false;
}

$("pair-form").onsubmit = async (event) => {
  event.preventDefault();
  $("pair-error").textContent = "";
  const response = await fetch("/api/pair", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: $("code").value.replace(/\D/g, ""), pin: $("pin").value,
                           name: $("device-name").value }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) return ($("pair-error").textContent = data.error || "That didn't work.");
  token = data.token;
  localStorage.setItem("jarvis-token", token);
  start();
};

/* Chat */

function addMessage(role, text) {
  const message = make("div", `msg ${role}`);
  if (role === "jarvis") renderReply(message, text);
  else message.textContent = text;
  $("chat").append(message);
  message.scrollIntoView({ block: "end" });
  return message;
}

async function ask(text) {
  addMessage("you", text);
  const pending = addMessage("jarvis waiting", "…");
  try {
    const { request_id } = await api("/api/ask", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    expect(request_id, pending);
  } catch (error) {
    pending.textContent = error.message;
  }
}

/* An instant reply can arrive before the answer to the request itself. */
function expect(requestId, pending) {
  if (early.has(requestId)) {
    showReply(pending, early.get(requestId));
    early.delete(requestId);
  } else waiting.set(requestId, pending);
}

function showReply(pending, text) {
  pending.className = "msg jarvis";
  renderReply(pending, text);
}

$("ask-form").onsubmit = (event) => {
  event.preventDefault();
  const text = $("ask").value.trim();
  if (!text) return;
  $("ask").value = "";
  ask(text);
};

let recorder = null;
$("record").onclick = async () => {
  if (recorder) return recorder.stop();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    return addMessage("jarvis", "The microphone isn't allowed for this page.");
  }
  const chunks = [];
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    $("record").classList.remove("on");
    recorder = null;
    const pending = addMessage("jarvis waiting", "Listening to your voice note…");
    try {
      const { text, request_id } = await api("/api/voice", { method: "POST", body: new Blob(chunks) });
      pending.before(Object.assign(make("div", "msg you"), { textContent: `🎙 ${text}` }));
      pending.textContent = "…";
      expect(request_id, pending);
    } catch (error) {
      pending.textContent = error.message;
    }
  };
  recorder.start();
  $("record").classList.add("on");
};

/* Tasks, approvals, files */

function fill(list, items, draw, empty) {
  list.replaceChildren(...(items.length ? items.map(draw) : [make("li", "empty", empty)]));
}

function drawJob(job) {
  const item = make("li");
  item.append(make("span", "status", job.status.replace("_", " ")), make("span", "", job.goal));
  if (["queued", "working", "waiting", "needs_you", "verifying"].includes(job.status)) {
    const cancel = make("button", "", "Cancel");
    cancel.onclick = async () => {
      cancel.disabled = true;
      const { said } = await api(`/api/jobs/${job.id}/cancel`, { method: "POST" });
      item.append(make("small", "", said));
      refresh();
    };
    const row = make("div", "row");
    row.append(cancel);
    item.append(row);
  }
  return item;
}

function drawApproval(approval) {
  const item = make("li");
  item.append(make("span", "", approval.summary));
  if (approval.preview) item.append(make("small", "", approval.preview));
  const row = make("div", "row");
  if (approval.phone_ok && state.can_approve) {
    for (const yes of [false, true]) {
      const button = make("button", "", yes ? "Yes" : "No");
      button.onclick = () => answer(approval, yes, item);
      row.append(button);
    }
  } else {
    row.append(make("small", "", "Answer this one at the PC."));
  }
  item.append(row);
  return item;
}

function askPin(question) {
  return new Promise((resolve) => {
    $("pin-question").textContent = question;
    $("pin-answer").value = "";
    $("pin-dialog").onclose = () => resolve($("pin-dialog").returnValue === "ok" ? $("pin-answer").value : null);
    $("pin-dialog").showModal();
  });
}

async function answer(approval, yes, item) {
  const pin = await askPin(`${yes ? "Approve" : "Decline"}: ${approval.summary}`);
  if (pin === null) return;
  try {
    const { said } = await api(`/api/approvals/${approval.id}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ yes, pin }) });
    item.replaceChildren(make("small", "", said));
  } catch (error) {
    item.append(make("small", "error", error.message));
  }
}

function drawFile(file) {
  const item = make("li");
  const open = make("a", "", file.name);
  open.href = "#";
  open.onclick = async (event) => {
    event.preventDefault();
    const response = await fetch(`/api/files/${file.id}`, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) return item.append(make("small", "error", "It isn't there any more."));
    window.open(URL.createObjectURL(await response.blob()), "_blank");
  };
  item.append(open, make("small", "", `${new Date(file.made * 1000).toLocaleString()} · ${Math.ceil(file.size / 1024)} KB`));
  return item;
}

function showApprovals(approvals) {
  state.approvals = approvals;
  fill($("approvals"), approvals, drawApproval, "Nothing waits for your yes.");
  $("needs-count").hidden = !approvals.length;
  $("needs-count").textContent = approvals.length;
}

async function refresh() {
  state = await api("/api/state");
  $("private").hidden = !state.private;
  fill($("jobs"), state.jobs, drawJob, "No recent jobs.");
  fill($("files"), state.files, drawFile, "Jarvis hasn't made any files yet.");
  showApprovals(state.approvals);
}

/* Live updates: replies to this phone's questions, approvals and jobs. */

function listen() {
  const source = new EventSourceWithToken();
  source.onmessage = (event) => {
    if (event.type === "reply") {
      const pending = waiting.get(event.request_id);
      waiting.delete(event.request_id);
      if (pending) showReply(pending, event.text);
      else {
        early.set(event.request_id, event.text);
        setTimeout(() => {
          if (early.delete(event.request_id)) addMessage("jarvis", event.text);
        }, 3000);
      }
    } else if (event.type === "note") addMessage("jarvis", event.text);
    else if (event.type === "approvals") showApprovals(event.approvals);
    else if (event.type === "job") refresh();
    else if (event.type === "bye") forget();
  };
}

/* EventSource can't send headers, so read the stream with fetch. Reconnects after a break. */
function EventSourceWithToken() {
  const source = { onmessage: null };
  (async function connect() {
    while (token) {
      try {
        const response = await fetch("/api/events", { headers: { Authorization: `Bearer ${token}` } });
        if (response.status === 401) return forget();
        $("connection").classList.add("on");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let end;
          while ((end = buffer.indexOf("\n\n")) >= 0) {
            const line = buffer.slice(0, end);
            buffer = buffer.slice(end + 2);
            if (line.startsWith("data: ")) source.onmessage?.(JSON.parse(line.slice(6)));
          }
        }
      } catch { /* the PC is asleep or Tailscale is off: try again */ }
      $("connection").classList.remove("on");
      await new Promise((resolve) => setTimeout(resolve, 5000));
    }
  })();
  return source;
}

for (const button of document.querySelectorAll("nav button")) {
  button.onclick = () => {
    for (const other of document.querySelectorAll("nav button")) other.classList.toggle("on", other === button);
    for (const tab of document.querySelectorAll(".tab")) tab.hidden = tab.id !== `tab-${button.dataset.tab}`;
    if (button.dataset.tab !== "chat") refresh();
  };
}

async function start() {
  $("pair").hidden = true;
  $("app").hidden = false;
  try {
    await refresh();
  } catch {
    return;
  }
  $("chat").replaceChildren();
  for (const line of state.chat) addMessage(line.role === "you" ? "you" : "jarvis", line.text);
  listen();
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
if (token) start();
else forget();
