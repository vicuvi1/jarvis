"""Growth's versions: what a pack may hold, the story of each version, the owner's yes, and that a cut
at any moment leaves exactly the old version or the new one."""
import json
import os
import re
import sqlite3
from pathlib import Path

import pytest

from core.db import open_shared
from plugins.growth import versions

BUILD = "f1ca033"
NOW = 1_800_000_000.0
ALL_FINE = {"rendered": True, "health": True, "recovery": True}


class PowerCut(BaseException):
    """Nothing in the module catches this, like a PC that lost power."""


def pack(pad=16, **more):
    return {"schema": 1, "parent": BUILD, "tokens": {"growth-card-pad": pad}, "strings": {}, **more}


@pytest.fixture
def store(tmp_path):
    db = open_shared(tmp_path / "growth.db")
    versions.create(db)
    yield db
    db.close()


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "growth-versions"
    made.mkdir()
    return made


def cut_at(monkeypatch, call, error=PowerCut):
    """The `call`-th rename from now on fails, and every one after it."""
    real, count = os.replace, {"n": 0}

    def replace(source, target):
        count["n"] += 1
        if count["n"] >= call:
            raise error("cut")
        return real(source, target)

    monkeypatch.setattr(versions.os, "replace", replace)


def refused(*_args, **_more):
    raise PermissionError("read-only")


def verified(store, folder, now=NOW, pad=16):
    """A pack that went the whole way."""
    name = versions.stage(store, now, folder, pack(pad))["digest"]
    versions.activate(store, now + 1, folder, name)
    assert versions.running(store, now + 2, folder, name, ALL_FINE)
    return name


def applied(folder):
    """The digest the page would use, and that it is a whole version: digest, CSS and words agree."""
    now = versions.active(folder, BUILD)
    if now is None:
        return None
    staged = json.loads((folder / "staged" / f"{now['digest']}.json").read_text(encoding="utf-8"))
    assert now["css"] == versions.as_css_vars(staged) and now["strings"] == staged["strings"]
    return now["digest"]


# The pack

def test_a_good_pack_comes_back_clean():
    clean = versions.validate({"schema": 1, "parent": BUILD, "tokens": {"growth-card-pad": 16.0},
                               "strings": {"growth.empty.title": "Nothing to look at yet"}})
    assert clean["tokens"] == {"growth-card-pad": 16} and type(clean["tokens"]["growth-card-pad"]) is int
    assert versions.digest(clean) == versions.digest(pack(16, strings={"growth.empty.title": "Nothing to look at yet"}))
    assert versions.digest(pack(16)) != versions.digest(pack(17))


def test_css_variables_are_built_from_the_numbers():
    both = pack(12.5, tokens={"growth-card-pad": 12.5, "growth-card-gap": 4})
    assert versions.as_css_vars(both) == {"--growth-card-pad": "12.5px", "--growth-card-gap": "4px"}
    assert versions.changes(pack(16)) == ["growth-card-pad: 14 px to 16 px"]


@pytest.mark.parametrize("bad, said", [
    ("a pack", "set of named values"),
    (pack(script="alert(1)"), "may not hold \"script\""),
    (pack(css=".card { padding: 0 }"), "may not hold \"css\""),
    (pack(tokens={"body-margin": 10}), "not a spacing"),
    (pack(strings={"confirm.yes": "Sure"}), "not a text"),
    (pack(True), "plain number"),
    (pack("16"), "plain number"),
    (pack(float("nan")), "plain number"),
    (pack(float("inf")), "plain number"),
    (pack({"px": 16}), "plain number"),
    (pack(7), "from 8 to 24"),
    (pack(25), "from 8 to 24"),
    (pack(strings={"growth.empty.title": "<b>Hi</b>"}), "may not contain <"),
    (pack(strings={"growth.empty.title": "See https://example.com"}), "may not contain http"),
    (pack(strings={"growth.empty.title": "x; background: url(a.png)"}), "may not contain url("),
    (pack(strings={"growth.empty.title": "JavaScript:alert(1)"}), "may not contain javascript:"),
    (pack(strings={"growth.empty.title": "@import a"}), "may not contain @import"),
    (pack(strings={"growth.empty.title": "Hello {name}"}), "may not contain {"),
    (pack(strings={"growth.empty.title": "a\\u003cb"}), "may not contain \\"),
    (pack(strings={"growth.empty.title": "line\none"}), "control characters"),
    (pack(strings={"growth.empty.title": "right\u202eleft"}), "control characters"),
    (pack(strings={"growth.empty.title": "x" * 81}), "at most 80"),
    (pack(strings={"growth.empty.title": ["a"]}), "must be words"),
    (pack(strings={"growth.empty.title": "  "}), "must be words"),
    (pack(tokens={f"t{n}": 10 for n in range(9)}), "at most 8"),
    (pack(strings={"growth.quiet.note": "x" * 5000}), "4 KB"),
    (pack(tokens={}), "change something"),
    (pack(tokens=[16]), "set of named values"),
    (pack(schema=0), "older Jarvis"),
    (pack(schema=2), "newer Jarvis"),
    (pack(schema=True), "which schema"),
    (pack(parent="../../etc"), "build it was made for"),
    ({"schema": 1, "tokens": {"growth-card-pad": 16}}, "build it was made for"),
])
def test_a_pack_with_anything_else_is_refused_whole(bad, said):
    with pytest.raises(ValueError, match=_literal(said)):
        versions.validate(bad)
    with pytest.raises(ValueError):
        versions.as_css_vars(bad)


