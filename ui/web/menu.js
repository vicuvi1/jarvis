/* One small menu for right clicks and "More" buttons, anywhere in the window.
   items: [text, action] or null for a line between groups. An action that can't be undone is
   [text, action, "Really?"]: the first click changes the text, the second one does it. */

function showMenu(at, items) {
  const menu = $("context-menu");
  const opener = document.activeElement;
  menu.replaceChildren(...items.filter((item, place) => item || (place && place < items.length - 1)).map((item) => {
    if (!item) return make("hr");
    const [text, action, question] = item;
    const button = make("button", "menu-choice", text);
    button.type = "button";
    button.setAttribute("role", "menuitem");
    button.addEventListener("click", () => {
      if (question && !button.dataset.sure) {
        button.dataset.sure = "yes";
        button.textContent = question;
        return;
      }
      menu.hidePopover();
      action();
    });
    return button;
  }));
  if (menu.matches(":popover-open")) menu.hidePopover();
  menu.showPopover();
  const box = at.getBoundingClientRect?.();
  const [x, y] = box ? [box.left, box.bottom + 4] : [at.clientX, at.clientY];
  menu.style.left = `${Math.max(8, Math.min(x, innerWidth - menu.offsetWidth - 8))}px`;
  const above = box && at.closest("#ask") && box.top >= menu.offsetHeight + 8;
  const top = above ? box.top - menu.offsetHeight - 6 : y;
  menu.style.top = `${Math.max(8, Math.min(top, innerHeight - menu.offsetHeight - 8))}px`;
  menu.firstElementChild?.focus({ preventScroll: true });
  menu.addEventListener("toggle", () => { if (opener?.isConnected && document.activeElement === document.body) opener.focus({ preventScroll: true }); }, { once: true });
}

/* A right click (or the menu key) on the node opens what items() gives. */
function menuOn(node, items) {
  node.addEventListener("contextmenu", (event) => {
    if (event.target.closest("input, textarea") || String(getSelection()).trim()) return;
    const found = items();
    if (!found?.length) return;
    event.preventDefault();
    event.stopPropagation();
    showMenu(event.clientX || event.clientY ? event : node, found);
  });
}

$("context-menu").addEventListener("keydown", (event) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const choices = [...$("context-menu").querySelectorAll("button")];
  choices[(choices.indexOf(document.activeElement) + step + choices.length) % choices.length]?.focus();
});
