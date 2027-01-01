/* Models & API keys (Settings): the accounts (one address and one key each) with their exact models, who
   does what, and every service Jarvis has an account for. One component, opened from Settings, from the
   box "Add another AI…" and from Growth (openModels).

   A key goes to Python once and never comes back: nothing here keeps one, and every field that held one
   is emptied when it is saved, when its form closes, and when this place is left (forgetTypedKeys). */

const ADD_PROVIDER = "add";
const NOT_CHOSEN = "";
let presets = {};
let providersNow = { providers: [], accounts: [] };
let formAccount = ""; // the account the form adds a model to; "" for a new service
let focusBefore = null; // where the keyboard was before the form opened

const modelName = (provider) => `${provider.name} · ${provider.model}`;
const when = (tested) => (tested ? `${tested.ok ? "Worked" : "Failed"} ${new Date(tested.at * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}` : "Never tested");

function renderProviders(data) {
  presets = data.presets;
  providersNow = data;
  $("provider-router").hidden = !presets.OpenRouter;
  const others = data.providers.map((provider) => [provider.id, modelName(provider)]);
  const paused = (role) => (data[role] !== "claude" && !data.providers.some((one) => one.id === data[role])
    ? [[data[role], "Paused: choose who does this"]] : []);
  fillSelect($("brain"), [["claude", "Claude Haiku (recommended)"], ...others, ...paused("brain")], data.brain);
  $("focus-model").querySelector("span").textContent = $("brain").selectedOptions[0]?.textContent.replace(" (recommended)", "") || "Models";
  fillSelect($("bar-brain"), [["claude", "Claude Haiku"], ...others, [ADD_PROVIDER, "Add another AI…"]], data.brain);
  fillSelect($("jobs-brain"), [["claude", "Claude (recommended)"], ...others, ...paused("jobs_brain")], data.jobs_brain);
  $("providers").replaceChildren(...(data.accounts || []).map(accountItem));
  if (!(data.accounts || []).length) $("providers").append(make("li", "note", "No other service yet. Claude answers. Add a provider to use OpenRouter, OpenAI, a model on this PC, or any service with the same kind of address."));
}

function accountItem(account) {
  const item = make("li", "memory account");
  item.dataset.account = account.id;
  const text = make("div", "routine-text");
  let local = false;
  try {
    const url = new URL(account.base_url);
    local = ["http:", "https:"].includes(url.protocol) && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { /* An invalid address is never labelled local. */ }
  const key = account.has_key ? "Key saved in the Windows Credential Manager" : local ? "No key needed: it runs on this PC" : "No key saved";
  text.append(make("div", "provider-name", account.name),
    make("div", "routine-steps", `${account.base_url} · ${key} · ${when(account.tested)}`));
  const tools = make("div", "setting-actions");
  tools.append(
    smallButton("Add model", () => openProviderForm("", account)),
    smallButton("Replace key", () => replaceKey(item, account)),
    smallButton("Disconnect", () => forgetModels("disconnect_account", account.id, account.name, account.models.map((one) => one.id))));
  const head = make("div", "account-head");
  head.append(text, tools);
  const models = make("ul", "account-models");
  models.append(...account.models.map((provider) => modelItem(provider)));
  item.append(head, models);
  return item;
}

function modelItem(provider) {
  const item = make("li");
  const text = make("div", "routine-text");
  const price = provider.price_in == null ? "no price filled in" : `$${provider.price_in} in, $${provider.price_out} out per 1M tokens`;
  const note = make("div", "routine-steps", `${provider.used_for.length ? `Used: ${provider.used_for.join(", ")}` : "Saved, not used for anything"} · ${price}`);
  text.append(make("div", "provider-name", provider.model), note);
  const test = smallButton("Test with a real request", async () => {
    test.disabled = true;
    note.textContent = "Asking it one small question…";
    const result = await window.pywebview.api.test_provider(provider.id);
    note.textContent = result.message;
    note.classList.toggle("bad-text", !result.ok);
    test.disabled = false;
  });
  const remove = crossButton(`Remove ${modelName(provider)}`, () => forgetModels("remove_provider", provider.id, modelName(provider), [provider.id]));
  item.append(text, test, remove);
  return item;
}

/* Another key for an account: every model of it uses the new one. */
function replaceKey(item, account) {
  item.querySelector(".replace-key")?.remove();
  const form = make("form", "replace-key setting-actions");
  form.autocomplete = "off";
  const field = make("input");
  field.type = "password";
  field.autocomplete = "off";
  field.setAttribute("aria-label", `New API key for ${account.name}`);
  field.placeholder = "Paste the new key";
  const problem = make("p", "field-error");
  problem.setAttribute("role", "alert");
  const save = make("button", "primary small", "Save key");
  save.type = "submit";
  const back = smallButton("Cancel", () => form.remove());
  form.append(field, save, back, problem);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const result = await window.pywebview.api.replace_provider_key(account.id, field.value);
    field.value = "";
    if (result.error) return (problem.textContent = result.error);
    renderProviders(result);
    renderModelExtras();
  });
  item.append(form);
  field.focus();
}

