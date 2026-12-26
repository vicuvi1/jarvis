/* Talk-log text is local data. It only ever goes into text nodes. */
(() => {
  const active = () => document.body.classList.contains("at-growth");
  const toggle = $("growth-switch");
  const money = n => "$" + n.toFixed(2);
  const time = ms => ms == null ? "—" : (ms / 1000).toFixed(2) + " s";
  const rate = (n, total) => total ? Math.round(100 * n / total) + "%" : "—";
  let generation = 0, timer, budget;

  function clear() {
    generation++;
    clearTimeout(timer);
    toggle.hidden = $("growth-content").hidden = $("growth-limits").hidden = true;
    $("growth-edit").setAttribute("aria-expanded", "false");
    $("growth-error").textContent = $("growth-wish").value = "";
    $("growth-daily").value = $("growth-monthly").value = $("growth-cost").textContent = "";
    toggle.textContent = "";
    $("growth-list").replaceChildren();
    $("growth-stats").replaceChildren();
    $("growth-money").replaceChildren();
    $("growth-sample").textContent = $("growth-exam").textContent = $("growth-count").textContent = "";
    $("growth-status").textContent = state?.private ? "Paused during private chat." : "";
    budget = null;
  }

  function allowance(label, used, limit) {
    const box = make("div");
    const bar = make("progress");
    bar.setAttribute("aria-label", label);
    bar.max = limit || 1;
    bar.value = limit ? used : 1;
    box.append(make("span", "", label), make("strong", "", money(used) + " of " + money(limit)), bar);
    return box;
  }

  function idea(item) {
    const card = make("article");
    const count = item.count + (item.count === 1 ? " case" : " cases");
    const detail = item.category === "Saved idea" ? item.category :
      count + " · " + (item.current ? item.current + " on this build" : "Unconfirmed on this build");
    const text = make("div");
    text.append(make("h4", "", item.title), make("span", "", detail));
    if (item.examples.length) {
      const examples = make("details");
      examples.append(make("summary", "", "Show examples"));
      for (const phrase of item.examples) examples.append(make("p", "", "“" + phrase + "”"));
      text.append(examples);
    }
    const more = make("button", "idea", "Options");
    more.type = "button";
    more.onclick = () => showMenu(more, [
      ["Not now · hide for a week", () => request("later", item.key)],
      ["Never suggest this", () => request("never", item.key), "Hide permanently?"]
    ]);
    card.append(text, more);
    return card;
  }

  function report({week, previous, exam}) {
    function stat(name, read) {
      const box = make("div");
      box.append(make("span", "", name), make("strong", "", read(week)),
        make("small", "", "Previous " + read(previous)));
      return box;
    }
    $("growth-stats").replaceChildren(
      stat("Problem-free", w => rate(w.clean, w.total)),
      stat("Instant", w => rate(w.instant, w.total)),
      stat("First sound · median", w => time(w.timings.median)),
      stat("First sound · 90% by", w => time(w.timings.p90)));
    const sample = [week.clean + " of " + week.total + " turns problem-free", week.timings.n + " voice timings"];
    if (week.collapsed) sample.push(week.collapsed + " extra empty turns grouped as noise");
    if (week.hidden) sample.push(week.hidden + " without saved text excluded");
    $("growth-sample").textContent = sample.join(" · ") + ". The last two minutes are still settling.";
    $("growth-exam").textContent = (exam ? "Routing exam · " + exam.correct + " of " + exam.total + " correct" :
      "Routing exam pending for this build") + " · No changes tracked yet.";
  }

  function render(data) {
    if (data.private) {
      clear();
      $("growth-status").textContent = "Paused during private chat.";
      return;
    }
    if (!data.enabled) clear();
    toggle.hidden = false;
    toggle.setAttribute("aria-checked", String(data.enabled));
    toggle.textContent = data.enabled ? "On" : "Off";
    if (!data.enabled) {
      $("growth-status").textContent = "Off. Turn on to check the talk log locally.";
      return;
    }
    const checked = new Date(data.checked * 1000).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
    $("growth-status").textContent = "Watching locally · Last checked " + checked;
    $("growth-content").hidden = false;
    budget = data.budget;
    $("growth-money").replaceChildren(allowance("Today", budget.today, budget.daily),
      allowance("This month", budget.month, budget.monthly));
    $("growth-cost").textContent = budget.unknown ? "Unknown cost. Paid work is blocked." :
      "Checking the talk log is free. Growth has its own limits.";
    $("growth-count").textContent = "3+ cases this week or a saved idea";
    const list = $("growth-list");
    list.replaceChildren(...data.ideas.slice(0, 3).map(idea));
    if (!data.ideas.length) list.append(make("p", "", "No recurring problems to review yet."));
    if (data.ideas.length > 3) {
      const rest = make("details");
      rest.append(make("summary", "", "More ideas (" + (data.ideas.length - 3) + ")"),
        ...data.ideas.slice(3).map(idea));
      list.append(rest);
    }
    report(data);
  }

  async function request(action, value = null) {
    clearTimeout(timer);
    if (!active() || state?.private) return clear();
    const id = ++generation;
    $("growth-error").textContent = "";
    try {
      const data = await window.pywebview.api.growth(action, value);
      if (id !== generation || !active() || state?.private) return;
      if (data?.error) {
        $("growth-error").textContent = data.error;
        return;
      }
      if (action === "add") $("growth-wish").value = "";
      if (action === "limits") edit(false);
      render(data);
    } catch {
      if (id === generation) $("growth-error").textContent = "Couldn’t refresh Growth. Reopen it to try again.";
    } finally {
      if (id === generation && active() && budget) timer = setTimeout(refresh, 60000);
    }
  }

  function refresh() {
    if (!active() || state?.private) return clear();
    if (document.activeElement.closest("#growth-list, #growth-limits") || $("growth").querySelector("details[open]") ||
        $("context-menu").matches(":popover-open")) timer = setTimeout(refresh, 10000);
    else request("view");
  }

  function edit(on) {
    $("growth-limits").hidden = !on;
    $("growth-edit").setAttribute("aria-expanded", String(on));
    if (on) {
      $("growth-daily").value = budget.daily;
      $("growth-monthly").value = budget.monthly;
      $("growth-daily").focus();
    }
  }

  $("growth-edit").onclick = () => edit($("growth-limits").hidden);
  $("growth-limits").onsubmit = event => {
    event.preventDefault();
    request("limits", {daily: $("growth-daily").valueAsNumber, monthly: $("growth-monthly").valueAsNumber});
  };
  $("growth-add").onsubmit = event => {
    event.preventDefault();
    request("add", $("growth-wish").value);
  };
  toggle.onclick = () => request("toggle", toggle.getAttribute("aria-checked") !== "true");
  $("growth-button").onclick = () => {
    if (stageOn) openDrawer("chat");
    if (innerWidth < 940 && !$("desk").hidden) toggleDesk(false);
    showPage("at-growth");
    clear();
    if (!state?.private) request("view");
  };
  document.addEventListener("privacy-changed", clear);
  document.addEventListener("growth-stopped", () => active() ? render({enabled: false}) : clear());
})();
