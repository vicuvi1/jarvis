/* Settings > Voice room: pick a voice, turn its knobs, press Play, compare the last takes. What the page shows is the
   draft a take is made with; a change saves itself like every other setting, and the running voice takes it at once.
   The order of the voices and Cartesia's own card are in voices.js. */

const voiceRoom = (() => {
  const ABOUT = {
    local: "Free, and it runs here: also without internet, and nothing Jarvis says leaves this PC.",
    edge: "Free, without a key. What Jarvis says goes to Microsoft.",
    cartesia: "A natural online voice (Sonic 3.6). Its Free plan has 20,000 credits a month: about 27 minutes of speech, one credit per letter.",
    openai: "Speaks the way you describe it. Paid: about 1.5 cents for a minute of speech, from your OpenAI account.",
  };
  const COMPANY = { edge: "Microsoft", azure: "Microsoft", polly: "Amazon" };
  const KEY_PAGES = { openai: "https://platform.openai.com/api-keys" };
  const TTS_NOTES = {
    supertonic: "English and Romanian, clear, and the quickest to start of the natural ones.",
    natural: "The warmest English. Romanian is spoken by Piper.",
    kokoro: "English, with a smaller model. Romanian is spoken by Piper.",
    piper: "The quickest and simplest. It sounds the most like a machine.",
  };
  const SUPERTONIC = { M1: "Max (male)", M2: "Marcus (male, deep)", M3: "Miles (male, calm)", M4: "Mark (male, warm)", M5: "Matt (male, bright)",
    F1: "Fay (female)", F2: "Flora (female, warm)", F3: "Faith (female, calm)", F4: "Freya (female, bright)", F5: "Fiona (female, soft)" };
  const MOODS = { "": "As the words feel", calm: "Calm", content: "Content", happy: "Happy", curious: "Curious", confident: "Confident", sympathetic: "Kind" };
  const TRIES = [
    ["Good news", "Good news, you got the seat by the window. Shall I add it to your calendar?"],
    ["Bad news", "I'm sorry, your flight is cancelled. Take your time, I'm looking for another one."],
    ["Numbers", "It's 14:30 and 21 degrees. The bill is $45.20, due on March 3rd."],
    ["Romanian", "Bună dimineața! Ai două ședințe azi, iar prima începe la ora zece."],
  ];
  const REGIONS = { azure: ["westeurope", "northeurope", "germanywestcentral", "swedencentral", "francecentral", "uksouth", "eastus", "westus2"],
    polly: ["eu-central-1", "eu-west-1", "eu-west-2", "eu-west-3", "us-east-1", "us-west-2"] };
  /* knob -> [smallest, biggest, step, its words] */
  const normal = (less, more) => (value) => (Number(value) === 100 ? "Normal" : `${Math.abs(value - 100)}% ${value < 100 ? less : more}`);
  const KNOBS = {
    speed: [70, 140, 5, normal("slower", "faster"), "Speed"], pauses: [0, 300, 25, normal("shorter", "longer"), "Pauses"],
    share: [0, 100, 5, (value) => `${value} / ${100 - value}`, "Mix"], steady: [0, 100, 5, (value) => (value < 35 ? "Lively" : value > 65 ? "Steady" : "In between"), "Steadiness"],
    style: [0, 100, 5, (value) => (Number(value) ? `${value}%` : "Off"), "Expression"],
    pitch: [-20, 20, 2, (value) => (Number(value) ? `${Math.abs(value)}% ${value < 0 ? "lower" : "higher"}` : "Normal"), "Pitch"],
  };
  const LIMITS = { cartesia: { speed: [60, 150] }, elevenlabs: { speed: [70, 120] }, speechify: { speed: [50, 150] }, azure: { speed: [50, 150] }, polly: { speed: [50, 150] } };

  let places = {}; // place -> what prefs("room") says about it
  let knobs = {}; // place -> its knobs as the page shows them
  const lists = {}; // place -> { en, ro }: the voices a service listed
  let chosen = "";
  let takes = [];
  let busy = false;

  const pane = (place) => document.querySelector(`#voice-pane > [data-place="${["local", "edge", "cartesia"].includes(place) ? place : "service"}"]`);

  function show(card) {
    if (!card) return;
    places = state.voice_places = card.places;
    knobs = Object.fromEntries(Object.entries(places).map(([place, one]) => [place, { ...one.knobs }]));
    state.settings.voice_order = state.voice_order = card.order;
    takes = card.takes || [];
    showVoiceOrder(card.order);
    showBasicVoice();
    drawTakes();
    select(places[chosen] ? chosen : card.order[0]);
  }

  /* The list on the left */
  function stateOf(place) {
    const one = places[place];
    const at = voiceOrder.indexOf(place);
    if (!one.ready) return "Needs your key";
    if (one.letters && !one.letters.speaks) return "Free amount used up";
    return at >= 0 ? PLACE_WORDS[at] : one.needs_key ? "Ready" : "Ready, free";
  }

  function drawList() {
    if (!Object.keys(places).length) return;
    const focused = $("voice-list").contains(document.activeElement);
    $("voice-list").replaceChildren(...Object.entries(places).map(([place, { name, ready }]) => {
      const button = make("button", "voice-item");
      button.type = "button";
      button.dataset.voice = place;
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", place === chosen);
      button.tabIndex = place === chosen ? 0 : -1;
      const at = voiceOrder.indexOf(place);
      button.append(make("span", "voice-at", at >= 0 ? at + 1 : ""), make("b", "", name), make("small", ready ? "" : "waits", stateOf(place)));
      button.addEventListener("click", () => select(place));
      return button;
    }));
    if (focused) $("voice-list").querySelector('[aria-selected="true"]').focus();
    const first = voiceOrder[0] === chosen;
    $("voice-first").textContent = first ? "Speaks first" : "Speak with this voice";
    $("voice-first").disabled = first || !places[chosen]?.ready;
    $("booth-play").disabled = busy || !places[chosen]?.ready;
  }

  function byKeys(event) {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const all = Object.keys(places);
    select(all[(all.indexOf(chosen) + step + all.length) % all.length]);
  }

  /* The pane on the right */
  function select(place) {
    if (!places[place]) return;
    chosen = place;
    for (const part of document.querySelectorAll("#voice-pane > [data-place]")) part.hidden = part !== pane(place);
    $("voice-name").textContent = places[place].name;
    $("voice-about").textContent = places[place].about || ABOUT[place] || "";
    if (pane(place).id === "voice-service") drawService(place);
    fillKnobs(pane(place), place);
    showLocal();
    drawList();
    $("booth-play").textContent = `Play ${place === "local" ? "this PC's voice" : places[place].name.replace("'s online voice", "")}`;
    $("booth-note").textContent = place === "local" ? "" : `Play sends this sentence to ${COMPANY[place] || places[place].name}${place === "openai" ? ", and your account there pays for it" : ""}.`;
    if (place === "cartesia") loadSection($("cartesia-more"), () => prefs("cartesia"), showCartesia, { what: "Cartesia's voice" }).catch(console.warn);
    if (places[place].ready && places[place].needs_key && place !== "cartesia" && !lists[place]) loadVoices(place).catch(console.warn);
  }

  function fillKnobs(box, place) {
    for (const node of box.querySelectorAll("[data-knob]")) {
      const knob = node.dataset.knob;
      const value = knobs[place][knob];
      if (node.type === "range") {
        const [smallest, biggest, step] = KNOBS[knob];
        [node.min, node.max] = LIMITS[place]?.[knob] || [smallest, biggest];
        node.step = step;
      }
      if (node.type === "checkbox") node.checked = value;
      else if (node.tagName === "SELECT") fillSelect(node, Object.entries(optionsOf(place, knob)), value);
      else node.value = value;
      showKnob(box, knob, value);
    }
  }

  function optionsOf(place, knob) {
    if (knob === "mood") return MOODS;
    if (place === "local" && knob === "voice") return SUPERTONIC;
    if (place === "local") return Object.fromEntries(Object.entries(state.kokoro_voices).filter(([id]) => /^[ab][fm]_[a-z]+$/.test(id)).map(([id, name]) => [id, short(name)]));
    const found = { ...lists[place]?.[knob === "voice_ro" ? "ro" : "en"] };
    const value = knobs[place][knob];
    if (value && !found[value]) found[value] = `${value[0].toUpperCase()}${value.slice(1)}`;
    if (!Object.keys(found).length) found[""] = "One moment…";
    return knob === "voice_ro" ? { "": ["elevenlabs", "azure"].includes(place) ? "The same voice" : "None: the next voice speaks it", ...found } : found;
  }

  function showKnob(box, knob, value) {
    for (const output of box.querySelectorAll(`[data-shows="${knob}"]`)) output.textContent = KNOBS[knob][3](value);
  }

  function turn(event) {
    const { knob } = event.target.dataset;
    if (!knob) return;
    const node = event.target;
    knobs[chosen][knob] = node.type === "checkbox" ? node.checked : node.type === "range" ? Number(node.value) : node.value;
    showKnob(pane(chosen), knob, knobs[chosen][knob]);
  }

  /* Which of the local rows fit the voice that is chosen */
  function showLocal() {
    const made = $("tts").value;
    const kokoro = ["natural", "kokoro"].includes(made);
    $("kokoro-voice").hidden = !kokoro;
    $("piper-voice").hidden = made !== "piper";
    $("supertonic-voice").hidden = made !== "supertonic";
    $("voice-row").hidden = made === "piper" && $("language").value !== "en";
    $("own-mix").hidden = !(kokoro && $("kokoro-voice").value === "own_mix");
    $("warm-row").hidden = !kokoro;
    $("careful-row").hidden = made !== "supertonic";
    $("pauses-row").hidden = made === "piper";
    $("tts-note").textContent = TTS_NOTES[made] || "";
  }

  /* A service with a key of the user's: its key, its voices, its knobs, what is left */
  function row(title, note, ...controls) {
    const box = make("div", "setting");
    const text = make("span", "setting-text");
    text.append(make("span", "setting-title", title), make("span", "note", note || ""));
    box.append(text, ...controls);
    return box;
  }

  function drawService(place) {
    const one = places[place];
    const box = $("voice-service");
    box.replaceChildren(keyForm(place, one));
    if (!one.ready) return;
    const has = (knob) => knob in one.knobs;
    const choices = make("span", "cartesia-voices");
    for (const [knob, words] of [["voice", has("voice_ro") ? "English" : "Voice"], ["voice_ro", "Romanian"]]) {
      if (!has(knob)) continue;
      const label = make("label", "", `${words} `);
      const list = make("select");
      list.dataset.knob = knob;
      label.append(list);
      choices.append(label);
    }
    const voices = row("Its voice", "", choices);
    voices.querySelector(".note").id = "service-voices-note";
    box.append(voices);
    const turned = ["speed", "pitch", "steady", "style"].filter(has);
    if (turned.length) {
      const sliders = make("span", "sliders");
      for (const knob of turned) {
        const label = make("label", "", `${KNOBS[knob][4]} `);
        const range = make("input");
        range.type = "range";
        range.dataset.knob = knob;
        const output = make("output");
        output.dataset.shows = knob;
        label.append(range, output);
        sliders.append(label);
      }
      box.append(row("How it speaks", has("steady") ? "Less steady sounds livelier, and a little different each time." : "", sliders));
    }
    if (has("how")) {
      const how = make("input");
      how.type = "text";
      how.maxLength = 300;
      how.dataset.knob = "how";
      how.placeholder = "Calm and close, like a friend beside me. A little dry humour.";
      how.setAttribute("aria-label", "How it should speak");
      const wide = row("How it should speak", "In your own words. Empty: it follows the mood of each sentence.", how);
      wide.classList.add("setting-wide");
      box.append(wide);
    }
    if (one.letters) box.append(...amountRows(place, one.letters));
  }

  function keyForm(place, one) {
    const form = make("form", "setting setting-wide");
    const text = make("span", "setting-text");
    text.append(make("span", "setting-title", `${one.name} key`), make("span", "note", one.saved_here ? "Saved in the Windows Credential Manager. Paste another one to change it."
      : one.ready ? `Used now: ${one.source}. A key you paste here goes first.` : "Paste it here. Jarvis keeps it in the Windows Credential Manager, and it only goes to this service."));
    const line = make("span", "voice-key");
    const typed = (label, hint, secret = true) => {
      const input = make("input");
      input.type = secret ? "password" : "text";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.placeholder = hint;
      input.setAttribute("aria-label", label);
      line.append(input);
      return input;
    };
    const first = place === "polly" ? typed("Access key ID", "Access key ID", false) : typed(`${one.name} key`, one.key_form || "sk-…");
    const second = place === "polly" ? typed("Secret access key", "Secret access key") : null;
    let region = null;
    if ("region" in one.knobs) {
      region = typed("Region", "Region", false);
      region.value = one.knobs.region;
      region.classList.add("voice-region");
      region.setAttribute("list", "voice-regions");
      const all = make("datalist");
      all.id = "voice-regions";
      all.append(...REGIONS[place].map((name) => { const option = make("option"); option.value = name; return option; }));
      line.append(all);
    }
    const save = make("button", "secondary small", "Save key");
    line.append(save, smallButton("Get a key", () => window.pywebview.api.open_link(one.page || KEY_PAGES[place])));
    if (one.saved_here) line.append(smallButton("Remove key", () => removeKey(place)));
    const note = make("span", "note");
    note.id = "service-note";
    note.setAttribute("role", "status");
    form.append(text, line, note);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const key = second ? `${first.value.trim()}:${second.value.trim()}` : first.value.trim();
      if (!first.value.trim()) return first.focus();
      if (second && !second.value.trim()) return second.focus();
      save.disabled = true;
      tell("service-note", `Checking with ${one.name}…`, true);
      try {
        await saveSettings();
        const card = await prefs("room", "key", place, { key, region: region?.value.trim() || "" });
        if (card.error) return tell("service-note", card.error, false);
        delete lists[place];
        show(card);
        tell("service-note", card.order[0] === place ? `Saved. ${one.name} speaks first now. Press Play to hear it.` : "Saved.", true);
        showVoiceRoute();
      } catch {
        tell("service-note", "That didn't work. Try again.", false);
      } finally {
        save.disabled = false;
      }
    });
    return form;
  }

  async function removeKey(place) {
    await saveSettings();
    show(await prefs("room", "remove", place));
    tell("service-note", "Removed from this PC. Your other voices speak.", true);
    showVoiceRoute();
  }

  function amountRows(place, { used, total, can_bill: canBill, free_only: freeOnly, speaks }) {
    const number = (value) => value.toLocaleString("en-US");
    const share = Math.min(1, used / total);
    const meter = make("span", "amount");
    const bar = make("i");
    bar.style.transform = `scaleX(${share})`;
    meter.append(bar);
    meter.setAttribute("role", "img");
    meter.setAttribute("aria-label", `${Math.round(share * 100)}% used`);
    const left = row("Free amount this month", speaks || !canBill ? `${number(Math.max(0, total - used))} of ${number(total)} letters left, as Jarvis counted them.`
      : "Used up. Your next voice speaks until next month.", meter);
    if (!canBill) return [left];
    const label = make("label", "setting");
    const text = make("span", "setting-text");
    text.append(make("span", "setting-title", "Free only"), make("span", "note", "Jarvis stops before the free amount is over, so this voice never costs anything."));
    const box = make("span", "switch");
    const tick = make("input");
    tick.type = "checkbox";
    tick.checked = freeOnly;
    tick.addEventListener("change", async () => show(await prefs("room", "free_only", place, tick.checked)));
    box.append(tick, make("span", "track"));
    label.append(text, box);
    return [left, label];
  }

  async function loadVoices(place) {
    const found = await prefs("room", "voices", place);
    if (!found) return;
    if (!found.error) lists[place] = found;
    Object.assign(knobs[place], found.picked);
    if (chosen !== place) return;
    fillKnobs($("voice-service"), place);
    if ($("service-voices-note")) $("service-voices-note").textContent = found.error || "";
  }

  /* Play, and the takes to compare */
  function voiceName(take) {
    const { settings, place } = take;
    const room = { ...places[place]?.knobs, ...settings.voice_room?.[place] };
    if (place === "edge") return `Microsoft, ${short((take.language === "ro" ? state.edge_voices_ro[settings.edge_voice_ro] : state.edge_voices[settings.edge_voice]) || "its voice")}`;
    if (place === "cartesia") return `Cartesia, ${short(cartesiaFound?.en?.[settings.cartesia_voice] || state.cartesia_voices[settings.cartesia_voice] || Object.values(state.cartesia_voices)[0])}`;
    if (place !== "local") return `${places[place]?.name || place}, ${short(lists[place]?.en?.[room.voice] || room.voice || "its voice")}`;
    if (take.engine === "Supertonic") return `Supertonic, ${short(SUPERTONIC[room.voice || "M1"])}`;
    if (take.engine === "Piper") return take.language === "ro" ? "Piper, Romanian" : `Piper, ${short(state.piper_voices[settings.piper_voice] || "")}`;
    const mix = settings.kokoro_voice === "own_mix" && `${short(state.kokoro_voices[room.first])} + ${short(state.kokoro_voices[room.second])} ${room.share} / ${100 - room.share}`;
    return `Kokoro, ${mix || short(state.kokoro_voices[settings.kokoro_voice] || "")}`;
  }
  const short = (name) => name.split(" (")[0];

  function drawTakes() {
    $("takes").hidden = !takes.length;
    $("takes").replaceChildren(...takes.map((take) => {
      const line = make("li", "take");
      line.dataset.take = take.number;
      const again = make("button", "take-play");
      again.type = "button";
      again.setAttribute("aria-label", `Play take ${take.number} again`);
      again.disabled = busy;
      again.addEventListener("click", () => run(() => prefs("room", "again", "", take.number), "Playing it again."));
      const words = make("span", "take-words");
      words.append(make("b", "", voiceName(take)), make("small", "", `First sound after ${(take.first_ms / 1000).toFixed(1)} s · “${take.text}”`));
      const use = smallButton("Use this one", async () => {
        await saveSettings();
        show(await prefs("room", "use", "", take.number));
        state.settings = await prefs("values") || state.settings;
        fillSettings();
        select(take.place);
        $("booth-note").textContent = `${voiceName(take)} speaks from now on.`;
      });
      use.setAttribute("aria-label", `Use take ${take.number}`);
      line.append(again, words, use, make("i", "take-bar"));
      return line;
    }));
  }

  /* Event "take": its sound begins now */
  function playing({ number, secs }) {
    const line = document.querySelector(`#takes [data-take="${number}"]`);
    $("booth-note").textContent = "Playing.";
    if (!line) return;
    line.classList.add("playing");
    line.querySelector(".take-bar").style.animationDuration = `${secs}s`;
  }

  async function run(call, words) {
    if (busy) return;
    busy = true;
    $("booth-play").disabled = true;
    $("booth-stop").hidden = false;
    for (const button of document.querySelectorAll(".take-play")) button.disabled = true;
    $("booth-note").textContent = words;
    let result;
    try {
      result = await call();
    } catch {
      result = { error: "That didn't work. Try again." };
    }
    busy = false;
    $("booth-stop").hidden = true;
    $("booth-play").disabled = !places[chosen]?.ready;
    takes = result.takes || takes;
    drawTakes();
    $("booth-note").textContent = result.error || (takes.length > 1 ? "Compare it with the ones below." : "Change something and press Play again to compare.");
  }

  const play = () => run(() => prefs("room", "play", chosen, { draft: voiceDraft(), text: $("booth-text").value }),
    chosen === "local" && $("tts").value === "supertonic" ? "Making it. The first time, Supertonic is downloaded (400 MB)…" : "Making it…");

  $("voice-list").addEventListener("keydown", byKeys);
  $("voice-pane").addEventListener("input", turn);
  $("voice-pane").addEventListener("change", (event) => { turn(event); showLocal(); });
  $("voice-first").addEventListener("click", () => {
    const next = [chosen, ...voiceOrder.filter((place) => place !== chosen)];
    showVoiceOrder(next.includes("local") ? next.slice(0, next.indexOf("local") + 1) : next);
    saveSoon("voice_order");
  });
  $("booth-play").addEventListener("click", play);
  $("booth-stop").addEventListener("click", () => window.pywebview.api.stop_sound_check());
  $("booth-text").addEventListener("keydown", (event) => { if (event.key === "Enter") play(); });
  $("booth-tries").append(...TRIES.map(([name, text]) => smallButton(name, () => { $("booth-text").value = text; play(); })));

  return { show, select, drawList, showLocal, playing, knobs: () => structuredClone(knobs) };
})();
