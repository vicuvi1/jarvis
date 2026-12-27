"""Growth's routes: the owner's list per role, and the decision that says which route and why not the others."""
import inspect

import pytest

from core.db import open_shared
from plugins.growth import catalog, models, routes

NOW = 1_800_000_000.0
ROLE = "code_review"
FREE = dict.fromkeys(routes.PRICE_PARTS, 0)
PAID = FREE | {"input": 2.0, "output": 10.0}


@pytest.fixture
def store(tmp_path):
    db = open_shared(tmp_path / "growth.db")
    routes.create(db)
    yield db
    db.close()


def route(**changes) -> dict:
    """A made-up online route that is free in every part; `changes` make it something else."""
    one = {"id": "cloud", "title": "Fixture online", "runner": "api", "runner_location": "this_pc",
           "inference": "cloud", "account": "fixture", "model": "fixture-model", "requested_model": "fixture-model",
           "endpoint": "https://fixture.example/v1", "loopback_verified": False, "redirects": False,
           "proxy_to_cloud": False, "price": dict(FREE), "price_fetched": NOW - 3600, "provider_zero_control": False,
           "auto_recharge": False, "can_spend_invisibly": False, "context": 32000, "images": False, "tools": [],
           "binary_version": None, "signed_in": True, "quota_class": "free", "retry_after": None, "status": None,
           "handoff_only": False}
    one.update(changes)
    one.setdefault("mark", routes.mark_of(one))
    return one


def local(**changes) -> dict:
    return route(**{"id": "local", "title": "Fixture on this PC", "inference": "this_pc",
                    "endpoint": "http://127.0.0.1:11434/v1", "loopback_verified": True, "price": None,
                    "price_fetched": None, "quota_class": "local"} | changes)


def packet(**changes) -> dict:
    return {"data_classes": ["sanitized_facts"], "tokens_in": 1000, "max_out": 500, "images": 0, "tool_turns": 0,
            "retries": 0, "hash": "p1"} | changes


def facts(**changes) -> dict:
    return {"online": True, "private": False, "spent_run": 0, "spent_day": 0, "spent_month": 0, "attempts_today": 0,
            "tokens_today": 0, "active_runs": 0, "unknown_charges": False,
            "consent": {"sanitized_facts": True, "screenshot": True}} | changes


def give(store, chosen: list[dict], role=ROLE, **more):
    """The owner chooses these routes, in this order, as they are now."""
    value = {"routes": [one["id"] for one in chosen], "marks": {one["id"]: one["mark"] for one in chosen},
             "data_classes": ["sanitized_facts"], "quotas": dict(routes.EXAMPLE_QUOTAS)} | more
    return routes.assign(store, NOW, role, value)


def free_on(store):
    routes.set_profile(store, NOW, "starter", {"zero_price": True})


def economy(store, run=1.0, day=2.0, month=10.0, **more):
    limits = {"run": run, "day": day, "month": month, "tokens_day": 50_000, "requests_day": 10, "busy_secs": 600,
              "retries": 1} | more
    return routes.set_profile(store, NOW, "economy", limits)


def paid_budget():
    return {"run": 1_000_000, "day": 2_000_000, "month": 10_000_000}


def why(found: dict, route_id: str) -> str:
    return next(one["why"] for one in found["decisions"] if one["route"] == route_id)


def skipped(store, one: dict, **more) -> str:
    """The reason this one chosen route is not used; the answer must then be the local rules."""
    found = routes.decide(store, NOW, ROLE, more.pop("packet", packet()), [one], facts(**more))
    assert found["chosen"] == "rules", found
    assert found["reserve_micro"] == 0
    reason = why(found, one["id"])
    assert reason.endswith((".", "?")) and len(reason) < 260
    return reason


def test_roles_and_data_classes():
    assert list(routes.ROLES) == ["triage", "code_review", "visual_review", "research", "patch_drafting", "evaluation",
                                  "release_summary"]
    assert all(one["title"] and one["about"].endswith(".") for one in routes.ROLES.values())
    assert list(routes.DATA_CLASSES) == ["public_docs", "synthetic_interface", "sanitized_facts", "private_code_excerpt",
                                         "external_document", "screenshot", "prohibited"]
    assert routes.CLOUD_ALLOWED == ()


