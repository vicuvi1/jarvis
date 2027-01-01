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
    $("growth-review").hidden = $("growth-voice-insights").hidden = true;
    $("growth-voice-routes").replaceChildren();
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
    $("growth-status").classList.remove("ink-reviewing");
    $("growth-status").textContent = state?.private ? "Paused in Private." : "";
    $("growth-models")?.remove();
    $("growth-compare")?.remove();
    $("growth-phone")?.remove();
    $("growth-run").hidden = $("growth-undo").hidden = $("growth-brief").hidden = true;
    $("growth-said").textContent = "";
    $("growth-cards").replaceChildren();
    $("growth-history").replaceChildren();
    budget = shown = undo = null;
  }

  /* The review of Jarvis itself (round 4): what was found on its own screens and in its own code, the three
     most useful first. Every line here is what the PC worked out; the page adds nothing and sends nothing.
     A finding's text only ever goes into text nodes. */
  const PLACES = [["all", "All"], ["interface", "Interface"], ["code", "Code"], ["voice", "Voice"], ["phone", "Phone"]];
  const when = (ts) => ts ? new Date(ts * 1000).toLocaleString([], {weekday: "long", hour: "2-digit", minute: "2-digit"}) : "";
  const said = (text) => { $("growth-said").textContent = text; };
  let shown = null, undo = null, place = "all";

  const busy = progress => progress?.queued || progress?.stage === "running";
  function paintProgress(progress) {
    const line = $("growth-progress");
    line.hidden = !busy(progress);
    $("growth-review-now").disabled = $("growth-refresh-checks").disabled = busy(progress);
    if (line.hidden) return;
    $("growth-status").textContent = progress.stage === "running" ? "Review in progress" : "Review queued";
    $("growth-status").classList.toggle("ink-reviewing", progress.stage === "running");
    const source = Object.entries(progress.sources || {}).find(([, status]) => status === "running")?.[0];
    const label = {code: "Checking code", ui: "Walking screens", ai: "Checking reviewer results"}[source];
    line.textContent = progress.stage === "running" ? (label || "Reviewing") + " · " + progress.elapsed + "s" :
      "Queued · " + (progress.why || "Waiting for a quiet moment");
    $("growth-pause").textContent = progress.stage === "running" ? "Stop this review" : "Cancel request";
  }

  function briefing(data) {
    const {last, progress} = data.review;
    paintProgress(progress);
    const sources = last?.coverage || [];
    const gaps = sources.filter(item => item.skipped || item.failed || item.incomplete);
    // What can't run on this PC (skipped) is said below; only a broken or unfinished check asks for something.
    const count = sources.reduce((sum, item) => sum + item.failed + item.incomplete, 0);
    const open = data.top.length + data.rest.length;  // the same ones as in the list below
    $("growth-next-title").textContent = !last ? "Start your first review" :
      count ? plural(count, "check needs attention", "checks need attention") :
      open ? plural(open, "open suggestion", "open suggestions") : "Review complete";
    const strip = $("growth-check-strip");
    strip.replaceChildren();
    for (const part of sources) {
      if (!part.expected) continue;
      const section = make("div", "growth-track");
      const name = {code:"Code", ui:"Interface", ai:"AI reviewer"}[part.source] || part.source;
      section.append(make("strong", "", name));
      const bar = make("div", "growth-track-bar");
      const labels = [];
      for (const [kind, label] of Object.entries({checked:"checked", reused:"reused", build:"from build",
        skipped:"skipped", incomplete:"unfinished", failed:"failed"})) {
        if (!part[kind]) continue;
        const segment = make("i", kind);
        segment.style.flex = String(part[kind]);
        bar.append(segment);
        labels.push(part[kind] + " " + label);
      }
      section.append(bar, make("span", "", labels.join(" · ")));
      strip.append(section);
    }
    const details = $("growth-gaps");
    details.hidden = !gaps.length;
    details.querySelector("summary").textContent = count ? "Why checks didn’t finish" : "What couldn’t be checked here";
    details.querySelector("ul").replaceChildren(...gaps.flatMap(part =>
      (part.reasons?.length ? part.reasons : ["No reason recorded"]).map(reason => make("li", "", ({code:"Code", ui:"Interface", ai:"AI reviewer"}[part.source] || part.source) + " · " + reason))));
    $("growth-refresh-checks").hidden = !last;
    $("growth-refresh-checks").onclick = () => request("review_now", {recheck:true});
  }

  async function pollReview(id) {
    if (id !== generation || !active() || state?.private) return;
    try {
      const result = await window.pywebview.api.growth("review_progress");
      if (id !== generation || !active() || state?.private) return;
      if (!result?.stage || !busy(result)) return request("view");
      paintProgress(result);
      timer = setTimeout(() => pollReview(id), result.queued ? 3500 : 1200);
    } catch {
      if (id === generation) timer = setTimeout(refresh, 5000);
    }
  }

  function reviewTop(data) {
    const review = data.review;
    $("growth-run").hidden = false;
    $("growth-setup").hidden = review.auto;
    $("growth-status").classList.toggle("ink-reviewing", review.stage === "running");
    $("growth-pause").textContent = review.stage !== "idle" ? "Stop this review" : review.auto ? "Pause" : "Resume";
    $("growth-pause").setAttribute("aria-pressed", String(!review.auto));
    $("growth-status").textContent = review.status + (review.why ? " · " + review.why : "");
    const last = review.last;
    $("growth-last-scan").textContent = (last ? "Last review finished " + when(last.ended) + " · build " + last.build +
      " · " + plural(last.checked.length, "check", "checks") : "No review has finished yet") +
      (review.auto && review.due ? " · Next review " + when(review.due) : review.auto ? "" : " · Reviews by themselves are off") + ".";
    $("growth-coverage").textContent = review.coverage.words.replace(/\.+$/, "") + (review.source ? " · Source folder: " + review.source : "") + ".";
    const paid = data.models.some(job => job.kind === "paid" || job.kind === "local");
    $("growth-local").textContent = (paid ? "Local checks, and a reviewer you chose" : "Local checks active · Connect a reviewer") +
      " · " + (data.budget.month ? money(data.budget.month) : "$0") + " spent this month.";
  }

  function card(item) {
    const box = make("article", "growth-card");
    const title = make("p", "growth-card-title", item.title);
    title.setAttribute("role", "heading");
    title.setAttribute("aria-level", "4");
    const evidence = make("div", "growth-evidence");
    evidence.hidden = true;
    evidence.append(make("p", "", "Where: " + item.where), make("p", "", "Rule: " + item.rule + " · Build " + item.build + " · " +
      (item.evidence_kind === "build" ? "Checked when this version was built" : "Checked on this PC")),
      ...item.evidence.map(line => make("p", "", line)));
    const act = (name, label, run) => {
      const button = make("button", "idea", label);
      button.type = "button";
      button.dataset.act = name;
      button.onclick = run;
      return button;
    };
    const tools = make("div", "growth-choices");
    const showIt = act("evidence", "Show evidence", () => {
      evidence.hidden = !evidence.hidden;
      showIt.setAttribute("aria-expanded", String(!evidence.hidden));
    });
    showIt.setAttribute("aria-expanded", "false");
    tools.append(showIt, act("copy", "Copy for Fable", () => handoff([item.key])),
      act("later", "Later", () => decide("later", item)), act("never", "Never", () => decide("never", item)),
      act("fixed", "Already fixed", () => { said("Checking again…"); request("review_now", {recheck: true}); }));
    box.append(title, make("span", "", item.label + " · " + item.component + (item.new ? " · New" : "")),
      make("p", "", item.observed + " " + item.consequence), make("p", "", "Change: " + item.proposal),
      make("p", "", "Success: " + item.test), evidence, tools);
    return box;
  }

  /* A group from the talk log among the first three: one line, and the way to its place in the list below. */
  function pointer(item) {
    const box = make("article", "growth-card growth-from-talk");
    const title = make("p", "growth-card-title", item.finding || item.title);
    title.setAttribute("role", "heading");
    title.setAttribute("aria-level", "4");
    const go = make("button", "idea", "Show it below");
    go.type = "button";
    go.onclick = () => $("growth-list").scrollIntoView({block: "start"});
    box.append(title, make("span", "", "From your conversations · counted"), make("p", "", item.title), go);
    return box;
  }

  function reviewCards(data) {
    const fits = key => place === "all" || (data.places[key] || []).includes(place);
    const ideasByKey = Object.fromEntries(data.ideas.map(item => [item.key, item]));
    const draw = key => data.cards[key] ? card(data.cards[key]) : ideasByKey[key] ? pointer(ideasByKey[key]) : null;
    const first = (place === "all" ? data.top : [...data.top, ...data.rest].filter(fits)).slice(0, 3);
    const rest = [...data.top, ...data.rest].filter(key => fits(key) && !first.includes(key) && data.cards[key]);
    const opinions = data.opinions.filter(key => fits(key) && data.cards[key]);
    if (place === "voice") $("growth-voice-insights").open = true;
    $("growth-filters").replaceChildren(...PLACES.map(([name, label]) => {
      const button = make("button", "idea", label);
      button.type = "button";
      button.setAttribute("aria-pressed", String(place === name));
      button.onclick = () => { place = name; reviewCards(data); };
      return button;
    }));
    const batch = first.filter(key => data.cards[key] && !data.opinions.includes(key));
    $("growth-batch").hidden = batch.length < 2;
    $("growth-batch").textContent = "Copy top " + batch.length + " for Fable";
    $("growth-batch").onclick = () => handoff(batch);
    const fold = (label, keys) => {
      const more = make("details");
      more.append(make("summary", "", label + " (" + keys.length + ")"), ...keys.map(draw));
      return more;
    };
    $("growth-cards").replaceChildren(...first.map(draw).filter(Boolean), ...(rest.length ? [fold("More suggestions", rest)] : []),
      ...(opinions.length ? [fold("Ideas to consider: opinions, not defects", opinions)] : []));
    const last = data.review.last;
    $("growth-empty").hidden = first.length > 0;
    $("growth-empty").textContent = first.length ? "" : place !== "all" ? "Nothing about this in the last review." :
      last?.outcome === "incomplete" || last?.complete === 0 ? "No suggestions from the checks that finished. Review the gaps above." :
      last ? "No new issues. Checked: " + last.checked.map(one => one.what).join("; ") + "." :
      data.review.auto ? "The first review hasn’t finished yet. Local checks need no key and no model." :
      "Nothing reviewed yet. Local checks need no key and no model: choose “Review now”.";
    $("growth-history").replaceChildren(
      ...data.review.would.map(one => make("p", "", one.what + (one.reused ? " · unchanged since the last review, would be reused" : ""))),
      ...data.review.runs.map(run => make("p", "", when(run.started) + " · " + run.kind + (run.area && run.area !== "all" ? " (" + run.area + ")" : "") +
        " · build " + run.build + " · " + (run.outcome === "done" ? run.found + " found, " + run.new + " new" : run.outcome + (run.why ? ": " + run.why : "")))));
  }

  /* Later and Never can be taken back at once: the card returns. */
  async function decide(action, item) {
    await request(action, item.key);
    if ($("growth-error").textContent) return;
    undo = item.key;
    said(action === "later" ? "Put off for a week: “" + item.title + "”." : "Hidden: “" + item.title + "”.");
    $("growth-undo").hidden = false;
  }

  /* Copy for Fable: the PC writes the brief, the page shows it and copies it. Nothing is sent anywhere. */
  async function handoff(keys) {
    said("Copying…");
    try {
      const data = await window.pywebview.api.growth("handoff", keys);
      if (!data?.handoff) return said(data?.error || "That suggestion is no longer in the list.");
      $("growth-brief-text").textContent = data.handoff;
      $("growth-brief").hidden = false;
      const done = await window.pywebview.api.copy_text(data.handoff);
      said(done ? "Copied. Paste it to Fable. Nothing was sent, and nothing was changed." :
        "Windows didn’t let Jarvis use the clipboard. The text is below: copy it from there.");
    } catch {
      said("Couldn’t make the brief. Try again.");
    }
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
    if (data.reviewers) card.append(reviewersBox(data.reviewers));
    for (const open of data.unsettled) card.append(unsettled(open));
    $("growth-content").append(card);
  }

  /* Reviewers that ask a model (round 4, 04). A chosen model and a saved key send nothing: each thing that
     may leave this PC has its own switch, and before one is switched on the page shows where it would go and
     a request made from an invented finding. The PC builds that text; the page only shows it. */
  const known = can => can ? "Text: " + can.text + " · Pictures: " + can.images + " · JSON answers: " + can.structured +
    (can.context ? " · Up to " + can.context.toLocaleString() + " tokens" : "") + (can.listed ? "" : " · Not in the service’s list") + "." : "";

  function reviewersBox(reviewers) {
    const box = make("div", "growth-job");
    box.id = "growth-ai";
    const allowed = reviewers.allowed;
    const lines = make("div", "growth-scopes"), ask = make("div", "growth-ask");
    ask.setAttribute("role", "alert");
    const flip = (label, on, run) => {
      const button = make("button", "idea", on ? "On" : "Off");
      button.type = "button";
      button.setAttribute("role", "switch");
      button.setAttribute("aria-checked", String(on));
      button.setAttribute("aria-label", label);
      button.onclick = run;
      return button;
    };
    const row = (title, words, button) => {
      const line = make("div", "growth-scope");
      const text = make("div");
      text.append(make("strong", "", title), make("p", "", words));
      line.append(text, button);
      return line;
    };
    const nothing = !reviewers.scopes.some(scope => allowed[scope.name]);
    const local = make("button", "idea", "Local only");
    local.type = "button";
    local.setAttribute("aria-pressed", String(nothing));
    local.onclick = () => request("local_only");
    lines.append(row("Local only", nothing ? "Nothing leaves this PC for a review, whatever is chosen above." :
      "Switch everything below off again.", local));
    for (const scope of reviewers.scopes) {
      lines.append(row(scope.title, scope.words, flip(scope.title, allowed[scope.name], () =>
        allowed[scope.name] ? request("scope", {name: scope.name, on: false}) : request("scope_preview", {name: scope.name, job: "code_review"}))));
    }
    lines.append(row("Only services that keep nothing", "A reviewer is asked only where it can be told not to keep what it gets. A service that can’t promise that is skipped.",
      flip("Only services that keep nothing", allowed.keep_private, () => request("scope", {name: "keep_private", on: !allowed.keep_private}))));
    const seen = reviewers.preview;
    if (seen) {
      const text = make("pre", "growth-payload", seen.payload || seen.blocked || "Choose a reviewer for this job first: then this shows the request.");
      text.tabIndex = 0;
      const yes = make("button", "idea", "Allow this from now on"), no = make("button", "idea", "Cancel");
      yes.type = no.type = "button";
      yes.disabled = !seen.payload;
      yes.onclick = () => request("scope", {name: seen.scope, on: true, seen: seen.seen});
      no.onclick = () => request("view");
      ask.append(make("p", "", "This is what a review would send, here made from an invented finding. To: " + seen.to +
        ". Never a key, your settings or your words. It costs nothing to look."), text, yes, " ", no);
    }
    const tools = make("div", "things-tools");
    const same = make("button", "idea", "Use the same reviewer for screens as for code");
    same.type = "button";
    same.onclick = () => request("same_reviewer");
    tools.append(same);
    for (const service of reviewers.services) {
      const fetchList = make("button", "idea", "Refresh " + service.name + "’s list of models");
      fetchList.type = "button";
      fetchList.title = service.fetched ? "Fetched " + new Date(service.fetched * 1000).toLocaleDateString() : "Not fetched yet";
      fetchList.onclick = () => request("catalog_refresh", service.id);
      if (!tools.querySelector(`[data-name="${CSS.escape(service.name)}"]`)) {
        fetchList.dataset.name = service.name;
        tools.append(fetchList);
      }
    }
    box.append(make("h4", "", "What a reviewer may be sent"), make("p", "", "A saved key and a chosen model send nothing by themselves. " +
      "A model’s suggestion is shown as “Suggested by a model · not run”, never as something that was checked."), lines, ask, tools,
      ...reviewers.runs.map(run => make("p", "", new Date(run.at * 1000).toLocaleString([], {weekday: "short", hour: "2-digit", minute: "2-digit"}) +
        " · " + run.model + " · " + run.why)));
    return box;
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
        ...(option.can ? [make("br"), known(option.can)] : []),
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

  /* One issue (round 3, 09): what happened and out of how many replies, then what to do about it. The
     first one leads the list with its three choices in sight; the others keep them in a menu. Details,
     the user's own sentences and the builds to compare stay closed until "Inspect". */
  const share = (a, n) => n ? a + " of " + n + " (" + Math.round(100 * a / n) + "%)" : String(a);

  function facts(item) {
    const lines = ["Last 7 days · " + (item.current ? item.current + " on this build" : "Unconfirmed on this build")];
    if (item.before.eligible) lines.push("The week before: " + share(item.before.affected, item.before.eligible));
    const seen = [];
    if (item.noticed) seen.push((item.code === "slow" ? "timed by Jarvis: " : "noticed by Jarvis: ") + item.noticed);
    if (item.reported) seen.push("reported by you: " + item.reported);
    if (seen.length) lines.push(seen.join(", "));
    if (item.code === "slow") {
      lines.push(item.stage ? "Most of the wait: " + item.stage : "Where the time goes was not measured");
      if (item.missing) lines.push(plural(item.missing, "reply", "replies") + " without a measured time");
    }
    return lines.join(" · ") + ".";
  }

  function buildsToCompare(item) {
    const row = make("form", "things-tools");
    const pick = (label, chosen) => {
      const select = make("select");
      select.setAttribute("aria-label", label);
      for (const one of item.builds) {
        const option = make("option", "", one.build + " · " + plural(one.replies, "reply", "replies"));
        option.value = one.build;
        option.selected = one.build === chosen;
        select.append(option);
      }
      return select;
    };
    const before = pick("The build before the change", item.builds[1]?.build);
    const after = pick("The build with the change", item.builds[0]?.build);
    row.append(make("span", "", "Did a change help? Compare"), before, make("span", "", "with"), after, make("button", "idea", "Compare"));
    row.onsubmit = event => {
      event.preventDefault();
      request("track", {key: item.key, baseline: before.value, candidate: after.value});
    };
    return row;
  }

  function idea(item, lead = false) {
    const card = make("article", lead ? "growth-first" : "");
    const text = make("div");
    const count = item.count + (item.count === 1 ? " case" : " cases");
    if (item.finding) {
      const finding = make("p", "growth-finding");
      finding.append(make("strong", "", item.finding));
      text.append(finding, make("h4", "", item.title), make("span", "", facts(item)));
    } else {
      text.append(make("h4", "", item.title), make("span", "", item.category === "Saved idea" ? item.category : count));
    }
    const details = make("details");
    if (item.examples.length || item.builds?.length > 1) {
      details.append(make("summary", "", "Inspect"));
      for (const phrase of item.examples) details.append(make("p", "", "“" + phrase + "”"));
      if (item.builds?.length > 1) details.append(buildsToCompare(item));
      text.append(details);
    }
    const later = () => request("later", item.key), never = () => request("never", item.key);
    const tools = make("div", "growth-choices");
    if (lead) {
      const inspect = make("button", "idea", "Inspect"), wait = make("button", "idea", "Remind me next week"), no = make("button", "idea", "Never suggest");
      inspect.type = wait.type = no.type = "button";
      inspect.hidden = !details.children.length;
      inspect.onclick = () => { details.open = !details.open; details.querySelector("summary").focus(); };
      wait.onclick = later;
      no.onclick = () => showMenu(no, [["Never suggest this", never, "Hide permanently?"]]);
      tools.append(inspect, wait, no);
    } else {
      const more = make("button", "idea", "Options");
      more.type = "button";
      more.onclick = () => showMenu(more, [
        ...(details.children.length ? [["Inspect", () => { details.open = true; details.querySelector("summary").focus(); }]] : []),
        ["Remind me next week", later],
        ["Never suggest", never, "Hide permanently?"]
      ]);
      tools.append(more);
    }
    card.append(text, tools);
    return card;
  }

  /* Did a change help? The two builds the user named, counted alike. Never more than what was measured. */
  function compareCard(data) {
    $("growth-compare")?.remove();
    if (!data.compare?.length) return;
    const card = make("section", "thing-card");
    card.id = "growth-compare";
    const head = make("div", "growth-head");
    head.append(make("h3", "", "Before and after"), make("span", "", "Two builds, counted the same way"));
    card.append(head);
    const line = (name, side, phone) => name + " " + side.build + ": " + share(side.affected, side.eligible) + " replies" +
      (phone ? " · the wait is not measured on the phone" : " · half by " + time(side.p50) + ", 90% by " + time(side.p90) +
        (side.missing ? " · " + side.missing + " not timed" : "")) + (side.errors ? " · " + plural(side.errors, "error", "errors") : "") + ".";
    for (const one of data.compare) {
      const box = make("div", "growth-job");
      const stop = make("button", "idea", "Stop comparing");
      stop.type = "button";
      stop.onclick = () => request("untrack", one.key);
      const verdict = make("p", "growth-verdict");
      verdict.append(make("strong", "", one.words));
      box.append(make("h4", "", one.title), make("p", "", line("Before, build", one.baseline, one.phone)),
        make("p", "", line("After, build", one.candidate, one.phone)), verdict, stop);
      card.append(box);
    }
    $("growth-content").append(card);
  }

  /* Feedback from the phone is the user's choice, off until it is switched on here. */
  function phoneCard(data) {
    $("growth-phone")?.remove();
    if (!data.feedback) return;
    const card = make("section", "thing-card");
    card.id = "growth-phone";
    const head = make("div", "growth-head");
    const flip = make("button", "idea", data.feedback.on ? "On" : "Off");
    flip.type = "button";
    flip.setAttribute("role", "switch");
    flip.setAttribute("aria-checked", String(data.feedback.on));
    flip.setAttribute("aria-label", "Feedback from your phone");
    flip.onclick = () => request("feedback", !data.feedback.on);
    head.append(make("h3", "", "Feedback from your phone"), flip);
    card.append(head, make("p", "", data.feedback.on ?
      "Under an answer on your phone you can tap “Too slow”, “Misheard me”, “Wrong voice” or “Answer was cut off”. " +
      "Jarvis keeps the tag and which kind of answer it was, never the words. " + plural(data.feedback.tags, "tag", "tags") +
      " kept. Switching this off forgets them." :
      "Off. On: under an answer on your phone you can say what was wrong with it. Only the tag and the kind of answer are kept, on this PC."));
    $("growth-content").append(card);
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
      $("growth-status").classList.remove("ink-reviewing");
      $("growth-status").textContent = "Paused in Private.";
      return;
    }
    if (!data.enabled) clear();
    toggle.hidden = false;
    toggle.setAttribute("aria-checked", String(data.enabled));
    toggle.textContent = data.enabled ? "On" : "Off";
    if (!data.enabled) {
      $("growth-status").classList.remove("ink-reviewing");
      $("growth-status").textContent = "Off. Turn on to check the talk log locally.";
      return;
    }
    shown = data;
    $("growth-review").hidden = !data.review;
    if (data.review) {
      reviewTop(data);
      briefing(data);
      reviewCards(data);
    } else $("growth-status").textContent = "Watching locally";
    $("growth-content").hidden = false;
    budget = data.budget;
    $("growth-money").replaceChildren(allowance("Today", budget.today, budget.daily),
      allowance("This month", budget.month, budget.monthly));
    $("growth-cost").textContent = budget.unknown ? "Unknown cost. Paid work is blocked." :
      "Checking the talk log is free. Growth has its own limits.";
    $("growth-count").textContent = "3+ cases this week or a saved idea";
    const list = $("growth-list");
    const first = data.ideas.find(item => item.finding);
    const others = data.ideas.filter(item => item !== first);
    list.replaceChildren(...(first ? [idea(first, true)] : []), ...others.slice(0, first ? 2 : 3).map(item => idea(item)));
    if (!data.ideas.length) list.append(make("p", "", "No recurring problems to review yet. " +
      "An issue shows here once it happened three times in a week."));
    const more = others.slice(first ? 2 : 3);
    if (more.length) {
      const rest = make("details");
      rest.append(make("summary", "", "More ideas (" + more.length + ")"), ...more.map(item => idea(item)));
      list.append(rest);
    }
    report(data);
    compareCard(data);
    phoneCard(data);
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
      if (!data) {
        $("growth-error").textContent = "Growth didn't load. Open it again to try again.";
        return;
      }
      if (data.error) {
        $("growth-error").textContent = data.error;
        return;
      }
      if (action === "add") $("growth-wish").value = "";
      if (action === "limits") edit(false);
      const reviewing = busy(shown?.review?.progress) || action === "review_now";
      render(data);
      if (reviewing && !busy(data.review?.progress) || action === "toggle" || action === "review_auto") {
        const progress = data.review?.progress;
        const ended = {done:"Review finished.", incomplete:"Review finished with gaps.", stopped:"Review stopped."};
        said(action === "review_stop" && !busy(progress) ? "Review request cancelled." :
          progress?.why || (reviewing ? ended[progress?.outcome] : "") || "");
        document.dispatchEvent(new Event("growth-updated"));
      }
    } catch {
      if (id === generation) $("growth-error").textContent = "Couldn’t refresh Growth. Reopen it to try again.";
    } finally {
      if (id === generation && active() && budget) {
        timer = busy(shown?.review?.progress) ? setTimeout(() => pollReview(id), 1000) : setTimeout(refresh, 60000);
      }
    }
  }

  function refresh() {
    if (!active() || state?.private) return clear();
    if (document.activeElement.closest("#growth-list, #growth-limits, #growth-models, #growth-compare, #growth-cards, #growth-brief") || !$("growth-brief").hidden || $("growth").querySelector("details[open]") ||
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
  $("growth-review-now").onclick = () => { said("A review was asked for. It waits for a quiet moment."); request("review_now"); };
  $("growth-pause").onclick = () => {
    const review = shown?.review;
    if (!review) return;
    if (review.stage !== "idle" || review.progress?.queued) request("review_stop");
    else request("review_auto", !review.auto);
  };
  $("growth-auto").onclick = () => request("review_auto", true);
  $("growth-undo").onclick = async () => {
    await request("restore", undo);
    $("growth-undo").hidden = true;
    said("It is back in the list.");
  };
  $("growth-models-keys").onclick = () => openModels();
  $("growth-brief-copy").onclick = async () => said(await window.pywebview.api.copy_text($("growth-brief-text").textContent) ? "Copied." : "Windows didn’t let Jarvis use the clipboard.");
  $("growth-brief-close").onclick = () => { $("growth-brief").hidden = true; };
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
