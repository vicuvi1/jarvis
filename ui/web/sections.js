/* Every section of the window loads its data the same way (loadSection): while it waits it says so,
   and when the data doesn't come it says that too, with a button to try again. A section is never
   just empty. The line stands above the box the data goes into. */

const SAY_WAITING_MS = 400; // quicker than this, a word would only flicker
const SAY_LATE_MS = 8000;
const sectionLoads = new WeakMap(); // the box -> { newest, loaded, failed, line }

function sectionOf(box) {
  if (!sectionLoads.has(box)) sectionLoads.set(box, { newest: 0, loaded: false, failed: false, line: null });
  return sectionLoads.get(box);
}

/* load() gets the data, show(data) draws it into the box. true once it is drawn; false when it
   didn't work, or when a newer load took over. What was drawn before stays while it loads again.
   what: its name in the sentence; waits: false says nothing while it only takes long. */
async function loadSection(box, load, show, { what = "This", waits = true } = {}) {
  const section = sectionOf(box);
  const number = ++section.newest;
  const newest = () => section.newest === number;
  const again = () => loadSection(box, load, show, { what, waits });
  const late = (ms, first, later, button) => setTimeout(() => {
    if (newest() && waits) sayLoad(box, section.loaded ? later : first, button);
  }, ms);
  if (section.failed) sayLoad(box, "Trying again…", again);
  box.classList.toggle("not-loaded", !section.loaded);
  const timers = [late(SAY_WAITING_MS, "One moment…", ""),
    late(SAY_LATE_MS, "This takes longer than usual.", "Still waiting for the newest.", again)];
  try {
    const data = await load();
    if (!newest()) return false;
    box.classList.remove("not-loaded"); // some boxes measure themselves while they draw
    await show(data);
    if (!newest()) return false;
    section.loaded = true;
    section.failed = false;
    sayLoad(box, "");
    return true;
  } catch (error) {
    if (!section.failed) reportPageError(error, `loading ${box.id}`);
    if (!newest()) return false;
    section.failed = true;
    box.classList.toggle("not-loaded", !section.loaded);
    sayLoad(box, section.loaded ? "Couldn't load the newest. This is from before." : `${what} didn't load.`, again);
    return false;
  } finally {
    timers.forEach(clearTimeout);
  }
}

/* The box is about to show something else (another task): what it had isn't "from before" */
function forgetSection(box) {
  const section = sectionOf(box);
  section.newest += 1;
  section.loaded = section.failed = false;
  sayLoad(box, "");
}

function sayLoad(box, text, again = null) {
  const section = sectionOf(box);
  if (!text && !section.line?.isConnected) return;
  if (!section.line?.isConnected) box.before(section.line = make("p", "load-line"));
  const line = section.line;
  const hadFocus = line.contains(document.activeElement);
  line.hidden = !text;
  line.setAttribute("role", section.failed ? "alert" : "status");
  line.replaceChildren(text, ...(again ? [smallButton("Try again", again)] : []));
  if (!hadFocus) return;
  if (again) line.querySelector("button").focus({ preventScroll: true });
  else {
    box.tabIndex = -1;
    box.focus({ preventScroll: true });
  }
}

/* A click that led to nothing: whatever a button started and nobody caught ends here, so it is said
   once instead of the button seeming dead. The error itself goes to the problem log (errors.js). */
const CLICK_LASTS_MS = 15000;
const ACTION_NOTE_MS = 6000;
let lastClick = -CLICK_LASTS_MS;
let actionNoteTimer = 0;

for (const kind of ["click", "keydown"]) addEventListener(kind, () => { lastClick = performance.now(); }, true);
addEventListener("unhandledrejection", () => {
  if (performance.now() - lastClick < CLICK_LASTS_MS) sayActionFailed();
});

function sayActionFailed(text = "That didn't work. Try again.") {
  clearTimeout(actionNoteTimer);
  $("action-note").textContent = text;
  $("action-note").hidden = false;
  actionNoteTimer = setTimeout(() => { $("action-note").hidden = true; }, ACTION_NOTE_MS);
}