/* Removing a model or a whole account. What it would change is shown first; a role it has is only handed on
   by the owner's own choice, and a Growth job that used it waits. */
async function forgetModels(method, id, name, going) {
  const first = await window.pywebview.api[method](id);
  renderProviders(first);
  if (!first.affected) return renderModelExtras();
  const ask = $("provider-ask");
  const staying = first.providers.filter((one) => !going.includes(one.id));
  const picks = {};
  const problem = make("p", "field-error");
  problem.setAttribute("role", "alert");
  const remove = make("button", "secondary small", method === "disconnect_account" ? "Disconnect" : "Remove");
  remove.type = "button";
  const ready = () => (remove.disabled = Object.values(picks).some((pick) => pick.value === NOT_CHOSEN));
  ask.replaceChildren(make("b", "", `Removing ${name} changes who does this:`));
  for (const role of first.affected.roles) {
    const pick = (picks[role] = make("select"));
    const does = role === "brain" ? "answers your questions" : "does background jobs";
    fillSelect(pick, [[NOT_CHOSEN, "Choose…"], ["claude", "Claude"], ...staying.map((one) => [one.id, modelName(one)]),
      ["pause", "Nobody: pause it until I choose"]], NOT_CHOSEN);
    pick.addEventListener("change", ready);
    const label = make("label", "", `Who ${does} instead? `);
    label.append(pick);
    ask.append(label);
  }
  if (first.affected.growth.length) {
    ask.append(make("p", "note", `Growth waits: ${first.affected.growth.join(", ")}. Nothing of Growth's is sent to another service in its place; choose a new model for it when you want.`));
  }
  remove.addEventListener("click", async () => {
    const instead = Object.fromEntries(Object.entries(picks).map(([role, pick]) => [role, pick.value]));
    const result = await window.pywebview.api[method](id, instead);
    if (result.error) return (problem.textContent = result.error);
    ask.hidden = true;
    ask.replaceChildren();
    renderProviders(result);
    renderModelExtras();
  });
  const keep = smallButton("Keep it", () => {
    ask.hidden = true;
    ask.replaceChildren();
  });
  const buttons = make("div", "setting-actions");
  buttons.append(remove, keep);
  ask.append(buttons, problem);
  ask.hidden = false;
  ready();
  ask.scrollIntoView({ block: "nearest" });
  (Object.values(picks)[0] || remove).focus();
}

/* The form: a new service, or one more model for a saved account. */

function usePreset() {
  $("provider-key").value = "";
  const name = $("provider-preset").value;
  $("provider-name").value = name;
  $("provider-url").value = presets[name] || "";
}

function openProviderForm(service = "", account = null) {
  $("provider-form").reset();
  $("provider-error").textContent = "";
  formAccount = account ? account.id : "";
  fillSelect($("provider-preset"), [...Object.keys(presets).map((name) => [name, name]), ["", "Something else"]], service in presets ? service : Object.keys(presets)[0]);
  usePreset();
  for (const id of ["provider-preset", "provider-name", "provider-url", "provider-key"]) $(id).closest("label").hidden = Boolean(account);
  $("provider-for").hidden = !account;
  $("provider-for").textContent = account ? `One more model for ${account.name} (${account.base_url}). It uses that account's key.` : "";
  $("provider-form").hidden = false;
  $("provider-new").hidden = true;
  $("provider-form").scrollIntoView({ block: "center" });
  $("provider-model").focus({ preventScroll: true });
}

function closeProviderForm() {
  $("provider-form").reset();
  $("provider-form").hidden = true;
  $("provider-new").hidden = false;
  formAccount = "";
  const back = focusBefore?.isConnected && focusBefore.offsetParent ? focusBefore : $("provider-new");
  focusBefore = null;
  back.focus({ preventScroll: true });
}

async function saveProvider(event) {
  event.preventDefault();
  const typed = {
    model: $("provider-model").value,
    price_in: $("provider-price-in").value.replace(",", "."),
    price_out: $("provider-price-out").value.replace(",", "."),
  };
  const result = await window.pywebview.api.add_provider(formAccount ? { ...typed, account: formAccount }
    : { ...typed, name: $("provider-name").value, base_url: $("provider-url").value, key: $("provider-key").value });
  $("provider-error").textContent = result.error || "";
  if (result.error) return $("provider-error").scrollIntoView({ block: "nearest" });
  closeProviderForm();
  renderProviders(result);
  renderModelExtras();
}

/* No typed key outlives the place it was typed in. */
function forgetTypedKeys() {
  $("cartesia-key").value = "";
  for (const input of document.querySelectorAll("#voice-service .voice-key input:not(.voice-region)")) input.value = "";
  if (!$("provider-form").hidden) {
    $("provider-form").reset();
    $("provider-form").hidden = true;
    $("provider-new").hidden = false;
  }
  for (const form of document.querySelectorAll(".replace-key")) form.remove();
  formAccount = "";
}

