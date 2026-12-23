/* Hover over a row and a small preview slides in next to it: a picture, the first frame of a
   video, or the first lines of a text. One panel for all rows; the mouse never hits it. */
const PREVIEW_WAIT_MS = 140; // passing over a row on the way to another shows nothing
const PREVIEW_GAP = 12;
const loadedPreviews = new Map();
let previewRow = null;
let previewTimer = 0;

/* key: the same for the same content, so it is asked only once. load gives (a promise of)
   {kind: "picture" | "video", src} or {kind: "text" | "markdown", text}. */
function showOnHover(row, key, load) {
  const start = () => {
    previewRow = row;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(() => showPreview(row, key, load), PREVIEW_WAIT_MS);
  };
  row.addEventListener("pointerenter", (event) => { if (event.pointerType !== "touch") start(); });
  row.addEventListener("pointerleave", hidePreview);
  row.addEventListener("focusin", (event) => { if (event.target.matches(":focus-visible")) start(); });
  row.addEventListener("focusout", hidePreview);
  row.addEventListener("click", hidePreview);
}

async function showPreview(row, key, load) {
  if (!loadedPreviews.has(key)) {
    const loaded = Promise.resolve(load()).catch(() => null);
    loadedPreviews.set(key, loaded);
    if (!await loaded) loadedPreviews.delete(key); // a file that was busy may work next time
    if (loadedPreviews.size > 20) loadedPreviews.delete(loadedPreviews.keys().next().value);
  }
  const found = await loadedPreviews.get(key);
  if (previewRow !== row || !row.isConnected) return;
  const content = previewContent(found);
  if (!content) return leavePreview();
  const panel = $("hover-preview");
  panel.replaceChildren(content);
  panel.className = `hover-preview ${found.kind}`;
  const media = content.matches("img, video") && content;
  if (media) {
    try { await (media.decode ? media.decode() : new Promise((done, failed) => {
      media.addEventListener("loadeddata", done, { once: true });
      media.addEventListener("error", failed, { once: true });
    })); } catch { return leavePreview(); }
    if (previewRow !== row || !row.isConnected || !panel.contains(media)) return;
  }
  placePreview(panel, row);
}

function previewContent(found) {
  if (!found?.src && !found?.text) return null;
  if (found.kind === "picture") return Object.assign(make("img"), { src: found.src, alt: "" });
  if (found.kind === "video") {
    return Object.assign(make("video"), { src: found.src, muted: true, preload: "auto" });
  }
  return found.kind === "markdown" ? markdown(make("div", "bubble"), found.text) : make("p", "", found.text);
}

/* Right of the row, or left of it when there is no room. From row to row the panel glides. */
function placePreview(panel, row) {
  const at = (row.closest("li") || row).getBoundingClientRect();
  panel.classList.toggle("long", panel.scrollHeight > panel.clientHeight + 1);
  const { offsetWidth: width, offsetHeight: height } = panel;
  const right = at.right + PREVIEW_GAP + width < innerWidth;
  const x = right ? at.right + PREVIEW_GAP : Math.max(PREVIEW_GAP, at.left - PREVIEW_GAP - width);
  const y = Math.max(PREVIEW_GAP, Math.min(innerHeight - height - PREVIEW_GAP, at.top + at.height / 2 - height / 2));
  if (!panel.dataset.shown) {
    panel.style.transition = "none";
    panel.style.transform = `translate(${x + (right ? 28 : -28)}px, ${y}px)`;
    void panel.offsetWidth; // start from here, not from where it was last time
    panel.style.transition = "";
  }
  panel.style.transform = `translate(${x}px, ${y}px)`;
  panel.dataset.shown = "yes";
}

function hidePreview() {
  previewRow = null;
  clearTimeout(previewTimer);
  // The next row may start right away: then the panel glides there instead of going away.
  previewTimer = setTimeout(leavePreview, 90);
}

function leavePreview() {
  delete $("hover-preview").dataset.shown;
}

document.addEventListener("scroll", hidePreview, { capture: true, passive: true });
document.addEventListener("keydown", (event) => { if (event.key === "Escape") hidePreview(); });
