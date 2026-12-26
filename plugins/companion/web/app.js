/* Pairing, chat, calling Jarvis, tasks, approvals and files, and the live connection to the PC.
   Loaded last: phone.js has the helpers, control.js the Home and Control pages. */

const waiting = new Map();
const early = new Map();
let newestPart = null; // of an answer being written; it can come before the answer to the request too
let sending = 0; // things on their way: the chat isn't drawn again meanwhile
let drawLater = false; // it should have been: a phone that shows its camera leaves the page for a moment

function sent() {
  sending -= 1;
  if (sending || !drawLater) return;
  refresh().then(drawChat).catch(() => {});
}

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
    if (response.status === 403) {
      scanned = ""; // a code works once, also a wrong try
      showPairing();
    }
    return ($("pair-error").textContent = data.error || "That didn't work.");
  }
  $("pair-form").reset();
  scanned = "";
  token = data.token;
  localStorage.setItem("jarvis-token", token);
  start();
};

/* The QR code on the PC opens this page with "#code=123456": then only the PIN is missing. It is kept
   while this phone still has an old token, in case the PC has forgotten that one. */
let scanned = "";
let inSafari = false; // the user of an iPhone wants it without the Home Screen
const HOW = $("pair-how").textContent;

function takeCode() {
  scanned = /^#code=(\d{6})$/.exec(location.hash)?.[1] || "";
  if (scanned) history.replaceState(null, "", "/");
}

function showPairing() {
  const installFirst = onIphone() && !installed() && !inSafari;
  $("install-first").hidden = !installFirst;
  $("pair-form").hidden = installFirst;
  $("install-code").textContent = scanned ? `${scanned.slice(0, 3)} ${scanned.slice(3)}` : "from the PC";
  $("code").value = scanned;
  $("code-field").hidden = Boolean(scanned);
  $("pair-how").textContent = installFirst ? "Two steps first, then it works like any app on your iPhone."
    : scanned ? "Almost done. Choose a PIN for this phone." : HOW;
}
$("pair-here").onclick = () => {
  inSafari = true;
  showPairing();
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

const SLOW_MS = 60000;

async function ask(text) {
  addMessage("you", text);
  const pending = addMessage("jarvis waiting", "Thinking…");
  sending += 1;
  try {
    const { request_id } = await (await post("/api/ask", { text })).json();
    expect(request_id, pending);
  } catch (error) {
    pending.textContent = error.message;
    toast(error.message, true);
  }
  sent();
}

/* An instant reply can arrive before the answer to the request itself. */
function expect(requestId, pending) {
  if (early.has(requestId)) {
    showReply(pending, early.get(requestId));
    early.delete(requestId);
  } else {
    waiting.set(requestId, pending);
    if (newestPart?.request_id === requestId) showPart(pending, newestPart);
    setTimeout(() => {
      if (waiting.get(requestId) === pending && !pending.dataset.live) pending.textContent = "Still waiting. Jarvis may be busy at the PC. The answer comes here.";
    }, SLOW_MS);
  }
}

function showReply(pending, text) {
  const forCall = pending.dataset.call === "1";
  if (call.byName) $("standby-jarvis").textContent = splitReply(text).spoken;
  const follow = atTheEnd();
  pending.className = "msg jarvis";
  pending.removeAttribute("aria-busy");
  renderReply(pending, text);
  if (follow) scrollToEnd();
  if (forCall) callSpeak(text);
}

const HALF_A_ROW = /\n\|[^\n]*$/; // of a table: shown once it is whole

/* The answer while it is being written: the words so far, and under them what Jarvis is doing. The
   screen reader waits for the whole answer. */
function showPart(pending, { text, step }) {
  const follow = atTheEnd();
  pending.dataset.live = "1";
  pending.setAttribute("aria-busy", "true");
  pending.classList.toggle("waiting", !text);
  renderReply(pending, text.replace(HALF_A_ROW, ""));
  if (step) pending.append(make("p", "step", `${step}…`));
  if (follow) scrollToEnd();
}

/* Only follows the answer down when the user hasn't scrolled up to read. */
const atTheEnd = () => $("chat").scrollHeight - $("chat").scrollTop - $("chat").clientHeight < 60;
const scrollToEnd = () => ($("chat").scrollTop = $("chat").scrollHeight);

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
  sending += 1;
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
    toast(note.textContent, true);
  }
  sent();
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

