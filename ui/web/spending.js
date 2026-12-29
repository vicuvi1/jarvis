const PERIODS = { today: "Today", week: "7 days", month: "This month", all: "All time" };
let period = "month";

function periodStart(name) {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  if (name === "all") return 0;
  if (name === "week") start.setDate(start.getDate() - 6);
  if (name === "month") start.setDate(1);
  return start.getTime() / 1000;
}

function money(dollars) {
  if (dollars == null) return "no price";
  if (dollars === 0) return "$0";
  if (dollars < 0.0001) return "<$0.0001";
  return `$${dollars.toFixed(dollars < 0.01 ? 4 : dollars < 0.1 ? 3 : 2)}`;
}

const tokens = (count) => Intl.NumberFormat([], { notation: "compact", maximumFractionDigits: 1 }).format(count);

function groupCost(group) {
  return group.unpriced === group.calls ? "no price" : money(group.dollars);
}

function barRow(name, value, share, note) {
  const row = make("div", "bar-row");
  const top = make("div", "bar-top");
  top.append(make("span", "bar-name", name), make("b", "", value));
  const track = make("div", "bar-track");
  const fill = make("i");
  fill.style.width = `${share * 100}%`;
  track.append(fill);
  row.append(top, track, make("span", "note", note));
  return row;
}

function renderBars(box, groups, name = (group) => group.name) {
  const most = Math.max(...groups.map((group) => group.dollars), 0);
  box.replaceChildren(...groups.map((group) => barRow(name(group), groupCost(group),
    most ? group.dollars / most : 0,
    `${group.calls} ${group.calls === 1 ? "call" : "calls"} · ${tokens(group.tokens_in)} tokens in, ${tokens(group.tokens_out)} out`)));
  if (!groups.length) box.append(make("p", "note", "Nothing in this period."));
}

function showLimit(limit, error) {
  dailyLimit = limit;
  if (!error) $("limit").value = limit || "";
  $("limit-note").classList.toggle("bad-text", Boolean(error));
  $("limit-note").textContent = error || "Alerts at 80% and 100%. Optional pause covers reports, second opinions, coding starts and memory analysis. Chat, unpriced usage and calls in progress can exceed the limit. Empty means no limit.";
}

async function openSpending() {
  openPanel("spending");
  $("pause-jobs").checked = state.settings.pause_paid_jobs;
  showLimit(dailyLimit);
  $("spend-periods").replaceChildren(...Object.entries(PERIODS).map(([name, label]) =>
    filterButton(label, name === period, () => { period = name; openSpending(); })));
  await loadSection($("spend-body"), () => window.pywebview.api.spending(periodStart(period)), renderSpending);
}

function renderSpending(data) {
  const total = data.total || { dollars: 0, calls: 0, tokens_in: 0, tokens_out: 0, unpriced: 0 };
  countTo($("spend-total"), total.calls ? groupCost(total) : "$0");
  countTo($("spend-calls"), String(total.calls));
  countTo($("spend-tokens"), tokens(total.tokens_in + total.tokens_out));
  $("spend-note").textContent = "An estimate from the token counts. The exact bill is in your provider's console."
    + (total.unpriced ? ` Not in the total: ${total.unpriced} ${total.unpriced === 1 ? "call" : "calls"} to a provider with no prices filled in.` : "");
  renderBars($("spend-sources"), data.by_source);
  renderBars($("spend-models"), data.by_model);
  renderBars($("spend-days"), data.by_day.slice(-14), (group) =>
    new Date(`${group.name}T00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }));
  fillTable($("spend-rows"), data.recent.map((call) => [
    [shortTimeLabel(new Date(call.ts * 1000))], [`${call.source} · ${call.model}`],
    [tokens(call.tokens_in)], [tokens(call.tokens_out)], [money(call.dollars)],
  ]));
}
