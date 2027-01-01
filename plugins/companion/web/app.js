/* Pairing, the chat and its earlier ones, tasks, approvals, files, search, and the live connection to
   the PC. Loaded last: phone.js has the helpers, control.js the day and the Control place, call.js
   the call. */

const waiting = new Map(); // request id → the "Thinking…" line its answer goes into
const early = new Map(); // answers that came before the request itself said its id
const shown = new Set(); // request ids whose answer is in the chat: a call's socket and the event stream both bring it
let newestPart = null; // of an answer being written; it can come before the answer to the request too
let sending = 0; // things on their way: the chat isn't drawn again meanwhile
let drawLater = false; // it should have been: a phone that shows its camera leaves the page for a moment

function sent() {
  sending -= 1;
  if (sending || !drawLater) return;
  refresh().then(drawChat).catch(() => {});
}

$("pair-form").onsubmit = async (event) => {
  event.preventDefault();
  $("pair-error").textContent = "";
  let response;
  try {
    response = await fetch("/api/pair", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("code").value.replace(/\D/g, ""), pin: $("pin").value,
                             name: $("device-name").value }),
    });
  } catch {
    return ($("pair-error").textContent = "I can't reach your PC. Is Tailscale on, here and there?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 403) {
      scanned = ""; // a code works once, also a wrong try
      showPairing();
    }
    return ($("pair-error").textContent = data.error || "That didn't work.");
  }
  $("pair-form").reset();
  scanned = "";
  clearGrowth();
  token = data.token;
  localStorage.setItem("jarvis-token", token);
  start();
};

/* The QR code on the PC opens this page with "#code=123456": then only the PIN is missing. It is kept
   while this phone still has an old token, in case the PC has forgotten that one. */
let scanned = "";
let inSafari = false; // the user of an iPhone wants it without the Home Screen
const HOW = $("pair-how").textContent;

function takeCode() {
  scanned = /^#code=(\d{6})$/.exec(location.hash)?.[1] || "";
  if (scanned) history.replaceState(null, "", "/");
}

function showPairing() {
  const installFirst = onIphone() && !installed() && !inSafari;
  $("install-first").hidden = !installFirst;
  const appFirst = appHere && !inBrowser;
  $("app-first").hidden = !appFirst;
  $("pair-form").hidden = installFirst || appFirst;
  $("install-code").textContent = scanned ? `${scanned.slice(0, 3)} ${scanned.slice(3)}` : "from the PC";
  $("code").value = scanned;
  $("code-field").hidden = Boolean(scanned);
  $("pair-how").textContent = installFirst ? "Two steps first, then it works like any app on your iPhone."
    : appFirst ? "The app hears you say “Jarvis”, also with the screen off."
    : scanned ? "Almost done. Choose a PIN for this phone." : HOW;
}
/* An Android phone's browser: the app comes from the PC, when this Jarvis has it with it. */
let appHere = false;
let inBrowser = false; // the user wants it without the app

async function lookForApp() {
  if (!/Android/.test(navigator.userAgent) || installed()) return;
  appHere = (await fetch("/Jarvis.apk", { method: "HEAD" }).catch(() => null))?.ok === true;
  if (appHere && !token) showPairing();
}
$("in-browser").onclick = () => {
  inBrowser = true;
  showPairing();
};
$("pair-here").onclick = () => {
  inSafari = true;
  showPairing();
};

/* The chat. What you said stands in a bubble; what Jarvis says is plain text with a few quiet buttons
   under it. Everything from the PC goes in as text (make, renderReply), never as HTML. */

function showStart() {
  const talked = $("chat").childElementCount > 0;
  $("start").hidden = talked;
  $("chat").hidden = !talked;
  showToEnd();
  showWhere();
}

const chatTitle = () => $("chat").querySelector(".msg.you")?.textContent.replace(/\s+/g, " ").trim() || "";

/* A finger held on something you said: copy it, or change it and ask again. */
let heldWords = "";
$("chat").addEventListener("contextmenu", (event) => {
  const mine = event.target.closest(".msg.you");
  if (!mine) return;
  event.preventDefault();
  tick();
  heldWords = mine.textContent;
  $("said-words").textContent = heldWords;
  openLayer($("said-sheet"));
});
$("said-copy").onclick = () => {
  closeLayer($("said-sheet"));
  copyText(heldWords, "Copied.");
};
$("said-change").onclick = () => {
  closeLayer($("said-sheet"));
  $("ask").value = heldWords;
  fitAsk();
  $("ask").focus();
};

/* While you read further up, a button leads back to the newest line. */
const showToEnd = () => ($("to-end").hidden = $("chat").hidden || $("chat").scrollHeight - $("chat").scrollTop - $("chat").clientHeight < 240);
$("chat").addEventListener("scroll", showToEnd, { passive: true });
$("to-end").onclick = () => $("chat").scrollTo({ top: $("chat").scrollHeight, behavior: still.matches ? "auto" : "smooth" });

