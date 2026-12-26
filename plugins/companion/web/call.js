/* Calling Jarvis: hands-free, like a phone call. Free: it runs over Tailscale like the rest of the
   page. It records all the time while it listens, so the first word isn't cut off; a sentence ends
   after a second of quiet and goes up, and Jarvis's own voice comes back. The mic rests meanwhile.

   A sentence goes over the call's socket when that is open (the answer and its sound come back on it),
   and else as a voice note, whose answer comes on the event stream like any other (app.js). The event
   stream gets every answer, so each one is shown once, by its request id (expect, showReply, shown). */

const call = { on: false, id: null, stream: null, context: null, meter: null, recorder: null, state: "ready",
               startedAt: 0, loudAt: 0, quietSince: 0, floor: 0.01, timer: null, lock: null, timeout: null,
               ws: null, turn: null, orphan: null, lastReply: "", player: null, playing: null, sound: null,
               audioAbort: null, line: null, small: false, spokeAt: 0, bargeSince: 0 };
const QUIET_MS = 1000;
const LONGEST_MS = 30000;
const SHORTEST_MS = 250; // a click or a cough
const NOTHING_SAID_MS = 8000; // then the recording starts again, so it never gets long
const THINKING_MS = 68000; // slightly above server CALL_ANSWER_SECS (60s); a late answer still comes in the chat
const STEADY_MS = 5000; // a socket that held this long is opened again when it drops
const BARGE_GRACE_MS = 500; // ignore initial speaker onset when Jarvis starts talking
const BARGE_HOLD_MS = 260; // sustained voice energy needed to interrupt Jarvis
const READY_WORDS = "Tap to start. Your phone asks for the microphone.";

function callState(state, words) {
  call.state = state;
  if (state === "speaking") {
    call.spokeAt = Date.now();
    call.bargeSince = 0;
  }
  $("call-state").textContent = $("bar-state").textContent = words;
  $("call-shape").dataset.state = state;
  $("call-shape").setAttribute("aria-label", state === "ready" ? "Talk to Jarvis" : state === "speaking" ? "Stop Jarvis and speak" : words);
}

/* The line under the state: what Jarvis heard, or what it is saying. */
function callWords(text) {
  $("call-words").textContent = text;
}