/* Opens Settings at this place. service: a name of the presets ("OpenRouter"): its form opens with the
   service chosen and the keyboard in Model. form: open the empty form. */
async function openModels(service = "", form = false) {
  if (!document.activeElement?.closest("#provider-form")) focusBefore = document.activeElement;
  if ($("settings").hidden) await openSettings("models");
  else showSettingsTab("models");
  if (service || form) return openProviderForm(service);
  $("provider-new").focus({ preventScroll: true });
}

/* Under the two selectors: Growth's own jobs, each with its own model. And the list of every service. */

async function renderModelExtras() {
  await Promise.all([
    loadSection($("growth-roles"), () => window.pywebview.api.growth("view"), growthRoles, { what: "Growth's models" }),
    loadSection($("services"), () => prefs("services"), renderServices, { what: "The list" }),
  ]);
}

function renderServices(services) {
  $("services").replaceChildren(...(services || []).flatMap((group) => [make("h4", "", group.group), ...group.rows.map(serviceRow)]));
}

function growthRoles(data) {
  const why = !data ? "" : data.private ? "Growth is paused in private chat." : data.error ? data.error
    : data.enabled === false ? "Growth is off, so its reviewers use nothing. Switch it on in the Growth room to choose their models." : "";
  if (!data?.models) return $("growth-roles").replaceChildren(...(why ? [make("p", "note", why)] : []));
  $("growth-roles").replaceChildren(...data.models.map(growthRole));
}

function growthRole(job) {
  const row = make("div", "setting growth-role");
  const text = make("span", "setting-text");
  text.append(make("span", "setting-title", `Growth: ${job.title.toLowerCase()}`),
    make("span", "note", `Now: ${job.chosen}${job.blocked ? `. Not used: ${job.blocked}` : ""}`));
  const pick = make("select");
  pick.setAttribute("aria-label", `Model for Growth: ${job.title}`);
  fillSelect(pick, job.options.map((option, at) => [at, `${option.title} · ${option.model}${option.blocked ? " (not available)" : ""}`]),
    job.options.findIndex((option) => option.kind === job.kind && option.mark === job.mark));
  const most = make("input");
  most.type = "number";
  most.min = "0.01";
  most.step = "0.01";
  most.value = job.most || "";
  most.setAttribute("aria-label", "The most one Growth job may cost, in dollars");
  most.placeholder = "$ at most";
  const facts = make("p", "note");
  const ask = make("p", "note");
  ask.setAttribute("role", "alert");
  const chosen = () => job.options[pick.value];
  const show = () => {
    most.hidden = chosen().kind !== "paid";
    ask.replaceChildren();
    facts.textContent = `Runs: ${chosen().where}. Sends: ${chosen().sends}${chosen().blocked ? ` ${chosen().blocked}` : ""}`;
  };
  const send = async () => {
    const data = await window.pywebview.api.growth("model", { job: job.job, kind: chosen().kind, mark: chosen().mark, most: most.valueAsNumber || 0 });
    if (data?.error) return (ask.textContent = data.error);
    growthRoles(data);
    renderProviders(await window.pywebview.api.providers());
  };
  const save = smallButton("Save", () => {
    if (chosen().kind === "rules") return send();
    const yes = smallButton("Yes, use it for Growth", send);
    ask.replaceChildren(`Use “${chosen().title} · ${chosen().model}” for “${job.title}”? It would send: ${chosen().sends} `, yes, " ", smallButton("Cancel", show));
    yes.focus();
  });
  pick.addEventListener("change", show);
  const tools = make("span", "setting-actions");
  tools.append(pick, most, save);
  const all = make("div", "growth-role-text");
  all.append(text, facts, ask);
  row.append(all, tools);
  show();
  return row;
}

const SERVICE_STATES = { ready: "Set up", missing: "Missing", none: "No account needed", off: "Off" };

function serviceRow(one) {
  const row = make("div", `connection ${one.state === "ready" ? "connected" : one.state}`);
  const text = make("div");
  text.append(make("b", "", one.name), make("small", "", `${one.used} · ${one.kind}`), make("small", "", `${one.source} · ${when(one.tested)}`));
  row.append(text, make("span", "connection-state", SERVICE_STATES[one.state]));
  if (one.go?.connect) row.append(smallButton("Key", () => openConnect(one.go.connect)));
  if (one.go?.plugin && one.state !== "off") row.append(smallButton("Set up", () => goToSetting({ plugin: one.go.plugin })));
  if (one.go?.tab) row.append(smallButton("Set up", () => showSettingsTab(one.go.tab)));
  if (one.go?.models) row.append(smallButton("Show", () => document.querySelector(`[data-account="${one.go.models}"]`)?.scrollIntoView({ block: "center" })));
  return row;
}

$("provider-new").addEventListener("click", () => openModels("", true));
$("provider-preset").addEventListener("change", usePreset);
$("provider-url").addEventListener("input", () => { $("provider-key").value = ""; });
$("provider-form").addEventListener("submit", saveProvider);
$("provider-back").addEventListener("click", closeProviderForm);
$("models-open").addEventListener("click", () => openModels());