/* The end of a short line, the beginning of a long answer. */
function bringIntoView(message) {
  const long = message.offsetHeight > $("chat").clientHeight - 80;
  (long ? message : $("chat").lastElementChild).scrollIntoView({ block: long ? "start" : "end" });
}

function addMessage(role, text, live = true) {
  const message = make("div", `msg ${role}${live ? " new" : ""}`);
  if (role === "jarvis") renderReply(message, text);
  else message.textContent = text;
  $("chat").append(message);
  if (role === "jarvis") addActs(message, text);
  showStart();
  bringIntoView(message);
  return message;
}

/* Under an answer: copy it, share it, hear it. */
function addActs(message, text, requestId) {
  const acts = make("div", "acts");
  const did = (node) => {
    node.classList.add("did");
    setTimeout(() => node.classList.remove("did"), 1500);
  };
  const copy = iconButton("copy", "Copy", async () => (await copyText(plainReply(text))) && did(copy));
  const read = iconButton("sound", "Read aloud", () => readAloud(text, read));
  acts.append(copy, read);
  if (navigator.share) {
    acts.append(iconButton("share", "Share", () => navigator.share({ text: plainReply(text) }).catch(() => {})));
  }
  if (requestId) {
    const more = button("⋯", () => showFeedback(acts, requestId, more), "more");
    more.setAttribute("aria-label", "Something was wrong with this answer");
    more.setAttribute("aria-expanded", "false");
    acts.append(more);
  }
  message.after(acts);
}

/* What was wrong with an answer that just came: "Too slow", "Misheard me", "Wrong voice", "Answer was cut off".
   Optional: it works once it is switched on in the Growth room at the PC, and says so when it isn't. A row
   under the answer, never a window over a call. The PC knows the answer by a reference it gives out here; a
   tag that didn't arrive is not kept for later. */
const FEEDBACK_TAGS = { too_slow: "Too slow", misheard: "Misheard me", wrong_voice: "Wrong voice", cut_off: "Answer was cut off" };

async function showFeedback(acts, requestId, more) {
  if (acts.nextElementSibling?.classList.contains("feedback")) {
    more.setAttribute("aria-expanded", "false");
    return acts.nextElementSibling.remove();
  }
  const row = make("div", "feedback");
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", "What was wrong with this answer?");
  acts.after(row);
  more.setAttribute("aria-expanded", "true");
  let opened;
  try {
    opened = await (await post("/api/feedback/open", { request_id: requestId })).json();
  } catch (error) {
    opened = { off: error.message };
  }
  if (!row.isConnected) return;
  if (opened.off) return row.append(make("small", "", opened.off));
  const send = async (tag, undo) => {
    try {
      draw((await (await post("/api/feedback", { ref: opened.ref, tag, undo })).json()).given, undo ? "" : tag);
    } catch (error) {
      toast(error.message, true);
    }
  };
  const draw = (given, noted) => {
    row.replaceChildren(...Object.entries(FEEDBACK_TAGS).map(([tag, name]) => {
      const chip = button(name, () => send(tag, given.includes(tag)), given.includes(tag) ? "on" : "");
      chip.setAttribute("aria-pressed", String(given.includes(tag)));
      return chip;
    }));
    if (!noted) return;
    const note = make("small", "", `Noted: ${FEEDBACK_TAGS[noted]}. `);
    note.setAttribute("role", "status");
    note.append(button("Undo", () => send(noted, true), "quiet"));
    row.append(note);
  };
  draw(opened.given);
}

/* One answer read out, with Jarvis's voice from the PC or else the phone's own. A second tap stops it.
   The player starts inside the tap (with silence): an iPhone lets nothing start later by itself. */
let reading = null;

function stopReading() {
  if (!reading) return;
  reading.player.pause();
  reading.node.classList.remove("did");
  window.speechSynthesis?.cancel();
  reading = null;
}

async function readAloud(text, node) {
  const again = reading?.node === node;
  stopReading();
  const spoken = spokenPart(text) || spokenPart(plainReply(text).slice(0, 600));
  if (again || !spoken) return;
  if (call.on) return toast("You are talking to Jarvis already.");
  const mine = (reading = { player: new Audio(URL.createObjectURL(silence())), node });
  mine.player.play().catch(() => {});
  window.speechSynthesis?.speak(new SpeechSynthesisUtterance(""));
  node.classList.add("did");
  const over = () => reading === mine && stopReading();
  const onlyShown = (why) => {
    if (reading !== mine) return;
    over();
    voiceNote(node, "text");
    toast(why);
  };
  let said = { voice: "text", language: "" };
  try {
    const answer = await post("/api/speak", { text: spoken, v: 2 });
    said = saidBy(answer);
    const sound = answer.status === 204 ? null : await answer.blob();
    if (reading !== mine) return;
    if (sound?.size) {
      mine.player.src = URL.createObjectURL(new Blob([sound], { type: "audio/mpeg" }));
      mine.player.onended = over;
      mine.player.onerror = () => onlyShown("That sound didn't play. Tap Read aloud to try once more.");
      await mine.player.play();
      return voiceNote(node, "pc", said.language);
    }
  } catch {
    return onlyShown("The voice didn't come through. Tap Read aloud to try once more.");
  }
  const voice = said.voice === "phone" ? await ownVoice(said.language) : null;
  if (reading !== mine) return;
  if (!voice) {
    return onlyShown(said.voice === "phone" ? "This phone has no voice of its own for this language. The answer is on the screen."
      : "Local voice unavailable on the phone. The answer is on the screen.");
  }
  const line = (mine.line = new SpeechSynthesisUtterance(spoken));
  line.voice = voice;
  line.lang = voice.lang;
  line.onend = line.onerror = over;
  speechSynthesis.speak(line);
  voiceNote(node, "phone", said.language);
}

