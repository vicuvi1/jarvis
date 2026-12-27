/* How long a sentence call's answer takes, on this phone's own clock (performance.now, which never
   jumps). One timer per sentence, started at the end of speech the page detected. The marks are ms from
   there: stop (the recording ended), sent (it left for the PC, or the PC took it), heard (the PC's
   transcript), text (the answer's words), audio (its sound arrived), play (the player moved). When the
   turn is over a few numbers go to the PC: no words, no sound, nothing about this phone. A live call has
   no timer: nothing there tells when an answer's own sound plays. call.js calls these. */

let turnClock = null;

/* The sentence ended `ago` ms before now. */
function turnTimer(ago = 0) {
  const id = [...crypto.getRandomValues(new Uint8Array(8))].map((byte) => byte.toString(36).padStart(2, "0")).join("");
  turnClock = { id, path: "socket", started: performance.now() - ago, marks: {}, pieces: false };
  return turnClock;
}

/* path: "socket" or "voice_note". */
function turnPath(path) {
  if (turnClock) turnClock.path = path;
}

/* The first time something happened in this turn; later ones of the same name change nothing. */
function turnMark(name, clock = turnClock) {
  if (!clock || clock !== turnClock) return;
  if (name === "audio" && "audio" in clock.marks) clock.pieces = true;
  if (!(name in clock.marks)) clock.marks[name] = Math.round(performance.now() - clock.started);
}

/* The turn is over: "played", "phone_voice" (the phone's own voice read it), "text_only", "cancelled",
   "failed" or "timeout". Sent once, and never for a turn that is no longer the current one. */
function turnDone(outcome, clock = turnClock) {
  if (!clock || clock !== turnClock) return;
  turnClock = null;
  if (outcome === "played") clock.marks.play = Math.round(performance.now() - clock.started);
  if (state?.private) return;
  post("/api/call/timing", { id: clock.id, path: clock.path, outcome, marks: clock.marks, pieces: clock.pieces }).catch(() => {});
}
