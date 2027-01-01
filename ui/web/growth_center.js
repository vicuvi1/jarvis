/* The Growth room's four places: Overview, Activity, Versions, Connections. Everything shown is what the PC
   worked out (plugins/growth/center.py); the page adds nothing, sends nothing and only ever writes text nodes.
   A button that can't be used says why. Nothing is shown as done before the PC answered. */
(() => {
  const room = $("growth");
  const api = (action, value = null) => window.pywebview.api.growth(action, value);
  const dollars = micro => "$" + (micro / 1e6).toFixed(micro && micro < 10000 ? 4 : 2);
  const clock = ts => ts ? new Date(ts * 1000).toLocaleString([], {weekday: "short", hour: "2-digit", minute: "2-digit"}) : "";
  const span = ms => ms < 1000 ? ms + " ms" : ms < 90000 ? Math.round(ms / 1000) + " s" : Math.round(ms / 60000) + " min";
  const secs = ms => ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(2) + " s";
  const CHECKS = {code: "Code", ui: "Interface", ai: "AI reviewer"};
  const ENDED = {done: "Finished", no_change: "Finished, nothing new", incomplete: "Finished, but not everything was checked",
    awaiting_approval: "Waiting for your decision", deferred: "Put off"};
  const many = (n, one, more) => n + " " + (n === 1 ? one : more);
  const word = text => String(text || "").replaceAll("_", " ");
  const QUOTAS = ["tokens_day", "requests_day", "busy_secs", "retries"];
  const PLACES = ["overview", "activity", "versions", "connections"];
  let tab = "overview", revision = null, cursor = "", newest = 0;

  function row(title, ...lines) {
    const box = make("div", "growth-row");
    box.append(make("strong", "", title), ...lines.filter(Boolean).map(line => typeof line === "string" ? make("span", "", line) : line));
    return box;
  }

  function button(label, run, why = "") {
    const made = make("button", "idea", label);
    made.type = "button";
    if (why) {
      made.setAttribute("aria-disabled", "true");
      made.title = why;
    }
    made.onclick = () => why ? say(why) : run();
    return made;
  }

  const say = text => { $("growth-said").textContent = text; };
  const lines = (...texts) => texts.filter(Boolean).map(text => make("p", "", text));

  /* One request; an answer that is an error is said, never drawn. Commands carry their own id, so a
     double click does it once, and the revision they were made under. */
  async function ask(action, value = null, command = false) {
    if (!window.pywebview?.api?.growth || state?.private) return null;
    if (command) value = {...(value || {}), operation_id: crypto.randomUUID(), ...(revision == null ? {} : {expected_revision: revision})};
    try {
      const data = await api(action, value);
      if (!data) {
        $("growth-error").textContent = $("growth-error").textContent || "Growth didn't load. Open it again to try again.";
        return null;
      }
      if (data.error) {
        $("growth-error").textContent = data.error;
        if (data.conflict) show(tab);
        return null;
      }
      $("growth-error").textContent = "";
      return data.private ? null : data;
    } catch {
      $("growth-error").textContent = "Couldn’t reach Growth. Reopen it to try again.";
      return null;
    }
  }

  function show(name) {
    tab = name;
    room.dataset.tab = name;
    for (const one of $("growth-tabs").children) one.setAttribute("aria-selected", String(one.dataset.growthTab === name));
    for (const pane of ["activity", "versions", "connections"]) $("growth-" + pane).hidden = pane !== name;
    ({overview, activity, versions, connections})[name]();
  }

  /* Overview */

  let drawId = 0;
  document.addEventListener("growth-updated", () => { if (tab === "overview") overview(); });
  async function overview() {
    const id = ++drawId;
    const data = await ask("overview");
    if (id !== drawId || state?.private) return;
    if (!data?.modes) {
      $("growth-error").textContent = $("growth-error").textContent || "Growth didn't load. Open it again to try again.";
      return;
    }
    revision = data.policy_revision;
    $("growth-tabs").hidden = $("growth-over").hidden = false;
    drawVoice(data);
    drawOverview(data);
  }

  function drawVoice(data) {
    const routes = data.voice_routes || [];
    const insights = $("growth-voice-insights");
    insights.hidden = false;
    const names = {instant:"Instant commands", confirm:"Confirmations", model:"AI replies", "model+tools":"AI with tools"};
    const slow = routes.find(route => route.n && route.largest);
    insights.querySelector("summary").textContent = slow ?
      "Voice · " + (names[slow.route] || slow.route) + " · " + secs(slow.median) + " median" : "Voice response time";
    const health = data.voice_health, trial = data.voice_trial;
    const checks = [];
    if (health?.samples) {
      checks.push(row("End of speech to speaker output", secs(health.median) + " median · " +
        (health.p95 == null ? "the slowest 1 in 20 needs 20 replies" : "19 of 20 within " + secs(health.p95)),
        health.samples + " timed replies from up to 200 saved voice turns this week. Interruptions excluded."));
    }
    if (health?.findings?.length) checks.push(row("Recurring problems", ...health.findings));
    const clause = trial?.rule === "speech_first_clause";
    if (trial) checks.push(row((clause ? "First clause" : "Edge voice speed") + " · " + trial.status, trial.group ?
      trial.group.join(" · ").replace(/^/, "Build ") + (clause ? " · first text to device" : " · speech synthesis to device") : "",
      trial.before != null ? "Before " + secs(trial.before) + " · After " +
      (trial.after == null ? "waiting" : secs(trial.after)) + " · " + trial.n + "/20 matching replies" : "",
      ["watching", "kept", "rolled back"].includes(trial.status) || trial.status.startsWith("Stopped") ? "" :
        "The change stays on without a comparison. Undo it below if replies feel slower."));
    $("growth-voice-health").replaceChildren(...checks);
    if (health?.findings?.length) insights.querySelector("summary").textContent += " · " +
      many(health.findings.length, "recurring problem", "recurring problems");
    $("growth-voice-routes").replaceChildren(
      make("p", "", routes.length ? "Up to 100 recent saved voice and push-to-talk turns. Each stage shows its own median." :
        "No saved voice turns yet. Try a spoken command and a question to compare them here."),
      ...routes.map(route => {
        const box = row(names[route.route] || route.route, route.n ?
          secs(route.median) + " median · " + route.n + " timed · " + route.to_speakers + " measured to speaker output" :
          "No complete timings yet", route.cancelled + " interrupted · " + route.failed + " failed · " + route.fallbacks + " fallbacks");
        for (const part of route.parts) {
          const line = make("div", "growth-stage");
          const meter = make("meter");
          meter.max = Math.max(1, route.largest.ms);
          meter.value = part.ms;
          meter.setAttribute("aria-hidden", "true");
          line.append(make("span", "", part.label), meter, make("strong", "", part.ms + " ms"));
          box.append(line);
        }
        if (route.n >= 3 && route.largest?.n >= 3 && route.largest.ms > (route.unknown_ms || 0)) {
          const advice = {
            "waiting for the end of your sentence": "Try push-to-talk for short requests. Release the key as soon as you finish.",
            "recognising your words": "Compare speech recognition models using the same phrase and microphone.",
            "waiting for the model's text": "Compare a faster model on the same question in Models & API keys.",
            "using tools": "Check the slowest tool in Activity before changing the voice.",
            "waiting for a whole phrase": "Try first-clause speech so Jarvis can start with a shorter phrase.",
            "making the voice": "Compare local and online speech with the same sentence.",
            "sending it to the speakers": "Compare the same reply on wired and Bluetooth audio."
          }[route.largest.label];
          if (advice) box.append(make("p", "growth-advice", advice));
        }
        if (route.unknown_ms) box.append(make("span", "", span(route.unknown_ms) + " without a stage breakdown"));
        return box;
      }));
    $("growth-voice-tune").onclick = () => $("growth-speed")?.click();
    const copy = $("growth-voice-copy");
    copy.hidden = !health?.samples && !routes.length && !health?.findings?.length;
    copy.onclick = async () => {
      if (state?.private || copy.hidden) return;
      const report = ["Jarvis voice performance", "Investigate the longest measured delay. Keep the configured providers and privacy settings."];
      if (health?.samples) report.push("Speech end to useful device output over seven days · " +
        health.samples + " replies · median " + health.median + " ms" + (health.p95 == null ? "" : " · p95 " + health.p95 + " ms"));
      report.push(...(health?.findings || []), "Recent voice and push-to-talk turns by route");
      for (const route of routes) {
        if (!Object.hasOwn(names, route.route)) continue;
        report.push(names[route.route] + " · " + route.n + " timed · " + route.failed + " failed · " + route.fallbacks + " fallbacks");
        for (const part of route.parts) report.push("  " + part.label + " · median " + part.ms + " ms across " + part.n + " samples");
        if (route.unknown_ms) report.push("  Unattributed · median " + route.unknown_ms + " ms");
      }
      report.push("Reproduce with matched requests. Compare median and p95 before and after, including failed and interrupted turns separately.");
      let copied = false;
      try { copied = await window.pywebview.api.copy_text(report.join("\n")); } catch { /* clipboard unavailable */ }
      $("growth-voice-copied").textContent = copied ? "Copied timings and counts. No transcripts or keys included." : "Couldn’t copy the report. Try again.";
    };
    const pulseEl = $("growth-pulse");
    if (!data.pulse) pulseEl?.replaceChildren();
    if (pulseEl && data.pulse) {
      const p = data.pulse;
      const enough = n => n >= 20 ? n + " measured" : (n || 0) + " of the 20 needed";
      const card = (val, label) => {
        const box = make("div", "growth-pulse-card");
        box.append(make("strong", "", val), make("span", "", label));
        return box;
      };
      pulseEl.replaceChildren(
        card(p.understood_pct == null ? "—" : p.understood_pct + "%", "Of the answers you rated, rated good"),
        card(p.median_answer_ms == null ? "—" : secs(p.median_answer_ms), "Half of the answers came within this"),
        card(p.clean_interrupts_pct == null ? "—" : p.clean_interrupts_pct + "%", "Of your interruptions, Jarvis was quiet within 0.4 s"),
        card(p.p95_voice_ms == null ? "—" : secs(p.p95_voice_ms), "19 of 20 spoken questions answered within this · " + enough(p.voice_samples)),
        card(p.p95_interrupt_ms == null ? "—" : secs(p.p95_interrupt_ms), "19 of 20 interruptions quiet within this · " + enough(p.interrupt_samples)),
        card(String(p.echo_caught || 0), "Times Jarvis heard itself and ignored it"),
      );
    }
  }

  function drawOverview(data) {
    const learnedEl = $("growth-learned");
    if (learnedEl) {
      const proposals = data.proposals || [];
      const learned = data.learned || [];
      learnedEl.hidden = !proposals.length && !learned.length;
      if (!learnedEl.hidden) {
        const items = [];
        for (const prop of proposals) {
          const guard = prop.kind === "first_clause" ?
            "Growth compares the next 20 matching replies and restores whole replies if median delay rises by at least 30% and 200 ms within a week." :
            prop.kind === "voice_speed" ?
            "With 20 matching Edge replies before and after, Growth restores the old rate if voice delay rises by at least 30% and 200 ms within a week." : "";
          const choices = make("div", "growth-choices");
          choices.append(button("Apply", async () => {
            if (await ask("apply_learning", {rule: prop}, true)) { say("Applied: " + prop.title); overview(); }
          }), button("Never suggest", async () => {
            if (await ask("refuse_learning", {id: prop.id}, true)) { say("Won’t be suggested again: " + prop.title); overview(); }
          }));
          items.push(row(prop.title, prop.reason, guard, choices));
        }
        for (const rule of learned) {
          items.push(row("Switched on · " + rule.title, clock(rule.applied_at), button("Undo", async () => {
            if (await ask("undo_learning", {id: rule.id}, true)) { say("Undone: " + rule.title); overview(); }
          })));
        }
        learnedEl.replaceChildren(make("h3", "", "Small changes you can try"), ...items);
      }
    }
    const news = data.since_seen.items;
    newest = news.length ? news[0].id : 0;
    $("growth-seen").hidden = !news.length;
    const quiet = "Nothing new since you last looked." + (data.last ? " Last review " + clock(data.last.ended) + "." : " No review has finished yet.") +
      (data.next_due ? " Next check " + clock(data.next_due) + "." : "") + (data.blocks.length ? " Waiting: " + data.blocks.join(" ") : "");
    $("growth-news").replaceChildren(...(news.length ? news.map(one => row(ENDED[one.kind] || word(one.kind), one.words, clock(one.utc))) : [make("p", "", quiet)]),
      ...(news.length ? [make("p", "", data.morning.words)] : []));
    const alerts = [data.paid_frozen, data.frozen, data.unsettled.length ? many(data.unsettled.length, "request has", "requests have") +
      " an unknown cost. Paid work waits until you say what it cost, in Activity." : "", data.stopped ? "Growth is stopped. Nothing new starts until you choose Go on." : ""];
    $("growth-alert").textContent = alerts.filter(Boolean).join(" ");
    $("growth-stop").textContent = data.stopped ? "Go on" : "Stop now";
    $("growth-stop").onclick = async () => { if (await ask(data.stopped ? "go_on" : "stop", null, true)) overview(); };
    $("growth-modes").replaceChildren(...data.modes.map(mode => {
      const made = button(mode.title, async () => {
        if (mode.name === "auto" && !confirm("Auto switches a change on by itself when your rule fits. It only watches for the first seven days. Switch it on?")) return;
        if (await ask("mode", {name: mode.name, confirmed: mode.name === "auto"}, true)) { say(mode.title + " is on."); overview(); }
      }, mode.missing.length ? mode.title + " is not available yet. " + mode.missing.join(" ") : "");
      made.setAttribute("role", "radio");
      made.setAttribute("aria-checked", String(mode.on));
      made.onfocus = made.onmouseenter = () => { $("growth-mode-why").textContent = mode.about + (mode.missing.length ? " Not available yet: " + mode.missing.join(" ") : ""); };
      return made;
    }));
    const next = data.modes.find(mode => mode.missing.length);
    $("growth-mode-waits").replaceChildren(...(next ? lines(next.title + " waits for:", ...next.missing) : []));
    $("growth-tested").textContent = data.tested.words + ".";
    $("growth-tested-why").textContent = data.tested.screens < data.tested.screens_all ? "Screens not tested: " +
      (data.tested.why || "the last review looked at only a part.") : "";
    drawAreas(data.matrix);
    drawAlive(data);
    const parts = data.coverage.sources.map(part => (CHECKS[part.source] || part.source) + ": " + ["checked", "reused", "build", "skipped", "incomplete", "failed"]
      .filter(kind => part[kind]).map(kind => part[kind] + " " + ({checked: "checked now", reused: "reused", build: "from the build", skipped: "skipped",
        incomplete: "not finished", failed: "failed"})[kind]).join(", "));
    $("growth-covered").textContent = !data.last ? "" : (data.coverage.whole ? "The last review looked at everything it should. " :
      "The last review could not look at everything. ") + parts.filter(part => !part.endsWith(": ")).join(" · ");
    const total = data.totals;
    $("growth-line-text").textContent = "This month: " + (total.attempts ? many(total.attempts, "request", "requests") + " to a model, tokens reported by " +
      total.reported + " of " + total.attempts + " (" + total.tokens.toLocaleString() + ")" : "no request to a model") + " · " + dollars(total.cash_microusd) +
      " charged" + (total.unresolved_microusd ? " · " + dollars(total.unresolved_microusd) + " unknown" : "") +
      (total.legacy.rows ? " · " + many(total.legacy.rows, "older row", "older rows") + " without token counts" : "") + ".";
  }

  /* A state is always said in words (row.words), never by a colour alone. */
  function drawAreas(matrix) {
    $("growth-areas-words").textContent = "Areas: " + matrix.words;
    $("growth-areas-rows").replaceChildren(...matrix.rows.map(area => row(area.title, area.words +
      (area.last_run ? " · last looked " + clock(area.last_run) : "") + (area.overdue ? " · due now" : area.next ? " · next " + clock(area.next) : ""))));
    $("growth-noisy").replaceChildren(...lines(...matrix.noisy.filter(rule => rule.noisy).map(rule => "Noisy rule " + rule.rule + ": " + rule.why)));
  }

  /* Is the minute timer alive, which source is watched, and what really starts next. */
  function drawAlive(data) {
    const source = data.source, next = data.next_job;
    const watched = !source.files ? "No source folder: the installed app." : many(source.files, "file", "files") +
      (source.unknown ? ", could not be read whole." : ", fingerprint " + source.observed + "…; " +
        (source.waiting ? "changed since " + clock(source.since) + ", waiting to be reviewed." : "as last reviewed."));
    $("growth-alive").replaceChildren(make("strong", "", "Running"), ...lines(
      "Last sign of life of the minute timer: " + (data.heartbeat ? clock(data.heartbeat) : "not yet") + ".",
      "Source watched: " + watched,
      next.at ? "Next: " + word(next.type) + " at " + clock(next.at) + (next.why ? " · " + next.why : "") + "." :
        "Nothing is planned to start. " + (next.why ? "Reason: " + next.why + "." : "")));
  }

  async function day() {
    const data = await ask("schedule");
    if (!data?.day) return;
    $("growth-day").replaceChildren(...data.day.map(one => make("p", "", (one.at ? clock(one.at) + " · " : "") + word(one.type) + " · " + one.why)),
      ...data.held.map(one => make("p", "", "Waiting · " + word(one.type) + " · " + one.why)),
      make("p", "", data.review.auto ? "Reviews: next " + clock(data.review.due) + (data.review.waiting ? " · " + data.review.waiting : "") + "." :
        "Reviews by themselves are off."));
  }

  /* Activity */

  function receipt(data) {
    const box = make("div", "growth-receipt");
    if (data.snapshot && !data.snapshot.outcome) box.dataset.live = data.snapshot.run_id;
    const list = make("ol");
    for (const event of data.events) {
      const more = Object.entries(event.payload).filter(([key]) => !["add", "tell"].includes(key)).map(([key, value]) => word(key) + " " + word(value)).join(", ");
      list.append(make("li", "", event.words + " · +" + span(event.elapsed_ms) + (more ? " · " + more : "")));
    }
    box.append(list, ...data.attempts.map(one => make("p", "", one.runner === "local-rules" ? "Local checks · no model · $0" :
      one.role.replaceAll("_", " ") + " · " + one.account + " · " + (one.model || one.requested_model) + " · " + one.state +
      " · tokens " + (one.known_tokens == null ? "not reported" : one.known_tokens.toLocaleString()) + " · " +
      (one.state === "unknown" ? dollars(one.held) + " held, cost unknown" : one.cash == null ? "no charge known" : dollars(one.cash) + " (" + one.charge_source + ")"))),
      ...data.attempts.filter(one => one.state === "unknown").map(one => button("Say what it cost", async () => {
        const typed = prompt("What did the service charge for this request, in dollars? Enter 0 if its bill shows nothing.");
        if (typed === null || typed.trim() === "" || Number.isNaN(Number(typed))) return;
        if (await ask("settle_attempt", {id: one.attempt_id, dollars: Number(typed)}, true)) activity();
      })),
      ...(data.missing_ranges.length ? [make("p", "", "Steps missing from this receipt: " + data.missing_ranges.join(", "))] : []));
    return box;
  }

  function run(item) {
    const ended = item.outcome || item.state;
    const head = make("button", "growth-open");
    head.type = "button";
    head.setAttribute("aria-expanded", "false");
    const mark = make("span", "growth-state", (ENDED[ended] || word(ended)) + (item.why ? " · " + item.why : ""));
    mark.dataset.state = ["failed", "interrupted", "blocked", "rejected"].includes(ended) ? "bad" : ["incomplete", "deferred", "cancelled", "expired"].includes(ended) ? "warn" : "ok";
    head.append(make("strong", "", clock(item.requested) + " · " + word(item.kind) + (item.area && item.area !== "all" ? " (" + item.area + ")" : "") + " · build " + item.build), mark,
      make("span", "", "Worked " + span(item.active_ms) + " · waited " + span(item.queued_ms + item.blocked_ms + item.paused_ms) + " · elapsed " + span(item.elapsed_ms) +
        (item.unknown_ms ? " · " + span(item.unknown_ms) + " unknown" : "") + " · " + (item.cost.attempts ? many(item.cost.attempts, "request", "requests") + ", " +
        (item.cost.reported ? item.cost.tokens.toLocaleString() + " tokens (" + item.cost.reported + "/" + item.cost.attempts + " reported)" : "tokens unreported") +
        " · " + dollars(item.cost.cash_microusd) + (item.cost.unresolved_microusd ? " + " + dollars(item.cost.unresolved_microusd) + " unknown" : "") : "no model")));
    const box = make("div", "growth-row");
    box.append(head);
    head.onclick = async () => {
      const open = box.querySelector(".growth-receipt");
      if (open) { open.remove(); head.setAttribute("aria-expanded", "false"); return; }
      const data = await ask("receipt", {run_id: item.run_id});
      if (data && !state?.private && box.isConnected && !box.querySelector(".growth-receipt")) {
        box.append(receipt(data));
        head.setAttribute("aria-expanded", "true");
      }
    };
    return box;
  }

  let pageId = 0, paged = false, polling = false;
  async function activity(more = false) {
    const id = ++pageId;
    const filters = $("growth-paid").value ? {paid: $("growth-paid").value} : {};
    const data = await ask("runs", {cursor: more ? cursor : "", range: $("growth-range").value, filters});
    if (!data?.items || id !== pageId || tab !== "activity" || state?.private) return;
    paged = more;
    const working = data.items.filter(item => !item.outcome && !item.finished);
    $("growth-live").textContent = working.length ? "In progress · " + working.map(item =>
      word(item.kind) + " · " + word(item.state)).join(" / ") : "";
    cursor = data.next_cursor;
    $("growth-more-runs").hidden = !cursor;
    const drawn = data.items.map(run);
    if (more) $("growth-runs").append(...drawn);
    else $("growth-runs").replaceChildren(...(drawn.length ? drawn : [make("p", "", "No runs in this range yet. A review writes its receipt here when it ends.")]));
    $("growth-reported").textContent = data.reporting_coverage.attempts ? "Token counts reported by " + data.reporting_coverage.reported + " of " +
      many(data.reporting_coverage.attempts, "request", "requests") + " in this range." : "No request went to a model in this range.";
  }

  // Leave expanded receipts, older pages and keyboard focus undisturbed.
  setInterval(async () => {
    if (polling || document.hidden || state?.private || !document.body.classList.contains("at-growth")) return;
    polling = true;
    try {
      const live = $("growth-runs").querySelector(".growth-receipt[data-live]");
      if (tab === "activity" && live && !live.contains(document.activeElement)) {
        const data = await ask("receipt", {run_id: live.dataset.live});
        if (data?.snapshot && tab === "activity" && !state?.private && live.isConnected && !live.contains(document.activeElement)) {
          const updated = run({...data.snapshot, cost: data.cost});
          const head = live.previousElementSibling;
          head.replaceChildren(...updated.firstElementChild.childNodes);
          live.replaceWith(receipt(data));
          if (data.snapshot.outcome) $("growth-live").textContent = word(data.snapshot.kind) + " · " + word(data.snapshot.outcome);
        }
      } else if (tab === "activity" && !paged && !$("growth-runs").querySelector(".growth-receipt") &&
          !$("growth-runs").contains(document.activeElement) && !$("growth-csv").textContent) await activity();
      else if (tab === "overview" && $("growth-voice-insights").open) {
        const id = drawId;
        const data = await ask("voice_status");
        if (data?.voice_routes && id === drawId && tab === "overview" && !state?.private) drawVoice(data);
      }
    } finally { polling = false; }
  }, 5000);

  /* Versions */

  function drawVersions(data) {
    $("growth-running").textContent = "Running now: build " + data.running + (data.active ? " with a spacing change" + (data.active.pending ? " (health check pending)" : "") : "") + ".";
    const good = data.pinned.last_good;
    $("growth-good").textContent = "Last known good: " + (good.kind === "official" ? "build " + (good.version || good.base) : (good.summary || "a spacing change")) + ".";
    const select = $("growth-token"), kept = select.value;
    select.replaceChildren(...Object.entries(data.tokens).map(([name, token]) => {
      const option = make("option", "", word(name.replace("growth-", "").replaceAll("-", " ")) + " (now " + token.now + ", " + token.low + "–" + token.high + ")");
      option.value = name;
      return option;
    }));
    if (kept) select.value = kept;
    const token = data.tokens[select.value];
    $("growth-px").min = token.low;
    $("growth-px").max = token.high;
    if (!$("growth-px").value) $("growth-px").value = token.now;
    select.onchange = () => { const one = data.tokens[select.value]; $("growth-px").min = one.low; $("growth-px").max = one.high; $("growth-px").value = one.now; };
    $("growth-pack-undo").hidden = !data.undo;
    $("growth-pack-undo").title = data.undo ? "Back to: " + (data.undo.to ? "the change before" : "Jarvis as installed") + ". " + data.undo.data : "";
    $("growth-records").replaceChildren(...(data.records.length ? data.records.map(one => row(clock(one.ts) + " · " + one.kind,
      one.summary || one.revert_reason || "", one.reason || "", (one.verified_at ? "Verified " + clock(one.verified_at) : one.reverted_at ? "Undone " + clock(one.reverted_at) :
        one.activated_at ? "Switched on " + clock(one.activated_at) + ", not verified" : one.staged_at ? "Staged " + clock(one.staged_at) : ""))) :
      [make("p", "", "Nothing has been changed by Growth. Updates of Jarvis itself are in the Updates panel.")]));
    const seen = new Set();  /* every step of a change is a row of its own: the newest row stands for the change */
    drawDiff(data.records.filter(one => one.kind === "pack" && !seen.has(one.artifact_digest) && seen.add(one.artifact_digest)));
    window.growthRoom.candidates(data);
  }

  /* Any two spacing changes side by side. The history keeps each one's summary, not its numbers. */
  function drawDiff(packs) {
    $("growth-diff").hidden = packs.length < 2;
    if (packs.length < 2) return;
    const first = $("growth-diff-a"), second = $("growth-diff-b"), kept = [first.value, second.value];
    for (const select of [first, second]) {
      select.replaceChildren(...packs.map(one => {
        const option = make("option", "", clock(one.ts) + " · " + (one.summary || "a spacing change"));
        option.value = one.id;
        return option;
      }));
    }
    first.value = packs.some(one => String(one.id) === kept[0]) ? kept[0] : packs[1].id;
    second.value = packs.some(one => String(one.id) === kept[1]) ? kept[1] : packs[0].id;
    const sides = () => {
      const chosen = [first, second].map(select => packs.find(one => String(one.id) === select.value)).sort((a, b) => a.ts - b.ts);
      $("growth-diff-sides").replaceChildren(...chosen.map((one, at) => row(at ? "Later" : "Earlier", clock(one.ts),
        ...(one.summary || "No summary was kept.").split("; "))));
    };
    first.onchange = second.onchange = sides;
    sides();
  }

  async function versions() {
    const data = await ask("versions");
    if (data?.tokens) drawVersions(data);
  }

  function wear(pack) {
    for (const name of ["--growth-card-pad", "--growth-card-gap", "--growth-section-gap", "--growth-choice-gap"]) document.documentElement.style.removeProperty(name);
    for (const [name, value] of Object.entries(pack?.css || {})) document.documentElement.style.setProperty(name, value);
  }

  /* The page says it shows exactly this pack and still works: only then is the change verified. */
  async function confirmPack(pack, afterUndo = false) {
    wear(pack);
    if (!pack?.pending) return true;
    const first = Object.entries(pack.css)[0];
    const rendered = getComputedStyle(document.documentElement).getPropertyValue(first[0]).trim() === first[1];
    const data = await ask("pack_running", {digest: pack.digest, rendered, health: Boolean($("growth-review-now")), recovery: Boolean($("growth-pack-undo")), after_undo: afterUndo}, true);
    return Boolean(data?.verified);
  }

  /* Connections */

  function drawConnections(data) {
    $("growth-accounts").replaceChildren(...(data.accounts.filter(one => one.runner === "api").map(one => row(one.title,
      (one.inference === "this_pc" ? "Runs on this PC" : "Sends data to the provider") + " · " + (one.signed_in ? "key saved" : "no key") + " · " + one.price_class +
      (one.price_fetched ? " · price list from " + clock(one.price_fetched) : one.inference === "this_pc" ? "" : " · no price list fetched")))));
    $("growth-detect-said").textContent = data.detected_at ? "Looked " + clock(data.detected_at) + (data.detect_old ? " (a while ago: choose Detect to look again)" : "") +
      ". Only version and help text were asked for; no prompt was sent." : "Detect only asks each tool for its version and help text. No prompt is sent.";
    $("growth-tools").replaceChildren(...(data.tools.length ? data.tools.map(tool => row(tool.title + " · " + word(tool.state) + (tool.version ? " · " + tool.version : ""),
      tool.state === "missing" ? "Not found on this PC." : tool.wording, tool.state === "missing" ? "" : "Hand-off only: " + tool.why_handoff,
      ...(tool.blockers || []).map(String), tool.disabled ? button("Allow again", async () => { const made = await ask("adapter_enable", {name: tool.name}, true); if (made) drawConnections(made); }) : null)) :
      [make("p", "", "Not looked for yet.")]));
    drawNeeds(data);
    drawProfile(data.assignments.profile);
    $("growth-notes").replaceChildren(...lines(...data.assignments.notes));
    $("growth-who").replaceChildren(...data.assignments.roles.map(role => drawRole(role, data.accounts)));
    $("growth-folders").replaceChildren(...(data.sources.length ? data.sources.filter(one => one.state !== "revoked").map(one => row(one.alias + " · " + one.state,
      one.path, many(one.included, "file", "files") + " read at the last look" + (Object.keys(one.excluded).length ? " · left out: " +
        Object.entries(one.excluded).map(([why, count]) => count + " " + word(why)).join(", ") : ""),
      button(one.share ? "Excerpts may leave this PC: on" : "Excerpts may leave this PC: off", async () => { const made = await ask("source_share", {id: one.id, on: !one.share}, true); if (made) drawConnections(made); }),
      button("Remove", async () => { const made = await ask("source_revoke", {id: one.id}, true); if (made) drawConnections(made); }))) :
      [make("p", "", "No folder yet. Growth reads only Jarvis’s own code.")]));
    $("growth-watch").setAttribute("aria-checked", String(data.watchlist.on));
    $("growth-watch").textContent = data.watchlist.on ? "On" : "Off";
    $("growth-watched").replaceChildren(...data.watchlist.entries.map(one => row(one.repo + " · " + word(one.state), "Compared with: " + one.feature,
      one.newest ? one.newest.tag + " · license " + (one.newest.license || "unknown") + (one.newest.attribution === "link_only" ? " · link only, no reuse" : "") + " · " + one.newest.title : (one.why || "Not checked yet."),
      one.checked ? "Checked " + clock(one.checked) : "", button("Check now", async () => { const made = await ask("watch_check", {id: one.id}, true); if (made) drawConnections(made); },
        data.watchlist.on ? "" : "The watchlist is off. Switch it on first."),
      button("Remove", async () => { const made = await ask("watch_remove", {id: one.id}, true); if (made) drawConnections(made); }))));
  }

  /* What a candidate needs before one can be made: a closed-off place to try it, and a worker. */
  function drawNeeds(data) {
    const place = data.backend, worker = data.worker;
    $("growth-needs").replaceChildren(
      row("A place to try a change", !place.verified ? "Not found: " + (place.why || "no reason given.") :
        place.kind === "browser" ? "A browser on this PC, for stylesheets only." : "Docker on this PC, without network (" + place.kind + ")."),
      row("A worker", worker.ready ? "Ready: " + worker.model + "." : (worker.model ? worker.model + ": " : "") + (worker.why || "None is chosen.")),
      row("Image for Python candidates", data.workshop_image || "None is set."));
    if (document.activeElement !== $("growth-image-name")) $("growth-image-name").value = data.workshop_image;
  }

  function drawProfile(profile) {
    $("growth-profile").textContent = profile.title + " · at most " + dollars(profile.limits.run) + " a run, " + dollars(profile.limits.day) + " a day, " + dollars(profile.limits.month) + " a month";
    $("growth-profile-name").value = profile.name;
    $("growth-profile-subscription").checked = profile.subscription;
    $("growth-profile-zero").checked = profile.zero_price;
    $("growth-economy").hidden = profile.name !== "economy";
    for (const period of ["run", "day", "month"]) $("growth-limit-" + period).value = profile.limits[period] / 1e6;
    for (const name of QUOTAS) $("growth-limit-" + name).value = profile.quotas[name] ?? "";
  }

  /* One role: its routes in the order they are tried. Every change sends the whole choice again, with what
     was saved for the fields this page doesn't edit, and each route's mark from the moment it was chosen. */
  function drawRole(role, accounts) {
    const out = make("span", "");
    const why = button("Why this route?", async () => {
      const made = await ask("route_preview", {role: role.role});
      if (made) out.textContent = "Would use: " + (made.chosen === "rules" ? "the local checks" : made.chosen === "handoff" ? "a hand-off for you" : made.chosen) +
        (made.fallback_reason ? " (" + made.fallback_reason + ")" : "") + ". " + made.decisions.map(one => one.route.split("|").slice(0, 2).join(" ") + ": " + one.why).join(" ") + " Nothing was sent.";
    });
    const marks = {};
    for (const route of role.routes) marks[route.id] = route.mark || role.marks?.[route.id];
    const unmarked = role.routes.find(route => route.id !== "rules" && !marks[route.id]);
    const blocked = unmarked ? "This list can’t be changed here: the PC did not send the saved mark of " + unmarked.title + "." : "";
    const save = async (order, told) => {
      const value = {routes: order, marks: Object.fromEntries(order.filter(id => id !== "rules").map(id => [id, marks[id]])),
        max_context: role.max_context, data_classes: role.data_classes, budget: role.budget, quotas: role.quotas};
      const made = await ask("assign", {role: role.role, value}, true);
      if (made) { say(told); drawConnections(made); }
    };
    const order = role.routes.map(route => route.id);
    const moved = (at, to) => { const next = [...order]; next.splice(to, 0, ...next.splice(at, 1)); return next; };
    const list = make("ol", "growth-routes");
    role.routes.forEach((route, at) => {
      const item = make("li", "", (at + 1) + ". " + route.title + (route.where === "this_pc" ? " · on this PC" : route.where ? " · " + word(route.where) : "") +
        (route.missing ? " · no longer there" : "") + (route.paused ? " · waiting: " + route.paused : "") +
        (route.changed.length ? " · changed since you chose it: " + route.changed.join(", ") : ""));
      const up = button("Up", () => save(moved(at, at - 1), route.title + " is tried earlier for " + role.title + "."), blocked || (at ? "" : "It is already first."));
      const down = button("Down", () => save(moved(at, at + 1), route.title + " is tried later for " + role.title + "."), blocked || (at < order.length - 1 ? "" : "It is already last."));
      const remove = button("Remove", () => save(order.filter(id => id !== route.id), route.title + " is no longer used for " + role.title + "."),
        blocked || (order.length === 1 && route.id === "rules" ? "The local checks are what is used when the list is empty." : ""));
      for (const [made, verb] of [[up, "Move up"], [down, "Move down"], [remove, "Remove"]]) made.setAttribute("aria-label", verb + ": " + route.title + ", " + role.title);
      const tools = make("span", "growth-choices");
      tools.append(up, down, remove);
      item.append(tools);
      list.append(item);
    });
    const free = accounts.filter(one => !order.includes(one.id));
    const pick = make("select");
    pick.setAttribute("aria-label", "A model to add to " + role.title);
    pick.append(...free.map(one => { const option = make("option", "", one.title); option.value = one.id; return option; }));
    const chosen = () => free.find(one => one.id === pick.value);
    const add = button("Add", () => {
      const one = chosen();
      if (!one.mark) return say("This model can’t be added here: the PC did not send its mark.");
      marks[one.id] = one.mark;
      save([...order, one.id], one.title + " was added to " + role.title + ". It is tried last.");
    }, blocked || (free.length ? "" : "Every saved model is already in this list. Add another in Models & API keys."));
    add.setAttribute("aria-label", "Add to " + role.title);
    const adding = make("span", "growth-choices");
    adding.append(...(free.length ? [pick] : []), add);
    return row(role.title, role.about, list, adding, why, out);
  }

  async function connections() {
    const data = await ask("connections");
    if (data?.assignments) drawConnections(data);
  }

  for (const one of $("growth-tabs").children) one.onclick = () => show(one.dataset.growthTab);
  $("growth-tabs").onkeydown = event => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    const all = [...$("growth-tabs").children], at = all.indexOf(document.activeElement);
    all[(at + (event.key === "ArrowRight" ? 1 : all.length - 1)) % all.length].focus();
  };
  $("growth-seen").onclick = async () => { if (await ask("seen", {upto: newest}, true)) overview(); };
  $("growth-line-open").onclick = () => show("activity");
  $("growth-schedule").ontoggle = () => { if ($("growth-schedule").open) day(); };
  $("growth-tomorrow").onclick = async () => { if (await ask("pause_until_tomorrow", null, true)) { say("Paused until tomorrow."); day(); } };
  $("growth-range").onchange = $("growth-paid").onchange = () => activity();
  $("growth-more-runs").onclick = () => activity(true);
  $("growth-export").onclick = async () => {
    const data = await ask("export", {range: $("growth-range").value});
    if (!data) return;
    $("growth-csv").textContent = data.csv;
    $("growth-csv").hidden = false;
    say(await window.pywebview.api.copy_text(data.csv) ? "Copied as CSV. Nothing was sent." : "The CSV is below: copy it from there.");
  };
  $("growth-pack").onsubmit = async event => {
    event.preventDefault();
    $("growth-pack-said").textContent = "Checking…";
    const data = await ask("pack_try", {token: $("growth-token").value, px: $("growth-px").valueAsNumber}, true);
    if (!data) { $("growth-pack-said").textContent = ""; return; }
    const fine = await confirmPack(data.pack);
    $("growth-pack-said").textContent = fine ? "Switched on and verified. Undo takes it back." : "It could not be verified, so it will be taken back at the next start. Choose Undo to take it back now.";
    versions();
  };
  $("growth-pack-undo").onclick = async () => {
    const data = await ask("pack_undo", null, true);
    if (!data) return;
    await confirmPack(data.active, true);
    $("growth-pack-said").textContent = "Taken back.";
    drawVersions(data);
  };
  $("growth-open-models").onclick = () => openModels();
  $("growth-detect").onclick = async () => { $("growth-detect-said").textContent = "Looking…"; const data = await ask("detect", null, true); if (data) drawConnections(data); };
  $("growth-add-folder").onclick = async () => { const data = await ask("source_add", null, true); if (data) drawConnections(data); };
  $("growth-watch").onclick = async () => { const data = await ask("watch_toggle", {on: $("growth-watch").getAttribute("aria-checked") !== "true"}, true); if (data) drawConnections(data); };
  $("growth-watch-add").onsubmit = async event => {
    event.preventDefault();
    const data = await ask("watch_add", {repo: $("growth-repo").value, feature: $("growth-feature").value}, true);
    if (data) { $("growth-repo").value = $("growth-feature").value = ""; drawConnections(data); }
  };
  $("growth-image").onsubmit = async event => {
    event.preventDefault();
    const image = $("growth-image-name").value.trim();
    const data = await ask("workshop_image", {image}, true);
    if (data) { say(image ? "The image is saved. Nothing was downloaded." : "The image was cleared."); drawConnections(data); }
  };
  $("growth-profile-name").onchange = () => { $("growth-economy").hidden = $("growth-profile-name").value !== "economy"; };
  $("growth-profile-form").onsubmit = async event => {
    event.preventDefault();
    const name = $("growth-profile-name").value;
    const limits = {subscription: $("growth-profile-subscription").checked, zero_price: $("growth-profile-zero").checked};
    for (const one of name === "economy" ? ["run", "day", "month", ...QUOTAS] : []) {
      if ($("growth-limit-" + one).value === "") return say("Economy has no numbers of its own. Fill in every limit first.");
      limits[one] = $("growth-limit-" + one).valueAsNumber;
    }
    const data = await ask("profile", {name, limits}, true);
    if (data) { say("The profile is saved."); drawConnections(data); }
  };
  $("growth-button").addEventListener("click", () => {
    $("growth-tabs").hidden = $("growth-over").hidden = true;
    show("overview");
  });
  document.addEventListener("privacy-changed", () => { $("growth-tabs").hidden = $("growth-over").hidden = true; });
  /* At every start, and when the tray says a change was switched on or taken back: wear the spacing change
     that is switched on, and tell the PC that the room shows it. */
  async function readPack() {
    const data = await ask("pack_active");
    if (data) await confirmPack(data.pack);
  }
  window.addEventListener("pywebviewready", readPack);
  document.addEventListener("growth-place", event => { if (PLACES.includes(event.detail)) show(event.detail); });
  for (const name of ["growth-pack", "growth-changed"]) {
    document.addEventListener(name, async () => {
      await readPack();
      if (document.body.classList.contains("at-growth") && !$("growth-tabs").hidden) show(tab);
    });
  }
  /* What the candidates' part of the room (growth_candidates.js) uses from here. */
  window.growthRoom = {ask, row, button, say, lines, clock, drawVersions};
})();
