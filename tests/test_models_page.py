"""Models & API keys in the window (round 4, brief 01): found by search with the form closed, one account
with several models, a key that is changed once and never comes back to the page, and a removal that first
says what it changes. The real page in a browser; Python is played by ACCOUNTS."""
from pathlib import Path

import pytest

from core.providers import PRESETS
from scripts.ui_tour import answers
from tests.desktop_page import chromium, open_page, press

playwright_api = pytest.importorskip("playwright.sync_api")
PICTURES = Path(__file__).parent.parent / "documentation" / "phases" / "round4-01"
SIZES = [(800, 720), (1440, 900)]
DUMMY = "sk-dummy-ROUND4-0123456789abcdef"
# What ui/app.py answers, kept in the page: the key that comes in is counted and thrown away.
ACCOUNTS = """(presets) => {
  const kept = { providers: [], brain: "claude", jobs_brain: "claude", keys: {}, growth: {} };
  window.kept = kept;
  const list = (more = {}) => {
    const accounts = [];
    for (const one of kept.providers) {
      const id = one.account || one.id;
      let account = accounts.find((found) => found.id === id);
      if (!account) accounts.push(account = { id, name: one.name, base_url: one.base_url, has_key: id in kept.keys, tested: null, models: [] });
      account.models.push({ ...one, used_for: [["brain", "answers your questions"], ["jobs_brain", "does background jobs"]]
        .filter(([role]) => kept[role] === one.id).map(([, does]) => does).concat(kept.growth[one.id] || []) });
    }
    return structuredClone({ providers: kept.providers, accounts, presets, brain: kept.brain, jobs_brain: kept.jobs_brain, ...more });
  };
  const forget = (going, instead) => {
    const roles = ["brain", "jobs_brain"].filter((role) => going.includes(kept[role]));
    const growth = going.flatMap((id) => kept.growth[id] || []);
    if ((roles.length || growth.length) && !instead) return list({ affected: { roles, growth } });
    for (const role of roles) if (instead[role] !== "pause") kept[role] = instead[role];
    kept.providers = kept.providers.filter((one) => !going.includes(one.id));
    for (const id of Object.keys(kept.keys)) if (!kept.providers.some((one) => (one.account || one.id) === id)) delete kept.keys[id];
    return list();
  };
  window.sampleAnswers = { ...window.sampleAnswers,
    providers: null, add_provider: null, remove_provider: null, replace_provider_key: null, disconnect_account: null };
  const real = window.pywebview.api;
  window.pywebview.api = new Proxy({}, { get(_, asked) {
    const mine = {
      providers: () => list(),
      add_provider(values) {
        window.calls.push(["add_provider", { ...values, key: values.key ? "a key" : "" }]);
        if (!values.model.trim()) return list({ error: "Fill in a name and a model." });
        const id = "m" + (kept.providers.length + 1);
        const account = kept.providers.find((one) => (one.account || one.id) === values.account);
        kept.providers.push(account ? { ...account, id, model: values.model, account: values.account }
          : { id, name: values.name, base_url: values.base_url, model: values.model, price_in: null, price_out: null });
        if (values.key) kept.keys[id] = values.key.length;
        return list({ error: null });
      },
      replace_provider_key(account, typed) {
        window.calls.push(["replace_provider_key", account, typed ? "a key" : ""]);
        if (!typed) return list({ error: "Paste the new key." });
        kept.keys[account] = typed.length;
        return list({ error: null });
      },
      remove_provider: (id, instead) => { window.calls.push(["remove_provider", id, instead ?? null]); return forget([id], instead); },
      disconnect_account: (id, instead) => {
        window.calls.push(["disconnect_account", id, instead ?? null]);
        return forget(kept.providers.filter((one) => (one.account || one.id) === id).map((one) => one.id), instead);
      },
    };
    if (asked in mine) return async (...args) => mine[asked](...args);
    return real[asked];
  } });
}"""


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


def window(browser, width, height):
    page, errors = open_page(browser, width=width, height=height, answers=answers())
    page.evaluate(ACCOUNTS, PRESETS)
    return page, errors


