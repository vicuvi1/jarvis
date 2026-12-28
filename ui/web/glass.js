/* The moving parts of the glass look (glass.css): the pill under what is chosen, titles that come
   up letter by letter, and numbers that count up. */

/* The pill. A group of choices has data-slide in index.html: "row" (next to each other), "line"
   (tabs with a line under them) or "list" (below each other). This looks where the chosen button
   is and lays the pill there, so nothing else has to know about it. */
const pillPlaces = new Map(); // group -> { index, edges }, where its pill lies now

function chosenIn(group) {
  if (!group.matches(".rail")) return group.querySelector('[aria-pressed="true"], [aria-selected="true"], [aria-current="page"], .on');
  const at = (name) => document.body.classList.contains(name);
  if (at("ink") && at("at-things")) return $(at("at-history") ? "ink-history" : at("at-growth") ? "focus-settings" : "things-button");
  if (at("focus") && at("at-growth")) return $("focus-growth");
  if (at("at-protocols") || at("at-everything") || at("at-growth")) return group.querySelector("#more-button");
  if (at("at-things")) return group.querySelector("#things-button");
  if (document.body.dataset.scene) return $("home-button");
  return group.querySelector('.channels [aria-pressed="true"]') || group.querySelector("#home-button");
}

function layPill(group) {
  let chosen = chosenIn(group);
  if (chosen?.offsetParent !== group) chosen = null; // hidden, or moved to another place
  for (const old of group.querySelectorAll(".on-pill")) if (old !== chosen) old.classList.remove("on-pill");
  let pill = group.querySelector(":scope > .pill");
  if (!chosen) {
    pill?.remove();
    pillPlaces.delete(group);
    return;
  }
  const { offsetLeft: left, offsetTop: top, offsetWidth: wide, offsetHeight: high } = chosen;
  const edges = [`${left}px`, `${top}px`, `calc(100% - ${left + wide}px)`, `calc(100% - ${top + high}px)`];
  const index = [...group.querySelectorAll("button")].indexOf(chosen);
  const before = pillPlaces.get(group);
  // Only when it changes: adding a class again would wake the watcher below without end
  if (!chosen.classList.contains("on-pill")) chosen.classList.add("on-pill");
  if (pill && before && before.edges.join() === edges.join()) return;
  const put = (places) => [pill.style.left, pill.style.top, pill.style.right, pill.style.bottom] = places;
  if (!pill) {
    pill = make("i", "pill");
    pill.setAttribute("aria-hidden", "true");
    if (before) put(before.edges); // its group was drawn again: start where it lay
    group.prepend(pill);
  }
  if (before && before.index !== index) {
    pill.dataset.way = index > before.index ? "on" : "back";
    void pill.offsetWidth;
  } else delete pill.dataset.way; // the first time, and when only the window changed: no movement
  put(edges);
  pillPlaces.set(group, { index, edges });
}

const pillGroups = [...document.querySelectorAll("[data-slide]")];
const pillWatcher = new MutationObserver((changes) => {
  for (const group of new Set(changes.map(({ target }) => target.closest("[data-slide]") || pillGroups[0]))) layPill(group);
});
const pillSizes = new ResizeObserver((sizes) => sizes.forEach(({ target }) => layPill(target)));
for (const group of pillGroups) {
  pillWatcher.observe(group, { childList: true, subtree: true, attributeFilter: ["aria-pressed", "aria-selected", "aria-current", "class", "hidden"] });
  pillSizes.observe(group);
}
pillWatcher.observe(document.body, { attributeFilter: ["class"] }); // the page the menu stands at

/* A title whose letters come up one after the other. Screen readers get the whole text. */
function spellOut(title, text) {
  if (title.getAttribute("aria-label") === text) return;
  let count = 0;
  title.classList.add("letters");
  title.setAttribute("aria-label", text);
  title.replaceChildren(...text.split(" ").flatMap((word, place) => {
    const box = make("span", "word");
    box.setAttribute("aria-hidden", "true");
    box.append(...[...word].map((letter) => {
      const one = make("i", "", letter);
      one.style.setProperty("--n", count++);
      return one;
    }));
    return place ? [" ", box] : [box];
  }));
}
for (const title of document.querySelectorAll(".things > h2")) spellOut(title, title.textContent);

/* A number that counts up to its value when it changes */
const COUNT_MS = 900;
const countsNow = new WeakMap();

function countTo(place, text) {
  const goal = parseFloat(text.replace(/[^\d.]/g, "")), digits = (text.match(/\.(\d+)/)?.[1] || "").length;
  const still = holo.still() || !place.offsetParent || document.hidden;
  if (place.dataset.shows === text) return;
  place.dataset.shows = text;
  cancelAnimationFrame(countsNow.get(place));
  if (still || !goal) return void (place.textContent = text);
  const from = performance.now();
  const step = (now) => {
    const part = Math.min(1, (now - from) / COUNT_MS);
    place.textContent = part === 1 ? text : text.replace(/[\d.]+/, (goal * (1 - (1 - part) ** 4)).toFixed(digits));
    if (part < 1) countsNow.set(place, requestAnimationFrame(step));
  };
  step(from);
}
