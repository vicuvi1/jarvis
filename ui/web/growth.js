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
    $("growth-sample").replaceChildren();
    $("growth-exam").textContent = $("growth-count").textContent = "";
    $("growth-status").textContent = state?.private ? "Paused during private chat." : "";
    $("growth-models")?.remove();
    budget = null;
  }

  /* Models and spending (round 3, 10): which model a Growth job may use is the owner's decision. The page
     only shows what the PC worked out (where it runs, what it sends, the most it can cost) and asks once
     more before a choice that isn't the local rules is saved. Nothing here is sent to a provider. */
  const cost = n => n == null ? "unknown" : n === 0 ? "$0" : n < 0.01 ? "under 1 cent" : money(n);

  function modelsCard(data) {
    $("growth-models")?.remove();
    const card = make("section", "thing-card");
    card.id = "growth-models";
    const head = make("div", "growth-head");
    head.append(make("h3", "", "Models and spending"), make("span", "", "Your decision"));
    card.append(head);
    for (const job of data.models) card.append(jobChoice(job, data.tried));
    for (const open of data.unsettled) card.append(unsettled(open));
    $("growth-content").append(card);
  }

  function jobChoice(job, tried) {
    const box = make("div", "growth-job");
    const pick = make("select");
    pick.setAttribute("aria-label", "Model for: " + job.title);
    job.options.forEach((option, i) => {
      const line = make("option", "", option.title + " · " + option.model + (option.blocked ? " (not available)" : ""));
      line.value = i;
      line.selected = option.kind === job.kind && option.mark === job.mark;
      pick.append(line);
    });
    const most = make("input");
    most.type = "number";
    most.min = "0.01";
    most.step = "0.01";
    most.value = job.most || "";
    most.setAttribute("aria-label", "The most one job may cost, in dollars");
    const mostLabel = make("label", "", "At most per job ($) ");
    mostLabel.append(most);
    const facts = make("p", "growth-facts");
    const ask = make("p", "growth-ask");
    ask.setAttribute("role", "alert");
    const save = make("button", "idea", "Save choice");
    const tryIt = make("button", "idea", "Try with an invented example");
    save.type = tryIt.type = "button";
    const chosen = () => job.options[pick.value];
    const show = () => {
      const option = chosen();
      mostLabel.hidden = option.kind !== "paid";
      ask.replaceChildren();
      facts.replaceChildren(
        "Runs: " + option.where + ". Sends: " + option.sends, make("br"),
        "Price: " + option.price_source + ". Most for one job: " + cost(option.worst) + ".",
        ...(option.blocked ? [make("br"), make("strong", "", option.blocked)] : []));
    };
    const send = () => request("model", {job: job.job, kind: chosen().kind, mark: chosen().mark, most: most.valueAsNumber || 0});
    save.onclick = () => {
      const option = chosen();
      if (option.kind === "rules") return send();
      const yes = make("button", "idea", "Yes, save this choice"), no = make("button", "idea", "Cancel");
      yes.type = no.type = "button";
      yes.onclick = send;
      no.onclick = show;
      ask.replaceChildren("Save “" + option.title + " · " + option.model + "” for “" + job.title + "”? " +
        (option.kind === "paid" ? "Each job could cost up to " + cost(option.worst) + ", and never more than the " +
          money(most.valueAsNumber || 0) + " you allow, inside Growth’s daily and monthly limits. " : "") +
        "It would send: " + option.sends + " ", yes, " ", no);
      yes.focus();
    };
    tryIt.onclick = () => request("try", job.job);
    pick.onchange = show;
    const tools = make("div", "things-tools");
    tools.append(pick, mostLabel, save, tryIt);
    box.append(make("h4", "", job.title), make("p", "", job.today + " " + job.bounds),
      make("p", "", "Now: " + job.chosen + (job.blocked ? " — not used: " + job.blocked : "") + "."), tools, facts, ask);
    if (tried?.job === job.job) box.append(make("p", "growth-tried",
      "Tried with an invented example (“" + tried.example.sentences[0] + "” and two more). Sent to: " + tried.to +
      " Nothing was sent. Most it could cost: " + cost(tried.worst) + ". " + (tried.blocked || tried.result)));
    show();
    return box;
  }

  /* A job that may have been charged while Jarvis closed: paid work waits until the owner says what it cost. */
  function unsettled(open) {
    const row = make("form", "things-tools");
    const paid = make("input");
    paid.type = "number";
    paid.min = "0";
    paid.step = "0.000001";
    paid.required = true;
    paid.setAttribute("aria-label", "What it cost, in dollars");
    row.append(make("span", "", "A job on " + open.model + " may have been charged up to " + cost(open.held) +
      ". Look in the provider’s console: what did it cost ($)?"), paid, make("button", "idea", "Settle"));
    row.onsubmit = event => {
      event.preventDefault();
      request("resolve", {id: open.id, dollars: paid.valueAsNumber});
    };
    return row;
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

  const ROUTES = {instant: "instant replies", confirm: "yes questions", model: "AI replies", "model+tools": "AI replies with a tool"};
  const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

  /* The wait for the useful answer first, the first sound (acknowledgements included) second */
  function usefulLines(week) {
    const useful = week.useful, lines = [];
    const first = [useful.n ? "Useful answer " + time(useful.p50) + " · " + useful.n + " measured" : "Useful answer not measured yet"];
    if (useful.ready) first.push(useful.ready + " timed when the sound was ready, not at the speakers");
    for (const [key, words] of [["missing", "not timed"], ["cancelled", "cut off"], ["failed", "failed"], ["invalid", "with times out of order"]])
      if (useful[key]) first.push(useful[key] + " " + words);
    if (useful.legacy) first.push(useful.legacy + " from older builds, first sound only");
    lines.push(first.join(" · ") + ".");
    const second = ["First sound " + time(week.timings.median) + " · " + plural(week.timings.n, "voice timing", "voice timings") + ", acknowledgements included"];
    if (useful.largest) second.push(useful.largest.state === "measured" ?
      "Most of the wait: " + useful.largest.label + ", " + time(useful.largest.ms) :
      "Most of the wait was not split into steps: " + time(useful.largest.ms));
    if (week.phone.turns) second.push(plural(week.phone.turns, "phone question", "phone questions") + ": the sound on the phone is not measured");
    lines.push(second.join(" · ") + ".");
    return lines;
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
      stat("Useful answer · half by", w => time(w.useful.p50)),
      stat("Useful answer · 90% by", w => time(w.useful.p90)));
    const [useful, first] = usefulLines(week);
    const sample = [week.clean + " of " + week.total + " turns problem-free"];
    if (week.collapsed) sample.push(week.collapsed + " extra empty turns grouped as noise");
    if (week.hidden) sample.push(week.hidden + " without saved text excluded");
    const speed = make("button", "idea", "Why was this slow?");
    speed.type = "button";
    speed.id = "growth-speed";
    speed.title = "Opens Settings › Speed" + (ROUTES[week.useful.route] ? ", where " + ROUTES[week.useful.route] + " are explained" : "");
    speed.onclick = async () => {
      await openSettings("speed");
      await showWhySlow();
      $("why-slow-answer").scrollIntoView({block: "center"});
    };
    $("growth-sample").replaceChildren(make("strong", "", useful), make("br"), first, make("br"),
      sample.join(" · ") + ". Seven days up to two minutes ago; newer turns are still settling. ", speed);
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
    if (data.models) modelsCard(data);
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
    if (document.activeElement.closest("#growth-list, #growth-limits, #growth-models") || $("growth").querySelector("details[open]") ||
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
