/* The live call's line to the PC: the phone's microphone and Jarvis's voice at the same time, like a real
   phone call (WebRTC, straight between the two; the PC's side is voice/live_call.py). The phone takes
   Jarvis's own voice out of the microphone, so you can talk while Jarvis speaks. call.js uses it. */

const GATHER_MS = 2000;
const LINE_MS = 12000; // the PC may have to load its speech recognition first
const SHAKY_MS = 4000; // a line that stopped may come back by itself

/* For finding where a line fails (off unless localStorage "jarvis-trace" is "1"): each try's steps with the ms
   since that try began, in window.lineTrace. Only the step's name and, for the PC's answer, its kind
   ("2xx", "4xx", "5xx", "none"): never an address, the offer, a ticket, sound or words.
   A try that fails always says why, as error.reason (LINE_FAILED in call.js has the words): "pc_unreachable"
   (no answer at all), "pc_busy" (5xx: no voice engine now), "pc_refused" (4xx), "no_route" (answered, but the
   two never joined) or "no_route_in_time". */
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
  if (inApp) return openAppLine(on, byName);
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
  audio.onplaying = () => step("first sound");
  pc.oniceconnectionstatechange = () => step(`ice ${pc.iceConnectionState}`);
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
      error.reason = !error.status ? "pc_unreachable" : error.status >= 500 ? "pc_busy" : "pc_refused";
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

function noLine(reason) {
  return Object.assign(new Error("No live line to the PC."), { reason });
}

function joined(pc) {
  return new Promise((done, failed) => {
    const check = () => {
      if (pc.connectionState === "connected") done();
      else if (["failed", "closed"].includes(pc.connectionState)) failed(noLine("no_route"));
    };
    pc.onconnectionstatechange = check;
    setTimeout(() => failed(noLine("no_route_in_time")), LINE_MS);
    check();
  });
}
