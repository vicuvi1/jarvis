/* Pairing, chat, calling Jarvis, tasks, approvals and files, and the live connection to the PC.
   Loaded last: phone.js has the helpers, control.js the Home and Control pages. */

const waiting = new Map();
const early = new Map();
let sending = 0; // questions on their way: the chat isn't drawn again meanwhile

$("pair-form").onsubmit = async (event) => {
  event.preventDefault();
  $("pair-error").textContent = "";
  let response;
  try {
    response = await fetch("/api/pair", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("code").value.replace(/\D/g, ""), pin: $("pin").value,
                             name: $("device-name").value }),
    });
  } catch {
    return ($("pair-error").textContent = "I can't reach your PC. Is Tailscale on, here and there?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    $("code-field").hidden = false;
    return ($("pair-error").textContent = data.error || "That didn't work.");
  }
  $("pair-form").reset();
  token = data.token;
  localStorage.setItem("jarvis-token", token);
  start();
};

/* The QR code on the PC opens this page with "#code=123456": then only the PIN is missing. */
function takeCode() {
  const code = /^#code=(\d{6})$/.exec(location.hash)?.[1];
  if (!code) return;
  history.replaceState(null, "", "/");
  if (token) return;
  $("code").value = code;
  $("code-field").hidden = true;
  $("pair-how").textContent = "Almost done. Choose a PIN for this phone.";
}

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
  const pending = addMessage("jarvis waiting", "Thinking…");
  sending += 1;
  try {
    const { request_id } = await (await post("/api/ask", { text })).json();
    expect(request_id, pending);
  } catch (error) {
    pending.textContent = error.message;
  }
  sending -= 1;
}

/* An instant reply can arrive before the answer to the request itself. */
function expect(requestId, pending) {
  if (early.has(requestId)) {
    showReply(pending, early.get(requestId));
    early.delete(requestId);
  } else waiting.set(requestId, pending);
}

function showReply(pending, text) {
  const forCall = pending.dataset.call === "1";
  pending.className = "msg jarvis";
  renderReply(pending, text);
  if (forCall) callSpeak(text);
}

$("ask-form").onsubmit = (event) => {
  event.preventDefault();
  const text = $("ask").value.trim();
  if (!text) return;
  $("ask").value = "";
  ask(text);
};

/* A photo: made smaller here, then it is in the conversation and the next question can be about it. */
$("photo").onclick = () => $("photo-file").click();
$("photo-file").onchange = async () => {
  const file = $("photo-file").files[0];
  $("photo-file").value = "";
  if (!file) return;
  const note = addMessage("jarvis waiting", "Sending the photo…");
  try {
    const picture = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(picture.width, picture.height));
    const canvas = make("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
    const small = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    await api("/api/picture", { method: "POST", body: small });
    note.textContent = "I have your photo. What would you like to know about it?";
    $("ask").focus();
  } catch (error) {
    note.textContent = error.message || "That photo couldn't be sent.";
  }
};

/* "Share" in another app (Android, once Jarvis is on the home screen) opens this page with the text. It only
   fills in the box: nothing is asked until you press send. */
function takeShared() {
  const shared = new URLSearchParams(location.search);
  const parts = ["title", "text", "url"].map((name) => shared.get(name)).filter(Boolean);
  if (!parts.length) return;
  history.replaceState(null, "", "/");
  openTab("chat");
  $("ask").value = [...new Set(parts)].join(" ").slice(0, 1000);
  $("ask").focus();
}

let recorder = null;
$("record").onclick = async () => {
  if (recorder) return recorder.stop();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  }
  const chunks = [];
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    $("record").classList.remove("on");
    $("record").setAttribute("aria-label", "Voice note");
    recorder = null;
    sending += 1;
    const pending = addMessage("jarvis waiting", "Listening to your voice note…");
    try {
      const { text, request_id } = await api("/api/voice", { method: "POST", body: new Blob(chunks) });
      pending.before(make("div", "msg you", text));
      pending.textContent = "Thinking…";
      expect(request_id, pending);
    } catch (error) {
      pending.textContent = error.message;
    }
    sending -= 1;
  };
  recorder.start();
  $("record").classList.add("on");
  $("record").setAttribute("aria-label", "Stop and send");
};

