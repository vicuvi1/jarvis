/* A stand-in for the Growth room the journey "Growth after seven idle days" is written for
   (ROOM in plugins/growth/ui_review.py), until the real room has these ids. window.roomWithoutUndo
   leaves the Undo out, to show that the journey notices. */
(() => {
  const room = document.getElementById("growth");
  const top = document.createElement("div");
  room.prepend(top); // at the top of the room, where nothing lies over it
  const add = (tag, id, text, parent = top) => {
    const node = document.createElement(tag);
    if (id) node.id = id;
    node.textContent = text;
    parent.append(node);
    return node;
  };
  add("button", "growth-review-now", "Review now");
  add("button", "growth-pause", "Pause");
  add("p", "growth-last-scan", "Checked this build seven days ago");
  const said = add("p", "growth-said", "");
  const card = add("article", "", "");
  card.className = "growth-card";
  add("h4", "", "Make OpenRouter easy to find", card);
  const evidence = add("p", "", "Search captures at two window sizes", card);
  evidence.className = "growth-evidence";
  evidence.hidden = true;
  for (const [act, text] of [["evidence", "Show evidence"], ["copy", "Copy for Fable"], ["later", "Later"], ["never", "Never"]]) {
    add("button", "", text, card).dataset.act = act;
  }
  card.querySelector('[data-act="evidence"]').onclick = () => (evidence.hidden = false);
  card.querySelector('[data-act="copy"]').onclick = () => (said.textContent = "Copied for Fable.");
  card.querySelector('[data-act="later"]').onclick = () => {
    card.remove();
    if (!window.roomWithoutUndo) add("button", "growth-undo", "Undo").onclick = () => top.append(card);
  };
})();