def test_a_role_without_a_choice_uses_the_local_rules_only(store):
    saved = routes.assignment(store, ROLE)
    assert saved["routes"] == [] and saved["data_classes"] == [] and saved["budget"] == {"run": 0, "day": 0, "month": 0}
    found = routes.decide(store, NOW, ROLE, packet(), [route(), local()], facts())
    assert found["chosen"] == "rules" and found["fallback_reason"] == ""
    assert "not allowed" in why(found, "cloud")
    assert "not chosen this route for Code review" in why(found, "local")
    assert found["decisions"][-1] == {"route": "rules", "outcome": "chosen", "why": routes.ALWAYS}


def test_assign_saves_and_checks(store):
    one = route()
    saved = give(store, [one], max_context=6000, budget=paid_budget())
    assert saved["routes"] == ["cloud"] and saved["marks"] == {"cloud": one["mark"]}
    assert saved["max_context"] == 6000 and saved["budget"]["day"] == 2_000_000 and saved["changed"] == NOW
    assert routes.assignment(store, "triage")["routes"] == []
    for bad, words in (
            ({"routes": ["cloud"]}, "mark"),
            ({"routes": ["a", "a"], "marks": {"a": one["mark"]}}, "different routes"),
            ({"data_classes": ["prohibited"]}, "never"),
            ({"data_classes": ["everything"]}, "from the list"),
            ({"budget": {"run": 1.5}}, "whole number"),
            ({"budget": {"run": 5, "day": 1, "month": 9}}, "more than a day"),
            ({"quotas": {"active_runs": 2}}, "one run"),
            ({"brain": "claude"}, "A role's choice"),
    ):
        with pytest.raises(ValueError, match=words):
            routes.assign(store, NOW, ROLE, bad)
    with pytest.raises(ValueError, match="roles"):
        routes.assign(store, NOW, "chat", {})
    assert routes.assignment(store, ROLE) == saved


def test_starter_is_the_default_and_costs_nothing(store):
    active = routes.profile(store)
    assert active["name"] == "starter" and active["limits"] == {"run": 0, "day": 0, "month": 0}
    assert active["subscription"] is False and active["zero_price"] is False
    with pytest.raises(ValueError, match="costs nothing"):
        routes.set_profile(store, NOW, "starter", {"day": 5})
    assert routes.set_profile(store, NOW, "starter", {"subscription": True})["subscription"] is True


def test_economy_is_refused_without_the_owners_own_limits(store):
    with pytest.raises(ValueError, match="no numbers of its own"):
        routes.set_profile(store, NOW, "economy")
    with pytest.raises(ValueError, match="Missing: busy_secs and retries"):
        routes.set_profile(store, NOW, "economy", {"run": 1, "day": 2, "month": 3, "tokens_day": 1, "requests_day": 1})
    with pytest.raises(ValueError, match="dollar"):
        economy(store, run=-1)
    with pytest.raises(ValueError, match="more than a day"):
        economy(store, run=5, day=1)
    assert routes.profile(store)["name"] == "starter"
    active = economy(store)
    assert active["name"] == "economy" and active["limits"] == {"run": 1_000_000, "day": 2_000_000, "month": 10_000_000}
    assert active["quotas"] == {"tokens_day": 50_000, "requests_day": 10, "busy_secs": 600, "retries": 1}
    assert routes.EXAMPLE_QUOTAS == {"attempts_day": 10, "tokens_day": 50_000, "tokens_in": 8000, "tokens_out": 1000,
                                     "retries": 1, "active_runs": 1}


def test_a_verified_free_route_is_chosen_once_free_routes_are_switched_on(store):
    one = route()
    give(store, [one])
    assert "switched off in your profile" in skipped(store, one)
    free_on(store)
    found = routes.decide(store, NOW, ROLE, packet(), [one], facts())
    assert found["chosen"] == "cloud" and found["reserve_micro"] == 0 and found["leaves_pc"] is True
    assert found["limits"]["free_only"] is True and found["packet"] == "p1"
    assert found["decisions"][-1]["outcome"] == "skipped"


