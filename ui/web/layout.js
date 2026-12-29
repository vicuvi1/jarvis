/* What the user arranged in the window: dragged widths and other choices, kept in the setting
   `layout` (one name, one value). resizable() makes an edge that can be dragged, or moved with the
   arrow keys. A double click on it goes back to the width it had. */

let layout = {};

function saveLayout(changes) {
  layout = Object.fromEntries(Object.entries({ ...layout, ...changes }).filter(([, value]) => value != null));
  return window.pywebview?.api.save_layout(changes).catch(console.warn);
}

/* side: which edge of the box the handle is on. most: a function, because the window changes size */
function resizable(handle, box, name, { side, least, most, also }) {
  const key = `width_${name}`;
  const put = (width) => {
    const fits = Math.round(Math.max(least, Math.min(most(), width)));
    box.style.width = `${fits}px`;
    handle.setAttribute("aria-valuenow", fits);
    also?.(fits);
    return fits;
  };
  if (layout[key]) put(layout[key]);
  const sign = side === "left" ? -1 : 1;
  handle.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    handle.setPointerCapture(event.pointerId);
    const from = event.clientX, width = box.offsetWidth;
    const move = (moved) => put(width + sign * (moved.clientX - from));
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", () => {
      handle.removeEventListener("pointermove", move);
      if (box.offsetWidth !== width) saveLayout({ [key]: box.offsetWidth });
      document.dispatchEvent(new Event("drawer-change"));
    }, { once: true });
  });
  handle.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -20, ArrowRight: 20 }[event.key];
    if (!step) return;
    event.preventDefault();
    saveLayout({ [key]: put(box.offsetWidth + sign * step) });
  });
  handle.addEventListener("dblclick", () => {
    box.style.width = "";
    also?.(null);
    saveLayout({ [key]: null });
  });
}

/* The panels that slide in from the right get such an edge. */
document.addEventListener("layout-ready", () => {
  for (const panel of document.querySelectorAll(".panel:not(.talk-page)")) {
    const edge = make("div", "panel-edge");
    edge.tabIndex = 0;
    edge.setAttribute("role", "separator");
    edge.setAttribute("aria-orientation", "vertical");
    edge.setAttribute("aria-label", "Width of this panel");
    panel.append(edge);
    resizable(edge, panel, panel.id, { side: "left", least: 360, most: () => innerWidth });
  }
});
