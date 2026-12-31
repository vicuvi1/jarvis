/* The live call's line to the PC: the phone's microphone and Jarvis's voice at the same time, like a real
   phone call (the PC's side is voice/live_call.py). The phone takes Jarvis's own voice out of the
   microphone, so you can talk while Jarvis speaks. call.js uses it.

   There are two ways. The direct one (WebRTC) goes straight between the two and is the best one. A
   firewall or a network may let nothing of that through; then the same call runs over the page's own
   connection (a WebSocket, with line-sound.js), which works wherever this page itself opens. */

const GATHER_MS = 2000;
const LINE_MS = 6000; // from the PC's answer on: a direct line joins within a second or two, or never
const SHAKY_MS = 4000; // a line that stopped may come back by itself
const WAY = "jarvis-line"; // in this phone's storage: when the direct way last failed while the other one worked
const TRY_DIRECT_AGAIN_MS = 24 * 3600 * 1000;
const STUCK_BYTES = 96000; // 3 s of sound that didn't leave the phone: the line is dead, though nobody said so

/* For finding where a line fails (off unless localStorage "jarvis-trace" is "1"): each try's steps with the ms
   since that try began, in window.lineTrace. Only the step's name and, for the PC's answer, its kind
   ("2xx", "4xx", "5xx", "none"): never an address, the offer, a ticket, sound or words. */
let lineTries = 0;
function lineSteps() {
  if (localStorage.getItem("jarvis-trace") !== "1") return () => {};
  const [attempt, began] = [(lineTries += 1), performance.now()];
  window.lineTrace = window.lineTrace || [];
  return (step) => lineTrace.push({ try: attempt, ms: Math.round(performance.now() - began), step });
}

/* Resolves once both sides are joined. on: state(name, words), heard(words, requestId), level(loud), lost().
   byName: only sentences that start with "Jarvis" are for Jarvis. signal: the call ended while the line was
   still on its way; the try stops at once, also one whose offer the PC never answers.
   Inside the Android app the app holds the line, with its own microphone (in-app.js). */
async function openLine(stream, on, byName = false, signal = null) {
  const direct = () => (inApp ? openAppLine(on, byName) : openDirectLine(stream, on, byName, signal));
  const socket = () => openSocketLine(stream, on, byName, signal);
  const failedAt = Number(localStorage.getItem(WAY));
  const [first, second] = Date.now() - failedAt < TRY_DIRECT_AGAIN_MS ? [socket, direct] : [direct, socket];
  try {
    return await first();
  } catch (error) {
    // The PC said no, or it isn't there: the other way would hear the same. In the app only the app
    // itself goes on listening with the screen off, so listening for the name waits for its line.
    if (error.status || error.away || signal?.aborted || (inApp && byName)) throw error;
    const line = await second();
    if (first === direct) localStorage.setItem(WAY, Date.now());
    else localStorage.removeItem(WAY);
    return line;
  }
}

/* The direct line (WebRTC). An error with .away: the PC didn't answer at all. */
async function openDirectLine(stream, on, byName, signal) {
  const step = lineSteps();
  const pc = new RTCPeerConnection();
  const audio = new Audio();
  const messages = pc.createDataChannel("jarvis");
  let over = false;
  let shaky = 0;
  step("microphone ready");
  const line = {
    muted: () => audio.paused, // a browser may keep Jarvis silent until the page has been touched
    unmute: () => audio.play().catch(() => {}),
    quiet: () => messages.readyState === "open" && messages.send(JSON.stringify({ type: "quiet" })),
    close() {
      if (!over) step("closed");
      over = true;
      clearTimeout(shaky);
      pc.close();
      audio.pause();
      audio.srcObject = null;
    },
  };
  const ended = new Promise((_, failed) => signal?.addEventListener("abort", () => failed(new Error("The call ended.")), { once: true }));
  ended.catch(() => {});
  const lost = () => {
    if (over) return;
    line.close();
    on.lost();
  };
  pc.addTrack(stream.getAudioTracks()[0], stream);
  pc.ontrack = (event) => {
    step("the PC's sound is joined");
    audio.srcObject = new MediaStream([event.track]);
    audio.play().catch(() => {});
  };
  messages.onopen = () => step("messages open");
  messages.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (over) return;
    step(message.type === "heard" ? "heard" : message.type === "state" ? `state ${message.state}` : "another message");
    if (message.type === "state") on.state(message.state);
    else if (message.type === "heard") on.heard(message.text, message.request_id);
  };
  const join = async () => {
    await pc.setLocalDescription(await pc.createOffer());
    step("offer made");
    await gathered(pc);
    step(pc.iceGatheringState === "complete" ? "addresses gathered" : "addresses: time was up");
    const { sdp, type } = pc.localDescription;
    let answered;
    try {
      answered = await post("/api/call/offer", { sdp, type, by_name: byName }, { signal });
    } catch (error) {
      step(`the PC answered ${error.status ? `${String(error.status)[0]}xx` : "none"}`);
      error.away = !error.status;
      throw error;
    }
    step("the PC answered 2xx");
    await pc.setRemoteDescription(await answered.json());
    step("answer taken");
    await joined(pc);
    step("joined");
  };
  try {
    const joining = join();
    joining.catch(() => {}); // when the call ended first, nobody waits for this one any more
    await Promise.race([joining, ended]);
  } catch (error) {
    line.close();
    throw error;
  }
  messages.onclose = lost;
  pc.onconnectionstatechange = () => {
    clearTimeout(shaky);
    if (["failed", "closed"].includes(pc.connectionState)) lost();
    else if (pc.connectionState === "disconnected") shaky = setTimeout(lost, SHAKY_MS);
  };
  return line;
}