def test_free_output_but_priced_input(store):
    free_on(store)
    one = route(price=FREE | {"input": 0.5})
    give(store, [one])
    assert "charges for input" in skipped(store, one)


def test_zero_price_with_paid_search(store):
    free_on(store)
    one = route(price=FREE | {"search": 0.01, "nested": 0.002})
    give(store, [one])
    assert "charges for search and nested" in skipped(store, one)


def test_a_stale_price_list_and_a_providers_own_zero_limit(store):
    free_on(store)
    one = route(price_fetched=NOW - catalog.STALE_SECS - 1)
    give(store, [one])
    assert "more than a week old" in skipped(store, one)
    assert "more than a week old" in skipped(store, route(price_fetched=None))
    found = routes.decide(store, NOW, ROLE, packet(), [one | {"provider_zero_control": True}], facts())
    assert found["chosen"] == "cloud"


def test_a_model_that_was_removed_from_the_list(store):
    free_on(store)
    one = route()
    give(store, [one])
    assert "no price in the service's list any more" in skipped(store, one | {"price": None})


def test_partial_counts_and_a_name_that_says_free(store):
    free_on(store)
    one = route(price=FREE | {"reasoning": None, "search": None})
    give(store, [one])
    reason = skipped(store, one)
    assert "does not say what reasoning and search cost" in reason and "Unknown is not free" in reason
    named = route(model="fixture:free", requested_model="fixture:free", price=FREE | {"input": None})
    give(store, [named])
    assert skipped(store, named).startswith('A model name that ends in "free" is no proof.')
    with pytest.raises(ValueError, match="not fully known"):
        routes.estimate(one, packet())


def test_an_unauthorized_model_switch_and_auto(store):
    free_on(store)
    one = route()
    give(store, [one])
    switched = one | {"model": "fixture-large"}
    assert "would answer with fixture-large, not the fixture-model you chose" in skipped(store, switched)
    assert '"auto"' in skipped(store, one | {"requested_model": "auto"})
    assert '"auto"' in skipped(store, one | {"requested_model": ""})


def test_a_team_account_with_auto_recharge_is_for_the_owners_hands_only(store):
    free_on(store)
    for change in ({"auto_recharge": True}, {"auto_recharge": None, "team": True}, {"can_spend_invisibly": True}):
        one = route(**change)
        give(store, [one])
        found = routes.decide(store, NOW, ROLE, packet(), [one], facts())
        assert found["chosen"] == "handoff" and found["handoff_route"] == "cloud" and found["reserve_micro"] == 0
        assert "send yourself" in why(found, "cloud")
    alone = route(auto_recharge=None)
    give(store, [alone])
    assert routes.decide(store, NOW, ROLE, packet(), [alone], facts())["chosen"] == "cloud"


def test_a_handoff_only_program_gives_handoff_unless_a_later_route_works(store):
    free_on(store)
    cli = route(id="cli", runner="cli", binary_version="1.2.3", handoff_only=True)
    give(store, [cli])
    found = routes.decide(store, NOW, ROLE, packet(), [cli], facts())
    assert found["chosen"] == "handoff" and "own hands" in why(found, "cli") and found["fallback_reason"] == ""
    other = route()
    give(store, [cli, other])
    found = routes.decide(store, NOW, ROLE, packet(), [cli, other], facts())
    assert found["chosen"] == "cloud" and found["handoff_route"] is None


def test_a_program_that_is_missing_or_not_signed_in(store):
    free_on(store)
    cli = route(id="cli", runner="cli", binary_version="1.2.3")
    give(store, [cli])
    assert "not installed" in skipped(store, cli | {"binary_version": None})
    assert "not signed in" in skipped(store, cli | {"signed_in": False})
    assert "earlier session" in skipped(store, cli | {"isolated": False})
    assert routes.decide(store, NOW, ROLE, packet(), [cli], facts())["chosen"] == "cli"