/* Beside Read aloud: which voice read this answer. */
function voiceNote(node, voice, language) {
  const acts = node.parentElement;
  if (!acts) return;
  const note = acts.querySelector(".voice-kind") || acts.appendChild(make("small", "voice-kind"));
  note.textContent = voiceLabel(voice, language);
}

const SLOW_MS = 60000;

async function ask(text) {
  if (viewing) showChat(0);
  if (tab !== "chat") openTab("chat");
  tick();
  addMessage("you", text);
  const pending = addMessage("jarvis waiting", "Thinking…");
  sending += 1;
  try {
    const { request_id } = await (await post("/api/ask", { text })).json();
    expect(request_id, pending);
  } catch (error) {
    problem(pending, error.message);
    toast(error.message, true);
  }
  sent();
}
const askNextStep = ask; // the buttons answer.js draws under an answer ("Next: …")

function problem(pending, text) {
  pending.className = "msg problem";
  pending.textContent = text;
}

/* An instant reply can arrive before the answer to the request itself. */
function expect(requestId, pending) {
  if (early.has(requestId)) {
    const text = early.get(requestId);
    early.delete(requestId);
    return showReply(pending, text, requestId);
  }
  waiting.set(requestId, pending);
  if (newestPart?.request_id === requestId) showPart(pending, newestPart);
  setTimeout(() => {
    if (waiting.get(requestId) === pending && !pending.dataset.live) pending.textContent = "Still waiting. Jarvis may be busy at the PC. The answer comes here.";
  }, SLOW_MS);
}

function showReply(pending, text, requestId) {
  if (requestId) shown.add(requestId);
  if (pending === call.turn?.pending) call.lastReply = text;
  const forCall = pending.dataset.call;
  const follow = !pending.dataset.live || atTheEnd();
  pending.className = "msg jarvis new";
  pending.removeAttribute("aria-busy");
  renderReply(pending, text);
  if (pending.steps) pending.prepend(finishedSteps(pending.steps));
  addActs(pending, text, requestId);
  if (follow) bringIntoView(pending);
  if (pending.call !== call.id) return; // the answer to a call that ended is shown, never spoken in the next
  if (forCall === "1") callSpeak(text);
  if (forCall === "live") callWords(spokenPart(text));
}

const HALF_A_ROW = /\n\|[^\n]*$/; // of a table: shown once it is whole
const atTheEnd = () => $("chat").scrollHeight - $("chat").scrollTop - $("chat").clientHeight < 60;

/* One line for each thing Jarvis did: an icon, plain words, and what it was about (ui/web/steps.js). */
function stepLine(step) {
  const line = make("div", `step-line ${step.status}`);
  const words = make("span", "", stepWords(step));
  const about = ["running", "ok"].includes(step.status) && (stepFile(step) || step.detail);
  if (about) words.append(" ", make("small", "", about));
  line.append(step.status === "running" ? make("i", "working") : stepIcon(step), words);
  return line;
}

const stepLines = (steps) => steps.flatMap((step) => [stepLine(step), sourceChips(step)].filter(Boolean));

/* Under the finished answer the steps are one line to open; a single step just stands there. */
function finishedSteps(steps) {
  const over = steps.map((step) => (step.status === "running" ? { ...step, status: "ok" } : step));
  const box = make(over.length > 1 ? "details" : "div", "steps");
  if (over.length > 1) box.append(make("summary", "", `${over.length} steps`));
  box.append(...stepLines(over));
  return box;
}

/* The answer while it is being written: what Jarvis did so far, then the words so far. The page follows
   until the answer fills the screen, never once the user has scrolled. The screen reader waits for the
   whole answer. */
function showPart(pending, { text, steps }) {
  const follow = atTheEnd();
  pending.dataset.live = "1";
  pending.setAttribute("aria-busy", "true");
  pending.classList.toggle("waiting", !text && !steps?.length);
  if (text) renderReply(pending, text.replace(HALF_A_ROW, ""));
  else pending.replaceChildren();
  if (steps?.length) {
    pending.steps = steps;
    const box = make("div", "steps");
    box.append(...stepLines(steps));
    if (!text && !steps.some((step) => step.status === "running")) box.append(stepLine({ title: "Thinking…", status: "running" }));
    pending.prepend(box);
  } else if (!text) pending.append(make("p", "", "Thinking…"));
  if (follow) bringIntoView(pending);
}

