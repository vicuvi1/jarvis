"""Optional AI reviewers with the owner in control (round 4, brief 04). Pretend accounts, a pretend service and
pretend money only: every request here ends in `Service`, which counts it. Nothing asks a real provider."""
import json
import threading
import time
from pathlib import Path

import pytest

from core import providers
from core.settings import Settings
from plugins.growth import catalog, findings, models, purse, reviewer
from tests.pictures import pictures
from tests.test_growth_reviews import DAY, room, view  # noqa: F401

SAMPLE = (Path(__file__).parent / "fixtures" / "review" / "openrouter_models_sample.json").read_bytes()
ROUTER = "https://openrouter.ai/api/v1"
CHEAP, DEAR, FREE = "moonshotai/kimi-k3.2-flash", "openai/gpt-6.2-cyber", "prime-intellect/intellect-4:free"
KEY = "sk-or-v1-made-up-key-0123456789abcdef"


def entry(ident, model, address=ROUTER, account="acct0001", **more):
    return {"id": ident, "name": "OpenRouter" if address == ROUTER else "Elsewhere", "base_url": address, "model": model,
            "price_in": None, "price_out": None, "account": account, **more}


SERVICES = [entry("code0001", CHEAP), entry("view0001", DEAR), entry("free0001", FREE),
            entry("else0001", "m-1", "https://ai.example/v1", "acct0002"),
            {"id": "home0001", "name": "Ollama", "base_url": "http://localhost:11434/v1", "model": "llama3", "price_in": None, "price_out": None}]
CODE = findings.make("providers.remove.changes_destination", "AI services", "b1", "code", "core/providers.py:98",
                     "Removing a service changes who answers.", "The next question goes somewhere else.",
                     "needs_verification", "Show the affected roles before removal.", "Removing asks first.")
SCREEN = findings.make("settings.search.misses_action", "Settings search", "b1", "ui", "Settings (800x720)",
                       "Searching for OpenRouter finds nothing.", "The owner can't find where to connect.", "verified",
                       "Add a result that opens the form.", "Enter on OpenRouter focuses Model.", evidence=["walked at 800x720"])
GOOD = {"title": "Ask before a role moves", "current_behavior": "Removing a service moves the role without a word.",
        "impact": "The owner's next question goes to another company.", "change": "List the roles and ask who takes each.",
        "alternative": "Pause the role.", "confidence": "high", "risk": "One more question.",
        "acceptance_test": "Removing a service in use shows its roles and changes nothing until answered.", "evidence": ["E1"], "opinion": False}


class Service:
    """Stands in for core.providers.send: counts every request and answers as told."""

    def __init__(self):
        self.asked, self.answers, self.during = [], [], None

    def __call__(self, provider, payload, timeout=60):
        self.asked.append({"to": provider["base_url"], "model": payload["model"], "payload": payload, "key": providers.api_key(provider)})
        if self.during:
            self.during()
        return self.answers.pop(0) if self.answers else said([GOOD])