def test_an_account_revoked_while_work_waits(store):
    free_on(store)
    one = route()
    give(store, [one])
    give(store, [one], role="triage")
    assert routes.removed(store, NOW + 5, "cloud") == ["triage", "code_review"]
    assert routes.removed(store, NOW + 6, "cloud") == ["triage", "code_review"]
    waiting = routes.assignment(store, ROLE)["paused"]
    assert waiting == [{"route": "cloud", "why": "It was removed or its account was disconnected.", "at": NOW + 5}]
    assert skipped(store, one).startswith("Paused: It was removed")
    found = routes.decide(store, NOW, ROLE, packet(), [], facts())
    assert found["chosen"] == "rules" and "no longer there" in why(found, "cloud")
    assert found["fallback_reason"].startswith("Free unavailable")
    assert routes.removed(store, NOW, "never-chosen") == []


def test_a_change_pauses_until_the_owner_confirms_again(store):
    free_on(store)
    one = route()
    give(store, [one])
    moved = route(endpoint="https://other.example/v1")
    found = routes.decide(store, NOW, ROLE, packet(), [moved], facts())
    assert found["chosen"] == "rules" and found["reconfirm"] == ["cloud"]
    assert "The address of this route changed since you chose it" in why(found, "cloud")
    assert routes.assignment(store, ROLE)["paused"] == []
    with pytest.raises(ValueError, match="what changed"):
        routes.on_change(store, NOW, "cloud", "weather")
    assert routes.on_change(store, NOW, "cloud", "endpoint") == [ROLE]
    assert skipped(store, moved) == "Paused: Its address changed. Look at it and confirm it again."
    give(store, [one])
    assert routes.assignment(store, ROLE)["paused"] != []
    with pytest.raises(ValueError, match="not in this role's list"):
        routes.reconfirm(store, NOW, ROLE, "other", moved["mark"])
    saved = routes.reconfirm(store, NOW + 9, ROLE, "cloud", moved["mark"])
    assert saved["paused"] == [] and saved["marks"]["cloud"] == moved["mark"]
    assert routes.decide(store, NOW, ROLE, packet(), [moved], facts())["chosen"] == "cloud"
    assert routes.changed(one["mark"], route(binary_version="2", model="m2", requested_model="m2")["mark"]) == \
        ["model", "program version"]


def test_a_route_that_was_free_and_has_a_price_now(store):
    free_on(store)
    one = route()
    give(store, [one])
    priced = route(price=dict(PAID))
    found = routes.decide(store, NOW, ROLE, packet(), [priced], facts())
    assert found["chosen"] == "rules" and why(found, "cloud") == routes.WAS_FREE
    assert found["digest_notes"] == [f"Fixture online: {routes.WAS_FREE}"]
    assert found["fallback_reason"].startswith("Free unavailable")


def test_cloud_through_a_local_proxy_counts_as_cloud(store):
    proxy = local(proxy_to_cloud=True, price=dict(FREE), price_fetched=NOW)
    assert routes.where(proxy) == ("cloud", "")
    give(store, [proxy], data_classes=[])
    assert "not allowed facts with names and paths taken out to leave this PC" in skipped(store, proxy)
    assert routes.where(local())[0] == "this_pc"
    assert routes.where(route(id="x", runner="cli", inference="cloud"))[0] == "cloud"


def test_a_local_address_with_a_redirect_or_without_proof_is_not_this_pc(store):
    one = local()
    give(store, [one], data_classes=["sanitized_facts"])
    assert "sends requests on to another address" in skipped(store, one | {"redirects": True})
    assert "has not been checked to be this PC" in skipped(store, one | {"loopback_verified": False})
    assert "can't tell where" in skipped(store, one | {"inference": "unknown"})
    found = routes.decide(store, NOW, ROLE, packet(), [one], facts(online=False, consent={}))
    assert found["chosen"] == "local" and found["leaves_pc"] is False and found["reserve_micro"] == 0