/* Calling Jarvis: hands-free, like a phone call. Free: it runs over Tailscale like the rest of
   the page. A sentence ends after a second of quiet; it goes up as a voice note, and the
   spoken part of the answer is read out by the phone's own voice. The mic rests meanwhile. */

const call = { on: false, stream: null, context: null, meter: null, recorder: null, state: "",
               loudAt: 0, quietSince: 0, floor: 0.01, timer: null, lock: null, timeout: null };
const QUIET_MS = 1000;
const LONGEST_MS = 30000;

function callState(state, words) {
  call.state = state;
  $("call-state").textContent = $("talk-label").textContent = words;
  $("call").dataset.state = state;
}

async function startCall() {
  try {
    call.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  }
  call.on = true;
  call.context = new AudioContext();
  call.meter = call.context.createAnalyser();
  call.meter.fftSize = 1024;
  call.context.createMediaStreamSource(call.stream).connect(call.meter);
  call.lock = await navigator.wakeLock?.request("screen").catch(() => null);
  $("call").classList.add("on");
  $("call-bar").hidden = false;
  // iPhones speak later only if they spoke once right after a tap
  speechSynthesis.speak(new SpeechSynthesisUtterance(""));
  callState("listening", "Listening…");
  call.timer = setInterval(callTick, 50);
}

function stopCall() {
  call.on = false;
  clearInterval(call.timer);
  clearTimeout(call.timeout);
  if (call.recorder && call.recorder.state !== "inactive") { call.recorder.onstop = null; call.recorder.stop(); }
  call.recorder = null;
  call.stream?.getTracks().forEach((track) => track.stop());
  call.context?.close();
  call.lock?.release?.();
  speechSynthesis.cancel();
  $("call").classList.remove("on");
  $("talk-label").textContent = "Talk to Jarvis";
  $("call-bar").hidden = true;
}

function level() {
  const samples = new Float32Array(call.meter.fftSize);
  call.meter.getFloatTimeDomainData(samples);
  return Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);
}

function callTick() {
  if (!call.on || call.state !== "listening") return;
  const now = Date.now();
  const loud = level();
  if (!call.recorder) call.floor = call.floor * 0.95 + loud * 0.05;
  const speaking = loud > Math.max(0.02, call.floor * 3);
  if (speaking) {
    call.quietSince = 0;
    if (!call.recorder) {
      call.loudAt = now;
      const chunks = [];
      call.recorder = new MediaRecorder(call.stream);
      call.recorder.ondataavailable = (event) => chunks.push(event.data);
      call.recorder.onstop = () => sendCallSentence(new Blob(chunks), Date.now() - call.loudAt);
      call.recorder.start();
    }
  } else if (call.recorder) {
    call.quietSince = call.quietSince || now;
    if (now - call.quietSince > QUIET_MS || now - call.loudAt > LONGEST_MS) {
      callState("thinking", "Jarvis is thinking…");
      call.recorder.stop();
      call.recorder = null;
    }
  }
}

async function sendCallSentence(blob, ms) {
  if (!call.on) return;
  if (ms < 1300) return callState("listening", "Listening…");
  const pending = addMessage("jarvis waiting", "Thinking…");
  pending.dataset.call = "1";
  sending += 1;
  try {
    const { text, request_id } = await api("/api/voice", { method: "POST", body: blob });
    pending.before(make("div", "msg you", text));
    expect(request_id, pending);
    call.timeout = setTimeout(() => call.state === "thinking" && callState("listening", "Listening…"), 45000);
  } catch (error) {
    pending.textContent = error.message;
    pending.dataset.call = "";
    callState("listening", "Listening…");
  }
  sending -= 1;
}