/* The box you write in grows with what you write; with words in it the round button sends them,
   without it starts a call. */
function fitAsk() {
  const box = $("ask");
  box.style.height = "auto";
  box.style.height = `${box.scrollHeight}px`;
  const words = Boolean(box.value.trim());
  $("send").hidden = !words || Boolean(recorder);
  $("call").hidden = words || Boolean(recorder);
}
$("ask").oninput = fitAsk;
$("ask").onkeydown = (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing || !kept("jarvis-enter-sends")) return;
  event.preventDefault();
  $("ask-form").requestSubmit();
};

$("ask-form").onsubmit = (event) => {
  event.preventDefault();
  const text = $("ask").value.trim();
  if (!text) return;
  $("ask").value = "";
  fitAsk();
  ask(text);
};

/* The plus: a photo for the chat, or something for the PC. A picker opens only right after the tap,
   so before the sheet closes. */
$("plus").onclick = () => openLayer($("plus-sheet"));
for (const [tile, picker] of [["camera", "camera-file"], ["photo", "photo-file"], ["plus-file", "file-picker"]]) {
  $(tile).onclick = () => {
    $(picker).click();
    closeLayer($("plus-sheet"));
  };
}
$("plus-search").onclick = () => {
  closeLayer($("plus-sheet"));
  openTab("search");
  $("knowledge-q").focus();
};
$("plus-screen").onclick = () => {
  closeLayer($("plus-sheet"));
  seeScreen();
};

/* A photo: made smaller here, then it is in the conversation and the next question can be about it.
   The picture itself is shown from this phone's memory, for this visit only. */
const photos = []; // {ts, url}

function drawPhoto(photo) {
  const node = make("img", "sent-photo");
  node.src = photo.url;
  node.alt = "The photo you sent";
  $("chat").append(node);
}

async function sendPhoto(picker) {
  const file = picker.files[0];
  picker.value = "";
  if (!file) return;
  if (viewing) showChat(0);
  openTab("chat");
  sending += 1;
  let note = null;
  try {
    const picture = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(picture.width, picture.height));
    const canvas = make("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
    const small = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    photos.push({ ts: pcNow(), url: URL.createObjectURL(small) });
    drawPhoto(photos.at(-1));
    note = addMessage("jarvis waiting", "Sending the photo…");
    await api("/api/picture", { method: "POST", body: small });
    note.className = "msg jarvis";
    note.textContent = "I have your photo. What would you like to know about it?";
    $("ask").focus();
  } catch (error) {
    note = note || addMessage("jarvis waiting", "");
    problem(note, error.message || "That photo couldn't be sent.");
    toast(note.textContent, true);
  }
  sent();
}
$("photo-file").onchange = () => sendPhoto($("photo-file"));
$("camera-file").onchange = () => sendPhoto($("camera-file"));

/* "Share" in another app (Android, once Jarvis is on the home screen) opens this page with the text. It only
   fills in the box: nothing is asked until you press send. */
function takeShared() {
  const shared = new URLSearchParams(location.search);
  const parts = ["title", "text", "url"].map((name) => shared.get(name)).filter(Boolean);
  if (!parts.length) return;
  history.replaceState(null, "", "/");
  $("ask").value = [...new Set(parts)].join(" ").slice(0, 1000);
  fitAsk();
  $("ask").focus();
}

/* A voice note: the box shows the time while it records; the same button stops and sends it. */

const LONGEST_NOTE_MS = 115000; // the PC listens to two minutes
let recorder = null;

function dropRecording() {
  if (!recorder) return;
  recorder.dropped = true;
  recorder.stop();
}
$("record-drop").onclick = dropRecording;

function showRecording(since) {
  $("record").classList.toggle("on", Boolean(since));
  $("record").setAttribute("aria-label", since ? "Stop and send" : "Voice note");
  $("record").replaceChildren(icon(since ? "stop" : "mic"));
  $("recording").hidden = !since;
  $("plus").disabled = Boolean(since);
  $("ask").hidden = Boolean(since);
  fitAsk();
  if (!since) return;
  const secs = Math.floor((Date.now() - since) / 1000);
  $("record-time").textContent = `Recording ${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, "0")}`;
}