def test_401_402_and_429_with_retry_after(store):
    free_on(store)
    one = route()
    give(store, [one])
    assert "(401)" in skipped(store, one | {"status": 401})
    assert "no credit left (402)" in skipped(store, one | {"status": 402})
    assert skipped(store, one | {"status": 429, "retry_after": NOW + 125}) == \
        "The service asked to wait. Try again in 3 minutes."
    assert "quota is used up (429)" in skipped(store, one | {"status": 429})
    assert "quota is used up" in skipped(store, one | {"quota_left": 0})
    assert routes.decide(store, NOW, ROLE, packet(), [one | {"retry_after": NOW - 1}], facts())["chosen"] == "cloud"


def test_a_subscription_route_is_skipped_while_its_switch_is_off(store):
    sub = route(id="sub", runner="cli", binary_version="2.0", quota_class="subscription", price=None, price_fetched=None)
    give(store, [sub])
    reason = skipped(store, sub)
    assert "subscription is switched off" in reason and "not counted as free" in reason
    routes.set_profile(store, NOW, "starter", {"subscription": True})
    assert routes.decide(store, NOW, ROLE, packet(), [sub], facts())["chosen"] == "sub"
    found = routes.decide(store, NOW, ROLE, packet(), [sub | {"can_spend_invisibly": True}], facts())
    assert found["chosen"] == "handoff"


def test_starter_never_picks_a_paid_route_and_says_why(store):
    free_on(store)
    paid = route(id="paid", price=dict(PAID), quota_class="paid")
    give(store, [paid], budget=paid_budget())
    found = routes.decide(store, NOW, ROLE, packet(), [paid], facts())
    assert found["chosen"] == "rules" and found["reserve_micro"] == 0
    assert "Your limit is $0 and this route charges for input and output" in why(found, "paid")
    assert found["fallback_reason"] == ("Free unavailable: no route you chose can be used at no cost right now, "
                                        "so the local checks were done.")
    assert found["limits"]["run"] == found["limits"]["day"] == found["limits"]["month"] == 0


def test_the_estimate_by_hand():
    one = route(price=FREE | {"input": 2.0, "output": 10.0, "request": 0.001})
    # 1,000 tokens in + 10% = 1,100 × $2 a million = 2,200; 500 out × $10 = 5,000; one request = 1,000:
    # 8,200 millionths a call, and (1 + 1 tool turn) × (1 + 1 retry) = 4 calls.
    assert routes.estimate(one, packet(tool_turns=1, retries=1)) == 32_800
    dearer = route(price=FREE | {"input": 2.0, "cache_write": 2.5, "output": 10.0, "reasoning": 12.0, "image": 0.002})
    # 1,100 × 2.5 = 2,750; 500 × 12 = 6,000; two pictures = 4,000.
    assert routes.estimate(dearer, packet(images=2)) == 12_750
    assert routes.estimate(route(price=FREE | {"input": 0.0001}), packet(tokens_in=1)) == 1
    assert routes.estimate(route(), packet()) == 0


def test_a_paid_route_in_economy_reserves_its_highest_cost(store):
    economy(store)
    paid = route(id="paid", price=dict(PAID), quota_class="paid")
    give(store, [paid], budget=paid_budget())
    found = routes.decide(store, NOW, ROLE, packet(), [paid], facts())
    assert found["chosen"] == "paid" and found["reserve_micro"] == 7200 == routes.estimate(paid, packet())
    assert found["limits"]["free_only"] is False
    assert "An earlier Growth job may have been charged" in skipped(store, paid, unknown_charges=True)
    assert "more than a week old" in skipped(store, paid | {"price_fetched": NOW - catalog.STALE_SECS - 1})
    assert "(402)" in skipped(store, paid | {"status": 402})


def test_budgets_per_run_day_and_month_each_block(store):
    economy(store)
    paid = route(id="paid", price=dict(PAID), quota_class="paid")
    give(store, [paid], budget=paid_budget())
    assert skipped(store, paid, spent_run=995_000).startswith("This run has $0.005 left and this could cost up to $0.0072.")
    assert skipped(store, paid, spent_day=1_995_000).startswith("Today has $0.005 left")
    assert skipped(store, paid, spent_month=10_000_000).startswith("This month has $0 left")
    give(store, [paid], budget={"run": 7000, "day": 2_000_000, "month": 10_000_000})
    assert "one run may cost $0.007 at most" in skipped(store, paid)
    give(store, [paid], budget=paid_budget())
    economy(store, run=0.005)
    assert "one run may cost $0.005 at most" in skipped(store, paid)


