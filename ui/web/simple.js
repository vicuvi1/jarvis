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

function drawSimple() {
  const on = Boolean(layout.simple) && !stageOn;
  if (on === simpleOn()) return;
  const focused = document.activeElement;
  document.body.classList.toggle("simple", on);
  if ($("more-menu").matches(":popover-open")) $("more-menu").hidePopover();
  if (on) {
    for (const [name, { into, before }] of SIMPLE_PLACES) {
      const piece = document.querySelector(name), mark = document.createComment(name);
      piece.before(mark);
      simpleMarks.push([mark, piece]);
      if (into) document.querySelector(into).append(piece);
      else document.querySelector(before).before(piece);
    }
  } else {
    for (const [mark, piece] of simpleMarks.reverse()) mark.replaceWith(piece);
    simpleMarks = [];
  }
  if (focused?.isConnected && focused !== document.body) focused.focus({ preventScroll: true });
  showHeadline();
  stayAwake();
}

/* The one switch: from the menu, the button at the top, "Look" in the settings or Ctrl + Shift + S */
function chooseSimple(on) {
  saveLayout({ simple: on || null });
  $("window-look").value = on ? "simple" : "full";
  if (on && stageOn) setStage(false);
  drawSimple();
  toggleDesk(!on && !layout.desk_closed && innerWidth >= DESK_OPENS_FROM);
  scrollDown();
}

$("simple-button").addEventListener("click", () => chooseSimple(true));
$("full-button").addEventListener("click", () => chooseSimple(false));
$("window-look").addEventListener("change", (event) => chooseSimple(event.target.value === "simple"));
document.addEventListener("keydown", (event) => {
  if (event.ctrlKey && event.shiftKey && event.code === "KeyS") {
    event.preventDefault();
    chooseSimple(!layout.simple);
  }
});
document.addEventListener("layout-ready", () => {
  $("window-look").value = layout.simple ? "simple" : "full";
  drawSimple();
});
