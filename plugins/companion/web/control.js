/* The Home and Control pages: what is going on, and buttons for the PC, the music, the lights,
   modes and protocols. The PC says what there is (ui/phone_control.py); nothing is kept here. */

const CHIPS = ["What's on today?", "Any new email?", "Set a timer for 10 minutes", "What are you working on?"];
const LOOK_EVERY_MS = 10000;
let now = null; // the last answer of "look"
let holding = false; // a finger is on a slider: don't draw it away
let drawn = ""; // what the page shows, so nothing is drawn twice; "" after a tap: draw again

const said = (answer) => answer && toast(answer.said);

function rows(list, items, draw, empty) {
  list.replaceChildren(...(items.length ? items.map(draw) : [make("li", "empty", empty)]));
}

/* A slider that tells the PC once the finger lets go. */
function slider(name, value, action) {
  const node = make("input", "slider");
  Object.assign(node, { type: "range", min: 0, max: 100, value });
  node.setAttribute("aria-label", name);
  node.onpointerdown = () => (holding = true);
  node.onpointerup = node.onpointercancel = () => (holding = false);
  node.onchange = async () => {
    holding = false;
    await action(Number(node.value));
    drawn = "";
    look();
  };
  return node;
}

async function act(action, args, question) {
  const answer = await control(action, args, question);
  said(answer);
  drawn = "";
  look();
  return answer;
}

/* A switch that moves at once. When it didn't happen, the next look puts it back. */
function changing(name, on, action) {
  const node = toggle(name, on, async () => {
    node.setAttribute("aria-checked", String(!on));
    node.disabled = true;
    await action(!on);
  });
  return node;
}

/* The player */

function playerButton(name, label, action) {
  const node = button("", () => act("player", { do: action }), "round");
  node.setAttribute("aria-label", label);
  node.append(icon(name));
  return node;
}

function playerCard(card, full) {
  const playing = now?.playing;
  card.replaceChildren();
  const words = make("div", "song");
  words.append(make("b", "", playing?.title || "Nothing is playing"), make("span", "", playing ? playing.artist : ""));
  const keys = make("div", "keys");
  const paused = !playing || playing.paused;
  const main = playerButton(paused ? "play" : "pause", paused ? "Play" : "Pause", paused ? "play" : "pause");
  main.classList.add("main");
  keys.append(playerButton("previous", "Previous song", "previous"), main, playerButton("next", "Next song", "next"));
  card.append(words, keys);
  if (!full) return;
  if (now?.volume != null) {
    const line = make("div", "volume");
    const mute = button("", () => act("mute", { on: !now.muted }), "round");
    mute.setAttribute("aria-label", now.muted ? "Turn the sound on" : "Mute");
    mute.setAttribute("aria-pressed", String(now.muted));
    mute.append(icon(now.muted ? "muted" : "sound"));
    const level = make("output", "", `${now.volume} %`);
    const slide = slider("Volume of the PC", now.volume, (value) => control("volume", { level: value }));
    slide.oninput = () => (level.textContent = `${slide.value} %`);
    line.append(mute, slide, level);
    card.append(line);
  }
}

$("song-form").onsubmit = async (event) => {
  event.preventDefault();
  const song = $("song").value.trim();
  if (!song) return;
  $("song-go").disabled = true;
  $("song-go").textContent = "Looking…";
  $("song").blur();
  if (await act("play", { song })) $("song").value = "";
  $("song-go").disabled = false;
  $("song-go").textContent = "Play";
};

/* The house */

function thingRow(thing) {
  const isLight = thing.id.startsWith("light.");
  const isScene = thing.id.startsWith("scene.");
  const gone = ["unavailable", "unknown"].includes(thing.state) && !isScene;
  const on = !["off", "closed", "idle", "standby", "unavailable", "unknown"].includes(thing.state);
  const row = make("li", "thing");
  row.append(icon(isLight ? "light" : "plug"), make("span", "", thing.name));
  if (gone) {
    row.append(make("small", "", "Not reachable"));
    return row;
  }
  const change = (to) => act(isLight ? "light" : "switch", { id: thing.id, on: to },
    `Turn ${to ? "on" : "off"} ${thing.name}: enter your PIN`);
  row.append(isScene ? button("Start", () => change(true)) : changing(thing.name, on, change));
  if (isLight && on && thing.brightness) {
    row.append(slider(`Brightness of ${thing.name}`, thing.brightness,
      (value) => control("light", { id: thing.id, on: value > 0, brightness: Math.max(1, value) })));
  }
  return row;
}

function showHouse(house) {
  if (!house.ready) return rows($("house"), [], null, "No smart home yet. Connect Home Assistant at the PC: Settings, Connections.");
  rows($("house"), house.things, thingRow, house.problem || "Home Assistant has no lights or plugs yet.");
}

/* Drawing it all */

function showControl() {
  if (!now || holding || drawn === JSON.stringify(now)) return;
  drawn = JSON.stringify(now);
  $("home-player").hidden = !now.playing;
  if (now.playing) playerCard($("home-player"), false);
  playerCard($("player-now"), true);
  $("sleep").hidden = !now.can_sleep;
  $("modes").replaceChildren(...now.modes.map((name) => {
    const one = button(name[0].toUpperCase() + name.slice(1), () => act("mode", { name }));
    one.setAttribute("aria-pressed", String(now.mode === name));
    return one;
  }));
  showHouse(now.house);
  rows($("protocols"), now.protocols, (name) => {
    const row = make("li", "thing");
    row.append(make("span", "", name[0].toUpperCase() + name.slice(1)),
      button("Start", () => act("protocol", { name }, `Start ${name}: enter your PIN`)));
    return row;
  }, "No protocols yet. Make one at the PC, or ask me for one.");
}