def hits(page, words):
    page.fill("#settings-find", words)
    return page.locator("#settings-found .settings-hit b").all_inner_texts()


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_a_service_is_found_by_its_name_while_its_form_is_closed(browser, width, height):
    """Before: "OpenRouter" and "add a provider" found nothing; "mic gain" did, and still does."""
    page, errors = window(browser, width, height)
    press(page, "#settings-button")
    page.wait_for_selector(".plugin-line", state="attached")
    assert page.inner_text(".settings-tabs [data-tab=keys]").strip() == "Keyboard shortcuts"
    assert page.inner_text(".settings-tabs [data-tab=models]").strip() == "Models & API keys"
    assert page.locator("#provider-form").is_hidden()
    assert hits(page, "OpenRouter") == ["Connect OpenRouter"]
    for words in ("add a provider", "API key", "provider", "LLM", "openrouter api key"):
        assert any(hit in ("Add a provider", "Connect OpenRouter", "Models & API keys") for hit in hits(page, words)[:3]), words
    assert hits(page, "Ollama")[0] == "Connect Ollama (this PC)"
    for name in PRESETS:
        assert f"Connect {name}" in hits(page, name), name
    assert "Mic gain" in " ".join(hits(page, "mic gain")), "what was found before is still found"

    page.fill("#settings-find", "OpenRouter")
    page.keyboard.press("Enter")
    page.wait_for_function("document.activeElement.id === 'provider-model'")
    assert page.input_value("#provider-preset") == "OpenRouter" and page.input_value("#provider-url") == "https://openrouter.ai/api/v1"
    assert page.inner_text("#provider-error") == "" and page.evaluate("window.calls.some((call) => call[0] === 'add_provider')") is False, \
        "the Enter that chose the result saves nothing"
    assert page.get_attribute(".settings-tabs [data-tab=models]", "aria-current") == "page"
    form = page.locator("#provider-form").bounding_box()
    assert 0 <= form["y"] < height and page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "in view, nothing sideways"
    page.locator("#provider-form button[type=submit]").scroll_into_view_if_needed()
    for part in ("#provider-form button[type=submit]", "#provider-error"):  # Save and its error: reachable, under nothing
        page.evaluate("(part) => document.querySelector(part).scrollIntoView({ block: 'nearest' })", part)
        assert page.evaluate("""(part) => {
          const node = document.querySelector(part), box = node.getBoundingClientRect();
          const top = document.elementFromPoint(box.left + box.width / 2, box.top + Math.max(1, box.height / 2));
          return box.top >= 0 && box.bottom <= innerHeight && (top === node || node.contains(top) || !box.height);
        }""", part), part
    page.wait_for_timeout(900)
    page.screenshot(path=str(PICTURES / f"openrouter-form-{width}x{height}.png"))
    page.click("#provider-back")
    assert page.locator("#provider-form").is_hidden() and page.evaluate("document.activeElement.id") == "settings-find"

    page.fill("#settings-find", "secret typed")  # what is in a field is never searched
    page.evaluate("openModels('OpenRouter')")
    page.fill("#provider-model", "secret typed")
    assert hits(page, "secret typed") == []
    assert not errors


def test_two_selections_from_growth_reach_openrouter(browser):
    """openModels is what Growth's shortcut calls: one click there, and the service is one choice away."""
    page, errors = window(browser, 1440, 900)
    page.evaluate("void openModels()")
    page.wait_for_function("document.activeElement.id === 'provider-new'")
    page.keyboard.press("Enter")  # the second selection: Add a provider
    page.wait_for_function("document.activeElement.id === 'provider-model'")
    page.select_option("#provider-preset", "OpenRouter")
    assert page.input_value("#provider-url") == "https://openrouter.ai/api/v1"
    page.evaluate("closePanels()")
    page.evaluate("void openModels('OpenRouter')")  # or straight to it
    page.wait_for_function("document.activeElement.id === 'provider-model'")
    assert page.input_value("#provider-preset") == "OpenRouter"
    assert not errors


