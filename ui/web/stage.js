/* Full screen. It has two sides: the conversation, exactly as in the window (body.chat-open), and
   voice mode, where only Jarvis, what is said and the tasks around him are left. An answer with a
   written part, a question that needs a yes, or typing goes to the conversation; the button with
   the voice goes back. A report board puts the hologram in the corner. Esc or F11 leaves. */
let stageOn = false;
let stageForBoard = false;
let stageWho = "";

function setStage(on, forBoard = false) {
  if (on === stageOn) return;
  stageOn = on;
  if (!on) document.body.classList.remove("ambient");
  stageForBoard = on && forBoard;
  document.body.classList.toggle("stage-on", on);
  drawSimple();
  if (on) {
    openDrawer($("confirm").hidden ? null : "chat");
    tickStageClock();
  } else {
    if (!$("board").hidden) closeBoard();
    openDrawer(null);
  }
  stayAwake();
  window.pywebview?.api.set_big_screen(on);
}

/* The big words in voice mode: what Jarvis says (the spoken part only). */
function stageSay(who, text) {
  const line = $("stage-said");
  if (who !== stageWho) {
    line.dataset.raw = "";
    line.dataset.opened = "";
  }
  stageWho = who;
  line.dataset.who = who === "you" ? "You" : "Jarvis";
  line.dataset.raw = (line.dataset.raw || "") + text;
  const [spoken, written] = line.dataset.raw.split("\n---");
  if (written?.trim() && stageOn && !line.dataset.opened) {
    line.dataset.opened = "yes";
    openDrawer("chat");
  }
  line.textContent = spoken.trim().length > 240 ? `…${spoken.trim().slice(-240)}` : spoken.trim();
}

/* Which side of the full screen is shown: "chat" or null (voice mode). In the window there is only
   the conversation. With focus, the keyboard goes along: to the typing box, or to the way back. */
function openDrawer(which, focus = false) {
  if (which !== "chat" && stageWho === "jarvis") $("stage-said").dataset.opened = "yes";
  const voice = stageOn && which !== "chat";
  const lost = voice && document.querySelector(".main, .rail, #desk").contains(document.activeElement);
  if (which === "chat") document.body.classList.remove("ambient");
  document.body.classList.toggle("chat-open", which === "chat");
  $("stage").hidden = !voice;
  document.dispatchEvent(new Event("drawer-change"));
  if (voice && (focus || lost)) $("stage-chat").focus({preventScroll: true});
  else if (which === "chat" && focus && !$("ask-input").disabled) $("ask-input").focus({preventScroll: true});
  if (which === "chat" && stageOn) scrollDown();
}

/* The other views: the big clock, and the small window over other apps */
async function showView(name) {
  if (name === "conversation") return openDrawer("chat", true);
  if (name !== "mini") {
    setStage(true);
    openDrawer(null, true);
    document.body.classList.toggle("ambient", name === "ambient");
    return tickStageClock();
  }
  if (!$("confirm").hidden) return openDrawer("chat");
  if (state?.private) return showBanner("Mini is unavailable during private chat.");
  try {
    const result = await window.pywebview.api.enter_mini();
    if (result === "settings") await openSettings("alerts");
    else if (result !== "shown") showBanner("Mini is unavailable. Your workspace is still open.");
  } catch { showBanner("Could not open Mini. Your workspace is still open."); }
}

/* The morning alarm: while it rings, a sunrise rises behind the hologram (warm light, once,
   over a minute and a half). Afterwards it says how long you slept, then fades away. */
let sunriseTimer = null;