/* The phone's own addresses, which go along with the offer. */
function gathered(pc) {
  return new Promise((done) => {
    const check = () => pc.iceGatheringState === "complete" && done();
    pc.onicegatheringstatechange = check;
    setTimeout(done, GATHER_MS);
    check();
  });
}

function joined(pc) {
  return new Promise((done, failed) => {
    const check = () => {
      if (pc.connectionState === "connected") done();
      else if (["failed", "closed"].includes(pc.connectionState)) failed(new Error("No live line to the PC."));
    };
    pc.onconnectionstatechange = check;
    setTimeout(() => failed(new Error("No live line to the PC.")), LINE_MS);
    check();
  });
}

/* The other way: the sound of both sides over the page's own connection. Inside the Android app the page
   needs a microphone of its own for it (stream is null there), and shows how loud it is. */
async function openSocketLine(stream, on, byName, signal) {
  const step = lineSteps();
  const parts = []; // what close() has to end
  let over = false;
  const close = () => {
    if (!over) step("closed");
    over = true;
    for (const end of parts.splice(0)) end();
  };
  const lost = () => {
    if (over) return;
    close();
    on.lost();
  };
  const goesOn = () => {
    if (!signal?.aborted) return;
    throw new Error("The call ended.");
  };
  try {
    const { ticket } = await (await post("/api/call/ticket", {}, { signal })).json();
    goesOn();
    let microphone = stream;
    if (!microphone) {
      microphone = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      parts.push(() => microphone.getTracks().forEach((track) => track.stop()));
    }
    const [hears, speaks] = [new AudioContext({ sampleRate: 16000 }), new AudioContext({ sampleRate: 24000 })];
    parts.push(() => hears.close(), () => speaks.close());
    await Promise.all([hears, speaks].map((context) => context.audioWorklet.addModule("/line-sound.js")));
    goesOn();
    const ear = new AudioWorkletNode(hears, "ear", { numberOfOutputs: 0 });
    const mouth = new AudioWorkletNode(speaks, "mouth", { numberOfInputs: 0, outputChannelCount: [1] });
    hears.createMediaStreamSource(microphone).connect(ear);
    mouth.connect(speaks.destination);
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/call/live?by_name=${byName ? 1 : 0}&ticket=${encodeURIComponent(ticket)}`);
    ws.binaryType = "arraybuffer";
    parts.push(() => {
      ws.onclose = ws.onerror = ws.onmessage = null;
      ws.close();
    });
    signal?.addEventListener("abort", close, { once: true });
    ear.port.onmessage = ({ data }) => {
      if (over || !ws.taken) return;
      if (ws.bufferedAmount > STUCK_BYTES) return lost();
      ws.send(data);
      if (!stream) on.level?.(loudness(new Int16Array(data)));
    };
    await new Promise((done, failed) => {
      const no = () => failed(new Error("No live line to the PC."));
      const late = setTimeout(no, LINE_MS * 2); // the PC may have to load its speech recognition first
      parts.push(() => clearTimeout(late), no);
      ws.onclose = ws.onerror = no;
      ws.onmessage = ({ data }) => {
        if (typeof data !== "string") return mouth.port.postMessage(data, [data]);
        const message = JSON.parse(data);
        if (message.type === "state") {
          if (!ws.taken) step("joined");
          ws.taken = true; // the PC took the call
          clearTimeout(late);
          done();
          mouth.port.postMessage(message.state === "hearing" ? "hold" : "go");
          on.state(message.state);
        } else if (message.type === "heard") {
          mouth.port.postMessage("clear"); // what Jarvis was saying is over
          on.heard(message.text, message.request_id);
        } else if (message.type === "busy") no();
      };
    });
    ws.onclose = ws.onerror = lost;
    return {
      muted: () => speaks.state !== "running",
      unmute: () => Promise.all([hears.resume(), speaks.resume()]).catch(() => {}),
      quiet: () => ws.readyState === WebSocket.OPEN && ws.send('{"type":"quiet"}'),
      close,
    };
  } catch (error) {
    close();
    throw error;
  }
}

/* 0 to 1, for the ring round the call's shape. */
function loudness(samples) {
  return Math.sqrt(samples.reduce((sum, value) => sum + (value / 32768) ** 2, 0) / samples.length);
}