def _literal(text):
    return re.escape(text)


# The story

def test_the_story_only_grows(store, folder):
    name = verified(store, folder)
    before = versions.records(store)
    assert [row["health"] for row in before] == ["ok", "pending", "staged"]
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("UPDATE versions SET health='ok'")
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("DELETE FROM versions")
    assert not [word for word in dir(versions) if word.startswith(("update", "delete", "remove"))]
    versions.rollback(store, NOW + 50, folder, "I liked it better before")
    after = versions.records(store)
    assert after[1:] == before
    assert after[0]["kind"] == "rollback" and after[0]["artifact_digest"] == name
    assert after[0]["revert_reason"] == "I liked it better before" and after[0]["reverted_at"] == NOW + 50


def test_the_dates_stay_apart(store, folder):
    name = versions.stage(store, NOW, folder, pack(), {"summary": "More room in the cards", "finding": "ab12",
                                                         "roles": [{"role": "coder", "model": "local-rules"}],
                                                         "token_report": "2 of 2 attempts reported",
                                                         "held": 40000})["digest"]
    versions.approve(store, NOW + 5, "pack-1", name, BUILD, "bundle", "policy-3", "desktop")
    versions.activate(store, NOW + 10, folder, name)
    versions.running(store, NOW + 20, folder, name, ALL_FINE)
    newest = versions.records(store)[0]
    assert (newest["approved_at"], newest["staged_at"], newest["activated_at"], newest["running_at"]) == (
        NOW + 5, NOW, NOW + 10, NOW + 20)
    assert newest["summary"] == "More room in the cards" and newest["roles"][0]["model"] == "local-rules"
    assert newest["held"] == 40000 and newest["local"] == 1 and newest["artifact_size"] > 0


def test_only_the_start_says_that_a_version_runs(store, folder):
    for field in ("running_at", "verified_at"):
        with pytest.raises(ValueError, match="start of Jarvis"):
            versions.record(store, NOW, {"version": "0.11.1", "kind": "official", field: NOW})
        with pytest.raises(ValueError, match="can't say that it runs"):
            versions.stage(store, NOW, folder, pack(), {field: NOW})
    assert versions.records(store) == [] and not (folder / "journal.json").exists()
    for bad in ({"version": "x", "kind": "magic"}, {"kind": "pack"}, {"version": "x", "kind": "pack", "colour": 1},
                {"version": "x", "kind": "pack", "held": 1.5}, {"version": "x", "kind": "pack", "summary": 3}):
        with pytest.raises(ValueError):
            versions.record(store, NOW, bad)


def test_a_published_release_is_not_a_local_build(store):
    versions.record(store, NOW, {"version": "0.11.1", "kind": "official", "revision": "44d4d21", "base": BUILD,
                                 "artifact_digest": "aa", "artifact_size": 300_000_000})
    versions.record(store, NOW, {"version": "local", "kind": "official", "base": "abc1234", "artifact_digest": "bb"})
    versions.record(store, NOW, {"version": "exp-1", "kind": "experiment", "revision": "44d4d21", "patch_digest": "cc"})
    assert [row["local"] for row in versions.records(store)] == [1, 1, 0]


