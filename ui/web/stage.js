/* The big screen: the window goes full screen, the eclipse moves into the middle of a
   hologram (rings of light that turn with what Jarvis does) and the chat makes way for one
   line of what was said. A report board puts the hologram in the corner. Esc, Exit, F11 or
   "back to normal" leave it. The rings stop turning when the page rests, like the eclipse. */
let stageOn = false;
let stageForBoard = false;
let stageWho = "";

function setStage(on, forBoard = false) {
  if (on === stageOn) return;
  stageOn = on;
  if (!on) document.body.classList.remove("ambient", "conversation-only");
  stageForBoard = on && forBoard;
  document.body.classList.toggle("stage-on", on);
  $("stage").hidden = !on;
  if (on) {
    $("holo-core").append($("talk"));
    openDrawer($("confirm").hidden ? null : "chat");
    unfold();
    tickStageClock();
  } else {
    document.querySelector(".hero").prepend($("talk"));
    if (!$("board").hidden) closeBoard();
    openDrawer(null);
  }
  stayAwake();
  window.pywebview?.api.set_big_screen(on);
}

/* Arriving: the hologram starts in pieces and folds into the badge. */
function unfold() {
  $("holo").classList.add("apart");
  setTimeout(() => $("holo").classList.remove("apart"), 1300);
}

function flicker() {
  const holo = $("holo");
  holo.classList.remove("flicker");
  void holo.offsetWidth;
  holo.classList.add("flicker");
}

/* One line under the hologram: what you said, then what Jarvis says (the spoken part only). */
function stageSay(who, text) {
  const line = $("stage-said");
  if (who !== stageWho || who === "you") {
    line.dataset.raw = "";
    line.dataset.opened = "";
  }
  stageWho = who;
  line.dataset.raw = (line.dataset.raw || "") + text;
  const [spoken, written] = line.dataset.raw.split("\n---");
  if (who === "jarvis" && written?.trim() && stageOn && !line.dataset.opened) {
    line.dataset.opened = "yes";
    if (!document.body.classList.contains("menu-open")) openDrawer("chat");
  }
  line.dataset.who = who === "you" ? "You" : "Jarvis";
  line.textContent = spoken.trim().length > 240 ? `…${spoken.trim().slice(-240)}` : spoken.trim();
}

/* On the big screen the chat and the menu are drawers: the chat slides in from the right
   (typing opens it, and so does an answer with a written part), the menu from the left.
   Opened from its button (focus), a drawer takes the keyboard; closing gives it back to that
   button. A closed drawer is hidden (CSS visibility) and the closed menu is also inert, so Tab
   never reaches it, not even while it slides away. */
let drawerOpener = null;

function openDrawer(which, focus = false) {
  const before = ["chat", "menu"].find((name) => document.body.classList.contains(`${name}-open`)) || null;
  if (which !== "chat" && stageWho === "jarvis") $("stage-said").dataset.opened = "yes";
  if (which === "chat") document.body.classList.remove("ambient");
  else document.body.classList.remove("conversation-only");
  document.body.classList.toggle("chat-open", which === "chat");
  document.body.classList.toggle("menu-open", which === "menu");
  $("stage-chat").setAttribute("aria-expanded", which === "chat");
  $("stage-menu").setAttribute("aria-expanded", which === "menu");
  document.querySelector(".rail").inert = stageOn && which !== "menu";
  document.dispatchEvent(new Event("drawer-change"));
  if (which && focus) {
    drawerOpener = document.activeElement;
    queueMicrotask(() => drawerEntry(which)?.focus({preventScroll: true}));
  } else if (before && before !== which) {
    const drawer = document.querySelector(before === "chat" ? ".main" : ".rail");
    const active = document.activeElement;
    if (!active || active === document.body || drawer.contains(active)) {
      const back = drawerOpener?.isConnected && drawerOpener.checkVisibility?.({visibilityProperty: true})
        ? drawerOpener : $(before === "chat" ? "stage-chat" : "stage-menu");
      if (stageOn) back.focus({preventScroll: true});
    }
    drawerOpener = null;
  }
}

function drawerEntry(which) {
  if (which === "menu") return document.querySelector(".rail button:not([hidden])");
  return $("ask-input").disabled ? $("dismiss-chat") : $("ask-input");
}

function toggleDrawer(which, focus = false) {
  openDrawer(document.body.classList.contains(`${which}-open`) ? null : which, focus);
}

function showStageJob(work, active = []) {
  const box = $("stage-job");
  box.hidden = false;
  const running = work.steps.find((step) => step.status === "running");
  box.replaceChildren(
    make("h3", "", work.goal),
    make("p", "stage-job-step", work.status === "working"
      ? running?.title || work.step || "Planning next step" : TASK_STATUS[work.status] || work.status),
  );
  if ((work.plan?.length || work.counts?.steps) && work.status === "working") box.append(jobGauges(work));
  if (active.length > 1) {
    const runningCount = active.filter(job => ["working", "verifying"].includes(job.status)).length;
    const queued = active.filter(job => job.status === "queued").length;
    const waiting = active.length - runningCount - queued;
    box.append(make("p", "stage-job-step", runningCount + " running · " + waiting + " waiting · " + queued + " queued"));
  }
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
  $("stage-clock").textContent = $("ambient-time").textContent =
    now.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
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


// The stage and the canvas consume the same snapshot. Never infer activity from
// a card's CSS class, which can also belong to a previous conversation.
let stageResult = null;
let stageResultTimer = 0;
function refreshStageActivity() {
  const body = document.body;
  const shown = body.dataset.state;
  const pending = !$("confirm").hidden;
  const live = [works.now, ...backgroundJobs.values()].filter(isOpen);
  const active = live.filter(job => ["working", "verifying"].includes(job.status));
  const selected = live.find(job => job.id === selectedTaskId);
  const job = selected || live.find(job => job.status === "needs_you") || active[0] || live[0];
  renderTaskPicker(live);
  const background = live.filter(item => item.kind === "background");
  body.classList.toggle("job-running", background.length > 0);
  if (job?.kind === "background") showStageJob(job, background);
  else $("stage-job").hidden = true;
  const step = job?.steps.find(item => item.status === "running");
  const canShow = !pending && ["idle", "thinking"].includes(shown) && !body.classList.contains("waking");
  const result = canShow && !job && !outcome ? stageResult : null;
  const multiple = !selected && active.length > 1 && job.status !== "needs_you";
  const understanding = body.classList.contains("understanding") && !job && !result;
  const status = pending ? stateLabel()
    : canShow && job ? multiple ? active.length + " tasks running"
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
    showBackgroundWork(job.id);
  } : null;

  document.dispatchEvent(new CustomEvent("stage-activity", {detail: {
    status: canShow && job ? job.status : result || "",
    title: canShow && job ? step?.title || job.step || "" : "", multiple: canShow && multiple
  }}));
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