async function pinPost(path, payload, question) {
  let wrong = "";
  let pin = "";
  for (;;) {
    try {
      return await (await post(path, { ...payload, ...(pin ? { pin } : {}) })).json();
    } catch (error) {
      if (!error.needPin && error.message !== "Wrong PIN.") {
        toast(error.message, true);
        return null;
      }
      wrong = error.message === "Wrong PIN." ? error.message : "";
      pin = await askPin(question, wrong);
      if (pin === null) return null;
    }
  }
}

function deviceRow(node) {
  const row = make("li", "thing");
  const info = make("div");
  info.append(make("span", "", node.name), make("small", "", `${node.kind} · ${node.online ? "online" : "offline"}`));
  row.append(info);
  if (node.online && (node.capabilities || []).includes("lock")) {
    row.append(button("Lock", async () => {
      const res = await pinPost(`/api/nodes/${encodeURIComponent(node.node_id)}/run`, { action: "lock" }, `Lock ${node.name}: enter your PIN`);
      said(res);
    }));
  } else if (!node.online && node.mac) {
    row.append(button("Wake", async () => {
      const res = await pinPost(`/api/nodes/${encodeURIComponent(node.node_id)}/wake`, {}, `Wake ${node.name}: enter your PIN`);
      said(res);
    }));
  }
  return row;
}

async function loadDevices() {
  if (!token || state?.private || !$("devices")) return;
  try {
    const { nodes } = await api("/api/nodes");
    rows($("devices"), nodes || [], deviceRow, "No other devices connected yet.");
  } catch { /* offline or private */ }
}

/* Asks the PC how things are. One question at a time; one that comes meanwhile (a tap just changed
   something) is asked after it, because the answer on its way can be from before the tap. */
let looking = false;
let lookAgain = false;
async function look() {
  if (!token || state?.private) return;
  lookAgain = true;
  if (looking) return;
  looking = true;
  while (lookAgain) {
    lookAgain = false;
    try {
      now = (await (await post("/api/control/look", {})).json()).data;
    } catch (error) {
      if (error instanceof Refused) refresh().catch(() => {}); // private chat began at the PC
    }
    if (!lookAgain) {
      showControl();
      loadDevices();
    }
  }
  looking = false;
}

function untilText(due) {
  const minutes = Math.round((due * 1000 - Date.now()) / 60000);
  if (minutes < 1) return "now";
  return minutes < 60 ? `in ${minutes} min` : new Date(due * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function hello() {
  const hour = new Date().getHours();
  $("hello").textContent = hour < 5 ? "Good night" : hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
}

async function showHome() {
  hello();
  if (state?.private) return;
  look();
  let day;
  try {
    day = (await (await post("/api/control/home", {})).json()).data;
  } catch { return; }
  const weather = day.weather;
  $("weather").textContent = weather && !weather.error ? `${weather.temp}° and ${weather.now} in ${weather.city}` : "";
  const lines = [...day.events.map((event) => [event.time, event.title]),
    ...day.timers.map((timer) => [untilText(timer.due), timer.label || timer.kind])];
  rows($("today"), lines, ([when, what]) => {
    const row = make("li", "when");
    row.append(make("time", "", when), make("span", "", what));
    return row;
  }, day.calendar ? "Nothing planned for the rest of today." : "No timers. Connect Google at the PC to see your calendar here.");
}

/* The PC */

for (const one of document.querySelectorAll("[data-do]")) {
  one.onclick = async () => {
    one.disabled = true;
    await act(one.dataset.do, {}, "Put the PC to sleep: enter your PIN");
    one.disabled = false;
  };
}

async function seeScreen() {
  $("see-screen").disabled = $("screen-again").disabled = true;
  const picture = await control("screen", {}, "See the PC's screen: enter your PIN");
  $("see-screen").disabled = $("screen-again").disabled = false;
  if (!picture) return;
  URL.revokeObjectURL($("screen-picture").src);
  $("screen-picture").src = URL.createObjectURL(picture);
  if (!$("screen-dialog").open) $("screen-dialog").showModal();
}
$("see-screen").onclick = $("screen-again").onclick = seeScreen;
$("screen-close").onclick = () => $("screen-dialog").close();
$("screen-dialog").onclose = () => {
  URL.revokeObjectURL($("screen-picture").src);
  $("screen-picture").removeAttribute("src");
};
$("screen-picture").onclick = () => $("screen-picture").classList.toggle("large");

/* A link opens in the PC's browser, other text goes on its clipboard. */
const isLink = (text) => /^https:\/\/\S+$/.test(text);
$("to-pc-text").oninput = () => ($("to-pc-send").textContent = isLink($("to-pc-text").value.trim()) ? "Open there" : "Copy there");
$("to-pc").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("to-pc-text").value.trim();
  if (!text) return;
  const answer = isLink(text) ? await act("open", { url: text }) : await act("clipboard", { text });
  if (answer) {
    $("to-pc-text").value = "";
    $("to-pc-send").textContent = "Copy there";
  }
};

$("chips").replaceChildren(...CHIPS.map((text) => button(text, () => {
  openTab("chat");
  ask(text);
})));

let ticks = 0;
setInterval(() => {
  if (document.hidden || $("app").hidden) return;
  ticks += 1;
  if (state?.private) refreshTab(); // it may be over
  else if (tab === "home" && ticks % 6 === 0) showHome();
  else if (["home", "control"].includes(tab)) look();
}, LOOK_EVERY_MS);