def test_running_now_and_last_known_good(store, folder):
    assert versions.pinned(store, BUILD)["running"] == {"kind": "official", "version": BUILD, "base": BUILD}
    versions.record(store, NOW - 9, {"version": "0.11.1", "kind": "official", "revision": "44d4d21", "base": BUILD})
    first = verified(store, folder, NOW, 16)
    second = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    now = versions.pinned(store, BUILD)
    assert now["running"]["artifact_digest"] == first and now["last_good"]["artifact_digest"] == first
    versions.running(store, NOW + 12, folder, second, ALL_FINE)
    assert versions.pinned(store, BUILD)["running"]["artifact_digest"] == second
    versions.rollback(store, NOW + 20, folder, "too wide")
    now = versions.pinned(store, BUILD)
    assert now["running"]["artifact_digest"] == first and now["last_good"]["artifact_digest"] == first
    versions.rollback(store, NOW + 30, folder, "all of it")
    now = versions.pinned(store, BUILD)
    assert now["running"]["version"] == "0.11.1" and now["last_good"]["kind"] == "official"
    assert versions.pinned(store, "0000000")["running"]["version"] == "0000000"


# The owner's yes and no

def test_an_approval_is_for_exactly_one_thing(store):
    name, other = versions.digest(pack(16)), versions.digest(pack(17))
    given = versions.approve(store, NOW, "pack-1", name, BUILD, "bundle-a", "policy-3", "desktop")
    assert given["expires"] == NOW + 3600 and given["owner"] == "desktop"
    yes = ("pack-1", name, BUILD, "bundle-a", "policy-3")
    assert versions.approved(store, NOW + 10, *yes)
    for place, changed in enumerate(("pack-2", other, "abc1234", "bundle-b", "policy-4")):
        asked = list(yes)
        asked[place] = changed
        assert not versions.approved(store, NOW + 10, *asked)
    assert not versions.approved(store, NOW + 3600, *yes)
    assert not versions.approved(store, NOW - 1, *yes)


@pytest.mark.parametrize("owner", ["phone", "voice", "agent", "file", "Desktop", "", None, True])
def test_only_a_click_at_the_pc_approves(store, owner):
    with pytest.raises(ValueError, match="click in the Jarvis window"):
        versions.approve(store, NOW, "pack-1", versions.digest(pack()), BUILD, "bundle", "policy", owner)
    assert not versions.approved(store, NOW, "pack-1", versions.digest(pack()), BUILD, "bundle", "policy")


def test_a_no_stays_a_no(store, folder):
    name = versions.digest(pack())
    versions.approve(store, NOW, "pack-1", name, BUILD, "bundle", "policy", "desktop")
    versions.decline(store, NOW + 1, name)
    versions.decline(store, NOW + 2, name)
    assert versions.declined(store, name) and not versions.declined(store, versions.digest(pack(17)))
    assert not versions.approved(store, NOW + 3, "pack-1", name, BUILD, "bundle", "policy")
    with pytest.raises(ValueError, match="said no"):
        versions.approve(store, NOW + 3, "pack-1", name, BUILD, "bundle", "policy", "desktop")
    with pytest.raises(ValueError, match="said no"):
        versions.stage(store, NOW + 3, folder, pack())
    assert versions.SAID_NO in versions.preflight(store, NOW, folder, pack(), BUILD, BUILD, [], 10**9, approved=True)
    assert not (folder / "staged").exists()


# Before anything is tried

def test_preflight_says_every_reason(store, folder):
    fine = {"parent": BUILD, "running_build": BUILD, "busy": [], "free_bytes": 10**9, "approved": True}
    assert versions.preflight(store, NOW, folder, pack(), **fine) == []

    def said(**other):
        return " ".join(versions.preflight(store, NOW, folder, pack(), **{**fine, **other}))

    assert "another build" in said(running_build="9e19021")
    assert "another build" in said(parent="9e19021")
    assert "no approval" in said(approved=False)
    assert "disk space" in said(free_bytes=999_999)
    assert "busy (dictation)" in said(busy=["dictation"]) and "nothing is stopped" in said(busy=["a call"])
    assert "older Jarvis" in " ".join(versions.preflight(store, NOW, folder, pack(schema=0), **fine))
    assert versions.lock(folder, "update", NOW)
    assert "update of Jarvis" in said()
    assert "update of Jarvis" not in " ".join(versions.preflight(store, NOW + 601, folder, pack(), **fine))
    assert versions.unlock(folder, "update")
    assert not list(folder.iterdir()) and versions.records(store) == []


