/* The Growth room, Versions: the candidates Jarvis prepared, and one of them opened to read. A candidate is
   text: Jarvis never applies one. The owner can read it, export it as a patch file, or say no for good.
   Everything shown is the PC's answer (plugins/growth/prepare.py); only text nodes and pictures the PC
   sent as data are put on the page. Helpers come from growth_center.js (window.growthRoom). */
(() => {
  const {ask, row, button, say, lines, clock} = window.growthRoom;
  const STAGES = {proposed: "Waiting to be prepared", preparing: "Being prepared", evaluating: "Being tested", ready: "Ready for you to read",
    rejected: "Refused by Jarvis’s own checks", failed: "Not ready: its checks did not pass", stopped: "Stopped before it was finished",
    no_change: "The model found nothing to change"};
  const NEVER = "Jarvis never applies a candidate. Export it as a patch file and apply it by hand if you want it.";
  let closeOpen = null;

  const heading = text => {
    const made = make("p", "growth-inspect-head", text);
    made.setAttribute("role", "heading");
    made.setAttribute("aria-level", "4");
    return made;
  };

  function list(texts) {
    const made = make("ul");
    made.append(...texts.filter(Boolean).map(text => make("li", "", text)));
    return made;
  }

  /* The patch as text, one line each. Added and removed lines are named for a screen reader as well. */
  function diff(text) {
    const box = make("pre", "growth-diff-text");
    box.tabIndex = 0;
    box.setAttribute("aria-label", "The change, line by line");
    for (const line of text.split("\n")) {
      const added = line.startsWith("+") && !line.startsWith("+++"), removed = line.startsWith("-") && !line.startsWith("---");
      const made = make("span", added ? "growth-added" : removed ? "growth-removed" : "", line + "\n");
      if (added || removed) made.title = added ? "Added line" : "Removed line";
      box.append(made);
    }
    return box;
  }

  /* One screen before and after: two buttons and a slider that wipes between the pictures. Nothing moves
     by itself. A picture is asked for only when its candidate is opened. */
  function compare(card, name, number) {
    const box = make("div", "growth-compare");
    const frame = make("div", "growth-wipe");
    const told = make("p", "", "Loading the two pictures…");
    const slider = make("input");
    slider.type = "range";
    slider.min = 0;
    slider.max = 100;
    slider.value = 100;
    slider.setAttribute("aria-label", "Screen " + number + ": how much of the picture after the change is shown, in percent");
    const before = button("Before", () => wipe(0)), after = button("After", () => wipe(100));
    const wipe = share => {
      slider.value = share;
      frame.style.setProperty("--growth-wipe", slider.value + "%");
      before.setAttribute("aria-pressed", String(slider.value === "0"));
      after.setAttribute("aria-pressed", String(slider.value === "100"));
      slider.setAttribute("aria-valuetext", slider.value === "0" ? "Before" : slider.value === "100" ? "After" : slider.value + "% after");
    };
    slider.oninput = () => wipe(slider.value);
    const choice = make("div", "growth-choices");
    choice.setAttribute("role", "group");
    choice.setAttribute("aria-label", "Screen " + number + ": which picture to show");
    choice.append(before, after, slider);
    box.append(make("strong", "", "Screen " + number), told, choice, frame);
    wipe(100);
    Promise.all(["base", "candidate"].map(side => ask("evidence", {run_id: card.run_id, side, name}))).then(found => {
      if (found.some(one => !String(one?.image || "").startsWith("data:image/png;base64,"))) {
        told.textContent = "A picture of this screen could not be loaded, so before and after can’t be compared here.";
        choice.hidden = true;
        return;
      }
      told.textContent = "Before is underneath, after on top. Move the slider or choose one.";
      frame.append(...found.map((one, at) => {
        const picture = make("img", at ? "growth-after" : "growth-before");
        picture.src = one.image;
        picture.alt = "Screen " + number + (at ? " after the change" : " before the change");
        return picture;
      }));
    });
    return box;
  }

  function cannot(item) {
    return item.declined ? "You already said no to this one." : item.exported ? "It was already exported." :
      ["ready", "failed"].includes(item.stage) ? "" : "Only a candidate that is ready, or whose checks failed, can be exported or declined. This one: " +
        (STAGES[item.stage] || item.stage) + ".";
  }

  function inspector(item, card, close) {
    const box = make("section", "growth-inspect");
    box.tabIndex = -1;
    box.setAttribute("aria-label", "Candidate: " + card.title);
    const both = card.kind === "screen" ? card.pictures.base.filter(name => card.pictures.candidate.includes(name)) : [];
    const why = cannot(item);
    const act = async (action, told) => {
      const data = await ask(action, {id: item.candidate}, true);
      if (!data) return;
      say(told(data.decided || {}));
      window.growthRoom.drawVersions(data);
      [...document.querySelectorAll("#growth-candidates .growth-row > button.idea")].find(one => one.dataset.candidate === item.candidate)?.focus();
    };
    const tools = make("div", "growth-choices");
    tools.append(
      button("Export as a patch", () => act("candidate_export", made => "Saved as " + made.patch + " in " + made.folder + ". Nothing in Jarvis was changed."), why),
      button("No, never again", () => { if (confirm("Never offer this change again?")) act("candidate_decline", () => "Declined. Jarvis will not offer this change again."); }, why),
      button("Close", close));
    box.append(make("strong", "", card.title), ...lines((STAGES[card.stage] || card.stage) + " · " + card.where, NEVER),
      heading("What changes"), list(card.what.length ? card.what : ["Nothing is kept for this one."]),
      heading("Why"), ...lines(card.why),
      heading("Evidence"), list(card.evidence),
      heading("Risks"), list(card.risks),
      heading("Undo"), ...lines(card.undo),
      ...(card.kind === "screen" ? [heading("Before and after"), ...(both.length ? both.map((name, at) => compare(card, name, at + 1)) :
        lines("No screen has a picture on both sides, so there is nothing to compare."))] : []),
      heading("The change"), card.diff ? diff(card.diff) : make("p", "", "No patch is kept for this candidate."), tools);
    box.onkeydown = event => { if (event.key === "Escape") { event.preventDefault(); close(); } };
    return box;
  }

  function candidate(item) {
    const size = item.files.length ? "+" + item.added + " −" + item.removed + " in " + item.files.join(", ") : "";
    const open = button("Open", async () => {
      if (open.getAttribute("aria-expanded") === "true") return closeOpen();
      const card = await ask("candidate", {id: item.candidate});
      if (!card) return;
      if (closeOpen) closeOpen();
      const close = () => { made.remove(); open.setAttribute("aria-expanded", "false"); closeOpen = null; open.focus(); };
      const made = inspector(item, card, close);
      box.append(made);
      open.setAttribute("aria-expanded", "true");
      closeOpen = close;
      made.focus();
    }, item.candidate ? "" : "Nothing was made for this one, so there is nothing to open.");
    open.dataset.candidate = item.candidate || "";
    open.setAttribute("aria-expanded", "false");
    open.setAttribute("aria-label", "Open: " + item.title);
    const box = row(item.title, (STAGES[item.stage] || item.stage) + (item.declined ? " · you said no" : item.exported ? " · exported" : ""),
      item.why, [item.where, size, clock(item.changed || item.made || item.asked)].filter(Boolean).join(" · "), open);
    return box;
  }

  window.growthRoom.candidates = data => {
    closeOpen = null;
    $("growth-prepare-why").textContent = data.prepared.length && data.prepare_why ? "No new candidate is being made: " + data.prepare_why : "";
    $("growth-candidates").replaceChildren(...(data.prepared.length ? data.prepared.map(candidate) :
      lines(data.prepare_why || "No candidates yet.")));
  };
})();