$("record").onclick = async () => {
  if (recorder) return recorder.stop();
  if (call.on) return showCall();
  $("record").disabled = true; // a second tap while the phone asks for the microphone
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch {
    return toast("Allow the microphone for Jarvis in your phone's settings.", true);
  } finally {
    $("record").disabled = false;
  }
  const chunks = [];
  const mine = (recorder = new MediaRecorder(stream));
  const began = Date.now();
  const tooLong = setTimeout(() => mine.stop(), LONGEST_NOTE_MS);
  const clock = setInterval(() => showRecording(began), 1000);
  recorder.ondataavailable = (event) => chunks.push(event.data);
  recorder.onstop = async () => {
    stream.getTracks().forEach((track) => track.stop());
    recorder = null;
    clearTimeout(tooLong);
    clearInterval(clock);
    showRecording(0);
    if (mine.dropped) return;
    if (viewing) showChat(0);
    sending += 1;
    const pending = addMessage("jarvis waiting", "Listening to your voice note…");
    try {
      const { text, request_id } = await api("/api/voice", { method: "POST", body: new Blob(chunks) });
      pending.before(make("div", "msg you", text));
      pending.textContent = "Thinking…";
      showWhere();
      expect(request_id, pending);
    } catch (error) {
      problem(pending, error.message);
      toast(error.message, true);
    }
    sent();
  };
  recorder.start();
  showRecording(began);
};

/* Tasks, approvals, files, search */

const JOB_WORDS = { queued: "Waiting for its turn", working: "Working", waiting: "Waiting", needs_you: "Needs you", paused: "Paused",
  verifying: "Checking", done: "Done", partial: "Partly done", failed: "Didn't work", cancelled: "Cancelled", uncertain: "May have run" };
const JOB_LOOKS = { needs_you: "amber", uncertain: "amber", partial: "amber", done: "good", failed: "bad-text" };
const GOING_ON = ["queued", "working", "waiting", "needs_you", "paused", "verifying"];

function drawJob(job) {
  const item = make("li");
  const words = make("div");
  words.append(make("span", "", job.goal), make("small", JOB_LOOKS[job.status] || "", JOB_WORDS[job.status] || job.status));
  item.append(words);
  if (GOING_ON.includes(job.status)) {
    const cancel = button("Cancel", async () => {
      cancel.disabled = true;
      try {
        toast((await api(`/api/jobs/${job.id}/cancel`, { method: "POST" })).said);
      } catch (error) {
        toast(error.message, true);
      }
      refresh();
    });
    item.append(cancel);
  }
  return item;
}

function drawApproval(approval) {
  const item = make("article");
  item.append(make("small", "", "Jarvis asks"), make("b", "", approval.summary));
  if (approval.preview) item.append(make("p", "preview", approval.preview));
  if (approval.phone_ok && state.can_approve) {
    const row = make("div", "answers");
    row.append(button("No", () => answer(approval, false)), button("Yes", () => answer(approval, true), "main"));
    item.append(row);
  } else item.append(make("small", "", "Answer this one at the PC."));
  return item;
}

async function answer(approval, yes) {
  let wrong = "";
  for (;;) {
    const pin = await askPin(`${yes ? "Yes" : "No"} to: ${approval.summary}`, wrong);
    if (pin === null) return;
    try {
      const { said } = await (await post(`/api/approvals/${approval.id}`, { yes, pin })).json();
      toast(said);
      tick();
      return showApprovals(state.approvals.filter((one) => one.id !== approval.id));
    } catch (error) {
      if (error.message !== "Wrong PIN.") return toast(error.message, true);
      wrong = error.message;
    }
  }
}

/* What waits for a yes shows above the box you write in and on Tasks; the menu button gets a dot. */
function showApprovals(approvals) {
  state.approvals = approvals;
  $("approvals").replaceChildren(...approvals.map(drawApproval));
  $("home-needs").replaceChildren(...approvals.map(drawApproval));
  $("needs-count").hidden = $("menu-dot").hidden = !approvals.length;
  $("needs-count").textContent = approvals.length;
  $("menu-button").setAttribute("aria-label", approvals.length ? `Menu. ${approvals.length} waiting for your yes` : "Menu");
}

const FILE_MS = 10 * 60000;
let shownFile = null; // {file, url} while the sheet is open

/* A file is shown here, and saved or shared with a second tap: a Home Screen app on an iPhone can't open
   it in a new page, and a phone shares only right after a tap. */
function showFile(blob, name, id) {
  const url = URL.createObjectURL(blob);
  shownFile = { file: new File([blob], name, { type: blob.type }), url, id };
  $("file-name").textContent = name;
  const kind = blob.type.split("/")[0];
  const tag = { image: "img", video: "video", audio: "audio" }[kind];
  const preview = tag ? make(tag) : make("p", "hint", "Save it, or share it to an app that opens it.");
  if (tag) preview.src = url;
  if (tag === "img") preview.alt = name;
  else if (tag) preview.controls = preview.playsInline = true;
  $("file-preview").replaceChildren(preview);
  openLayer($("file-dialog"));
}

