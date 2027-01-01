/* Jarvis calls this phone ("call me", or a call planned for later). While the page is open it rings here:
   the incoming call's screen, a ring tone and the phone's buzz. Behind a closed page a notification rings
   (sw.js), or the Android app: that one rings whenever this page didn't tell it that it rings itself. Taking the call starts an ordinary one (startCall in call.js), in which
   Jarvis says first why it calls. The PC's side is plugins/companion/ring.py. */

const BUZZ = [700, 400, 700, 1400]; // on, off, on, off: one ring
const RING_MS = 3200;
const TAKE_MS = 40000; // a little shorter than a call rings (RING_SECS in ring.py)
let ringing = null; // { id, timer, tone } while it rings
let taken = ""; // the call this phone took last: its ring may still arrive once more

function showRing({ id, words, secs }) {
  if (ringing?.id === id || taken === id) return;
  if (appRings && document.hidden) return; // behind another app or the lock the Android app rings
  if (appRings) tellApp({ do: "rings", id });
  if (call.on && !call.byName) { // you are talking with Jarvis already: it stays in the chat as a note
    toast(words || "Jarvis wants to talk to you.", false, ALERT_MS);
    return post("/api/ring/decline", { id, busy: true }).catch(() => {});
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

/* This page went behind another app or the lock while it rings: from here on the Android app does. */
document.addEventListener("visibilitychange", () => {
  if (!document.hidden || !ringing || !appRings) return;
  stopRinging();
  tellApp({ do: "rings", id: "" });
});

/* Answered or declined, here or on another device, or nobody took it. */
function ringOver(id) {
  if (ringing?.id === id) stopRinging();
  clearRingNotice();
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
  const listened = inApp ? appListens() : Promise.resolve(Boolean(localStorage.getItem(LISTEN)));
  const says = takeRing(id);
  ringOver(id);
  if (call.on) stopCall(); // it was listening for the name, and goes on with that after the call
  showCall();
  startCall(false, says);
  call.listened = listened;
}

/* What Jarvis says first; "" when it doesn't ring any more. A phone that just woke up may have no network
   yet, and a tunnel takes one away, so it asks again for as long as a call rings. */
async function takeRing(id) {
  for (const until = Date.now() + TAKE_MS; Date.now() < until; await pause(1000)) {
    try {
      return (await (await post("/api/ring/answer", { id }, { wait: 8000 })).json()).says;
    } catch (error) {
      if (error.status || !token || !call.on) return "";
    }
  }
  return "";
}

function declineRing() {
  const id = ringing?.id;
  stopRinging();
  if (id) post("/api/ring/decline", { id }).catch(() => {});
}

async function clearRingNotice() {
  const worker = await navigator.serviceWorker?.getRegistration().catch(() => null);
  for (const notice of (await worker?.getNotifications?.({ tag: "ring" })) || []) if (notice.data?.ring) notice.close();
}

$("ring-answer").onclick = () => ringing && answerRing(ringing.id);
$("ring-decline").onclick = declineRing;
// Escape or the back gesture. Open again already: what closed was the call before
$("ring-screen").addEventListener("close", () => $("ring-screen").open || declineRing());
