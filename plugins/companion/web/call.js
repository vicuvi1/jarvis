/* Calling Jarvis: hands-free, like a phone call. Free: it runs over Tailscale like the rest of the
   page. First a live line (live.js), where both sides can talk at once. When the PC has none, the call
   takes turns: it records all the time while it listens, so the first word isn't cut off; a sentence ends
   after a second of quiet and goes up, and Jarvis's own voice comes back. The mic rests meanwhile.

   The same screen is for the phone that lies nearby and waits for "Jarvis, ..." (call.byName). That needs
   the live line: taking turns would answer everybody.

   Taking turns, a sentence goes over the call's socket when that is open (the answer and its sound come back on it),
   and else as a voice note, whose answer comes on the event stream like any other (app.js). The event
   stream gets every answer, so each one is shown once, by its request id (expect, showReply, shown).

   A call owns what it started. call.id is new with every call, call.attempt with every try for the live line
   and call.socketTry with every try for the socket. Whatever comes back later (a ticket, a line, a recording,
   an upload, a timer, a screen lock) first asks whether it is still its turn, and else lets go of what it
   brought. Ending a call takes the id away first and stops what is still on its way (call.abort). */

const call = { on: false, id: null, stream: null, context: null, meter: null, recorder: null, state: "ready",
               startedAt: 0, loudAt: 0, quietSince: 0, floor: 0.01, timer: null, lock: null, timeout: null,
               ws: null, turn: null, orphan: null, lastReply: "", player: null, playing: null, sound: null,
               audioAbort: null, line: null, small: false, live: null, byName: false, spokeAt: 0, bargeSince: 0,
               mode: "", attempt: null, calling: null, socketTry: null, abort: null, told: false, path: "", away: false,
               rang: false, says: "" };
// rang: Jarvis called (ring.js); says: what it still has to say first, when the call takes turns; listened: a
// promise of whether the phone listened for the name before that call
// mode: "live" (the line) or "turns" (voice messages), "" before either; path: the same in words, for the screen
const QUIET_MS = 1000;
const LONGEST_MS = 30000;
const SHORTEST_MS = 250; // a click or a cough
const NOTHING_SAID_MS = 8000; // then the recording starts again, so it never gets long
const THINKING_MS = 68000; // slightly above server CALL_ANSWER_SECS (60s); a late answer still comes in the chat
const STEADY_MS = 5000; // a socket that held this long is opened again when it drops
const BARGE_GRACE_MS = 500; // ignore initial speaker onset when Jarvis starts talking
const BARGE_HOLD_MS = 260; // sustained voice energy needed to interrupt Jarvis
const READY_WORDS = "Tap to start. Your phone asks for the microphone.";
const NEARBY_WORDS = inApp ? "Put the phone near you. It goes on listening with the screen off and in other apps."
  : "Put the phone near you, best on the charger. Its screen stays on, and your PC stays awake.";
const LIVE_WORDS = { waiting: "Say “Jarvis” and what you want", listening: "Listening…", hearing: "I hear you…", thinking: "Jarvis is thinking…", speaking: "Jarvis is speaking…" };
const CALL_BACK_MS = [300, 1000, 2000, 4000, 8000]; // the line dropped: how long before each new try
const LISTEN = "jarvis-listen"; // in this phone's storage while it listens for the name

function callState(state, words) {
  call.state = state;
  showRetry();
  showTop();
  $("call-interrupt").hidden = !(call.on && (state === "speaking" || (state === "thinking" && !call.live)));
  if (state === "speaking") {
    call.spokeAt = Date.now();
    call.bargeSince = 0;
  }
  $("call-state").textContent = $("bar-state").textContent = words;
  $("call-shape").dataset.state = state;
  $("call-shape").setAttribute("aria-label", state === "ready" ? "Talk to Jarvis" : state === "speaking" ? "Stop Jarvis and speak" : words);
}

/* The two lines under the state: what Jarvis heard last, and what it is saying (or a word about the call). */
function callWords(text) {
  $("call-words").textContent = text;
}

function callHeard(text) {
  $("call-you").textContent = text;
  $("call-you").hidden = !text;
}

/* The answers to "is the microphone on?" and "can my PC hear me?", in words. The microphone is on while
   this page records (a browser, or taking turns) or the app's line is joined; never because a button says so. */