def test_one_key_for_two_models_changed_once_and_never_seen_again(browser):
    page, errors = window(browser, 1440, 900)
    page.evaluate("void openModels('OpenRouter')")
    page.wait_for_function("document.activeElement.id === 'provider-model'")
    page.keyboard.type("vendor/text-model")
    assert page.get_attribute("#provider-key", "type") == "password"
    page.fill("#provider-key", DUMMY)
    page.click("#provider-form button[type=submit]")
    page.wait_for_selector(".account")
    assert page.input_value("#provider-key") == "" and page.locator("#provider-form").is_hidden()
    page.locator(".account").get_by_text("Add model").click()
    assert page.locator("#provider-key").is_hidden() and page.locator("#provider-url").is_hidden(), "the account's own address and key"
    assert "uses that account's key" in page.inner_text("#provider-for")
    page.click("#provider-form button[type=submit]")  # nothing filled in
    assert page.inner_text("#provider-error") == "Fill in a name and a model."
    page.fill("#provider-model", "vendor/vision-model")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelectorAll('.account-models li').length === 2")
    assert page.locator(".account").count() == 1
    assert page.locator(".account-models .provider-name").all_inner_texts() == ["vendor/text-model", "vendor/vision-model"]
    assert "Key saved in the Windows Credential Manager" in page.inner_text(".account-head")
    assert "Saved, not used for anything" in page.inner_text(".account-models li >> nth=0")
    assert page.locator(".account-models").get_by_text("Test with a real request").count() == 2

    page.locator(".account").get_by_text("Replace key").click()
    assert page.evaluate("document.activeElement.type") == "password"
    page.keyboard.press("Enter")  # empty
    assert page.inner_text(".replace-key [role=alert]") == "Paste the new key."
    page.locator(".replace-key input").fill(DUMMY + "-second")
    page.keyboard.press("Enter")
    page.wait_for_function("!document.querySelector('.replace-key')")
    assert page.evaluate("kept.keys") == {"m1": len(DUMMY + "-second")}, "one key for both models"

    page.locator(".account").get_by_text("Replace key").click()
    page.locator(".replace-key input").fill(DUMMY)  # typed, then the place is left
    page.evaluate("showSettingsTab('ai')")
    page.click("#models-open")
    assert page.locator(".replace-key").count() == 0
    page.click("#provider-new")
    page.fill("#provider-key", DUMMY)
    page.evaluate("closePanels()")
    page.evaluate("void openSettings('models')")
    page.wait_for_selector(".account")
    assert page.locator("#provider-form").is_hidden()
    everywhere = page.evaluate("document.documentElement.outerHTML + [...document.querySelectorAll('input, textarea')].map((field) => field.value).join(' ') + JSON.stringify(window.calls)")
    assert "sk-dummy" not in everywhere, "no key in the page, its fields or what was sent besides the one save"
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.wait_for_timeout(900)
        page.screenshot(path=str(PICTURES / f"accounts-{width}x{height}.png"))
    assert not errors


def test_removing_says_what_it_changes_and_waits_for_a_choice(browser):
    page, errors = window(browser, 800, 720)
    page.evaluate("""() => {
      kept.providers = [{ id: "m1", name: "OpenRouter", base_url: "https://openrouter.ai/api/v1", model: "vendor/text-model", price_in: null, price_out: null },
                        { id: "m2", name: "OpenRouter", base_url: "https://openrouter.ai/api/v1", model: "vendor/vision-model", price_in: null, price_out: null, account: "m1" }];
      kept.keys = { m1: 9 }; kept.brain = "m1"; kept.jobs_brain = "m1"; kept.growth = { m1: ["Review Jarvis's code"] };
    }""")
    page.evaluate("void openModels()")
    page.wait_for_selector(".account")
    assert "Used: answers your questions, does background jobs, Review Jarvis's code" in page.inner_text(".account-models li >> nth=0")
    page.locator(".account-models li").first.get_by_label("Remove OpenRouter · vendor/text-model").click()
    ask = page.locator("#provider-ask")
    ask.wait_for()
    assert page.evaluate("kept.providers.length") == 2 and page.evaluate("kept.brain") == "m1", "nothing removed yet"
    assert "Growth waits: Review Jarvis's code" in ask.inner_text() and ask.get_by_text("Remove", exact=True).is_disabled()
    choices = ask.locator("select").first.locator("option").all_inner_texts()
    assert choices == ["Choose…", "Claude", "OpenRouter · vendor/vision-model", "Nobody: pause it until I choose"]
    ask.locator("select").nth(0).select_option("m2")
    assert ask.get_by_text("Remove", exact=True).is_disabled(), "both roles need a word"
    ask.locator("select").nth(1).select_option("pause")
    page.wait_for_timeout(900)
    page.screenshot(path=str(PICTURES / "removing-800x720.png"))
    ask.get_by_text("Remove", exact=True).click()
    page.wait_for_function("kept.providers.length === 1")
    assert page.evaluate("[kept.brain, kept.jobs_brain, kept.keys]") == ["m2", "m1", {"m1": 9}], "the other model keeps the key"
    assert page.input_value("#brain") == "m2" and page.locator("#jobs-brain option:checked").inner_text() == "Paused: choose who does this"
    assert ask.is_hidden()

    page.locator(".account").get_by_text("Disconnect").click()  # the last of the account
    ask.wait_for()
    ask.get_by_text("Keep it").click()
    assert page.evaluate("kept.providers.length") == 1 and ask.is_hidden()
    page.locator(".account").get_by_text("Disconnect").click()
    ask.locator("select").select_option("claude")
    ask.get_by_text("Disconnect", exact=True).click()
    page.wait_for_function("kept.providers.length === 0")
    assert page.evaluate("[kept.brain, kept.keys]") == ["claude", {}] and "No other service yet" in page.inner_text("#providers")
    assert page.evaluate("window.calls.filter((call) => call[0] === 'disconnect_account').map((call) => call[2])") == [None, None, {"brain": "claude"}]
    assert not errors