function showWakeup(wakeup) {
  clearTimeout(sunriseTimer);
  const box = $("sunrise");
  $("sunrise-text").classList.toggle("slept", Boolean(wakeup.slept));
  $("sunrise-question").hidden = !wakeup.question;
  $("sunrise-question").textContent = wakeup.question || "";
  $("sunrise-up").hidden = Boolean(wakeup.question);
  if (wakeup.rated) {
    $("sunrise-rate-label").textContent = wakeup.rated;
    $("sunrise-rate").querySelector(".sunrise-stars").hidden = true;
    sunriseTimer = setTimeout(() => { box.hidden = true; }, 4000);
  } else if (wakeup.ringing) {
    setStage(true);
    document.body.classList.add("waking");
    box.hidden = false;
    $("sunrise-rate").hidden = true;
    $("sunrise-text").textContent = `It's ${wakeup.time}`;
    $("sunrise-buttons").hidden = false;
  } else if (wakeup.snoozed) {
    $("sunrise-text").textContent = `Snoozing until ${wakeup.snoozed}`;
    $("sunrise-buttons").hidden = false;
  } else {
    document.body.classList.remove("waking");
    $("sunrise-buttons").hidden = true;
    $("sunrise-text").textContent = wakeup.slept ? `You slept ${wakeup.slept}` : "";
    $("sunrise-rate").hidden = !wakeup.rate;
    $("sunrise-rate-label").textContent = "How did you sleep?";
    $("sunrise-rate").querySelector(".sunrise-stars").hidden = false;
    const stays = wakeup.slept || wakeup.rate;
    sunriseTimer = setTimeout(() => { box.hidden = true; }, stays ? 90000 : 0);
  }
  refreshStageActivity();
  stayAwake();
}

function tickStageClock() {
  if (!stageOn) return;
  const now = new Date();
  $("ambient-time").textContent = now.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
  $("ambient-date").textContent = now.toLocaleDateString([], {weekday: "long", month: "long", day: "numeric"});
}

/* The report board: a background job's cards full screen. Esc, the cross or "close the
   report" takes it away. Its text comes from web pages: only ever set as textContent. */
function showBoard(board) {
  const shown = $("board");
  if (board && !stageOn) setStage(true, true);
  else if (!board && stageForBoard) setStage(false);
  shown.hidden = !board;
  document.body.classList.toggle("board-open", Boolean(board));
  focusCard(null);
  if (!board) return;
  $("board-title").textContent = board.title;
  $("board-count").textContent = `${some(board.cards.length, "card", "cards")} · ${some(board.sources.length, "source", "sources")}`;
  const grid = $("board-cards");
  grid.replaceChildren(...board.cards.map(boardCard));
  if (board.sources.length) grid.append(sourcesCard(board.sources));
  [...grid.children].forEach((card, index) => { card.style.animationDelay = `${Math.min(index, 5) * 34}ms`; });
  shown.scrollTop = 0;
}

function closeBoard() {
  showBoard(null);
  window.pywebview.api.board_closed();
}

/* While Jarvis presents the board, the card he talks about lights up and the rest dim. */
function focusCard(index) {
  const cards = [...$("board-cards").children];
  $("board").classList.toggle("presenting", index != null);
  cards.forEach((card, at) => card.classList.toggle("focus", at === index));
  const still = document.body.matches('[data-motion="still"],[data-graphics="minimal"]') ||
    matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (index != null) cards[index]?.scrollIntoView({behavior: still ? "instant" : "smooth", block: "nearest"});
}

function boardCard(card) {
  const node = make("article", `board-card ${card.kind}`);
  if (card.kind === "picture" || card.kind === "video") return pictureCard(node, card);
  if (card.kind === "number") {
    node.append(make("p", "board-value", card.value), make("h3", "", card.title));
    if (card.text) node.append(make("p", "board-text", card.text));
    return node;
  }
  node.append(make("h3", "", card.title));
  if (card.kind === "bars") node.append(boardBars(card.bars));
  if (card.kind === "list") {
    const list = make("ul", "board-points");
    list.append(...card.points.map((point) => make("li", "", point)));
    node.append(list);
  }
  if (card.text) node.append(make("p", "board-text", card.text));
  return node;
}