function showTop() {
  const mic = call.on && (call.stream?.getAudioTracks()[0]?.readyState === "live" || (inApp && Boolean(call.live)));
  $("call-screen").dataset.mic = mic ? "on" : "off";
  $("call-mic-words").textContent = mic ? "Microphone on" : call.on ? "Microphone not in use yet" : "Microphone off";
  $("call-pc").textContent = !call.on ? "" : call.away ? "PC unavailable" : call.path === "Live" ? "Your PC hears you"
    : call.mode === "turns" && call.path !== "Reconnecting" ? "Your PC gets each sentence" : "Reaching your PC…";
}

/* Which way the call goes, in words beside its state: "Live", "Reconnecting", "Taking turns" or "Sending a
   voice message". Nothing before it is connected. Said once: the text only changes when the way does. */
function showPath(path) {
  if (call.path === path) return;
  call.path = path;
  for (const id of ["call-path", "bar-path"]) {
    $(id).textContent = path;
    $(id).hidden = !path;
    $(id).dataset.path = path === "Live" ? "live" : path === "Reconnecting" ? "calling" : "turns";
  }
  showRetry();
  showTop();
}

/* Under the call's state: which voice read the last answer ("PC voice · English", "Text only"). */
function showVoice(voice, language) {
  $("call-voice").textContent = voice ? voiceLabel(voice, language) : "";
  $("call-voice").hidden = !voice;
}

/* Trying the live line again is offered between two sentences only. */
function showRetry() {
  $("call-retry").hidden = !(call.path === "Taking turns" && call.state === "listening");
}

/* call.timeout, for the call that set it: a call that ended meanwhile is never woken by it. */
function later(run, ms) {
  const mine = call.id;
  clearTimeout(call.timeout);
  call.timeout = setTimeout(() => call.id === mine && run(), ms);
}