function callSpeak(text) {
  if (!call.on) return;
  clearTimeout(call.timeout);
  const spoken = splitReply(text).spoken.replace(/[*_#`>|]/g, " ").trim();
  if (!spoken) return callState("listening", "Listening…");
  callState("speaking", "Jarvis is speaking…");
  const line = new SpeechSynthesisUtterance(spoken);
  line.lang = document.documentElement.lang || "en";
  line.onend = line.onerror = () => call.on && setTimeout(() => callState("listening", "Listening…"), 300);
  speechSynthesis.speak(line);
}

$("call").onclick = () => (call.on ? stopCall() : startCall());
$("hang-up").onclick = stopCall;

/* Tasks, approvals, files */

const JOB_WORDS = { queued: "Waiting for its turn", working: "Working", waiting: "Waiting", needs_you: "Needs you", paused: "Paused",
  verifying: "Checking", done: "Done", partial: "Partly done", failed: "Didn't work", cancelled: "Cancelled", uncertain: "May have run" };
const GOING_ON = ["queued", "working", "waiting", "needs_you", "paused", "verifying"];

function drawJob(job) {
  const item = make("li", "job");
  const words = make("div");
  words.append(make("span", "", job.goal), make("small", job.status === "needs_you" ? "amber" : "", JOB_WORDS[job.status] || job.status));
  item.append(words);
  if (GOING_ON.includes(job.status)) {
    const cancel = button("Cancel", async () => {
      cancel.disabled = true;
      try {
        toast((await api(`/api/jobs/${job.id}/cancel`, { method: "POST" })).said);
      } catch (error) {
        toast(error.message, true);
      }
      refresh();
    });
    item.append(cancel);
  }
  return item;
}

function drawApproval(approval) {
  const item = make("article", "card needs");
  item.append(make("b", "", approval.summary));
  if (approval.preview) item.append(make("p", "preview", approval.preview));
  if (approval.phone_ok && state.can_approve) {
    const row = make("div", "answers");
    row.append(button("No", () => answer(approval, false, item)), button("Yes", () => answer(approval, true, item), "main"));
    item.append(row);
  } else item.append(make("small", "", "Answer this one at the PC."));
  return item;
}

async function answer(approval, yes, item) {
  let wrong = "";
  for (;;) {
    const pin = await askPin(`${yes ? "Yes" : "No"} to: ${approval.summary}`, wrong);
    if (pin === null) return;
    try {
      const { said } = await (await post(`/api/approvals/${approval.id}`, { yes, pin })).json();
      toast(said);
      return item.remove();
    } catch (error) {
      if (error.message !== "Wrong PIN.") return toast(error.message, true);
      wrong = error.message;
    }
  }
}

function drawFile(file) {
  const item = make("li", "file");
  const open = button("", async () => {
    open.disabled = true;
    try {
      const url = URL.createObjectURL(await (await request(`/api/files/${file.id}`)).blob());
      const link = make("a");
      Object.assign(link, { href: url, target: "_blank", rel: "noopener" });
      if (!/\.(pdf|png|jpe?g|gif|webp|svg|txt|mp[34]|webm)$/i.test(file.name)) link.download = file.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (error) {
      toast(error.message, true);
    }
    open.disabled = false;
  }, "open");
  const size = file.size > 900000 ? `${(file.size / 1048576).toFixed(1)} MB` : `${Math.ceil(file.size / 1024)} KB`;
  open.append(make("span", "", file.name),
    make("small", "", `${new Date(file.made * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, ${size}`));
  item.append(open);
  return item;
}

$("send-file").onclick = () => $("file-picker").click();
$("file-picker").onchange = async () => {
  const file = $("file-picker").files[0];
  $("file-picker").value = "";
  if (!file) return;
  $("send-file").disabled = true;
  $("send-file").textContent = "Sending…";
  try {
    toast((await api("/api/files", { method: "POST", body: file, headers: { "X-File-Name": encodeURIComponent(file.name) } })).said);
    refresh();
  } catch (error) {
    toast(error.message, true);
  }
  $("send-file").disabled = false;
  $("send-file").textContent = "Send a file to the PC";
};

function showApprovals(approvals) {
  state.approvals = approvals;
  $("approvals").replaceChildren(...approvals.map(drawApproval));
  $("home-needs").replaceChildren(...approvals.map(drawApproval));
  $("needs-count").hidden = !approvals.length;
  $("needs-count").textContent = approvals.length;
}

async function refresh() {
  state = await api("/api/state");
  $("private").hidden = !state.private;
  rows($("jobs"), state.jobs, drawJob, "No background tasks. Ask for one in the chat, like “research a weekend trip in the background”.");
  rows($("files"), state.files, drawFile, "Nothing yet. What Jarvis makes for you shows up here.");
  showApprovals(state.approvals);
}

function refreshTab() {
  if (tab === "home") showHome();
  if (tab === "control") look();
  refresh().catch(() => {});
}

function drawChat() {
  if (sending) return;
  const last = [...waiting.keys()].pop();
  const forCall = waiting.get(last)?.dataset.call;
  waiting.clear();
  $("chat").replaceChildren();
  for (const line of state.chat) addMessage(line.role === "you" ? "you" : "jarvis", line.text);
  if (!state.chat.length) $("chat").append(make("p", "empty", "Ask anything, or hold a conversation with the microphone. It is the same conversation as on your PC."));
  if (last && state.chat.at(-1)?.role === "you") {
    const pending = addMessage("jarvis waiting", "Thinking…");
    if (forCall) pending.dataset.call = forCall;
    waiting.set(last, pending);
  }
}

/* Live updates while the page is open: answers, approvals and jobs. EventSource can't send the token,
   so the stream is read with fetch. A closed page lets go of it: then answers come as notifications. */

function onEvent(event) {
  if (event.type === "reply") {
    const pending = waiting.get(event.request_id);
    waiting.delete(event.request_id);
    if (pending) return showReply(pending, event.text);
    early.set(event.request_id, event.text);
    setTimeout(() => {
      if (early.delete(event.request_id)) addMessage("jarvis", event.text);
    }, 3000);
  } else if (event.type === "note") addMessage("jarvis", event.text);
  else if (event.type === "approvals") showApprovals(event.approvals);
  else if (event.type === "job") refresh().catch(() => {});
  else if (event.type === "bye") forget();
}

let stream = null; // an AbortController while connected or trying
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function connection(on) {
  $("connection").textContent = on ? "Connected" : "Connecting…";
  $("connection").classList.toggle("on", on);
  if (on) $("lost").hidden = true;
}

async function readStream(signal) {
  const response = await request("/api/events", { signal });
  await refresh();
  drawChat();
  connection(true);
  refreshTab();
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const line = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)));
    }
  }
}

async function listen() {
  if (stream) return;
  const mine = (stream = new AbortController());
  let tries = 0;
  while (token && !mine.signal.aborted) {
    try {
      await readStream(mine.signal);
      tries = 0;
    } catch { tries += 1; }
    if (mine.signal.aborted) return;
    connection(false);
    $("lost").hidden = tries < 2;
    await pause(tries < 3 ? 1500 : 5000);
  }
  if (stream === mine) stream = null;
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (token) listen();
  } else if (!call.on) {
    stream?.abort();
    stream = null;
  }
});

function start() {
  $("pair").hidden = true;
  $("app").hidden = false;
  hello();
  listen();
}

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js");
  navigator.serviceWorker.addEventListener("message", (event) => openTab(event.data?.tab));
}
takeCode();
const wanted = new URLSearchParams(location.search).get("tab");
takeShared();
if (token) {
  start();
  if (wanted) openTab(wanted);
} else forget();
