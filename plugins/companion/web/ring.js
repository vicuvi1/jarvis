/* Jarvis calls this phone ("call me", or a call planned for later). While the page is open it rings here:
   the incoming call's screen, a ring tone and the phone's buzz. Behind a closed page a notification rings
   (sw.js), or the Android app. Taking the call starts an ordinary one (startCall in call.js), in which
   Jarvis says first why it calls. The PC's side is plugins/companion/ring.py. */

const BUZZ = [700, 400, 700, 1400]; // on, off, on, off: one ring
const RING_MS = 3200;
let ringing = null; // { id, timer, tone } while it rings
let taken = ""; // the call this phone took last: its ring may still arrive once more

function showRing({ id, words, secs }) {
  if (ringing?.id === id || taken === id) return;
  if (call.on && !call.byName) { // you are talking with Jarvis already
    toast(words || "Jarvis wants to talk to you.", false, ALERT_MS);
    return post("/api/ring/decline", { id }).catch(() => {});
  }
  stopRinging();
  $("ring-words").textContent = words || "Wants to talk to you";
  ringing = { id, tone: ringTone(), timer: setTimeout(stopRinging, secs * 1000) };
  openLayer($("ring-screen"));
}

function stopRinging() {
  if (!ringing) return;
  clearTimeout(ringing.timer);
  ringing.tone();
  ringing = null; // first: closing the screen then isn't a "no"
  closeLayer($("ring-screen"));
}

/* Rings until the function it gives is called. A browser may keep it silent until the page was touched. */
function ringTone() {
  const context = new AudioContext();
  const ring = () => {
    navigator.vibrate?.(BUZZ);
    for (const [at, pitch] of [[0, 659], [0.18, 880], [0.9, 659], [1.08, 880]]) {
      const [note, loud] = [context.createOscillator(), context.createGain()];
      const from = context.currentTime + at;
      note.frequency.value = pitch;
      loud.gain.setValueAtTime(0.0001, from);
      loud.gain.exponentialRampToValueAtTime(0.35, from + 0.02);
      loud.gain.exponentialRampToValueAtTime(0.0001, from + 0.6);
      note.connect(loud).connect(context.destination);
      note.start(from);
      note.stop(from + 0.62);
    }
  };
  ring();
  const again = setInterval(ring, RING_MS);
  return () => {
    clearInterval(again);
    navigator.vibrate?.(0);
    context.close();
  };
}

/* The call is taken on the PC first, so its line already knows what Jarvis has to say. */
function answerRing(id) {
  taken = id;
  const says = post("/api/ring/answer", { id }).then(async (answer) => (await answer.json()).says).catch(() => "");
  stopRinging();
  clearRingNotice();
  if (call.on) stopCall(); // it was listening for the name, and goes on with that after the call
  showCall();
  startCall(false, says);
}

function declineRing() {
  const id = ringing?.id;
  stopRinging();
  if (id) post("/api/ring/decline", { id }).catch(() => {});
}

async function clearRingNotice() {
  const worker = await navigator.serviceWorker?.getRegistration().catch(() => null);
  for (const notice of (await worker?.getNotifications?.({ tag: "ring" })) || []) notice.close();
}

$("ring-answer").onclick = () => ringing && answerRing(ringing.id);
$("ring-decline").onclick = declineRing;
$("ring-screen").addEventListener("close", declineRing); // Escape or the back gesture
