/* Settings > Voice: who speaks first, second and third, and Cartesia's voice (key, free credits, which one).
   The rules of an order are the same as order_from in voice/speech_plan.py: each voice once, and nothing
   after the voice on this PC. */

const PLACE_WORDS = ["Speaks first", "Speaks second", "Speaks third", "Speaks fourth"];
let voiceOrder = ["edge", "local"]; // as the page shows it

function showVoiceOrder(order) {
  const places = state.voice_places;
  voiceOrder = [...order];
  const slots = Math.min(voiceOrder.at(-1) === "local" ? voiceOrder.length : voiceOrder.length + 1, Object.keys(places).length);
  const focused = $("voice-order").contains(document.activeElement) ? document.activeElement.dataset.slot : null;
  $("voice-order").replaceChildren(...PLACE_WORDS.slice(0, slots).map((words, slot) => {
    const label = make("label", "", `${words} `);
    const select = make("select");
    select.dataset.slot = slot;
    const options = Object.entries(places).map(([place, { name, ready }]) => [place, ready ? name : `${name} (needs its key)`]);
    fillSelect(select, slot ? [...options, ["", "Nobody"]] : options, voiceOrder[slot] || "");
    for (const option of select.options) option.disabled = Boolean(option.value) && !places[option.value].ready && option.value !== voiceOrder[slot];
    select.addEventListener("change", () => showVoiceOrder(orderWith(voiceOrder, slot, select.value)));
    label.append(select);
    return label;
  }));
  if (focused !== null) document.querySelector(`#voice-order [data-slot="${Math.min(focused, slots - 1)}"]`).focus();
  showEdgeVoice();
}

/* The order after the user picked a place for one slot: two voices change places, and the voice on this PC
   moves one down instead of dropping out. */
function orderWith(order, slot, place) {
  if (!place) return order.slice(0, slot);
  const next = [...order];
  const before = next[slot];
  const other = next.indexOf(place);
  next[slot] = place;
  if (other >= 0 && before) next[other] = before;
  else if (before === "local") next.splice(slot + 1, 0, "local");
  return next.includes("local") ? next.slice(0, next.indexOf("local") + 1) : next;
}

let cartesiaFound = null; // { en, ro }: the voices Cartesia listed, once they are here

function fillCartesiaVoices() {
  const { cartesia_voice: voice, cartesia_voice_ro: voiceRo } = state.settings;
  const voices = { ...(cartesiaFound?.en || state.cartesia_voices) };
  if (voice && !voices[voice]) voices[voice] = "The one you picked";
  const own = { ...cartesiaFound?.ro };
  if (voiceRo && !own[voiceRo]) own[voiceRo] = "The one you picked";
  fillSelect($("cartesia-voice"), Object.entries(voices), voice || Object.keys(voices)[0]);
  fillSelect($("cartesia-voice-ro"), [["", "The same voice"], ...Object.entries(own)], voiceRo);
}

/* What prefs("cartesia") says: whether there is a key (never the key), the order and the free credits. */
async function showCartesia(card) {
  if (!card) return;
  state.voice_places = card.places;
  state.settings.voice_order = state.voice_order = card.order;
  showVoiceOrder(card.order);
  showBasicVoice();
  $("cartesia-more").hidden = !card.has_key;
  $("cartesia-remove").hidden = !card.saved_here;
  $("cartesia-key-now").textContent = card.saved_here ? "Saved in the Windows Credential Manager. Paste another one to replace it."
    : card.has_key ? `Used now: ${card.source}. A key you paste here goes first.`
    : "Paste it here. Jarvis keeps it in the Windows Credential Manager.";
  const { credits } = card;
  $("cartesia-free").checked = credits.free_only;
  fillSelect($("cartesia-day"), Array.from({ length: 31 }, (_, day) => [day + 1, day + 1]), credits.day);
  $("cartesia-left").textContent = creditWords(credits);
  if (card.has_key && !cartesiaFound) loadCartesiaVoices().catch(console.warn);
}

function creditWords({ left, total, spare, minutes, again, speaks, problem, free_only: freeOnly }) {
  const day = new Date(`${again}T12:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
  const number = (value) => value.toLocaleString("en-US");
  if (problem === "key") return "Cartesia refused your key, so the next voice speaks. Paste a new key.";
  if (freeOnly && !speaks) return `Used up. Your next voice speaks until ${day}, then Cartesia is back.`;
  if (problem === "used_up") return "Cartesia says the credits are used up, so the next voice speaks.";
  return `About ${number(left)} of ${number(total)} (${minutes} minutes). Counted again from zero on ${day}. `
    + `${freeOnly ? `Jarvis stops with ${number(spare)} left, to be sure. ` : ""}What you use outside this Jarvis isn't counted here.`;
}

async function loadCartesiaVoices() {
  const found = await prefs("cartesia", "voices");
  if (!found) return;
  if (!found.error) cartesiaFound = found;
  fillCartesiaVoices();
  $("cartesia-voices-note").textContent = found.error || "The first ones are those Cartesia recommends.";
}

async function changeCartesia(what, value = null) {
  await saveSettings(); // an order that is still waiting to be saved goes first
  await showCartesia(await prefs("cartesia", what, value));
  if (what === "remove") tell("cartesia-note", "Removed from this PC. Your other voices speak.", true);
  showVoiceRoute();
}

async function saveCartesiaKey(event) {
  event.preventDefault();
  const typed = $("cartesia-key").value.trim();
  if (!typed) return $("cartesia-key").focus();
  $("cartesia-save").disabled = true;
  tell("cartesia-note", "Checking with Cartesia…", true);
  try {
    await saveSettings();
    const card = await prefs("cartesia", "key", typed);
    if (card.error) return tell("cartesia-note", card.error, false);
    $("cartesia-key").value = "";
    cartesiaFound = null;
    await showCartesia(card);
    tell("cartesia-note", card.order[0] === "cartesia" ? "Saved. Cartesia speaks first now." : "Saved.", true);
    showVoiceRoute();
  } catch {
    tell("cartesia-note", "That didn't work. Try again.", false);
  } finally {
    $("cartesia-save").disabled = false;
  }
}

async function previewCartesia() {
  await soundCheck(false, false, false, ["cartesia", "local"], $("cartesia-heard"));
  const card = await prefs("cartesia");
  if (card) $("cartesia-left").textContent = creditWords(card.credits);
}