def test_prohibited_data_and_private_mode_reach_no_model(store):
    one = local()
    give(store, [one])
    assert "never go to a model" in skipped(store, one, packet=packet(data_classes=["sanitized_facts", "prohibited"]))
    assert skipped(store, one, private=True).startswith("Private chat is on.")
    stranger = route(id="stranger")
    found = routes.decide(store, NOW, ROLE, packet(), [one, stranger], facts(private=True))
    assert why(found, "stranger").startswith("Private chat is on.")
    with pytest.raises(ValueError, match="kinds of data"):
        routes.decide(store, NOW, ROLE, packet(data_classes=["secrets"]), [one], facts())


def test_a_data_class_needs_the_roles_yes_and_the_owners_consent(store):
    free_on(store)
    one = route(images=True)
    give(store, [one])
    shot = packet(data_classes=["sanitized_facts", "screenshot"], images=1)
    assert "not allowed screenshots to leave this PC for Code review" in skipped(store, one, packet=shot)
    give(store, [one], data_classes=["sanitized_facts", "screenshot"])
    assert "Your yes to sending screenshots is missing" in skipped(store, one, packet=shot, consent={"sanitized_facts": True})
    assert routes.decide(store, NOW, ROLE, shot, [one], facts())["chosen"] == "cloud"
    assert "takes none" in skipped(store, one | {"images": False}, packet=shot)


def test_context_limits(store):
    free_on(store)
    one = route(context=1200)
    give(store, [one])
    assert "needs 1,500 tokens and the route takes 1,200" in skipped(store, one)
    give(store, [route()], max_context=1400)
    assert "you allow 1,400 for Code review" in skipped(store, route())


def test_quotas(store):
    free_on(store)
    one = route()
    give(store, [one])
    assert skipped(store, one, active_runs=1) == "Another Growth run is still going. One at a time."
    assert "wants 2 retries and you allow 1" in skipped(store, one, packet=packet(retries=2))
    assert "8,000 tokens in and 1,000 out" in skipped(store, one, packet=packet(tokens_in=8001))
    assert "8,000 tokens in and 1,000 out" in skipped(store, one, packet=packet(max_out=1001))
    assert "Today's 10 attempts off this PC are used up" in skipped(store, one, attempts_today=10)
    assert "attempts off this PC are used up" in skipped(store, one, attempts_today=9, packet=packet(retries=1))
    assert "today's 50,000 tokens off this PC" in skipped(store, one, tokens_today=48_501)
    assert routes.decide(store, NOW, ROLE, packet(), [one], facts(attempts_today=9, tokens_today=48_500))["chosen"] == "cloud"
    give(store, [one], quotas={})
    assert "Today's 0 attempts" in skipped(store, one)
    on_pc = local()
    give(store, [on_pc], quotas={})
    assert routes.decide(store, NOW, ROLE, packet(), [on_pc], facts(attempts_today=99))["chosen"] == "local"


def test_the_profiles_own_quotas_count_in_economy(store):
    economy(store, requests_day=2, busy_secs=60)
    one = route()
    give(store, [one], budget=paid_budget())
    assert "Today's 2 attempts" in skipped(store, one, attempts_today=2)
    assert "busy time" in skipped(store, one, busy_secs=60)
    assert routes.decide(store, NOW, ROLE, packet(), [one], facts(busy_secs=59))["chosen"] == "cloud"


def test_the_owners_order_is_respected(store):
    free_on(store)
    first, second, third = route(id="a"), local(id="b"), route(id="c")
    give(store, [first, second, third])
    found = routes.decide(store, NOW, ROLE, packet(), [third, second, first], facts())
    assert found["chosen"] == "a" and [one["route"] for one in found["decisions"]] == ["a", "b", "c", "rules"]
    assert why(found, "b") == "It could be used, but an earlier route in your order comes first."
    give(store, [second, first, third])
    assert routes.decide(store, NOW, ROLE, packet(), [first, second, third], facts())["chosen"] == "b"
    found = routes.decide(store, NOW, ROLE, packet(), [first | {"status": 402}, second | {"redirects": True}, third], facts())
    assert found["chosen"] == "c" and found["fallback_reason"] == ""