def test_one_change_at_a_time_and_a_way_back_must_exist(store, folder):
    fine = {"parent": BUILD, "running_build": BUILD, "busy": [], "free_bytes": 10**9, "approved": True}
    first = verified(store, folder)
    second = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    assert "health check" in " ".join(versions.preflight(store, NOW + 12, folder, pack(20), **fine))
    with pytest.raises(ValueError, match="health check"):
        versions.stage(store, NOW + 12, folder, pack(20))
    versions.running(store, NOW + 13, folder, second, ALL_FINE)
    with pytest.raises(ValueError, match="already active"):
        versions.stage(store, NOW + 14, folder, pack(18))
    (folder / "staged" / f"{second}.json").unlink()
    assert "go back to is missing" in " ".join(versions.preflight(store, NOW + 15, folder, pack(20), **fine))
    assert (folder / "staged" / f"{first}.json").exists()


def test_the_lock_has_one_owner(folder):
    assert versions.lock(folder, "growth", NOW) and versions.lock(folder, "growth", NOW + 5)
    assert not versions.lock(folder, "update", NOW + 599)
    assert not versions.unlock(folder, "update")
    assert versions.lock(folder, "update", NOW + 601)
    assert not versions.lock(folder, "growth", NOW + 602)
    assert versions.unlock(folder, "update") and not (folder / "change.lock").exists()
    (folder / "change.lock").write_text("half a li", encoding="utf-8")
    assert versions.lock(folder, "growth", NOW)


# The steps

def test_the_whole_way(store, folder):
    assert versions.active(folder, BUILD) is None and versions.recover(store, NOW, folder)["state"] == "idle"
    staged = versions.stage(store, NOW, folder, pack(16, strings={"growth.empty.title": "All quiet"}))
    name = staged["digest"]
    assert staged["previous"] == "" and versions.active(folder, BUILD) is None
    assert versions.recover(store, NOW, folder)["state"] == "staged" and versions.active(folder, BUILD) is None
    waiting = versions.activate(store, NOW + 1, folder, name)
    assert waiting["deadline"] == NOW + 121 and waiting["attempts"] == 1
    now = versions.active(folder, BUILD)
    assert now == {"digest": name, "css": {"--growth-card-pad": "16px"},
                   "strings": {"growth.empty.title": "All quiet"}, "pending": True}
    assert versions.recover(store, NOW + 2, folder)["state"] == "pending_health"
    assert versions.running(store, NOW + 3, folder, name, ALL_FINE)
    assert versions.active(folder, BUILD)["pending"] is False
    again = versions.recover(store, NOW + 5000, folder)
    assert again == {"state": "verified", "reverted": False, "disable_auto": False, "reason": "", "back_to": ""}
    assert applied(folder) == name
    assert not [path for path in folder.rglob("*.tmp")]


def test_a_pack_for_another_build_is_not_applied(store, folder):
    name = verified(store, folder)
    assert versions.active(folder, BUILD)["digest"] == name
    assert versions.active(folder, "44d4d21") is None


def test_activating_needs_the_staged_pack(store, folder):
    name = versions.digest(pack())
    with pytest.raises(ValueError, match="Stage this change first"):
        versions.activate(store, NOW, folder, name)
    versions.stage(store, NOW, folder, pack())
    with pytest.raises(ValueError, match="Stage this change first"):
        versions.activate(store, NOW, folder, versions.digest(pack(17)))
    versions.decline(store, NOW, name)
    with pytest.raises(ValueError, match="said no"):
        versions.activate(store, NOW, folder, name)
    assert versions.active(folder, BUILD) is None


def test_the_file_is_checked_after_writing(store, folder, monkeypatch):
    real = versions._write

    def scrambled(path, data):
        real(path, data.replace(b"16", b"24") if path.parent.name == "staged" else data)

    monkeypatch.setattr(versions, "_write", scrambled)
    with pytest.raises(ValueError, match="not what was written"):
        versions.stage(store, NOW, folder, pack(16))
    assert not list((folder / "staged").iterdir()) and not (folder / "journal.json").exists()
    assert versions.records(store) == []


