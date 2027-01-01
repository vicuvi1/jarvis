/* The seam to the Android app (android/). There this page runs in the app's own window, and the app does
   what a page can't: it holds the live line to the PC itself, so Jarvis goes on listening with the screen
   off or in another app. The app puts window.jarvisApp here, for this PC's address only. In a browser
   there is no such thing, and nothing in this file does anything.
   Both ways the messages are JSON (android/app/src/main/kotlin/app/jarvis/phone/logic/Messages.kt). */

const inApp = Boolean(window.jarvisApp);
const appAnswers = {}; // what was asked → the one waiting for the app's answer
let appHears = null; // the handlers of the line that is open: state, heard, level
let opens = 0; // each "open" has a number, and the app's answer says which one it answers

function tellApp(message) {
  window.jarvisApp?.postMessage(JSON.stringify(message));
}

/* The app answers with a message of the same name. wait: ms after which the answer is null; an app from
   before a question never answers it. */
function askApp(message, wait = 0) {
  return new Promise((answered) => {
    appAnswers[message.do] = answered;
    tellApp(message);
    if (wait) setTimeout(() => {
      if (appAnswers[message.do] !== answered) return;
      delete appAnswers[message.do];
      answered(null);
    }, wait);
  });
}

/* The Android permission for the microphone (and, to listen for the name, the notification that shows
   it): the app asks for what is missing. */
const appMicrophone = async (byName) => (await askApp({ do: "microphone", byName })).ok;

/* Is this phone listening for the name? The app knows: "Stop listening" in its notification also works
   while this page is closed. */
const appListens = async () => (await askApp({ do: "listens" })).on;

/* Which app this is, "0.9.8". The first one (0.9.6) doesn't know the question and never answers. With the
   version comes what else the app can be asked (appCan): "session", "settings", "ring". */
let appCan = [];
const appVersion = async () => {
  const answer = await askApp({ do: "version" });
  appCan = Array.isArray(answer.can) ? answer.can : [];
  return answer.version;
};

/* Where the app's own service is: { on, byName, state, words }. null from an app that doesn't know the
   question. "Stop" in the notification counts also while this page was asleep. */
const appSession = () => (appCan.includes("session") ? askApp({ do: "session" }, 1500) : Promise.resolve(null));

/* The app waits for calls and notes while this page is closed. on: start or stop that; ask: with Android's
   question when notifications aren't allowed yet. Gives whether it waits. */
const appWaits = async (on, ask = false) => (await askApp({ do: "ring", on, ask, token })).on;

/* What openLine (live.js) gives, with the app's line. When that line drops the app calls again by itself
   and says so as a state, so on.lost is never needed here. */
async function openAppLine(on, byName) {
  appHears = on;
  const answer = await askApp({ do: "open", byName, token, n: (opens += 1) });
  if (!answer.ok) {
    const error = new Error(answer.error || "No live line to the PC.");
    error.status = answer.status;
    throw error;
  }
  return {
    app: true, // its own service holds this line, and knows best whether it still runs (agreeWithApp)
    muted: () => false,
    unmute() {},
    quiet: () => tellApp({ do: "quiet" }),
    close() {
      if (appHears !== on) return; // a newer line has taken its place
      appHears = null;
      tellApp({ do: "close" });
    },
  };
}

function fromApp(message) {
  if (message.type === "open" && message.n && message.n !== opens) return; // the answer to an earlier call
  if (message.type in appAnswers) {
    appAnswers[message.type](message);
    delete appAnswers[message.type];
  } else if (message.type === "insets") {
    // Where the phone's own bars and camera are: app.css keeps clear of them
    for (const side of ["top", "right", "bottom", "left"]) document.documentElement.style.setProperty(`--safe-${side}`, `${message[side]}px`);
  } else if (message.type === "state") appHears?.state(message.state, message.words);
  else if (message.type === "heard") appHears?.heard(message.text, message.request_id);
  else if (message.type === "level") appHears?.level(message.level);
  else if (message.type === "ended") { // "Stop listening" in the notification
    endCall();
    closeLayer($("call-screen"));
  } else if (message.type === "answer") answerRing(message.id); // "Answer" on the phone's own call screen
  else if (message.type === "unpaired") forget();
  else if (message.type === "update") updateGoesOn(message);
  else if (message.type === "toast") toast(message.text, message.bad);
}

/** "I can't reach your PC" gets the one thing that often helps: Tailscale, a tap away. */
function offerTailscale() {
  const open = document.createElement("button");
  open.textContent = "Open Tailscale";
  open.onclick = () => tellApp({ do: "tailscale" });
  $("lost").append(open);
}

if (inApp) {
  window.jarvisApp.onmessage = (event) => fromApp(JSON.parse(event.data));
  addEventListener("DOMContentLoaded", offerTailscale);
}

/* A file of this page got lost on the way (the phone went from Wi-Fi to mobile data). Without it the page
   stays empty, so it is opened again as it was, at most three times in a row. */
{
  const openedAs = location.href;
  let missing = false;
  addEventListener("error", (event) => { missing ||= event.target.tagName === "SCRIPT"; }, true);
  addEventListener("load", () => {
    const tries = Number(sessionStorage.getItem("jarvis-again"));
    if (!missing) sessionStorage.removeItem("jarvis-again");
    if (!missing || tries >= 3) return;
    sessionStorage.setItem("jarvis-again", tries + 1);
    setTimeout(() => {
      history.replaceState(null, "", openedAs);
      location.reload();
    }, 1000);
  });
}