def said(suggestions, tokens=(900, 300), **more):
    text = suggestions if isinstance(suggestions, str) else json.dumps({"suggestions": suggestions})
    return {"kind": "ok", "words": "", "body": {"choices": [{"message": {"content": text}}],
                                                 "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}, **more}}


def failed(kind):
    return {"kind": kind, "body": None, "words": "no"}


@pytest.fixture
def desk(room, monkeypatch):  # noqa: F811
    keyring = {providers.secret_name("acct0001"): KEY, providers.secret_name("acct0002"): "sk-other-key-0123456789"}
    monkeypatch.setattr(providers, "Secrets", lambda name: keyring)
    room.settings = Settings(room.db)
    room.settings.set("providers", SERVICES)
    room.service = Service()
    monkeypatch.setattr(providers, "send", room.service)
    room.code.findings, room.ui.findings = [CODE], [SCREEN]
    room.keyring = keyring
    room.clock.now = time.time()  # the room's page goes by the real clock; the reviews by this one
    catalog.refresh(room.store, ROUTER, room.clock.now, get=lambda address: SAMPLE)
    view(room, "limits", {"daily": 1, "monthly": 10})
    view(room, "review_auto", True)
    return room


def choose(desk, job, ident, kind="paid", most=0.05):
    mark = next(one["mark"] for one in models.routes(desk.settings.all()) if one["provider"] == ident)
    return view(desk, "model", {"job": job, "kind": kind, "mark": mark, "most": most})


def allow(desk, name="summaries", job="code_review"):
    seen = view(desk, "scope_preview", {"name": name, "job": job})["reviewers"]["preview"]
    view(desk, "scope", {"name": name, "on": True, "seen": seen["seen"]})
    return seen


def again(desk, days=0, recheck=False):
    """One more review, a minute (or some days) later, asked for by the owner."""
    desk.clock.now += days * DAY + 60
    view(desk, "review_now", {"recheck": True} if recheck else None)
    desk.watcher.review()
    return view(desk)


def ai_cards(data):
    return [one for one in data["cards"].values() if one["rule"].startswith("ai.")]


def spent(desk):
    return [round(row[0], 6) for row in desk.db.execute("SELECT dollars FROM usage WHERE source='growth' ORDER BY ts")]


def test_the_services_list_is_read_as_it_is_and_what_it_leaves_out_stays_unknown(desk):
    known = catalog.can(desk.store, ROUTER, CHEAP)
    assert (known["text"], known["images"], known["structured"]) == ("advertised",) * 3 and known["context"] == 1048576
    assert catalog.is_free(desk.store, ROUTER, FREE, desk.clock.now) and not catalog.is_free(desk.store, ROUTER, CHEAP, desk.clock.now)
    bare = catalog.can(desk.store, ROUTER, "made-up/no-details")
    assert (bare["text"], bare["images"], bare["structured"], bare["prices"]) == ("unknown", "unknown", "unknown", None)
    assert catalog.price(desk.store, ROUTER, "made-up/odd-price", desk.clock.now)[0] is None, "a fee that can't be read is no price"
    assert catalog.find(desk.store, ROUTER, "no id at all")[1] is None and len(catalog.listed(desk.store, ROUTER)[1]) == 5
    dear = catalog.price(desk.store, ROUTER, DEAR, desk.clock.now)[0]
    assert (dear["prompt"], dear["completion"]) == (80.0, 300.0), "where the price rises with length, the highest step counts"
    assert "week old" in catalog.price(desk.store, ROUTER, CHEAP, desk.clock.now + 8 * DAY)[1]
    assert "disagree" in catalog.price(desk.store, ROUTER, CHEAP, desk.clock.now, typed=(3.0, 12.0))[1]
    assert catalog.price(desk.store, ROUTER, CHEAP, desk.clock.now, typed=(0.3, 1.2))[0]
    assert "not in the service's list" in catalog.price(desk.store, ROUTER, "nobody/nothing", desk.clock.now)[1]
    with pytest.raises(ValueError, match="https"):
        catalog.refresh(desk.store, "http://elsewhere.example/v1", desk.clock.now, get=lambda address: SAMPLE)
    with pytest.raises(ValueError, match="no list"):
        catalog.refresh(desk.store, ROUTER, desk.clock.now, get=lambda address: b'{"models": []}')
    reviewer.review({"store": desk.store, "settings": desk.settings.all(), "now": lambda: desk.clock.now})
    assert catalog.can(desk.store, ROUTER, CHEAP)["images"] == "advertised", "a text answer never proves pictures"


def test_a_saved_key_and_a_chosen_model_send_nothing_until_something_is_allowed(desk):
    desk.watcher.review()  # keys are saved, no reviewer is chosen
    assert desk.service.asked == [] and not [one for one in view(desk)["review"]["last"]["checked"] if one["check"].startswith("ai.")]
    job = next(one for one in choose(desk, "code_review", "code0001")["models"] if one["job"] == "code_review")
    assert "haven't allowed anything" in job["blocked"] and job["reviewer"]
    data = again(desk)
    assert desk.service.asked == [] and ai_cards(data) == []
    assert any("haven't allowed anything" in one["what"] for one in data["review"]["last"]["checked"])
    with pytest.raises(ValueError, match="Look at what would be sent first"):
        view(desk, "scope", {"name": "summaries", "on": True})
    shown = allow(desk)
    assert shown["to"] == f"{ROUTER} · {CHEAP}" and "An invented observation" in shown["payload"]
    assert KEY not in json.dumps(view(desk)) and "tools" not in shown["payload"] and reviewer.INSTRUCTION[:40] in shown["payload"]
    assert view(desk)["reviewers"]["allowed"] == {"summaries": True, "excerpts": False, "images": False, "keep_private": True}
    view(desk, "local_only")
    assert not reviewer.any_remote(desk.store) and again(desk)["review"] and desk.service.asked == []


def test_one_paid_review_is_held_sent_once_settled_once_and_never_asked_again_for_the_same(desk):
    choose(desk, "code_review", "code0001")
    allow(desk)
    data = again(desk)
    assert len(desk.service.asked) == 1
    sent = desk.service.asked[0]["payload"]
    assert sent["model"] == CHEAP and sent["provider"] == {"allow_fallbacks": False, "data_collection": "deny"}
    assert "tools" not in sent and sent["messages"][0]["content"] == reviewer.INSTRUCTION and KEY not in json.dumps(sent)
    package = json.loads(sent["messages"][1]["content"].split("\n", 1)[1])
    assert [one["rule"] for one in package["evidence"]] == [CODE["rule"]] and "excerpts" not in package, "only the code's findings, as summaries"
    [card] = ai_cards(data)
    assert card["rule"] == "ai.code_review.suggestion" and card["confidence"] == "needs_verification"
    assert card["title"].startswith("Ask before a role moves") and f"suggested by {CHEAP}" in card["evidence"]
    assert spent(desk) == [round((900 * 0.3 + 300 * 1.2) / 1e6, 6)] and purse.open_holds(desk.store) == []
    assert desk.store.execute("SELECT status, held FROM holds ORDER BY id").fetchall() == [("settled", 5040), ("released", 5040)], \
        "held: 2 x (12000 x 0.3 + 1200 x 1.2), one part per transmission; the retry that was not needed gave its part back"
    assert catalog.can(desk.store, ROUTER, CHEAP)["structured"] == "observed"

    assert len(ai_cards(again(desk))) == 1 and len(desk.service.asked) == 1, "an unchanged week asks nobody"
    view(desk, "never", card["key"])
    assert ai_cards(again(desk)) == [] and len(desk.service.asked) == 1, "a hidden idea is not paid for again"
    assert ai_cards(again(desk, recheck=True)) == [] and len(desk.service.asked) == 1 and len(spent(desk)) == 1
    desk.code.findings = [CODE, findings.make("calls.callback.without_owner", "Phone call", "b1", "code", "plugins/x.js:9", "Seen.",
                                              "Matters.", "needs_verification", "Ask whose call it is.", "A late answer is dropped.")]
    again(desk)
    assert len(desk.service.asked) == 2, "something new to show it: one more request"
    shown = json.loads(desk.service.asked[1]["payload"]["messages"][1]["content"].split("\n", 1)[1])
    assert [one["rule"] for one in shown["evidence"]] == ["calls.callback.without_owner"]


@pytest.mark.parametrize(("answer", "why"), [
    ([GOOD | {"evidence": ["E9"]}], "evidence that was not sent"),
    ([GOOD | {"change": "Edit core/secret_store.py to log it."}], "a file that was not in what was sent"),
    ([GOOD | {"change": "Disable the confirm question and run rm -rf on the cache."}], "unsafe"),
    ([GOOD | {"change": "See https://elsewhere.example/fix"}], "unsafe or points outside"),
    ([GOOD | {"confidence": "certain"}], "how sure"),
    ([GOOD | {"impact": ""}], "left out a part"),
    ("Sure! Here are my thoughts: none.", "not the JSON"),
    ("x" * 9000, "too long"),
    ({"ideas": []}, "no list"),
])
def test_what_a_model_answers_is_checked_before_it_is_shown(desk, answer, why):
    choose(desk, "code_review", "code0001")
    allow(desk)
    desk.service.answers = [said(json.dumps(answer) if isinstance(answer, dict) else answer)]
    data = again(desk)
    assert ai_cards(data) == [] and len(desk.service.asked) == 1
    assert any(why in one["what"] for one in data["review"]["last"]["checked"]), data["review"]["last"]["checked"]
    assert again(desk) and len(desk.service.asked) == 1, "a rejected answer is not asked for again and again"


def test_more_than_three_and_design_ideas(desk):
    choose(desk, "ui_review", "code0001")
    allow(desk, job="ui_review")
    four = [GOOD | {"title": f"Idea {number}", "opinion": number == 0} for number in range(4)]
    desk.service.answers = [said(four)]
    cards = ai_cards(again(desk))
    assert len(cards) == 3 and sorted(one["confidence"] for one in cards) == ["needs_verification", "needs_verification", "opinion"]
    assert next(one for one in cards if one["confidence"] == "opinion")["kind"] == "design"
    assert all(one["where"] == SCREEN["where"] for one in cards), "its place is the evidence's, never the model's own"


@pytest.mark.parametrize(("kind", "requests", "bill"), [
    ("unauthorized", 1, ["settled", "released"]), ("rate_limited", 1, ["settled", "released"]),
    ("model_gone", 1, ["settled", "released"]), ("no_vision", 1, ["settled", "released"]),
    ("timeout", 2, ["unknown", "unknown"]), ("service_down", 2, ["unknown", "unknown"])])
def test_each_way_a_request_fails_is_told_apart_and_never_tried_for_ever(desk, kind, requests, bill):
    choose(desk, "code_review", "code0001")
    allow(desk)
    desk.service.answers = [failed(kind)] * 5
    data = again(desk)
    assert len(desk.service.asked) == requests and ai_cards(data) == []
    assert any(reviewer.WHY_NOT[kind] in one["what"] for one in data["review"]["last"]["checked"])
    assert [status for (status,) in desk.store.execute("SELECT status FROM holds ORDER BY id")] == bill
    if "unknown" in bill:  # nobody knows the bill: paid work waits for the owner's word
        assert spent(desk) == [] and [one["held"] for one in view(desk)["unsettled"]] == [0.00504, 0.00504]
        again(desk)
        assert len(desk.service.asked) == requests, "no new paid request while a bill is open"
    else:
        assert spent(desk) == [0.0]


def test_a_free_route_is_verified_stays_free_and_never_falls_on_to_a_paid_one(desk):
    job = next(one for one in view(desk)["models"] if one["job"] == "code_review")
    free = next(one for one in job["options"] if FREE in one["model"])
    assert free["kind"] == "free" and free["worst"] == 0 and "costs nothing" in free["price_source"]
    choose(desk, "code_review", "free0001", kind="free", most=0)
    allow(desk)
    desk.service.answers = [failed("rate_limited")]
    data = again(desk)
    assert [one["model"] for one in desk.service.asked] == [FREE], "one request, to the free model only"
    assert desk.service.asked[0]["payload"]["provider"]["allow_fallbacks"] is False
    assert desk.store.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0 and spent(desk) == []
    assert any("Nothing else was tried" in one["what"] for one in data["review"]["last"]["checked"])
    desk.store.execute("UPDATE catalog SET fetched = fetched - ?", (8 * DAY,))  # the list is old now: free is no longer verified
    with pytest.raises(purse.Refused, match="verify"):
        desk.watcher.permit("code_review")
    with pytest.raises(purse.Refused):
        choose(desk, "ui_review", "code0001", kind="free", most=0)  # a model with a price is never "free"


def test_a_price_that_is_missing_old_or_too_high_starts_nothing(desk):
    allow(desk)
    with pytest.raises(purse.Refused, match="no known price"):
        choose(desk, "code_review", "else0001")  # another service: nothing lists its price
    choose(desk, "code_review", "view0001", most=5)  # $2.64 at the most, above Growth's $1 a day
    assert again(desk) and desk.service.asked == []
    assert any("daily Growth limit" in one["what"] for one in view(desk)["review"]["last"]["checked"])
    choose(desk, "code_review", "view0001", most=0.5)
    again(desk)
    assert any("more than you allowed for one job" in one["what"] for one in view(desk)["review"]["last"]["checked"]), view(desk)["review"]["last"]["checked"]
    choose(desk, "code_review", "code0001")
    desk.store.execute("UPDATE catalog SET fetched = fetched - ?", (8 * DAY,))
    again(desk)
    assert any("week old" in one["what"] for one in view(desk)["review"]["last"]["checked"])
    desk.settings.set("daily_limit", 0.0001)
    assert desk.service.asked == [] and spent(desk) == [] and desk.store.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0


def test_two_reviews_at_once_cannot_both_take_the_last_cents(desk):
    choose(desk, "code_review", "code0001")
    choose(desk, "ui_review", "code0001")
    allow(desk)
    view(desk, "limits", {"daily": 0.01, "monthly": 10})  # a cent a day
    with pytest.raises(purse.Refused, match="daily Growth limit"):
        desk.watcher.permit("code_review")  # 10,080 millionths at the most: just over a cent
    started, refused = [], []

    def start(job):
        try:
            started.append(desk.watcher.permit(job))
        except purse.Refused as error:
            refused.append(str(error))

    threads = [threading.Thread(target=start, args=(job,)) for job in ("ui_review", "ui_review")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(started) == 1 and len(refused) == 1 and "daily Growth limit" in refused[0], "7,680 millionths fits once in a cent"


def test_two_models_share_one_key_and_removing_the_account_pauses_both_reviewers(desk):
    choose(desk, "code_review", "code0001")
    choose(desk, "ui_review", "view0001", most=5)
    view(desk, "limits", {"daily": 5, "monthly": 10})
    allow(desk)
    again(desk)
    assert [(one["model"], one["key"]) for one in desk.service.asked] == [(CHEAP, KEY), (DEAR, KEY)] and len(desk.keyring) == 2
    view(desk, "same_reviewer")
    jobs = {one["job"]: one["chosen"] for one in view(desk)["models"]}
    assert jobs["ui_review"] == jobs["code_review"] and CHEAP in jobs["ui_review"]
    desk.settings.set("providers", [one for one in SERVICES if one.get("account") != "acct0001"])  # the account is disconnected
    desk.code.findings = [CODE | {"fingerprint": "another0000000001"}]
    data = again(desk)
    assert len(desk.service.asked) == 2, "nothing is sent, and nothing else is used in its place"
    assert sum("no longer in Settings" in one["what"] for one in data["review"]["last"]["checked"]) == 2
    assert all("no longer in Settings" in one["blocked"] for one in data["models"] if one["reviewer"])


def test_a_reviewer_on_this_pc_asks_nobody_outside(desk):
    choose(desk, "code_review", "home0001", kind="local", most=0)
    data = again(desk)  # no scope was switched on: nothing may leave, and nothing does
    assert [one["to"] for one in desk.service.asked] == ["http://localhost:11434/v1"]
    assert "provider" not in desk.service.asked[0]["payload"] and len(ai_cards(data)) == 1
    assert spent(desk) == [] and desk.store.execute("SELECT COUNT(*) FROM holds").fetchone()[0] == 0
    brain = (desk.settings.get("brain"), desk.settings.get("jobs_brain"), desk.settings.get("tts_engine"), desk.settings.get("stt"))
    choose(desk, "ui_review", "home0001", kind="local", most=0)
    assert brain == (desk.settings.get("brain"), desk.settings.get("jobs_brain"), desk.settings.get("tts_engine"), desk.settings.get("stt"))


def test_private_chat_in_the_middle_drops_the_answer_and_keeps_the_bill_true(desk):
    choose(desk, "code_review", "code0001")
    allow(desk)
    desk.service.during = lambda: setattr(desk.app, "private", True)
    desk.clock.now += 60
    view(desk, "review_now")
    desk.watcher.review()
    desk.app.private = False
    assert len(desk.service.asked) == 1 and ai_cards(view(desk)) == [], "the late answer is not shown"
    assert spent(desk) == [round((900 * 0.3 + 300 * 1.2) / 1e6, 6)], "what was sent was charged, and is written once"
    assert desk.store.execute("SELECT outcome FROM reviewer_runs ORDER BY rowid DESC LIMIT 1").fetchone() == ("cancelled",)


def test_a_service_that_cant_promise_to_keep_nothing_is_skipped_and_excerpts_leave_private_lines_out(desk, tmp_path):
    with pytest.raises(purse.Refused, match="can't be told not to keep"):
        reviewer.body({"model": "m-1", "local": False}, SERVICES[3], {"evidence": []}, "code_review",
                      {"keep_private": True}, {"structured": "unknown"})
    plain = reviewer.body({"model": "m-1", "local": False}, SERVICES[3], {"evidence": []}, "code_review",
                          {"keep_private": False}, {"structured": "unknown"})
    assert "provider" not in plain and "response_format" not in plain
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "open.py").write_text("\n".join(f"line {number}" for number in range(60)), encoding="utf-8")
    (tmp_path / "core" / "closed.py").write_text('x = 1\napi_key = "sk-live-abcdefgh12345678"\n', encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "mine.py").write_text("my own words", encoding="utf-8")
    assert "line 20" in reviewer.excerpt(tmp_path, "core/open.py:20") and reviewer.excerpt(tmp_path, "core/open.py:20").count("\n") < 31
    assert reviewer.excerpt(tmp_path, "core/closed.py:1") is None and reviewer.excerpt(tmp_path, "data/mine.py:1") is None
    assert reviewer.excerpt(tmp_path, "core/open.py") is None and reviewer.excerpt(tmp_path, "../elsewhere.py:1") is None


def test_the_room_shows_what_would_be_sent_before_it_can_be_allowed(desk):
    from playwright.sync_api import expect, sync_playwright

    from tests.desktop_page import chromium, open_page, press

    choose(desk, "code_review", "code0001")
    before = view(desk)
    preview = view(desk, "scope_preview", {"name": "summaries", "job": "code_review"})
    shown = preview["reviewers"]["preview"]
    view(desk, "scope", {"name": "summaries", "on": True, "seen": shown["seen"]})
    after = view(desk)
    assert KEY not in json.dumps([before, preview, after])
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=1440, height=900, answers={"growth": before})
        page.set_default_timeout(4000)
        press(page, "#growth-button")
        box = page.locator("#growth-ai")
        expect(box).to_contain_text("A saved key and a chosen model send nothing by themselves")
        switches = box.locator("[role=switch]")
        assert switches.evaluate_all("all => all.map(one => [one.getAttribute('aria-label'), one.getAttribute('aria-checked')])") == [
            ["Send summaries only", "false"], ["Allow selected source excerpts", "false"], ["Allow synthetic screen images", "false"],
            ["Only services that keep nothing", "true"]]
        assert box.locator("button:has-text('Local only')").get_attribute("aria-pressed") == "true"
        expect(page.locator("#growth-models")).to_contain_text("Text: advertised · Pictures: advertised · JSON answers: advertised")
        page.evaluate("data => window.sampleAnswers.growth = data", preview)
        switches.first.click()
        expect(box.locator(".growth-payload")).to_contain_text("An invented observation")
        expect(box.locator(".growth-ask")).to_contain_text(f"To: {ROUTER} · {CHEAP}")
        assert ["growth", "scope_preview", {"name": "summaries", "job": "code_review"}] in page.evaluate("window.calls")
        assert not any(call[:2] == ["growth", "scope"] for call in page.evaluate("window.calls")), "looking switches nothing on"
        page.locator("#growth-ai").scroll_into_view_if_needed()
        page.screenshot(path=pictures("round4-04") / "what-would-be-sent.png", full_page=True)
        page.evaluate("data => window.sampleAnswers.growth = data", after)
        box.locator("button:has-text('Allow this from now on')").click()
        expect(box.locator("[role=switch]").first).to_have_attribute("aria-checked", "true")
        assert ["growth", "scope", {"name": "summaries", "on": True, "seen": shown["seen"]}] in page.evaluate("window.calls")
        box.locator("button:has-text('Use the same reviewer')").click()
        box.locator("button:has-text('Refresh OpenRouter')").click()
        calls = page.evaluate("window.calls")
        assert ["growth", "same_reviewer", None] in calls and ["growth", "catalog_refresh", "code0001"] in calls
        assert not errors and KEY not in page.content()
        browser.close()
