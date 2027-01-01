/* The main window's menu has six places: Home, Tasks, Library, History, Growth and Settings. What the other
   looks keep behind "More" stands here where it belongs: the same buttons, moved, and put back when
   another look is chosen. Only what you need in the middle of a talk stays behind "…". */

// [the piece, the box it goes into, or the piece it goes before]
const MENU_PLACES = [
  ["#more-button", { before: ".rail > .search" }],
  ["#focus-settings", { before: ".rail > .cap" }],
  [".more-chats", { into: "#history-chats" }],
  ["#talk-log-button", { into: "#history-more" }],
  ["#protocols-button", { into: "#library-more" }],
  ["#everything-button", { into: "#library-more" }],
  ["#about-button", { into: "#settings-places" }],
  ["#activity-button", { into: "#settings-places" }],
  ["#spending-button", { into: "#settings-places" }],
  ["#your-phone-button", { into: "#settings-places" }],
  ["#growth-button", { into: "#settings-places" }],
];
let menuMarks = []; // [a mark left where a piece belongs, the piece]

function arrangeMenu(on) {
  if (on === Boolean(menuMarks.length)) return;
  if (on) {
    for (const [name, { into, before }] of MENU_PLACES) {
      const piece = document.querySelector(name), mark = document.createComment(name);
      piece.before(mark);
      menuMarks.push([mark, piece]);
      if (into) document.querySelector(into).append(piece);
      else document.querySelector(before).before(piece);
    }
  } else {
    for (const [mark, piece] of menuMarks.reverse()) mark.replaceWith(piece);
    menuMarks = [];
    if (document.body.classList.contains("at-history")) leavePage();
  }
  countMore();
}

/* Earlier chats, and the talk log with every sentence and what went wrong with it */
function openHistoryPage() {
  showPage("at-history");
  refreshConversations();
  $("history").scrollTop = 0;
}

$("ink-history").addEventListener("click", openHistoryPage);