def test_the_growth_reviewers_and_the_services_have_their_own_rows(browser):
    page, errors = window(browser, 1440, 900)
    page.evaluate("""() => {
      const option = (kind, title, model, mark, blocked = "") => ({ kind, title, model, mark, blocked, where: kind === "rules" ? "This PC" : "Online", sends: kind === "rules" ? "Nothing leaves this PC." : "Names of files and functions.", worst: 0 });
      const job = (name, title) => ({ job: name, title, kind: "rules", mark: "", most: 0, chosen: "Local rules only", blocked: "",
        options: [option("rules", "Local rules only", "No model", ""), option("paid", "Paid online", "OpenRouter · vendor/text-model", "m1|vendor/text-model|false", "Switched off in this build.")] });
      window.growthAsked = [];
      const real = window.pywebview.api;
      const view = { enabled: true, models: [job("code_review", "Review Jarvis's code"), job("ui_review", "Review Jarvis's screens")] };
      window.pywebview.api = new Proxy({}, { get: (_, asked) => asked === "growth" ? async (action, value) => { growthAsked.push([action, value]); return view; }
        : asked === "prefs" ? async (action, ...rest) => action === "services" ? [{ group: "Speech recognition", rows: [
            { key: "deepgram", name: "Deepgram", used: "Not used now", kind: "API key", state: "missing", source: "Not set. Jarvis can't keep this key yet: set DEEPGRAM_API_KEY in Windows.", tested: null, go: null }] }]
          : real.prefs(action, ...rest) : real[asked] });
    }""")
    page.evaluate("void openModels()")
    page.wait_for_selector(".growth-role")
    assert page.locator(".growth-role .setting-title").all_inner_texts() == ["Growth: review jarvis's code", "Growth: review jarvis's screens"]
    code = page.locator(".growth-role").first
    code.locator("select").select_option("1")
    assert code.locator("input[type=number]").is_visible() and "Names of files and functions." in code.inner_text()
    code.get_by_text("Save", exact=True).click()
    assert page.evaluate("growthAsked.filter((call) => call[0] === 'model').length") == 0, "a model that isn't the rules is asked about first"
    code.get_by_text("Yes, use it for Growth").click()
    page.wait_for_function("growthAsked.some((call) => call[0] === 'model')")
    sent = page.evaluate("growthAsked.find((call) => call[0] === 'model')[1]")
    assert (sent["job"], sent["kind"], sent["mark"]) == ("code_review", "paid", "m1|vendor/text-model|false")
    assert page.evaluate("window.calls.some((call) => call[0] === 'choose_brain' || call[0] === 'choose_jobs_brain')") is False
    assert "Deepgram" in page.inner_text("#services") and "DEEPGRAM_API_KEY" in page.inner_text("#services")
    page.wait_for_timeout(900)
    page.screenshot(path=str(PICTURES / "who-does-what-1440x900.png"), full_page=False)
    assert not errors