def test_a_damaged_staged_file_is_never_activated(store, folder):
    name = versions.stage(store, NOW, folder, pack(16))["digest"]
    path = folder / "staged" / f"{name}.json"
    path.write_bytes(path.read_bytes().replace(b"16", b"24"))
    with pytest.raises(ValueError, match="damaged or missing"):
        versions.activate(store, NOW + 1, folder, name)
    assert versions.active(folder, BUILD) is None
    path.write_text('{"schema":1,"parent":"f1ca033","tokens":{},"strings":{},"script":"x"}', encoding="utf-8")
    assert versions._staged(folder, name) is None


def test_a_damaged_active_file_is_not_applied_and_is_undone(store, folder):
    first = verified(store, folder, NOW, 16)
    second = verified(store, folder, NOW + 10, 18)
    (folder / "staged" / f"{second}.json").write_text("{}", encoding="utf-8")
    assert versions.active(folder, BUILD) is None
    told = versions.recover(store, NOW + 20, folder)
    assert told["reverted"] and told["disable_auto"] and told["back_to"] == first
    assert told["reason"] == versions.DAMAGED and applied(folder) == first
    (folder / "active.json").write_text("not json", encoding="utf-8")
    assert versions.active(folder, BUILD) is None
    told = versions.recover(store, NOW + 30, folder)
    assert told["reverted"] and told["back_to"] == "" and not (folder / "active.json").exists()
    assert [row["kind"] for row in versions.records(store)][:2] == ["rollback", "rollback"]


def test_the_report_must_be_whole_and_for_this_digest(store, folder):
    name = versions.stage(store, NOW, folder, pack())["digest"]
    with pytest.raises(ValueError, match="not the version waiting"):
        versions.running(store, NOW, folder, name, ALL_FINE)
    versions.activate(store, NOW + 1, folder, name)
    with pytest.raises(ValueError, match="not the version waiting"):
        versions.running(store, NOW + 2, folder, versions.digest(pack(17)), ALL_FINE)
    for checks in ({}, {"rendered": True, "health": True}, {**ALL_FINE, "recovery": False},
                   {**ALL_FINE, "health": 1}, None, [True, True, True]):
        assert versions.running(store, NOW + 2, folder, name, checks) is False
    assert versions.running(store, NOW + 122, folder, name, ALL_FINE) is False
    assert versions.active(folder, BUILD)["pending"] is True
    assert all(row["running_at"] is None for row in versions.records(store))
    assert versions.running(store, NOW + 100, folder, name, ALL_FINE) is True


# Faults

def test_a_launch_that_never_reports_is_undone_after_the_deadline(store, folder):
    first = verified(store, folder, NOW, 16)
    second = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    assert versions.recover(store, NOW + 20, folder)["reverted"] is False and applied(folder) == second
    told = versions.recover(store, NOW + 200, folder)
    assert told == {"state": "verified", "reverted": True, "disable_auto": True,
                    "reason": versions.NOT_IN_TIME, "back_to": first}
    assert applied(folder) == first and versions.active(folder, BUILD)["pending"] is False
    newest = versions.records(store)[0]
    assert newest["kind"] == "rollback" and newest["artifact_digest"] == second and newest["back_to"] == first
    assert newest["revert_reason"] == versions.NOT_IN_TIME and newest["running_at"] is None
    assert versions.recover(store, NOW + 300, folder)["reverted"] is False
    with pytest.raises(ValueError, match="not the version waiting"):
        versions.running(store, NOW + 301, folder, second, ALL_FINE)
    third = versions.stage(store, NOW + 400, folder, pack(18))
    assert versions.activate(store, NOW + 401, folder, third["digest"])["attempts"] == 2


def test_a_second_start_without_a_report_undoes_it(store, folder):
    name = versions.stage(store, NOW, folder, pack())["digest"]
    versions.activate(store, NOW + 1, folder, name)
    assert versions.recover(store, NOW + 5, folder)["state"] == "pending_health"
    told = versions.recover(store, NOW + 10, folder)
    assert told["reverted"] and told["disable_auto"] and told["reason"] == versions.TWO_STARTS
    assert versions.active(folder, BUILD) is None and told["state"] == "idle"
    assert (folder / "staged" / f"{name}.json").exists()


def test_a_report_clears_the_count_of_starts(store, folder):
    name = versions.stage(store, NOW, folder, pack())["digest"]
    versions.activate(store, NOW + 1, folder, name)
    versions.recover(store, NOW + 5, folder)
    assert versions.running(store, NOW + 6, folder, name, ALL_FINE)
    for later in (10, 20, 30):
        assert versions.recover(store, NOW + later, folder)["reverted"] is False
    assert applied(folder) == name