const spokenPart = (text) => splitReply(text || "").spoken.replace(/[*_#`>|]/g, " ").trim();

function showCall() {
  openLayer($("call-screen"));
  if ($("call-screen").classList.contains("nearby")) tellApp({ do: "look", dark: true }); // that screen is almost black
  $("call-bar").hidden = true;
}

/* The live line */

/* True when the line is there, or the call ended meanwhile. */
async function goLive(mine) {
  const attempt = (call.attempt = {});
  const current = () => call.id === mine && call.attempt === attempt;
  let line;
  try {
    line = await openLine(call.stream, {
      state: (name, words) => current() && callState(name, words || LIVE_WORDS[name] || ""),
      heard: (words, requestId) => current() && liveHeard(words, requestId),
      level: (loud) => current() && showLevel(loud),
      lost: () => current() && callBack(mine),
    }, call.byName, call.abort?.signal);
  } catch (error) {
    if (!current()) return true;
    call.away = !error.status; // no answer at all: the PC is off, asleep or out of reach
    if (call.byName) callState("calling", error.status ? error.message : "I can't reach your PC. I keep trying…");
    if (call.byName || error.status !== 403) return false;
    stopCall();
    toast(error.message, true);
    return true;
  }
  if (!current()) line.close(); // the call ended, or a newer try took its place
  else {
    call.live = line;
    call.mode = "live";
    call.away = false;
    call.says = ""; // over the line Jarvis says it itself
    showPath("Live");
    if (call.byName || call.rang) setTimeout(() => call.live === line && line.muted() && toast("Tap the screen once, so you can hear Jarvis."), 1000);
  }
  return true;
}

/* The line dropped (another network, Jarvis was closed): the call goes on by itself once it can. */
async function callBack(mine) {
  const loop = (call.calling = {}); // one loop of calling back at a time
  const over = () => call.id !== mine || call.calling !== loop;
  call.live = call.attempt = null;
  showPath("Reconnecting");
  if (!call.byName) callState("calling", "Calling Jarvis back…");
  for (let tries = 0; call.byName || tries < CALL_BACK_MS.length; tries += 1) {
    await pause(CALL_BACK_MS[Math.min(tries, CALL_BACK_MS.length - 1)]);
    if (over() || (await goLive(mine))) return;
  }
  if (!over()) takeTurns(mine);
}

function liveHeard(words, requestId) {
  if (viewing) showChat(0);
  callHeard(words);
  callWords("");
  addMessage("you", words);
  const pending = addMessage("jarvis waiting", "Thinking…");
  pending.call = call.id;
  pending.dataset.call = "live"; // its voice comes over the line
  expect(requestId, pending);
}

/* Without a live line: one sentence, then its answer. Inside the Android app the microphone was the
   app's until now. */
async function takeTurns(mine = call.id) {
  if (!call.on || call.id !== mine || call.byName) return; // listening for the name never becomes voice messages
  call.attempt = call.calling = null; // a live line that still comes is closed
  if (!(call.stream || (await openMic(mine, true))) || call.id !== mine) return;
  if (!call.told) toast("No live line to your PC right now, so this call takes turns: one sentence, then its answer.", false, 7000);
  call.told = true; // said once per call: it is slower, and what you say goes as a voice message
  call.mode = "turns";
  call.away = false;
  showPath("Taking turns");
  startMeter();
  openCallSocket();
  const says = call.says;
  call.says = "";
  if (says) callSpeak(says);
  else callListen();
}

/* Listening for the name goes on until it is switched off: also after the page was closed or another
   app had the microphone, it starts again as soon as the page is open. */
function listenForName() {
  if (!(call.on && call.byName)) {
    localStorage.setItem(LISTEN, "on");
    stopCall();
    startCall(true);
  }
  showCall();
}

function listenAgain() {
  if (!token || call.on) return;
  if (inApp) return appListens().then((on) => on && !call.on && listenForName());
  if (localStorage.getItem(LISTEN)) listenForName();
}

/* "Try live again", between two sentences: the line once more, and taking turns again without it. */
async function retryLive() {
  if (!call.on || call.path !== "Taking turns" || call.state !== "listening" || call.turn) return;
  const mine = call.id;
  clearTimeout(call.timeout);
  endRecording(false);
  closeCallSocket();
  if (inApp) dropOwnMic(); // the app's line has the microphone itself
  showPath("Reconnecting");
  callState("calling", "Calling Jarvis…");
  if (!(await goLive(mine))) takeTurns(mine);
}

function dropOwnMic() {
  clearInterval(call.timer);
  call.stream?.getTracks().forEach((track) => track.stop());
  call.stream = call.meter = null;
}

/* The user ended it, so it doesn't start again by itself. After a call of Jarvis a phone that listened for
   the name goes on with that, in the bar above the chat. */
function endCall() {
  const { rang, listened } = call;
  if (!rang) localStorage.removeItem(LISTEN);
  stopCall();
  if (rang) listened.then((on) => on && token && !call.on && startCall(true));
}

/* The socket */

async function openCallSocket() {
  closeCallSocket();
  const mine = call.id;
  const attempt = (call.socketTry = {});
  try {
    const { ticket } = await (await post("/api/call/ticket", {}, { signal: call.abort?.signal })).json();
    if (!ticket || call.id !== mine || call.socketTry !== attempt || call.mode !== "turns") return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/call/ws?v=2&ticket=${encodeURIComponent(ticket)}`);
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
  call.turn = call.socketTry = null;
}

function onCallMessage(data) {
  if (data instanceof Blob) {
    turnMark("audio");
    if (call.turn) call.turn.sounded = true;
    return playCallAudioBlob(data);
  }
  let msg;
  try { msg = JSON.parse(data); } catch { return; }
  const turn = call.turn;
  if (!turn) return;
  if (msg.type === "transcript" && msg.text) {
    turnMark("heard");
    turn.pending.before(make("div", "msg you", msg.text));
    callHeard(msg.text);
    callWords("");
  } else if (msg.type === "asked" && msg.request_id) {
    turn.id = msg.request_id;
    expect(turn.id, turn.pending);
  } else if (msg.type === "reply_text") {
    turnMark("text");
    call.lastReply = msg.text || "";
    callWords(spokenPart(call.lastReply));
    turn.id = msg.request_id || turn.id;
    early.delete(turn.id); // the event stream was faster and doesn't know the sentence was the call's
    waiting.delete(turn.id);
    if (!shown.has(turn.id)) showReply(turn.pending, call.lastReply, turn.id);
  } else if (msg.type === "audio_end") {
    call.turn = null;
    if (msg.has_audio) showVoice("pc", msg.language);
    else speakOrListen(call.lastReply, msg);
  } else if (msg.type === "late") {
    // It takes longer than the socket waits: the answer comes on the event stream, and is spoken then
    turn.id = msg.request_id || turn.id;
    call.turn = null;
    turnDone("timeout");
    awaitOnStream(turn, "Still working on it…");
    callWords("Still working on it. Go on, I'm listening.");
    callListen();
  } else if (msg.type === "error") {
    call.turn = null;
    turnDone("failed");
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
    later(callListen, 220);
  };
  const failed = () => {
    if (call.playing !== mine) return;
    stopPhoneAudio();
    speakOrListen(call.lastReply);
  };
  player.onended = done;
  player.onerror = failed;
  player.src = call.sound;
  later(done, THINKING_MS);
  const clock = turnClock;
  player.addEventListener("playing", () => turnDone("played", clock), { once: true });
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

/* The PC sent no sound. Only a voice built into this phone may then read the answer, and only when the PC
   said so (said: what came with the answer; nothing when the sound was lost on its way). Else the answer is
   only shown, and the call listens again; a lost sound can be asked for once more. */
async function speakOrListen(text, said) {
  const mine = call.id;
  const spoken = spokenPart(text);
  const voice = call.on && spoken && said?.voice === "phone" ? await ownVoice(said.language) : null;
  if (!call.on || call.id !== mine) return;
  if (!voice) {
    turnDone("text_only");
    if (spoken) showVoice("text");
    $("call-again").hidden = Boolean(said) || !spoken;
    return callListen();
  }
  showVoice("phone", said.language);
  callState("speaking", "Jarvis is speaking…");
  const line = new SpeechSynthesisUtterance(spoken);
  line.voice = voice;
  line.lang = voice.lang;
  const over = () => {
    if (call.line !== line) return;
    call.line = null;
    later(callListen, 300);
  };
  call.line = line; // also keeps it: some browsers drop a line that nothing holds, and never say that it ended
  line.onend = line.onerror = over;
  later(over, 6000 + spoken.length * 110);
  turnDone("phone_voice");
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
  call.lastReply = text;
  $("call-again").hidden = true;
  const abort = (call.audioAbort = new AbortController());
  try {
    const answer = await post("/api/speak", { text: spoken, v: 2 }, { signal: abort.signal });
    if (!call.on || abort.signal.aborted) return;
    const sound = answer.status === 204 ? null : await answer.blob();
    if (!call.on || abort.signal.aborted) return;
    if (!sound?.size) return speakOrListen(text, saidBy(answer));
    showVoice("pc", saidBy(answer).language);
    turnMark("text");
    turnMark("audio");
    playCallAudioBlob(sound);
  } catch {
    if (call.on && !abort.signal.aborted) speakOrListen(text);
  }
}

/* Starting and ending */

/* rang: Jarvis called; a promise of what it says first, "" when it doesn't ring any more. */
async function startCall(byName = false, rang = null) {
  if (call.on) return;
  call.on = true;
  call.byName = byName;
  call.rang = Boolean(rang);
  call.says = "";
  call.told = call.away = false;
  call.abort = new AbortController();
  $("call-settings").hidden = true;
  callHeard("");
  const mine = (call.id = {});
  if (!byName) {
    // All three only work right after a tap on an iPhone, so before the question about the microphone
    window.speechSynthesis?.speak(new SpeechSynthesisUtterance(""));
    call.context = new AudioContext();
    call.context.resume().catch(() => {});
    call.player = new Audio();
    call.player.src = call.sound = URL.createObjectURL(silence());
    call.player.play().catch(() => {});
  }
  callState("starting", "One moment…");
  callWords(byName ? NEARBY_WORDS : "");
  $("call-screen").classList.toggle("nearby", byName);
  $("hang-up").classList.add("on");
  $("hang-up-label").textContent = byName ? "Stop listening" : "End call";
  if (!(await openMic(mine))) return;
  await wakeSound();
  const says = rang && (await rang);
  if (call.id !== mine) return;
  if (rang && !says) {
    endCall();
    closeLayer($("call-screen"));
    return toast("It stopped ringing.");
  }
  if (rang) callWords((call.says = says));
  if (!byName) startMeter();
  $("call-hide").hidden = call.rang && inApp; // the app may show this call over the lock screen, and never the chat there
  $("call-bar").hidden = $("call-screen").open;
  callState("calling", byName ? "Connecting to your PC…" : "Calling Jarvis…");
  if (!(inApp && byName)) stayOn();
  if (await goLive(mine)) return;
  if (byName) callBack(mine);
  else takeTurns(mine);
}

/* The microphone. Inside the Android app the app has it for the live line and only its permission is
   asked for here; own: this page needs it itself. False without one, or when the call ended meanwhile. */
async function openMic(mine, own = !inApp) {
  let stream = null;
  try {
    if (own) stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    else if (!(await appMicrophone(call.byName))) throw new Error("not allowed");
  } catch {
    if (call.id !== mine) return false;
    endCall();
    toast("Allow the microphone for Jarvis in your phone's settings.", true);
    callWords("Jarvis needs the microphone. Allow it in your phone's settings, then tap to start.");
    $("call-settings").hidden = !appCan.includes("settings");
    return false;
  }
  if (call.id !== mine) { // ended while the phone asked
    stream?.getTracks().forEach((track) => track.stop());
    return false;
  }
  call.stream = stream;
  if (stream) stream.getAudioTracks()[0].onended = () => call.id === mine && micGone();
  showTop();
  return true;
}

/* How loud it is, twenty times a second: for the ring, and to know when a sentence ends. */
function startMeter() {
  if (call.meter || !call.stream) return;
  call.meter = call.context.createAnalyser();
  call.meter.fftSize = 1024;
  call.context.createMediaStreamSource(call.stream).connect(call.meter);
  call.timer = setInterval(callTick, 50);
}

/* A browser may hold the sound back until the page is touched (a page opened from a notification): the call
   doesn't wait for that. */
const wakeSound = () => Promise.race([call.context?.resume().catch(() => {}), pause(1000)]);

/* The screen stays on during a call. The phone lets go of this each time the page is left. */
async function stayOn() {
  const mine = call.id;
  const lock = await navigator.wakeLock?.request("screen").catch(() => null);
  if (!call.on || call.id !== mine) return lock?.release(); // it came after its call
  call.lock?.release?.();
  call.lock = lock;
}

function micGone() {
  stopCall();
  if (localStorage.getItem(LISTEN)) return toast("Another app took the microphone. I listen again once you open this page.", true);
  toast("The phone took the microphone away. Tap Talk to Jarvis to go on.", true);
}

function interruptCall() {
  if (!call.on || (call.state !== "speaking" && call.state !== "thinking")) return;
  if (call.live) return call.state === "speaking" && call.live.quiet();
  turnDone("cancelled");
  stopPhoneAudio();
  window.speechSynthesis?.cancel();
  if (call.ws?.readyState === WebSocket.OPEN) call.ws.send(JSON.stringify({ type: "interrupt" }));
  if (call.turn && !shown.has(call.turn.id)) { // the PC drops this answer: nothing waits for it any more
    waiting.delete(call.turn.id);
    if (call.turn.pending.classList.contains("waiting")) problem(call.turn.pending, "Stopped.");
  }
  call.turn = null;
  call.bargeSince = 0;
  callListen();
}

/* Back after a locked screen or a real phone call: the sound was paused, or the microphone is gone. */
async function wakeCall() {
  if (call.live?.app) agreeWithApp();
  if (!call.stream) return;
  if (call.stream.getAudioTracks()[0].readyState === "ended") return micGone();
  const mine = call.id;
  stayOn();
  await wakeSound();
  if (call.id !== mine) return; // the call ended while the phone woke up
  if (call.live) return call.live.unmute();
  if (!["listening", "thinking", "speaking"].includes(call.state)) return; // still calling
  if (!call.ws || call.ws.readyState > WebSocket.OPEN) openCallSocket();
  if (call.state === "listening") callListen();
}

/* Back in the app: its service knows whether it still listens or the call still runs. What ended there
   while this page was asleep ("Stop" in the notification) is over here too; a line that goes on shows
   where it is now. The service's word counts, never a "connected" this page remembers. */
async function agreeWithApp() {
  const mine = call.id;
  const now = await appSession();
  if (!now || !call.on || call.id !== mine || !call.live) return;
  if (now.on) return callState(now.state, now.words || LIVE_WORDS[now.state] || "");
  endCall();
  closeLayer($("call-screen"));
}

function stopCall() {
  if (!call.on) return;
  if (call.rang && inApp) tellApp({ do: "done" }); // however it ended: the page leaves the lock screen
  call.on = call.rang = false;
  call.mode = "";
  call.id = call.attempt = call.calling = null; // first: whatever still comes back finds no call to be part of
  call.abort?.abort();
  call.abort = null;
  turnDone("cancelled");
  showPath("");
  showVoice("");
  $("call-again").hidden = true;
  clearInterval(call.timer);
  clearTimeout(call.timeout);
  endRecording(false);
  closeCallSocket();
  if (call.live) call.live.close();
  else tellApp({ do: "close" }); // the Android app may still be connecting, with the microphone on
  call.stream?.getTracks().forEach((track) => track.stop());
  call.context?.close();
  call.lock?.release?.();
  call.stream = call.context = call.meter = call.lock = call.orphan = call.live = call.line = null;
  stopPhoneAudio();
  call.player = null;
  window.speechSynthesis?.cancel();
  callState("ready", "Talk to Jarvis");
  callWords(READY_WORDS);
  $("call-screen").style.removeProperty("--level");
  callHeard("");
  $("call-screen").classList.remove("nearby");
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
  const owner = call.id;
  const mine = (call.recorder = new MediaRecorder(call.stream));
  mine.ondataavailable = (event) => chunks.push(event.data);
  mine.onstop = () => mine.wanted && call.id === owner && sendCallSentence(new Blob(chunks)); // never in a later call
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

/* The outer ring follows the voice (not with reduced motion). */
function showLevel(loud) {
  if (!still.matches) $("call-screen").style.setProperty("--level", Math.min(1, loud * 10).toFixed(2));
}

function callTick() {
  if (!call.on || !call.meter) return;
  const now = Date.now();
  const loud = level();
  if (call.live) return showLevel(loud);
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
  showLevel(loud);
  const talking = loud > Math.max(0.02, call.floor * 3);
  // Only what isn't speech counts as the room: else a loud first sound makes the rest of the sentence "quiet"
  if (!call.loudAt && !talking) call.floor = call.floor * 0.95 + loud * 0.05;
  if (talking) {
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
    turnTimer(call.quietSince ? now - call.quietSince : 0); // timing.js: the wait counts from the end of the sentence
    callState("thinking", "Jarvis is thinking…");
    endRecording(true);
  }
}

async function sendCallSentence(blob) {
  if (!call.on) return;
  const mine = call.id;
  turnMark("stop");
  const pending = addMessage("jarvis waiting", "Thinking…");
  pending.call = mine;
  $("call-again").hidden = true;
  call.orphan = null;
  later(() => {
    turnDone("timeout");
    if (call.state === "thinking") callListen();
  }, THINKING_MS);
  if (call.ws?.readyState === WebSocket.OPEN) {
    call.lastReply = "";
    call.turn = { pending, id: "", sounded: false };
    try {
      call.ws.send(blob);
      turnMark("sent");
      return;
    } catch {
      closeCallSocket();
    }
  }
  pending.dataset.call = "1";
  showPath("Sending a voice message");
  turnPath("voice_note");
  sending += 1;
  try {
    const { text, request_id } = await api("/api/voice", { method: "POST", body: blob, signal: call.abort.signal });
    turnMark("sent");
    turnMark("heard");
    pending.before(make("div", "msg you", text));
    if (call.id === mine) {
      callHeard(text);
      callWords("");
    }
    expect(request_id, pending); // after its call the answer is only shown: showReply asks whose it is
  } catch (error) {
    pending.dataset.call = "";
    turnDone("failed");
    if (call.id !== mine) pending.remove(); // the call ended. Never sent again: the PC may have it already
    else {
      problem(pending, error.message);
      callWords(error.message);
      callListen();
    }
  } finally {
    sent();
    if (call.id === mine && call.path === "Sending a voice message") showPath("Taking turns");
  }
}

/* The buttons. Leaving the call's screen with Escape or the back gesture ends the call, so the
   microphone is never on behind a screen that looks closed; "Show the chat" keeps it, with a bar above
   the box you write in. A phone that listens for the name always goes on, with that bar. */

$("call").onclick = () => {
  showCall();
  startCall();
};
$("call-shape").onclick = () => {
  if (!call.on) return startCall();
  interruptCall();
};
$("hang-up").onclick = () => {
  tick();
  endCall();
  closeLayer($("call-screen"));
};
$("call-hide").onclick = () => {
  call.small = true;
  closeLayer($("call-screen"));
};
$("call-screen").addEventListener("close", () => {
  applyLook();
  if (!call.small && !call.byName) (call.rang ? endCall : stopCall)();
  call.small = false;
  $("call-bar").hidden = !call.on;
});
$("call-back").onclick = showCall;
$("bar-hang-up").onclick = endCall;
$("call-retry").onclick = retryLive;
$("call-interrupt").onclick = interruptCall;
$("call-settings").onclick = () => tellApp({ do: "settings" });
$("call-again").onclick = () => callSpeak(call.lastReply); // the same answer's sound once more: nothing is asked again
$("listen").onclick = listenForName;
$("drawer-listen").onclick = () => {
  closeLayer($("drawer"));
  listenForName();
};
// A browser may keep Jarvis silent until the page has been touched
document.addEventListener("pointerdown", () => call.live?.muted() && call.live.unmute());
$("call-hide").hidden = true;
callWords(READY_WORDS);