const LONGEST_NOTE_MS = 115000; // the PC listens to two minutes
let recorder = null;

function dropRecording() {
  if (!recorder) return;
  recorder.dropped = true;
  recorder.stop();
}

$("record").onclick = async () => {
  if (recorder) return recorder.stop();
  if (call.on) return endCall();
  $("record").disabled = true; // a second tap while the phone asks for the microphone
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch {
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  } finally {
    $("record").disabled = false;
  }
  const chunks = [];
  const mine = (recorder = new MediaRecorder(stream));
  const tooLong = setTimeout(() => mine.stop(), LONGEST_NOTE_MS);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    $("record").classList.remove("on");
    $("record").setAttribute("aria-label", "Voice note");
    recorder = null;
    clearTimeout(tooLong);
    if (mine.dropped) return;
    sending += 1;
    const pending = addMessage("jarvis waiting", "Listening to your voice note…");
    try {
      const { text, request_id } = await api("/api/voice", { method: "POST", body: new Blob(chunks) });
      pending.before(make("div", "msg you", text));
      pending.textContent = "Thinking…";
      expect(request_id, pending);
    } catch (error) {
      pending.textContent = error.message;
      toast(error.message, true);
    }
    sent();
  };
  recorder.start();
  $("record").classList.add("on");
  $("record").setAttribute("aria-label", "Stop and send");
};

/* Calling Jarvis: hands-free, like a phone call. Free: it runs over Tailscale like the rest of
   the page. First a live line (live.js), where both sides can talk at once. When the PC has none, the
   call takes turns: it records all the time while it listens, so the first word isn't cut off; a sentence
   ends after a second of quiet and goes up as a voice note, and the spoken part of the answer is
   read out by the phone's own voice. The mic rests meanwhile. */

const call = { on: false, stream: null, context: null, meter: null, recorder: null, state: "",
               startedAt: 0, loudAt: 0, quietSince: 0, floor: 0.01, timer: null, lock: null, timeout: null };
const QUIET_MS = 1000;
const LONGEST_MS = 30000;
const SHORTEST_MS = 250; // a click or a cough
const NOTHING_SAID_MS = 8000; // then the recording starts again, so it never gets long

const LIVE_WORDS = { waiting: "Say “Jarvis” and what you want", listening: "Listening…", hearing: "I hear you…", thinking: "Jarvis is thinking…", speaking: "Jarvis is speaking…" };
const CALL_BACK_MS = [300, 1000, 2000, 4000, 8000]; // the line dropped: how long before each new try

function callState(state, words) {
  call.state = state;
  $("standby").dataset.state = state;
  $("standby-state").textContent = words;
  $("call-state").textContent = $("talk-label").textContent = words;
  $("call").dataset.state = state;
}

async function openCallSocket() {
  closeCallSocket();
  try {
    const resp = await post("/api/call/ticket", {});
    const { ticket } = await resp.json();
    if (!ticket || !call.on) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/call/ws?ticket=${encodeURIComponent(ticket)}`);
    ws.binaryType = "blob";
    call.ws = ws;
    ws.onmessage = (event) => {
      if (call.ws !== ws || !call.on) return;
      if (event.data instanceof Blob) {
        playCallAudioBlob(event.data);
        return;
      }
      let msg;
      try { msg = JSON.parse(event.data); } catch { return; }
      if (msg.type === "transcript" && msg.text) {
        if (call.pending) call.pending.before(make("div", "msg you", msg.text));
      } else if (msg.type === "reply_text") {
        call.lastReply = msg.text || "";
        if (call.pending) {
          call.pending.className = "msg jarvis";
          renderReply(call.pending, call.lastReply);
          call.pending = null;
        }
      } else if (msg.type === "audio_end") {
        if (!msg.has_audio && call.lastReply) {
          const spoken = splitReply(call.lastReply).spoken.replace(/[*_#`>|]/g, " ").trim();
          if (spoken) fallbackSpeak(spoken);
          else callListen();
        }
      } else if (msg.type === "error") {
        if (call.pending) {
          call.pending.textContent = msg.error || "Didn't catch that.";
          call.pending = null;
        }
        callListen();
      }
    };
    ws.onclose = () => { if (call.ws === ws) call.ws = null; };
    ws.onerror = () => { if (call.ws === ws) { ws.close(); call.ws = null; } };
  } catch { /* fall back cleanly to HTTP /api/voice + /api/speak */ }
}