const spokenPart = (text) => splitReply(text || "").spoken.replace(/[*_#`>|]/g, " ").trim();

function showCall() {
  openLayer($("call-screen"));
  $("call-bar").hidden = true;
}

/* The socket */

async function openCallSocket() {
  closeCallSocket();
  try {
    const { ticket } = await (await post("/api/call/ticket", {})).json();
    if (!ticket || !call.on || call.ws) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/call/ws?ticket=${encodeURIComponent(ticket)}`);
    ws.binaryType = "blob";
    call.ws = ws;
    ws.onopen = () => (ws.openedAt = Date.now());
    ws.onmessage = (event) => call.ws === ws && call.on && onCallMessage(event.data);
    ws.onclose = () => call.ws === ws && socketLost(ws);
    ws.onerror = () => call.ws === ws && socketLost(ws);
  } catch { /* no socket: sentences go as voice notes */ }
}

function closeCallSocket() {
  if (call.ws) {
    call.ws.onclose = call.ws.onerror = call.ws.onmessage = null;
    try { call.ws.close(); } catch { /* it was closed already */ }
    call.ws = null;
  }
  call.turn = null;
}

function onCallMessage(data) {
  if (data instanceof Blob) {
    if (call.turn) call.turn.sounded = true;
    return playCallAudioBlob(data);
  }
  let msg;
  try { msg = JSON.parse(data); } catch { return; }
  const turn = call.turn;
  if (!turn) return;
  if (msg.type === "transcript" && msg.text) {
    turn.pending.before(make("div", "msg you", msg.text));
    callWords(msg.text);
  } else if (msg.type === "asked" && msg.request_id) {
    turn.id = msg.request_id;
    expect(turn.id, turn.pending);
  } else if (msg.type === "reply_text") {
    call.lastReply = msg.text || "";
    callWords(spokenPart(call.lastReply));
    turn.id = msg.request_id || turn.id;
    early.delete(turn.id); // the event stream was faster and doesn't know the sentence was the call's
    waiting.delete(turn.id);
    if (!shown.has(turn.id)) showReply(turn.pending, call.lastReply, turn.id);
  } else if (msg.type === "audio_end") {
    call.turn = null;
    if (!msg.has_audio) speakOrListen(call.lastReply);
  } else if (msg.type === "late") {
    // It takes longer than the socket waits: the answer comes on the event stream, and is spoken then
    turn.id = msg.request_id || turn.id;
    call.turn = null;
    awaitOnStream(turn, "Still working on it…");
    callWords("Still working on it. Go on, I'm listening.");
    callListen();
  } else if (msg.type === "error") {
    call.turn = null;
    turn.pending.className = "msg problem";
    turn.pending.textContent = msg.error || "Didn't catch that.";
    callWords(turn.pending.textContent);
    callListen();
  }
}

/* The answer to this sentence will come on the event stream; showReply then speaks it. */
function awaitOnStream(turn, words) {
  if (shown.has(turn.id)) return;
  turn.pending.textContent = words;
  turn.pending.dataset.call = "1";
  if (turn.id) expect(turn.id, turn.pending);
  else call.orphan = turn.pending; // the PC never said its request id: the next answer nobody waits for is its
}

/* The socket dropped. A sentence Jarvis is still thinking about is answered on the event stream; one
   whose words came but not the sound is read out now. The next sentence gets a new socket. */
function socketLost(ws) {
  const turn = call.turn;
  ws.onclose = ws.onerror = ws.onmessage = null;
  call.ws = call.turn = null;
  if (!call.on) return;
  if (Date.now() - (ws.openedAt || Infinity) > STEADY_MS) openCallSocket();
  else refresh().catch(() => {}); // the PC hangs up at once on a phone it has forgotten: this finds out
  if (!turn || turn.sounded) return;
  if (shown.has(turn.id)) callSpeak(call.lastReply);
  else awaitOnStream(turn, "Thinking…");
}

/* Sound. One player for the whole call: an iPhone lets a page play by itself only with a player that
   was started inside a tap, so startCall plays a moment of silence on it. */

function silence() {
  const bytes = new DataView(new ArrayBuffer(46));
  const word = (at, text) => [...text].forEach((letter, i) => bytes.setUint8(at + i, letter.charCodeAt(0)));
  word(0, "RIFF");
  bytes.setUint32(4, 38, true);
  word(8, "WAVEfmt ");
  bytes.setUint32(16, 16, true);
  bytes.setUint16(20, 1, true); // plain samples
  bytes.setUint16(22, 1, true); // one channel
  bytes.setUint32(24, 8000, true);
  bytes.setUint32(28, 16000, true);
  bytes.setUint16(32, 2, true);
  bytes.setUint16(34, 16, true);
  word(36, "data");
  bytes.setUint32(40, 2, true);
  return new Blob([bytes], { type: "audio/wav" });
}

function playCallAudioBlob(blob) {
  if (!call.on || !blob?.size) return callListen();
  clearTimeout(call.timeout);
  endRecording(false);
  stopPhoneAudio();
  callState("speaking", "Jarvis is speaking…");
  const mine = (call.playing = {});
  const player = call.player;
  // The type is said here: what comes over the socket has none, and an iPhone then plays nothing
  call.sound = URL.createObjectURL(new Blob([blob], { type: "audio/mpeg" }));
  const done = () => {
    if (call.playing !== mine) return;
    stopPhoneAudio();
    call.timeout = setTimeout(callListen, 220);
  };
  const failed = () => {
    if (call.playing !== mine) return;
    stopPhoneAudio();
    speakOrListen(call.lastReply);
  };
  player.onended = done;
  player.onerror = failed;
  player.src = call.sound;
  call.timeout = setTimeout(done, THINKING_MS);
  player.play().catch(failed);
}

function stopPhoneAudio() {
  call.audioAbort?.abort();
  call.audioAbort = call.playing = null;
  if (call.player) {
    call.player.onended = call.player.onerror = null;
    call.player.pause();
  }
  if (call.sound) URL.revokeObjectURL(call.sound);
  call.sound = null;
}

/* The phone's own voice, when the PC has none to send. */
function speakOrListen(text) {
  const spoken = spokenPart(text);
  if (!call.on || !spoken || !window.speechSynthesis) return callListen();
  callState("speaking", "Jarvis is speaking…");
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

/* Reads an answer that came on the event stream. Not over the user's own words: then it is only shown. */
async function callSpeak(text) {
  if (!call.on) return;
  const spoken = spokenPart(text);
  callWords(spoken);
  if (call.state === "listening" && call.loudAt) return;
  clearTimeout(call.timeout);
  endRecording(false);
  stopPhoneAudio();
  if (!spoken) return callListen();
  callState("speaking", "Jarvis is speaking…");
  const abort = (call.audioAbort = new AbortController());
  try {
    const answer = await request("/api/speak", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: spoken }), signal: abort.signal,
    });
    if (!call.on || abort.signal.aborted) return;
    const sound = answer.status === 204 ? null : await answer.blob();
    if (!call.on || abort.signal.aborted) return;
    call.lastReply = text;
    if (sound?.size) playCallAudioBlob(sound);
    else speakOrListen(text);
  } catch {
    if (call.on && !abort.signal.aborted) speakOrListen(text);
  }
}

/* Starting and ending */

async function startCall() {
  if (call.on) return;
  call.on = true;
  const mine = (call.id = {});
  // All three only work right after a tap on an iPhone, so before the question about the microphone
  window.speechSynthesis?.speak(new SpeechSynthesisUtterance(""));
  call.context = new AudioContext();
  call.context.resume().catch(() => {});
  call.player = new Audio();
  call.player.src = call.sound = URL.createObjectURL(silence());
  call.player.play().catch(() => {});
  callState("starting", "One moment…");
  callWords("");
  $("hang-up").classList.add("on");
  $("hang-up-label").textContent = "End";
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch {
    if (call.id !== mine) return;
    stopCall();
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  }
  if (call.id !== mine) return stream.getTracks().forEach((track) => track.stop()); // ended while the phone asked
  call.stream = stream;
  stream.getAudioTracks()[0].onended = () => call.id === mine && micGone();
  await call.context.resume().catch(() => {});
  if (call.id !== mine) return;
  call.meter = call.context.createAnalyser();
  call.meter.fftSize = 1024;
  call.context.createMediaStreamSource(call.stream).connect(call.meter);
  $("call-hide").hidden = false;
  $("call-bar").hidden = $("call-screen").open;
  call.timer = setInterval(callTick, 50);
  openCallSocket();
  callListen();
  stayOn();
}

/* The screen stays on during a call. The phone lets go of this each time the page is left. */
async function stayOn() {
  const lock = await navigator.wakeLock?.request("screen").catch(() => null);
  if (call.on) call.lock = lock;
  else lock?.release();
}

function micGone() {
  stopCall();
  toast("The phone took the microphone away. Tap Talk to Jarvis to go on.", true);
}

function interruptCall() {
  if (!call.on || (call.state !== "speaking" && call.state !== "thinking")) return;
  stopPhoneAudio();
  window.speechSynthesis?.cancel();
  if (call.ws?.readyState === WebSocket.OPEN) call.ws.send(JSON.stringify({ type: "interrupt" }));
  call.turn = null;
  call.bargeSince = 0;
  callListen();
}

/* Back after a locked screen or a real phone call: the sound was paused, or the microphone is gone. */
async function wakeCall() {
  if (!call.stream) return;
  if (call.stream.getAudioTracks()[0].readyState === "ended") return micGone();
  stayOn();
  await call.context.resume().catch(() => {});
  if (!call.ws || call.ws.readyState > WebSocket.OPEN) openCallSocket();
  if (call.state === "listening") callListen();
}

function stopCall() {
  if (!call.on) return;
  call.on = false;
  call.id = null;
  clearInterval(call.timer);
  clearTimeout(call.timeout);
  endRecording(false);
  closeCallSocket();
  call.stream?.getTracks().forEach((track) => track.stop());
  call.context?.close();
  call.lock?.release?.();
  call.stream = call.context = call.lock = call.orphan = null;
  stopPhoneAudio();
  call.player = null;
  window.speechSynthesis?.cancel();
  callState("ready", "Talk to Jarvis");
  callWords(READY_WORDS);
  $("call-shape").style.removeProperty("--level");
  $("hang-up").classList.remove("on");
  $("hang-up-label").textContent = "Close";
  $("call-hide").hidden = $("call-bar").hidden = true;
}

/* Listening */

function callListen() {
  if (!call.on) return;
  clearTimeout(call.timeout);
  endRecording(false);
  callState("listening", "Listening…");
  call.startedAt = Date.now();
  call.loudAt = call.quietSince = call.bargeSince = 0;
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
  if (!call.on || !call.meter) return;
  const now = Date.now();
  const loud = level();
  if (call.state === "speaking") {
    if (now - call.spokeAt < BARGE_GRACE_MS) return;
    if (loud > Math.max(0.055, call.floor * 4.5)) {
      call.bargeSince = call.bargeSince || now;
      if (now - call.bargeSince >= BARGE_HOLD_MS) interruptCall();
    } else {
      call.bargeSince = 0;
    }
    return;
  }
  if (call.state !== "listening") return;
  // The outer ring follows the voice (not with reduced motion)
  if (!still.matches) $("call-shape").style.setProperty("--level", Math.min(1, loud * 10).toFixed(2));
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
  call.orphan = null;
  call.timeout = setTimeout(() => call.state === "thinking" && callListen(), THINKING_MS);
  if (call.ws?.readyState === WebSocket.OPEN) {
    call.lastReply = "";
    call.turn = { pending, id: "", sounded: false };
    try {
      return call.ws.send(blob);
    } catch {
      closeCallSocket();
    }
  }
  pending.dataset.call = "1";
  sending += 1;
  try {
    const { text, request_id } = await api("/api/voice", { method: "POST", body: blob });
    pending.before(make("div", "msg you", text));
    callWords(text);
    expect(request_id, pending);
  } catch (error) {
    pending.className = "msg problem";
    pending.textContent = error.message;
    pending.dataset.call = "";
    callWords(error.message);
    callListen();
  }
  sent();
}

/* The buttons. Leaving the call's screen with Escape or the back gesture ends the call, so the
   microphone is never on behind a screen that looks closed; "Show the chat" keeps it, with a bar above
   the box you write in. */

$("call").onclick = () => {
  showCall();
  startCall();
};
$("call-shape").onclick = () => {
  if (!call.on) return startCall();
  interruptCall();
};
$("hang-up").onclick = () => {
  stopCall();
  closeLayer($("call-screen"));
};
$("call-hide").onclick = () => {
  call.small = true;
  closeLayer($("call-screen"));
};
$("call-screen").addEventListener("close", () => {
  if (!call.small) stopCall();
  call.small = false;
  $("call-bar").hidden = !call.on;
});
$("call-back").onclick = showCall;
$("bar-hang-up").onclick = stopCall;
$("call-hide").hidden = true;
callWords(READY_WORDS);