$("file-save").onclick = async () => {
  const { file, url, id } = shownFile;
  if (inApp) return tellApp({ do: "save", id, name: file.name, token }); // the Android app saves it in Downloads and offers to share it
  if (navigator.canShare?.({ files: [file] })) {
    try {
      return await navigator.share({ files: [file] });
    } catch (error) {
      if (error.name === "AbortError") return; // the user closed the share sheet
    }
  }
  const link = make("a");
  Object.assign(link, { href: url, download: file.name });
  link.click();
};
$("file-close").onclick = () => closeLayer($("file-dialog"));
$("file-dialog").onclose = () => {
  $("file-preview").replaceChildren();
  const { url } = shownFile;
  setTimeout(() => URL.revokeObjectURL(url), 60000); // a download may still be reading it
};

function drawFile(file) {
  const item = make("li", "file");
  const open = button("", async () => {
    open.disabled = true;
    try {
      showFile(await (await request(`/api/files/${file.id}`, { wait: FILE_MS })).blob(), file.name, file.id);
    } catch (error) {
      toast(error.message, true);
    }
    open.disabled = false;
  }, "open");
  const size = file.size > 900000 ? `${(file.size / 1048576).toFixed(1)} MB` : `${Math.ceil(file.size / 1024)} KB`;
  open.append(icon("files"), make("span", "", file.name),
    make("small", "", `${new Date(file.made * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}, ${size}`));
  item.append(open);
  return item;
}

$("send-file").onclick = () => $("file-picker").click();
$("file-picker").onchange = async () => {
  const file = $("file-picker").files[0];
  $("file-picker").value = "";
  if (!file) return;
  $("send-file").disabled = true;
  $("send-file-label").textContent = "Sending…";
  toast(`Sending ${file.name} to your PC…`, false, FILE_MS);
  try {
    toast((await api("/api/files", { method: "POST", body: file, wait: FILE_MS, headers: { "X-File-Name": encodeURIComponent(file.name) } })).said);
    refresh();
  } catch (error) {
    toast(error.message, true);
  }
  $("send-file").disabled = false;
  $("send-file-label").textContent = "Send a file to the PC";
};

$("knowledge-form").onsubmit = async (event) => {
  event.preventDefault();
  const q = $("knowledge-q").value.trim();
  if (!q) return;
  $("knowledge-go").disabled = true;
  $("knowledge-go").textContent = "Searching…";
  $("knowledge-q").blur();
  try {
    const data = await api(`/api/knowledge?q=${encodeURIComponent(q)}`);
    rows($("knowledge-results"), data.items || [], (hit) => {
      const item = make("li", "found");
      const box = make("div");
      box.append(make("b", "", hit.title), make("small", "", hit.snippet));
      item.append(box);
      return item;
    }, `Nothing found for “${q}”.`);
  } catch (error) {
    rows($("knowledge-results"), [], null, `The search didn't work. ${error.message}`);
  }
  $("knowledge-go").disabled = false;
  $("knowledge-go").textContent = "Search";
};

let newest = 0; // the time of the newest line this page knows of; the PC's clock
let pcAhead = 0; // seconds the PC's clock is ahead of this phone's
const pcNow = () => Date.now() / 1000 + pcAhead;

async function refresh() {
  const wasPrivate = state?.private;
  state = await api("/api/state");
  newest = Math.max(newest, state.chat.at(-1)?.ts || 0);
  $("private").hidden = !state.private;
  if (state.private) clearGrowth();
  else if (wasPrivate && tab === "tasks") loadGrowth();
  rows($("jobs"), state.jobs, drawJob, "No background tasks. Ask for one in the chat, like “research a weekend trip in the background”.");
  rows($("files"), state.files, drawFile, "Nothing yet. What Jarvis makes for you shows up here.");
  showApprovals(state.approvals);
  showAppUpdate();
  if (tab === "settings") showSettings();
}

function refreshTab() {
  if (tab === "chat" && !$("start").hidden) showHome();
  if (tab === "control") look();
  if (tab === "tasks") loadGrowth();
  refresh().catch(() => {});
}

/* Earlier chats. The PC keeps this phone's last lines and counts a conversation as over after ten
   quiet minutes (core/conversations.py); the same rule cuts them here, and so does "New chat". Opening
   an earlier one only shows it: what you ask next belongs to now. */

const GAP_SECS = 600;
let viewing = 0; // the time of the first line of the earlier chat that is open; 0: the one going on
const newChats = () => JSON.parse(localStorage.getItem("jarvis-new-chats") || "[]"); // where "New chat" was tapped: the PC's time of the line before

function conversations() {
  const cuts = newChats();
  const all = [];
  for (const line of state?.chat || []) {
    const last = all.at(-1)?.at(-1);
    if (!last || line.ts - last.ts > GAP_SECS || cuts.some((cut) => last.ts <= cut && cut < line.ts)) all.push([]);
    all.at(-1).push(line);
  }
  return all;
}

/* The lines of the conversation going on: the newest one, unless it is over. */
function goingOn(all) {
  const last = all.at(-1)?.at(-1);
  const over = !last || pcNow() - last.ts > GAP_SECS || newChats().some((cut) => cut >= last.ts);
  return over ? [] : all.at(-1);
}

function showChat(first) {
  viewing = first;
  sending ? (drawLater = true) : drawChat();
}