def test_a_clock_that_went_back_does_not_keep_a_pack_waiting_forever(store, folder):
    name = versions.stage(store, NOW, folder, pack())["digest"]
    versions.activate(store, NOW + 1, folder, name)
    told = versions.recover(store, NOW - 86400, folder)
    assert told["reverted"] and versions.active(folder, BUILD) is None


@pytest.mark.parametrize("call, new", [(1, False), (2, False), (3, True)])
@pytest.mark.parametrize("with_older", [False, True])
def test_power_cut_while_activating_leaves_old_or_new(store, folder, monkeypatch, call, new, with_older):
    older = verified(store, folder, NOW, 16) if with_older else None
    name = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    with monkeypatch.context() as patch:
        cut_at(patch, call)
        with pytest.raises(PowerCut):
            versions.activate(store, NOW + 11, folder, name)
    assert applied(folder) in (older, name)
    told = versions.recover(store, NOW + 12, folder)
    assert told["reverted"] is False
    assert applied(folder) == (name if new else older)
    if new:
        assert told["state"] == "pending_health" and versions.active(folder, BUILD)["pending"]
        assert versions.running(store, NOW + 13, folder, name, ALL_FINE)
    else:
        assert told["state"] == "staged"
        versions.activate(store, NOW + 13, folder, name)
        assert applied(folder) == name


@pytest.mark.parametrize("call", [1, 2])
def test_power_cut_while_staging_changes_nothing(store, folder, monkeypatch, call):
    older = verified(store, folder, NOW, 16)
    with monkeypatch.context() as patch:
        cut_at(patch, call)
        with pytest.raises(PowerCut):
            versions.stage(store, NOW + 10, folder, pack(18))
    assert versions.recover(store, NOW + 11, folder)["reverted"] is False and applied(folder) == older
    name = versions.stage(store, NOW + 12, folder, pack(18))["digest"]
    versions.activate(store, NOW + 13, folder, name)
    assert applied(folder) == name


@pytest.mark.parametrize("with_older, call", [(False, 1), (True, 1), (True, 2)])
def test_power_cut_while_undoing_ends_at_the_old_version(store, folder, monkeypatch, with_older, call):
    older = verified(store, folder, NOW, 16) if with_older else None
    name = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, name)
    with monkeypatch.context() as patch:
        cut_at(patch, call)
        with pytest.raises(PowerCut):
            versions._recover(store, NOW + 500, folder)
    assert applied(folder) in (older, name)
    told = versions.recover(store, NOW + 501, folder)
    assert applied(folder) == older
    assert told["reverted"] or versions._journal(folder)["state"] in ("verified", "idle")
    assert versions.recover(store, NOW + 502, folder)["reverted"] is False and applied(folder) == older
    assert "rollback" in [row["kind"] for row in versions.records(store)]


def test_read_only_storage_leaves_the_old_version_and_says_so(store, folder, monkeypatch):
    older = verified(store, folder, NOW, 16)
    name = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    for call in (1, 2, 3):
        with monkeypatch.context() as patch:
            cut_at(patch, call, PermissionError)
            with pytest.raises(ValueError, match="could not write"):
                versions.activate(store, NOW + 11, folder, name)
            assert applied(folder) in (older, name)
        assert versions.recover(store, NOW + 12, folder)["reverted"] is False
        if applied(folder) == name:
            assert versions._journal(folder)["state"] == "pending_health"
            versions.rollback(store, NOW + 13, folder, "back")
            versions.stage(store, NOW + 14, folder, pack(18))
        assert applied(folder) == older
    assert all(row["activated_at"] is None or row["artifact_digest"] == older or row["kind"] == "rollback"
               for row in versions.records(store))
    with monkeypatch.context() as patch:
        cut_at(patch, 1, PermissionError)
        patch.setattr(Path, "unlink", refused)
        with pytest.raises(ValueError, match="could not write"):
            versions.stage(store, NOW + 20, folder, pack(20))
        with pytest.raises(ValueError, match="could not write"):
            versions.rollback(store, NOW + 21, folder, "back")
    assert applied(folder) == older and versions.records(store)[0]["kind"] != "rollback"