function closeCallSocket() {
  if (call.ws) {
    call.ws.onclose = call.ws.onerror = call.ws.onmessage = null;
    try { call.ws.close(); } catch {}
    call.ws = null;
  }
  call.pending = null;
}

function playCallAudioBlob(blob) {
  if (!call.on || !blob?.size) return callListen();
  clearTimeout(call.timeout);
  endRecording(false);
  stopPhoneAudio();
  callState("speaking", "Jarvis is speaking…");
  const url = (call.audioUrl = URL.createObjectURL(blob));
  const audio = (call.audio = new Audio(url));
  const done = () => {
    if (call.audio !== audio) return;
    stopPhoneAudio();
    call.timeout = setTimeout(callListen, 220);
  };
  audio.onended = done;
  audio.onerror = () => {
    if (call.audio !== audio) return;
    stopPhoneAudio();
    const spoken = splitReply(call.lastReply || "").spoken.replace(/[*_#`>|]/g, " ").trim();
    if (spoken) fallbackSpeak(spoken);
    else callListen();
  };
  call.timeout = setTimeout(done, 45000);
  audio.play().catch(() => {
    stopPhoneAudio();
    const spoken = splitReply(call.lastReply || "").spoken.replace(/[*_#`>|]/g, " ").trim();
    if (spoken) fallbackSpeak(spoken);
    else callListen();
  });
}

/* byName: the phone lies nearby and waits for "Jarvis, ...". That needs the live line, never turns. */
async function startCall(byName = false) {
  if (call.on) return;
  call.on = true;
  call.byName = byName;
  const mine = (call.id = {});
  if (!byName) {
    // Both only work right after a tap on an iPhone, so before the question about the microphone
    speechSynthesis.speak(new SpeechSynthesisUtterance(""));
    call.context = new AudioContext();
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    if (call.id !== mine) return;
    endCall();
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  }
  if (call.id !== mine) return stream.getTracks().forEach((track) => track.stop()); // ended while the phone asked
  call.stream = stream;
  stream.getAudioTracks()[0].onended = () => call.id === mine && micGone();
  await call.context?.resume();
  if (call.id !== mine) return;
  $("call").classList.add("on");
  $("call-bar").hidden = false;
  callState("calling", byName ? "Connecting to your PC…" : "Calling Jarvis…");
  if (byName) showStandby();
  stayOn();
  if (await goLive(mine)) return;
  if (byName) callBack(mine);
  else takeTurns();
}

/* Listening for the name goes on until it is switched off: also after the page was closed or another app
   had the microphone, it starts again as soon as the page is open. */
const LISTEN = "jarvis-listen";

function listenForName(on) {
  if (!on) return endCall();
  localStorage.setItem(LISTEN, "on");
  if (call.on) stopCall();
  startCall(true);
}

function listenAgain() {
  if (token && !call.on && localStorage.getItem(LISTEN)) startCall(true);
}

/* The user ended it, so it doesn't start again by itself. */
function endCall() {
  localStorage.removeItem(LISTEN);
  stopCall();
}

function showStandby() {
  $("listen-switch").setAttribute("aria-checked", "true");
  $("standby-you").textContent = $("standby-jarvis").textContent = "";
  if (!$("standby").open) $("standby").showModal();
}

$("listen-switch").onclick = () => listenForName(!(call.on && call.byName));
$("standby-stop").onclick = endCall;
$("standby-close").onclick = () => $("standby").close();

/* True when the live line is there, or the call ended meanwhile. */
async function goLive(mine) {
  let line;
  try {
    line = await openLine(call.stream, {
      state: (name) => call.id === mine && callState(name, LIVE_WORDS[name] || ""),
      heard: (words, requestId) => call.id === mine && liveHeard(words, requestId),
      lost: () => call.id === mine && callBack(mine),
    }, call.byName);
  } catch (error) {
    if (call.id !== mine) return true;
    if (call.byName) callState("calling", error.status ? error.message : "I can't reach your PC. I keep trying…");
    if (call.byName || error.status !== 403) return false;
    stopCall();
    toast(error.message, true);
    return true;
  }
  if (call.id !== mine) line.close();
  else {
    call.live = line;
    if (call.byName) setTimeout(() => call.live === line && line.audio.paused && toast("Tap the screen once, so you can hear Jarvis."), 1000);
  }
  return true;
}

/* The line dropped (another network, Jarvis was closed): the call goes on by itself once it can. */
async function callBack(mine) {
  call.live = null;
  if (!call.byName) callState("calling", "Calling Jarvis back…");
  for (let tries = 0; call.byName || tries < CALL_BACK_MS.length; tries += 1) {
    await pause(CALL_BACK_MS[Math.min(tries, CALL_BACK_MS.length - 1)]);
    if (call.id !== mine || (await goLive(mine))) return;
  }
  takeTurns();
}

function liveHeard(words, requestId) {
  $("standby-you").textContent = words;
  $("standby-jarvis").textContent = "";
  addMessage("you", words);
  expect(requestId, addMessage("jarvis waiting", "Thinking…"));
}

/* Without a live line: one sentence, then its answer. */
function takeTurns() {
  if (!call.on) return;
  call.meter = call.context.createAnalyser();
  call.meter.fftSize = 1024;
  call.context.createMediaStreamSource(call.stream).connect(call.meter);
  call.timer = setInterval(callTick, 50);
  openCallSocket();
  callListen();
}

/* The screen stays on during a call. The phone lets go of this each time the page is left. */
async function stayOn() {
  const lock = await navigator.wakeLock?.request("screen").catch(() => null);
  if (call.on) call.lock = lock;
  else lock?.release();
}

function micGone() {
  stopCall();
  if (localStorage.getItem(LISTEN)) return toast("Another app took the microphone. I listen again once you open this page.", true);
  toast("The phone took the microphone away. Tap Talk to Jarvis to go on.", true);
}

/* Back after a locked screen or a real phone call: the sound was paused, or the microphone is gone. */
async function wakeCall() {
  if (!call.stream) return;
  if (call.stream.getAudioTracks()[0].readyState === "ended") return micGone();
  stayOn();
  await call.context?.resume().catch(() => {});
  if (call.live) call.live.audio.play().catch(() => {});
  else if (call.state === "listening") callListen();
}

function stopCall() {
  if (!call.on) return;
  call.on = false;
  call.id = null;
  clearInterval(call.timer);
  clearTimeout(call.timeout);
  endRecording(false);
  closeCallSocket();
  call.live?.close();
  call.live = null;
  call.stream?.getTracks().forEach((track) => track.stop());
  call.context?.close();
  call.lock?.release?.();
  call.stream = call.context = call.lock = null;
  stopPhoneAudio();
  speechSynthesis.cancel();
  $("listen-switch").setAttribute("aria-checked", "false");
  if ($("standby").open) $("standby").close();
  $("call").classList.remove("on");
  $("talk-label").textContent = "Talk to Jarvis";
  $("call-bar").hidden = true;
}

function stopPhoneAudio() {
  call.audioAbort?.abort();
  call.audioAbort = null;
  if (call.audio) {
    call.audio.onended = call.audio.onerror = null;
    call.audio.pause();
    call.audio = null;
  }
  if (call.audioUrl) {
    URL.revokeObjectURL(call.audioUrl);
    call.audioUrl = null;
  }
}

function callListen() {
  if (!call.on) return;
  clearTimeout(call.timeout);
  endRecording(false);
  callState("listening", "Listening…");
  call.startedAt = Date.now();
  call.loudAt = call.quietSince = 0;
  const chunks = [];
  const mine = (call.recorder = new MediaRecorder(call.stream));
  mine.ondataavailable = (event) => chunks.push(event.data);
  mine.onstop = () => mine.wanted && sendCallSentence(new Blob(chunks));
  mine.start();
}

function endRecording(wanted) {
  const mine = call.recorder;
  call.recorder = null;
  if (!mine || mine.state === "inactive") return;
  mine.wanted = wanted;
  mine.stop();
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
  if (!call.loudAt) call.floor = call.floor * 0.95 + loud * 0.05;
  if (loud > Math.max(0.02, call.floor * 3)) {
    call.loudAt = call.loudAt || now;
    call.quietSince = 0;
  } else if (call.loudAt) call.quietSince = call.quietSince || now;
  if (!call.loudAt) {
    if (now - call.startedAt > NOTHING_SAID_MS) callListen();
    return;
  }
  const quiet = call.quietSince && now - call.quietSince > QUIET_MS;
  if (quiet && call.quietSince - call.loudAt < SHORTEST_MS) return callListen();
  if (quiet || now - call.loudAt > LONGEST_MS) {
    callState("thinking", "Jarvis is thinking…");
    endRecording(true);
  }
}

async function sendCallSentence(blob) {
  if (!call.on) return;
  const pending = addMessage("jarvis waiting", "Thinking…");
  pending.dataset.call = "1";
  if (call.ws && call.ws.readyState === WebSocket.OPEN) {
    call.pending = pending;
    call.lastReply = "";
    call.timeout = setTimeout(() => call.state === "thinking" && callListen(), 45000);
    try {
      call.ws.send(blob);
      return;
    } catch {
      closeCallSocket();
    }
  }
  sending += 1;
  try {
    const { text, request_id } = await api("/api/voice", { method: "POST", body: blob });
    pending.before(make("div", "msg you", text));
    call.timeout = setTimeout(() => call.state === "thinking" && callListen(), 45000);
    expect(request_id, pending);
  } catch (error) {
    pending.textContent = error.message;
    pending.dataset.call = "";
    callListen();
  }
  sent();
}

function fallbackSpeak(spoken) {
  if (!call.on) return;
  const line = new SpeechSynthesisUtterance(spoken);
  line.lang = state?.language || "en";
  const over = () => {
    if (call.line !== line) return;
    call.line = null;
    call.timeout = setTimeout(callListen, 300);
  };
  call.line = line; // also keeps it: some browsers drop a line that nothing holds, and never say that it ended
  line.onend = line.onerror = over;
  call.timeout = setTimeout(over, 6000 + spoken.length * 110);
  speechSynthesis.speak(line);
}

async function callSpeak(text) {
  if (!call.on) return;
  clearTimeout(call.timeout);
  endRecording(false);
  stopPhoneAudio();
  const spoken = splitReply(text).spoken.replace(/[*_#`>|]/g, " ").trim();
  if (!spoken) return callListen();
  callState("speaking", "Jarvis is speaking…");
  const abort = (call.audioAbort = new AbortController());
  try {
    const resp = await request("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: spoken }),
      signal: abort.signal,
    });
    if (!call.on || abort.signal.aborted) return;
    if (resp.status === 204) return fallbackSpeak(spoken);
    const blob = await resp.blob();
    if (!call.on || abort.signal.aborted || !blob.size) return fallbackSpeak(spoken);
    playCallAudioBlob(blob);
  } catch {
    if (call.on && !abort.signal.aborted) {
      stopPhoneAudio();
      fallbackSpeak(spoken);
    }
  }
}

$("call").onclick = () => (call.on ? endCall() : startCall());
$("hang-up").onclick = endCall;
// A browser may keep Jarvis silent until the page has been touched
document.addEventListener("pointerdown", () => call.live?.audio.paused && call.live.audio.play().catch(() => {}));
$("call-state").onclick = () => {
  if (!call.on || call.state !== "speaking") return;
  if (call.live) return call.live.quiet();
  stopPhoneAudio();
  speechSynthesis.cancel();
  if (call.ws?.readyState === WebSocket.OPEN) call.ws.send(JSON.stringify({ type: "interrupt" }));
  callListen();
};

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

const FILE_MS = 10 * 60000;
let shownFile = null; // {file, url} while the dialog is open

/* A file is shown here, and saved or shared with a second tap: a Home Screen app on an iPhone can't open
   it in a new page, and a phone shares only right after a tap. */
function showFile(blob, name) {
  const url = URL.createObjectURL(blob);
  shownFile = { file: new File([blob], name, { type: blob.type }), url };
  $("file-name").textContent = name;
  const kind = blob.type.split("/")[0];
  const tag = { image: "img", video: "video", audio: "audio" }[kind];
  const preview = tag ? make(tag) : make("p", "hint", "Save it, or share it to an app that opens it.");
  if (tag) preview.src = url;
  if (tag === "img") preview.alt = name;
  else if (tag) preview.controls = preview.playsInline = true;
  $("file-preview").replaceChildren(preview);
  $("file-dialog").showModal();
}

$("file-save").onclick = async () => {
  const { file, url } = shownFile;
  if (navigator.canShare?.({ files: [file] })) {
    try {
      return await navigator.share({ files: [file] });
    } catch (error) {
      if (error.name === "AbortError") return; // the user closed the share sheet
    }
  }
  const link = make("a");
  Object.assign(link, { href: url, download: file.name });
  link.click();
};
$("file-close").onclick = () => $("file-dialog").close();
$("file-dialog").onclose = () => {
  $("file-preview").replaceChildren();
  const { url } = shownFile;
  setTimeout(() => URL.revokeObjectURL(url), 60000); // a download may still be reading it
};

function drawFile(file) {
  const item = make("li", "file");
  const open = button("", async () => {
    open.disabled = true;
    try {
      showFile(await (await request(`/api/files/${file.id}`, { wait: FILE_MS })).blob(), file.name);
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
if ($("knowledge-form")) {
  $("knowledge-form").onsubmit = async (event) => {
    event.preventDefault();
    const q = $("knowledge-q").value.trim();
    if (!q) return;
    $("knowledge-go").disabled = true;
    $("knowledge-go").textContent = "Searching…";
    try {
      const data = await api(`/api/knowledge?q=${encodeURIComponent(q)}`);
      rows($("knowledge-results"), data.items || [], (hit) => {
        const li = make("li", "job");
        const box = make("div");
        box.append(make("span", "", hit.title), make("small", "", hit.snippet));
        li.append(box);
        return li;
      }, "Nothing found in your personal knowledge.");
    } catch (error) {
      toast(error.message, true);
    }
    $("knowledge-go").disabled = false;
    $("knowledge-go").textContent = "Search";
  };
}
$("file-picker").onchange = async () => {
  const file = $("file-picker").files[0];
  $("file-picker").value = "";
  if (!file) return;
  $("send-file").disabled = true;
  $("send-file").textContent = "Sending…";
  try {
    toast((await api("/api/files", { method: "POST", body: file, wait: FILE_MS, headers: { "X-File-Name": encodeURIComponent(file.name) } })).said);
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

let drawnUntil = 0; // the time of the newest line in the chat; the PC's clock

function drawChat() {
  drawLater = sending > 0;
  if (drawLater) return;
  drawnUntil = state.chat.at(-1)?.ts || 0;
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

const ALERT_MS = 30000; // a timer: until a tap, or half a minute
let refreshSoon = 0;

function onEvent(event) {
  if (event.ts && event.ts <= drawnUntil) return; // it came while the chat was being drawn with it
  if (event.type === "reply") {
    const pending = waiting.get(event.request_id);
    waiting.delete(event.request_id);
    if (pending) return showReply(pending, event.text);
    early.set(event.request_id, event.text);
    setTimeout(() => {
      if (early.delete(event.request_id)) addMessage("jarvis", event.text);
    }, 3000);
  } else if (event.type === "part") {
    newestPart = event;
    const pending = waiting.get(event.request_id);
    if (pending) showPart(pending, event);
  } else if (event.type === "note") addMessage("jarvis", event.text);
  else if (event.type === "alert") {
    toast(event.text, false, ALERT_MS);
    navigator.vibrate?.([200, 100, 200]);
    if (tab === "home") showHome();
  }
  else if (event.type === "approvals") showApprovals(event.approvals);
  else if (event.type === "job") {
    clearTimeout(refreshSoon);
    refreshSoon = setTimeout(() => refresh().catch(() => {}), 500);
  }
  else if (event.type === "bye") forget();
}

let stream = null; // an AbortController while connected or trying
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const LOST_MS = 6000;
const CONNECT_MS = 10000;
const SILENCE_MS = 50000; // the PC says something every 20 seconds
let lostTimer = 0;

function connection(on) {
  $("connection").textContent = on ? "Connected" : "Connecting…";
  $("connection").classList.toggle("on", on);
  if (on) $("lost").hidden = true;
  if (on || !lostTimer) {
    clearTimeout(lostTimer);
    lostTimer = on ? 0 : setTimeout(() => ($("lost").hidden = false), LOST_MS);
  }
}

/* A phone that changes networks or a PC that falls asleep leaves the line open but dead: too long
   without a word means it is gone. */
async function readStream(signal) {
  const line = new AbortController();
  const hangUp = () => line.abort();
  signal.addEventListener("abort", hangUp);
  let quiet = setTimeout(hangUp, CONNECT_MS);
  try {
    const response = await request("/api/events", { signal: line.signal });
    await refresh();
    drawChat();
    connection(true);
    refreshTab();
    healPush().catch(() => {});
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      clearTimeout(quiet);
      quiet = setTimeout(hangUp, SILENCE_MS);
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const event = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        if (event.startsWith("data: ")) onEvent(JSON.parse(event.slice(6)));
      }
    }
  } finally {
    clearTimeout(quiet);
    signal.removeEventListener("abort", hangUp);
    line.abort();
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
    await pause(tries < 3 ? 1000 : 4000);
  }
  if (stream === mine) stream = null;
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (token && !stream) start();
    if (call.on) wakeCall();
    else listenAgain();
  } else if (!call.on) {
    stream?.abort();
    stream = null;
  }
});

let telemetryTimer = null;
let batteryWired = false;

async function reportPhoneState() {
  if (!token) return;
  const payload = {
    network: navigator.onLine ? (navigator.connection?.effectiveType || "online") : "offline",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
  };
  if (typeof navigator.getBattery === "function") {
    try {
      const bat = await navigator.getBattery();
      payload.battery = Math.round(bat.level * 100);
      payload.charging = Boolean(bat.charging);
      if (!batteryWired) {
        batteryWired = true;
        bat.addEventListener("levelchange", () => reportPhoneState().catch(() => {}));
        bat.addEventListener("chargingchange", () => reportPhoneState().catch(() => {}));
      }
    } catch { /* Battery API unavailable (e.g. Safari iOS — use iOS Shortcut for battery) */ }
  }
  post("/api/phone/state", payload).catch(() => {});
}

function start() {
  $("pair").hidden = true;
  $("app").hidden = false;
  hello();
  connection(false);
  listen();
  reportPhoneState();
  if (!telemetryTimer) telemetryTimer = setInterval(() => reportPhoneState(), 5 * 60 * 1000);
}

/* The keyboard: an iPhone puts it over the page instead of making the page smaller. */
const screenPart = window.visualViewport;
function fitKeyboard() {
  if (screenPart.scale > 1.01) return; // zoomed in with two fingers
  const covered = innerHeight - screenPart.height > 120;
  $("app").style.height = covered ? `${screenPart.height}px` : "";
  document.body.classList.toggle("typing", ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName) && (covered || screenPart.height < screen.height * 0.62));
  if (covered) scrollTo(0, 0);
  if (tab === "chat") $("chat").scrollTop = $("chat").scrollHeight;
}
screenPart?.addEventListener("resize", fitKeyboard);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js");
  navigator.serviceWorker.addEventListener("message", (event) => openTab(event.data?.tab));
}
takeCode();
const params = new URLSearchParams(location.search);
const wanted = params.get("tab");
const wantCall = params.get("call") === "1";
if (params.get("listen") === "1") localStorage.setItem(LISTEN, "on");
takeShared();
if (token) {
  start();
  if (wanted) openTab(wanted);
  if (params.get("listen") === "1") history.replaceState(null, "", "/");
  listenAgain();
  if (wantCall) {
    history.replaceState(null, "", "/");
    toast("Tap Talk to Jarvis to start your live voice call.");
    $("call").focus();
  }
} else forget();