function newChat() {
  if (waiting.size || sending) return toast("Jarvis is still answering. One moment.");
  if (newest) localStorage.setItem("jarvis-new-chats", JSON.stringify([...newChats(), newest].slice(-20)));
  showChat(0);
  openTab("chat");
}
$("new-chat").onclick = newChat;
$("drawer-new").onclick = () => {
  closeLayer($("drawer"));
  newChat();
};

function drawRecents() {
  const all = conversations().reverse();
  const open = viewing || goingOn(conversations())[0]?.ts;
  $("recents").replaceChildren(...all.map((lines) => {
    const item = make("li");
    const one = button("", async () => {
      closeLayer($("drawer"));
      openTab("chat");
      await refresh().catch(() => {});
      showChat(lines === all[0] && goingOn(conversations()).length ? 0 : lines[0].ts);
    });
    one.append(make("span", "", (lines.find((line) => line.role === "you") || lines[0]).text.replace(/\s+/g, " ").slice(0, 80)));
    if (tab === "chat" && lines[0].ts === open) one.setAttribute("aria-current", "page");
    item.append(one);
    return item;
  }));
  if (!all.length) $("recents").append(make("li", "empty", "What you ask from this phone shows here."));
}

let drawnUntil = 0; // the time of the newest line in the chat; the PC's clock

function drawChat() {
  drawLater = sending > 0;
  if (drawLater) return;
  drawnUntil = state.chat.at(-1)?.ts || 0;
  const all = conversations();
  const earlier = viewing ? all.find((lines) => lines[0].ts === viewing) : null;
  if (!earlier) viewing = 0;
  const lines = earlier || goingOn(all);
  const last = [...waiting.keys()].pop();
  const was = waiting.get(last) || call.turn?.pending || call.orphan;
  waiting.clear();
  $("chat").replaceChildren();
  const mine = earlier ? [] : photos.filter((photo) => photo.ts > (lines[0]?.ts || 0) - 60);
  for (const line of lines) {
    while (mine.length && mine[0].ts < line.ts) drawPhoto(mine.shift());
    addMessage(line.role === "you" ? "you" : "jarvis", line.text, false);
  }
  mine.forEach(drawPhoto);
  if (was && !earlier && state.chat.at(-1)?.role === "you") {
    const pending = addMessage("jarvis waiting", "Thinking…", false);
    if (was.dataset.call) pending.dataset.call = was.dataset.call;
    pending.call = was.call;
    if (last) waiting.set(last, pending);
    if (call.turn) call.turn.pending = pending;
    if (call.orphan) call.orphan = pending;
  }
  showStart();
  $("chat").scrollTop = $("chat").scrollHeight;
}

/* Live updates while the page is open: answers, approvals and jobs. EventSource can't send the token,
   so the stream is read with fetch. A closed page lets go of it: then answers come as notifications. */

const ALERT_MS = 30000; // a timer: until a tap, or half a minute
let refreshSoon = 0;

function onEvent(event) {
  if (event.ts) {
    pcAhead = event.ts - Date.now() / 1000;
    if (event.ts <= drawnUntil) return; // it came while the chat was being drawn with it
    newest = Math.max(newest, event.ts);
  }
  if (event.type === "reply") {
    if (shown.has(event.request_id)) return; // the call's socket brought it already
    let pending = waiting.get(event.request_id);
    waiting.delete(event.request_id);
    if (!pending && call.orphan) [pending, call.orphan] = [call.orphan, null];
    if (pending) return showReply(pending, event.text, event.request_id);
    early.set(event.request_id, event.text);
    setTimeout(() => {
      if (!early.delete(event.request_id)) return;
      shown.add(event.request_id);
      addMessage("jarvis", event.text);
    }, 3000);
  } else if (event.type === "part") {
    newestPart = event;
    const pending = waiting.get(event.request_id);
    if (pending) showPart(pending, event);
  } else if (event.type === "note") addMessage("jarvis", event.text);
  else if (event.type === "alert") {
    toast(event.text, false, ALERT_MS);
    navigator.vibrate?.([200, 100, 200]);
    if (tab === "chat" && !$("start").hidden) showHome();
  }
  else if (event.type === "ring") showRing(event);
  else if (event.type === "ring_over") ringing?.id === event.id && stopRinging();
  else if (event.type === "approvals") showApprovals(event.approvals);
  else if (event.type === "job") {
    clearTimeout(refreshSoon);
    refreshSoon = setTimeout(() => refresh().catch(() => {}), 500);
  }
  else if (event.type === "bye") forget();
}

let stream = null; // an AbortController while connected or trying
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const LOST_MS = 6000;
const CONNECT_MS = 10000;
const SILENCE_MS = 50000; // the PC says something every 20 seconds
let lostTimer = 0;

