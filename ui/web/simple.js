/* The simple chat window: your chats and all places on the left, only the conversation in the
   middle, the clock and a few buttons at the top. It is the same page with the same buttons, moved
   to other places (simple.css gives them their look). The choice is kept in the layout; the big
   screen always looks the same and gives the buttons back while it is open. */

// Where each piece stands in the simple window: [piece, the box it goes into, or the piece it goes before]
const SIMPLE_PLACES = [
  ["#talk-freely", { into: ".rail" }],
  [".more-chats", { into: ".rail" }],
  [".more-places", { into: ".rail" }],
  ["#things-button", { before: "#protocols-button" }],
  [".more-now", { into: "#simple-top" }],
  ["#alerts-button", { into: "#simple-top" }],
  ["#desk-button", { into: "#simple-top" }],
  ["#stage-button", { into: "#simple-top" }],
  ["#mute-button", { into: "#simple-top" }],
  [".more-picks", { into: "#simple-tools" }],
  ["#pick-file", { before: ".more-picks" }],
  ["#ask-main", { into: "#simple-tools" }],
];
let simpleMarks = []; // [a mark left where a piece belongs, the piece]

const simpleOn = () => document.body.classList.contains("simple");

/* In the Ink look the big screen is the window made big: the same colours, menu and Dot. The older
   looks still have the hologram there. */
function drawSimple() {
  const on = Boolean(layout.simple) && !stageOn, changed = on !== simpleOn();
  const ink = mainLook() === "ink";
  const focused = document.activeElement;
  if ($("more-menu").matches(":popover-open")) $("more-menu").hidePopover();
  if (changed && !on) { // before the menu of another look moves the same pieces
    for (const [mark, piece] of simpleMarks.reverse()) mark.replaceWith(piece);
    simpleMarks = [];
  }
  document.body.classList.toggle("focus", !on && !layout.classic && (!stageOn || ink));
  document.body.classList.toggle("ink-stage", stageOn && ink);
  document.body.classList.toggle("ink-simple", on && ink);
  setScene(document.body.classList.contains("focus") ? layout.scene : null);
  showTheme();
  showAccent();
  document.body.classList.toggle("calm", on && Boolean(layout.calm));
  if (!changed) return;
  document.body.classList.toggle("simple", on);
  if (on) {
    for (const [name, { into, before }] of SIMPLE_PLACES) {
      const piece = document.querySelector(name), mark = document.createComment(name);
      piece.before(mark);
      simpleMarks.push([mark, piece]);
      if (into) document.querySelector(into).append(piece);
      else document.querySelector(before).before(piece);
    }
  }
  if (focused?.isConnected && focused !== document.body) focused.focus({ preventScroll: true });
  showHeadline();
  stayAwake();
}

/* The one switch: from the menu, the button at the top, "Look" in the settings or Ctrl + Shift + S.
   look: "focus", "orbit", "dawn", "full", "simple" or "conversation" (the simple window, calmer: conversation.css). An older
   Jarvis reads only `simple`, so the Conversation look is the simple one there. */
function chooseLook(look) {
  const on = ["simple", "conversation"].includes(look), calm = look === "conversation";
  const change = { simple: on || null };
  if (calm || layout.calm) change.calm = calm || null;
  if (!on && Boolean(layout.classic) !== (look === "full")) change.classic = look === "full" || null;
  if (!on && (layout.scene || look === "orbit" || look === "dawn" || look === "ink")) {
    change.scene = ["orbit", "dawn", "ink"].includes(look) ? look : null;
  }
  saveLayout(change);
  $("window-look").value = look;
  if (on && stageOn) setStage(false);
  drawSimple();
  showAskBox();
  toggleDesk(look === "full" && !layout.desk_closed && innerWidth >= DESK_OPENS_FROM);
  showBrief(false);
  scrollDown();
}

const mainLook = () => layout.classic ? "full" : layout.scene || "focus";
const chooseSimple = (on) => chooseLook(on ? "simple" : mainLook());
const lookNow = () => (!layout.simple ? mainLook() : layout.calm ? "conversation" : "simple");

/* The Conversation look's start shows a greeting and one idea; "Today" opens the rest */
function showBrief(open) {
  document.body.classList.toggle("brief-shown", open);
  $("brief-button").setAttribute("aria-expanded", String(open));
}

/* In a narrow Conversation window the chats and places are a menu: Escape or a click in the
   conversation closes it and gives the keyboard back to the button. */
function showPlaces(open) {
  document.body.classList.toggle("places-shown", open);
  $("places-button").setAttribute("aria-expanded", String(open));
  if (open) document.querySelector(".rail :is(button, input, a)")?.focus();
  else if (document.activeElement?.closest(".rail")) $("places-button").focus();
}

$("places-button").addEventListener("click", () => showPlaces(!document.body.classList.contains("places-shown")));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && document.body.classList.contains("places-shown")) showPlaces(false);
});
document.querySelector(".main").addEventListener("pointerdown", (event) => {
  if (document.body.classList.contains("places-shown") && !event.target.closest("#places-button")) showPlaces(false);
});
$("brief-button").addEventListener("click", () => showBrief(!document.body.classList.contains("brief-shown")));
$("simple-button").addEventListener("click", () => chooseSimple(true));
$("full-button").addEventListener("click", () => chooseSimple(false));
$("window-look").addEventListener("change", (event) => chooseLook(event.target.value));
document.addEventListener("keydown", (event) => {
  if (event.ctrlKey && event.shiftKey && event.code === "KeyS") {
    event.preventDefault();
    chooseSimple(!layout.simple);
  }
});
document.addEventListener("layout-ready", () => {
  $("window-look").value = lookNow();
  drawSimple();
});