def test_rules_in_the_list_end_the_walk(store):
    free_on(store)
    one = route()
    routes.assign(store, NOW, ROLE, {"routes": ["rules", "cloud"], "marks": {"cloud": one["mark"]},
                                     "data_classes": ["sanitized_facts"], "quotas": dict(routes.EXAMPLE_QUOTAS)})
    found = routes.decide(store, NOW, ROLE, packet(), [one], facts())
    assert found["chosen"] == "rules" and "local checks come before it" in why(found, "cloud")


def test_offline_keeps_work_on_this_pc(store):
    free_on(store)
    one, on_pc = route(), local()
    give(store, [one, on_pc])
    found = routes.decide(store, NOW, ROLE, packet(), [one, on_pc], facts(online=False))
    assert found["chosen"] == "local" and "offline" in why(found, "cloud")


def test_simulate_and_decide_write_nothing(store):
    economy(store)
    paid, one = route(id="paid", price=dict(PAID), quota_class="paid"), route(endpoint="https://moved.example/v1")
    give(store, [route(), paid], budget=paid_budget())

    def everything():
        tables = [name for (name,) in store.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {name: store.execute(f"SELECT * FROM {name}").fetchall() for name in tables}

    before, changes = everything(), store.total_changes
    shown = routes.simulate(store, NOW, ROLE, packet(), [one, paid], facts())
    real = routes.decide(store, NOW, ROLE, packet(), [one, paid], facts())
    routes.overview(store, NOW, [one, paid], facts())
    assert everything() == before and store.total_changes == changes
    assert shown["sent"] is False and shown["reserve_micro"] == 0 and shown["would_reserve_micro"] == 7200
    assert real["reserve_micro"] == 7200 and "sent" not in real
    assert shown["chosen"] == real["chosen"] == "paid" and shown["decisions"] == real["decisions"]
    assert set(before) == {"assignments", "route_profile"}


def test_overview_for_the_window(store):
    free_on(store)
    one = route()
    give(store, [one, local()])
    routes.on_change(store, NOW, "cloud", "price")
    seen = routes.overview(store, NOW, [one | {"mark": routes.mark_of(route(model="m2"))}], facts(private=True, online=False))
    assert seen["profile"]["name"] == "starter" and seen["profile"]["limits"] == {"run": 0, "day": 0, "month": 0}
    assert len(seen["profile"]["rules"]) == 5 and len(seen["roles"]) == len(routes.ROLES)
    review = next(one for one in seen["roles"] if one["role"] == ROLE)
    assert [(one["id"], one["missing"]) for one in review["routes"]] == [("cloud", False), ("local", True)]
    assert review["routes"][0]["paused"] == "Its price changed." and review["routes"][0]["changed"] == ["model"]
    assert review["routes"][0]["where"] == "cloud" and review["free_only"] is True
    assert review["ceilings"] == {"run": 0, "day": 0, "month": 0}
    triage = seen["roles"][0]
    assert triage["routes"][0]["id"] == "rules" and triage["paused"] == []
    assert len(seen["notes"]) == 2


def test_growths_own_switch_and_the_apps_settings_are_never_touched(store):
    assert models.REMOTE_ENABLED is False
    free_on(store)
    one = route()
    give(store, [one])
    routes.decide(store, NOW, ROLE, packet(), [one], facts())
    routes.simulate(store, NOW, ROLE, packet(), [one], facts())
    assert models.REMOTE_ENABLED is False
    source = inspect.getsource(routes)
    assert "import models" not in source and "REMOTE_ENABLED =" not in source
    for name, thing in inspect.getmembers(routes, inspect.isfunction):
        assert "settings" not in inspect.signature(thing).parameters, name
    for word in ('"brain"', "jobs_brain", "import httpx", "import requests", "socket", "subprocess", "urllib"):
        assert word not in source, word