/* A picture comes as a small data: URL the app fetched, never straight from the web. */
function pictureCard(node, card) {
  const frame = make(card.kind === "video" ? "button" : "div", "board-picture");
  if (card.picture?.startsWith("data:image/")) {
    const picture = make("img");
    picture.src = card.picture;
    picture.alt = card.title;
    frame.classList.add("reveal");
    frame.append(picture);
  }
  if (card.kind === "video") {
    frame.type = "button";
    frame.title = "Play on YouTube";
    frame.append(make("span", "board-play", "▶"));
    frame.addEventListener("click", () => window.pywebview.api.open_link(card.page));
  }
  node.append(frame, make("h3", "", card.title));
  if (card.text) node.append(make("p", "board-text", card.text));
  return node;
}

function boardBars(bars) {
  const top = Math.max(...bars.map((bar) => Math.abs(bar.value))) || 1;
  const chart = make("div", "board-bars");
  for (const bar of bars) {
    const column = make("div", "board-bar");
    const fill = make("span", "board-fill");
    fill.style.height = `${Math.max(3, (92 * Math.abs(bar.value)) / top)}px`;
    column.append(make("b", "", bar.value.toLocaleString()), fill, make("small", "", bar.label));
    chart.append(column);
  }
  return chart;
}

function sourcesCard(sources) {
  const node = make("article", "board-card sources");
  node.append(make("h3", "", "Sources"));
  const list = make("ol", "board-sources");
  for (const source of sources) {
    const item = make("li");
    const link = make("button", "link", source.title);
    link.type = "button";
    link.title = source.url;
    link.addEventListener("click", () => window.pywebview.api.open_link(source.url));
    item.append(link, make("span", "board-site", new URL(source.url).hostname.replace(/^www\./, "")));
    list.append(item);
  }
  node.append(list);
  return node;
}


// Voice mode and the hologram read the same snapshots of the work. Never infer activity from
// a card's CSS class, which can also belong to a previous conversation.
let stageResult = null;
let stageResultTimer = 0;
function refreshStageActivity() {
  const body = document.body;
  const shown = body.dataset.state;
  const pending = !$("confirm").hidden;
  const live = [works.now, ...backgroundJobs.values()].filter(isOpen);
  const active = live.filter(job => ["working", "verifying"].includes(job.status));
  const selected = live.find(job => job.id === deskTask);
  const job = selected || live.find(job => job.status === "needs_you") || active[0] || live[0];
  const background = live.filter(item => item.kind === "background");
  if (background.length) showTasksAround();
  const step = job?.steps.find(item => item.status === "running");
  body.dataset.doing = !pending && ["idle", "thinking"].includes(shown) ? dotDoing(works.now) : "";
  const canShow = !pending && ["idle", "thinking"].includes(shown) && !body.classList.contains("waking");
  const result = canShow && !job && !outcome ? stageResult : null;
  const multiple = !selected && active.length > 1 && job.status !== "needs_you";
  const understanding = body.classList.contains("understanding") && !job && !result;
  const status = pending || voiceBroken ? stateLabel()
    : canShow && job ? multiple && workingLabel() ? workingLabel()
      : job.status === "working" ? "Working" : TASK_STATUS[job.status]
    : result ? TASK_STATUS[result]
    : understanding ? "Understanding" : stateLabel();
  if ($("stage-state").textContent !== status) $("stage-state").textContent = status;
  refreshAttention();
  announceState(status);

  const caption = $("signal-step");
  const title = canShow && job ? step?.title || job.step || job.goal || "" : "";
  caption.hidden = !title;
  if (caption.textContent !== title) caption.textContent = title;
  caption.onclick = title ? () => {
    openDrawer("chat");
    if (job.kind === "background") openTask(job.id, true);
  } : null;
}

// Show a terminal result only for an observed transition, never on history restore.
function stageWorkChanged(finished = "") {
  clearTimeout(stageResultTimer);
  stageResult = finished || null;
  if (stageResult) stageResultTimer = setTimeout(() => stageWorkChanged(), 2200);
  refreshStageActivity();
}

/* A screen reader hears the state when it settles, not every step on the way and never the
   words streaming in: quick changes (listening, working, speaking) are said once. */
let announceTimer = 0;
function announceState(text) {
  clearTimeout(announceTimer);
  announceTimer = setTimeout(() => {
    if ($("state-announcer").textContent !== text) $("state-announcer").textContent = text;
  }, 450);
}