function connection(on) {
  $("connection").textContent = on ? "Connected" : "Connecting…";
  $("connection").classList.toggle("on", on);
  $("drawer-state").textContent = on ? "Connected" : "Not connected";
  if (on) $("lost").hidden = true;
  if (on || !lostTimer) {
    clearTimeout(lostTimer);
    lostTimer = on ? 0 : setTimeout(() => ($("lost").hidden = false), LOST_MS);
  }
}

/* A phone that changes networks or a PC that falls asleep leaves the line open but dead: too long
   without a word means it is gone. */
async function readStream(signal) {
  const line = new AbortController();
  const hangUp = () => line.abort();
  signal.addEventListener("abort", hangUp);
  let quiet = setTimeout(hangUp, CONNECT_MS);
  try {
    const response = await request("/api/events", { signal: line.signal });
    await refresh();
    drawChat();
    connection(true);
    refreshTab();
    healPush().catch(() => {});
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      clearTimeout(quiet);
      quiet = setTimeout(hangUp, SILENCE_MS);
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let end;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const event = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        if (event.startsWith("data: ")) onEvent(JSON.parse(event.slice(6)));
      }
    }
  } finally {
    clearTimeout(quiet);
    signal.removeEventListener("abort", hangUp);
    line.abort();
  }
}

async function listen() {
  if (stream) return;
  const mine = (stream = new AbortController());
  let tries = 0;
  while (token && !mine.signal.aborted) {
    try {
      await readStream(mine.signal);
      tries = 0;
    } catch { tries += 1; }
    if (mine.signal.aborted) return;
    connection(false);
    await pause(tries < 3 ? 1000 : 4000);
  }
  if (stream === mine) stream = null;
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    if (token && !stream) start();
    if (call.on) wakeCall();
    else listenAgain();
  } else if (!call.on) {
    stopReading();
    stream?.abort();
    stream = null;
  }
});

/* Jarvis knows this phone's battery and network ("is my phone charged?"), unless Settings says no. */
let telemetryTimer = null;
let batteryWired = false;

async function reportPhoneState() {
  if (!token || !kept("jarvis-share-state")) return;
  const payload = {
    network: navigator.onLine ? (navigator.connection?.effectiveType || "online") : "offline",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
  };
  if (typeof navigator.getBattery === "function") {
    try {
      const bat = await navigator.getBattery();
      payload.battery = Math.round(bat.level * 100);
      payload.charging = Boolean(bat.charging);
      if (!batteryWired) {
        batteryWired = true;
        bat.addEventListener("levelchange", () => reportPhoneState().catch(() => {}));
        bat.addEventListener("chargingchange", () => reportPhoneState().catch(() => {}));
      }
    } catch { /* Battery API unavailable (e.g. Safari iOS — use iOS Shortcut for battery) */ }
  }
  post("/api/phone/state", payload).catch(() => {});
}

/* A link that asks for a call ("?tab=chat&call=1", from Telegram's /call) opens the call's screen with
   its one button: sound and microphone need a tap. It is kept while this phone is being connected.
   With "&ring=" it takes a call of Jarvis: "Answer" in the notification was that tap. */
const asked = new URLSearchParams(location.search);
const wantRing = asked.get("ring") || "";
let wantCall = asked.get("call") === "1";
let wantListening = asked.get("listen") === "1"; // the home screen's shortcut

function start() {
  $("pair").hidden = true;
  $("app").hidden = false;
  hello();
  showStart();
  connection(false);
  listen();
  reportPhoneState();
  if (!telemetryTimer) telemetryTimer = setInterval(() => reportPhoneState(), 5 * 60 * 1000);
  if (wantListening) listenForName();
  else listenAgain();
  waitInApp(); // phone.js
  if (wantCall && wantRing) answerRing(wantRing);
  else if (wantCall) showCall();
  if (wantCall || wantListening) history.replaceState(null, "", "/");
  wantCall = wantListening = false;
}

/* The keyboard: an iPhone puts it over the page instead of making the page smaller. The app then
   gets the height that is left, and --kb lifts the sheets (app.css) above the keyboard. */
const screenPart = window.visualViewport;
function fitKeyboard() {
  if (screenPart.scale > 1.01) return; // zoomed in with two fingers
  const covered = innerHeight - screenPart.height > 120;
  $("app").style.height = covered ? `${screenPart.height}px` : "";
  document.documentElement.style.setProperty("--kb", covered ? `${innerHeight - screenPart.height}px` : "0px");
  document.body.classList.toggle("typing", ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName) && (covered || screenPart.height < screen.height * 0.62));
  if (covered) scrollTo(0, 0);
  if (tab === "chat") $("chat").scrollTop = $("chat").scrollHeight;
}
screenPart?.addEventListener("resize", fitKeyboard);

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js");
  navigator.serviceWorker.addEventListener("message", (event) => event.data?.ring ? answerRing(event.data.ring) : openTab(event.data?.tab));
}
takeCode();
takeShared();
showRecording(0);
if (token) {
  start();
  if (asked.get("tab")) openTab(asked.get("tab"));
} else {
  forget();
  lookForApp();
}