def test_recover_reports_storage_it_cannot_write(store, folder, monkeypatch):
    name = versions.stage(store, NOW, folder, pack())["digest"]
    versions.activate(store, NOW + 1, folder, name)
    cut_at(monkeypatch, 1, PermissionError)
    told = versions.recover(store, NOW + 2, folder)
    assert told["state"] == "stuck" and told["disable_auto"] and told["reason"] == versions.CANNOT_WRITE


def test_the_version_before_is_gone_so_it_goes_back_to_none(store, folder):
    first = verified(store, folder, NOW, 16)
    second = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    (folder / "staged" / f"{first}.json").unlink()
    told = versions.recover(store, NOW + 500, folder)
    assert told["reverted"] and told["back_to"] == "" and told["state"] == "idle"
    assert versions.active(folder, BUILD) is None and not (folder / "active.json").exists()


def test_notes_that_cannot_be_read(store, folder):
    first = verified(store, folder, NOW, 16)
    (folder / "journal.json").write_text("{{", encoding="utf-8")
    assert versions.recover(store, NOW + 5, folder)["state"] == "verified" and applied(folder) == first
    second = versions.stage(store, NOW + 10, folder, pack(18))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    (folder / "journal.json").write_text('{"state": "pending_health", "digest": 7, "deadline": "soon"}', "utf-8")
    told = versions.recover(store, NOW + 12, folder)
    assert told["reverted"] and applied(folder) == first
    (folder / "journal.json").write_text('{"state": "happy"}', encoding="utf-8")
    assert versions.recover(store, NOW + 13, folder)["reverted"] is False and applied(folder) == first


# The owner's undo, and what is kept

def test_the_owner_sees_what_an_undo_changes_and_no_data_moves(store, folder, tmp_path):
    assert versions.rollback_preview(store, folder) is None
    with pytest.raises(ValueError, match="no change to undo"):
        versions.rollback(store, NOW, folder, "nothing there")
    first = verified(store, folder, NOW, 16)
    words = {"growth.empty.title": "All quiet"}
    second = versions.stage(store, NOW + 10, folder, pack(18, strings=words))["digest"]
    versions.activate(store, NOW + 11, folder, second)
    versions.running(store, NOW + 12, folder, second, ALL_FINE)
    settings = tmp_path / "settings.json"
    settings.write_text("the owner's own", encoding="utf-8")
    assert versions.rollback_preview(store, folder) == {
        "from": second, "to": first, "summary": "growth-card-pad: 14 px to 18 px; growth.empty.title: other words",
        "tokens": {"growth-card-pad": {"now": 18, "back_to": 16}},
        "strings": {"growth.empty.title": {"now": "All quiet", "back_to": None}},
        "compatible": True, "data": "No data is changed.", "restart": False}
    with pytest.raises(ValueError, match="Say why"):
        versions.rollback(store, NOW + 20, folder, " ")
    told = versions.rollback(store, NOW + 20, folder, "too wide")
    assert told["reverted"] and told["disable_auto"] is False and told["back_to"] == first
    assert applied(folder) == first and settings.read_text(encoding="utf-8") == "the owner's own"
    assert versions.rollback_preview(store, folder)["tokens"] == {"growth-card-pad": {"now": 16, "back_to": 14}}
    assert versions.rollback(store, NOW + 30, folder, "all of it")["back_to"] == ""
    assert versions.active(folder, BUILD) is None and (folder / "staged" / f"{second}.json").exists()
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file() and path.suffix == ".json") == [
        "settings.json"]


def test_pruning_never_takes_the_way_back(store, folder):
    made = []
    for step, pad in enumerate((10, 12, 16, 18, 20, 22)):
        made.append(verified(store, folder, NOW + step * 10, pad))
        os.utime(folder / "staged" / f"{made[-1]}.json", (NOW + step, NOW + step))
    waiting = versions.stage(store, NOW + 100, folder, pack(24))["digest"]
    os.utime(folder / "staged" / f"{waiting}.json", (NOW - 50, NOW - 50))
    with pytest.raises(ValueError, match="at least two"):
        versions.prune(folder, 1)
    assert versions.prune(folder, 20) == []
    assert sorted(versions.prune(folder, 5)) == sorted(made[:2])
    assert sorted(versions.prune(folder, 2)) == sorted(made[2:4])
    left = {path.stem for path in (folder / "staged").iterdir()}
    assert left == {made[5], made[4], waiting}
    versions.activate(store, NOW + 101, folder, waiting)
    assert versions.recover(store, NOW + 900, folder)["back_to"] == made[5] and applied(folder) == made[5]
