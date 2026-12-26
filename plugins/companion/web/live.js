/* The live call's line to the PC: the phone's microphone and Jarvis's voice at the same time, like a real
   phone call (WebRTC, straight between the two; the PC's side is voice/live_call.py). The phone takes
   Jarvis's own voice out of the microphone, so you can talk while Jarvis speaks. call.js uses it. */

const GATHER_MS = 2000;
const LINE_MS = 12000; // the PC may have to load its speech recognition first
const SHAKY_MS = 4000; // a line that stopped may come back by itself

/* Resolves once both sides are joined. on: state(name, words), heard(words, requestId), level(loud), lost().
   byName: only sentences that start with "Jarvis" are for Jarvis.
   Inside the Android app the app holds the line, with its own microphone (in-app.js). */
async function openLine(stream, on, byName = false) {
  if (inApp) return openAppLine(on, byName);
  const pc = new RTCPeerConnection();
  const audio = new Audio();
  const messages = pc.createDataChannel("jarvis");
  let over = false;
  let shaky = 0;
  const line = {
    muted: () => audio.paused, // a browser may keep Jarvis silent until the page has been touched
    unmute: () => audio.play().catch(() => {}),
    quiet: () => messages.readyState === "open" && messages.send(JSON.stringify({ type: "quiet" })),
    close() {
      over = true;
      clearTimeout(shaky);
      pc.close();
      audio.pause();
      audio.srcObject = null;
    },
  };
  const lost = () => {
    if (over) return;
    line.close();
    on.lost();
  };
  pc.addTrack(stream.getAudioTracks()[0], stream);
  pc.ontrack = (event) => {
    audio.srcObject = new MediaStream([event.track]);
    audio.play().catch(() => {});
  };
  messages.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (over) return;
    if (message.type === "state") on.state(message.state);
    else if (message.type === "heard") on.heard(message.text, message.request_id);
  };
  try {
    await pc.setLocalDescription(await pc.createOffer());
    await gathered(pc);
    const { sdp, type } = pc.localDescription;
    const answer = await (await post("/api/call/offer", { sdp, type, by_name: byName })).json();
    await pc.setRemoteDescription(answer);
    await joined(pc);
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
