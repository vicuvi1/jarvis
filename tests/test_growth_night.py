"""Growth's night shift (plugins/growth/night.py): it reads Jarvis's own code while the owner sleeps. A pretend
AI, a real small git checkout, a pretend clock; nothing here reaches the network."""
import asyncio
import json
import subprocess
import threading
import zipfile
from datetime import datetime
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect, sync_playwright

from core import llm, problems, providers, usage
from core.db import connect, open_shared
from core.settings import Settings
from plugins.growth import manifest, night, night_text, phone_report, planner, source_policy
from plugins.growth.watcher import Watcher
from tests.desktop_page import chromium, open_page, press
from ui.growth import growth

NOW = datetime(2027, 1, 5, 2, 0).timestamp()
BROKEN = '''"""Adds up."""


def average(numbers):
    return sum(numbers) / len(numbers)


def total(numbers):
    return sum(numbers)
'''
FOUND = """<finding>
<kind>bug</kind>
<title>An empty list crashes average</title>
<why>With no numbers it divides by zero, so the user gets no answer.</why>
<before>
    return sum(numbers) / len(numbers)
</before>
<after>
    return sum(numbers) / len(numbers) if numbers else 0.0
</after>
</finding>"""


class PretendAI:
    """Answers like a model: a finding for the file with `average`, nothing for the rest, and a verdict."""

    def __init__(self, verdict="real", finding=FOUND, error=None):
        self.verdict, self.finding, self.error, self.asked = verdict, finding, error, []

    async def __call__(self, messages, *, system, model, provider, log_usage, max_tokens, **_):
        words = messages[0]["content"]
        self.asked.append((system, words, model))
        self.most = max_tokens
        if self.error:
            raise self.error
        text = f"<verdict>{self.verdict}</verdict> Because." if system == night_text.DOUBT else (
            self.finding if "def average" in words else "<nothing/>")
        reply = llm.Reply([SimpleNamespace(type="text", text=text)], "end_turn", model, llm.Usage(1000, 100), 0.001)
        log_usage(model, 1000, 100, 0, 0)
        return reply


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *args], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def shift(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    root = tmp_path / "source"
    for name, text in {"core/build.py": "BUILD = 1\n", "core/sums.py": BROKEN, "voice/say.py": "WORDS = ['hello']\n",
                       "android/app/src/main/kotlin/app/jarvis/phone/Line.kt": "class Line { }\n",
                       "core/token_store.py": "KEY = 'never read'\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "start")
    db, store = connect(tmp_path / "jarvis.db"), open_shared(tmp_path / "growth.db")
    app = SimpleNamespace(private=False)
    ctx = SimpleNamespace(main_db=db, store=store, is_private=lambda: app.private,
                          log=SimpleNamespace(warning=lambda *_: None))
    monkeypatch.setattr(manifest, "packed", lambda: None)
    watcher = Watcher(ctx)
    watcher.source_root = lambda: {"root": root, "same": True, "why": ""}
    made = watcher.night
    made.clock = lambda: clock.now
    made.idle_secs = lambda: clock.idle
    clock = SimpleNamespace(now=NOW, idle=3600)
    made.ask = PretendAI()
    made.packed = tmp_path / "none.zip"
    yield SimpleNamespace(night=made, watcher=watcher, root=root, db=db, store=store, app=app, clock=clock, tmp=tmp_path)
    store.close()
    db.close()


def work(shift, steps=20):
    """The night's steps, as the plugin's loop takes them."""
    async def go():
        for _ in range(steps):
            if not await shift.night.step():
                return
    asyncio.run(go())


def page(shift, action="night", value=None):
    return shift.watcher.page(action, value)


def ready(shift, **choice):
    page(shift, "night_connect", {"service": "Claude"})
    page(shift, "night_set", {"on_": 1, **choice})


def test_a_night_reads_everything_and_shows_before_and_after(shift):
    ready(shift)
    work(shift)
    seen = page(shift)["night"]
    find = seen["finds"][0]
    assert (find["path"], find["line"], find["kind"]) == ("core/sums.py", 5, "bug")
    assert find["before"].strip() == "return sum(numbers) / len(numbers)" and find["after"].endswith("if numbers else 0.0")
    assert seen["read"] == seen["all"] == 4, "the key file is never read, the phone app's code is"
    assert not any("never read" in words for _, words, _ in shift.night.ask.asked)
    assert seen["nights"][0] | {"state": "done", "parts": 4, "found": 1, "fixed": 1, "requests": 5} == seen["nights"][0]
    assert seen["nights"][0]["dollars"] == pytest.approx(0.005)
    assert "I read 4 parts of my own code and found 1 thing to fix. 1 fix is ready" in seen["words"]
    assert usage.spent_today(shift.db, datetime.now()) == 0, "the night has its own limit"
    assert [area["read"] for area in seen["areas"]] == [2, 1, 1]


def test_the_fix_is_a_commit_on_its_own_branch_and_nothing_else_moves(shift):
    (shift.root / "voice" / "say.py").write_text("WORDS = ['my own change']\n", encoding="utf-8")
    before = git(shift.root, "rev-parse", "HEAD"), git(shift.root, "status", "--porcelain"), git(shift.root, "branch", "--show-current")
    ready(shift)
    work(shift)
    assert before == (git(shift.root, "rev-parse", "HEAD"), git(shift.root, "status", "--porcelain"), git(shift.root, "branch", "--show-current"))
    assert "if numbers else 0.0" in git(shift.root, "show", f"{night.BRANCH}:core/sums.py")
    assert git(shift.root, "diff", "--name-only", "main", night.BRANCH) == "core/sums.py"
    assert "Growth's night shift" in git(shift.root, "log", "-1", "--format=%B", night.BRANCH)
    assert (shift.root / "core" / "sums.py").read_text(encoding="utf-8") == BROKEN
    assert not (shift.root / ".git" / "jarvis-growth-index").exists()


def test_without_the_branch_it_only_shows_them(shift):
    ready(shift, fix=0)
    work(shift)
    assert page(shift)["night"]["finds"][0]["commit_"] == ""
    assert night.BRANCH not in git(shift.root, "branch", "--list", night.BRANCH)


@pytest.mark.parametrize(("ai", "why"), [
    (PretendAI(verdict="wrong"), "the second look said no"),
    (PretendAI(verdict="unsure"), "in doubt it is left out"),
    (PretendAI(finding=FOUND.replace("return sum(numbers) / len(numbers)\n</before>", "return 1 / 0\n</before>")), "lines that aren't there"),
    (PretendAI(finding=FOUND.replace("if numbers else 0.0", "if numbers else (")), "a file nobody could read any more"),
])
def test_what_does_not_hold_is_thrown_away(shift, ai, why):
    shift.night.ask = ai
    ready(shift)
    work(shift)
    seen = page(shift)["night"]
    assert not seen["finds"] and seen["nights"][0]["thrown"] == 1 and seen["read"] == 4, why


def test_it_waits_for_the_night_an_idle_pc_and_ends_with_its_limits(shift):
    ready(shift, start=1, until=6, parts=2)
    shift.clock.now = datetime(2027, 1, 4, 22, 0).timestamp()
    work(shift, 1)
    assert not shift.night.run(), "not at ten in the evening"
    shift.clock.now, shift.clock.idle = NOW, 30
    work(shift, 1)
    assert not shift.night.run(), "somebody is at the PC"
    shift.clock.idle = 3600
    work(shift, 1)
    assert shift.night.run()
    shift.clock.idle = 5
    work(shift, 1)
    assert shift.night.waits == "you are at the PC" and shift.night.run()["parts"] == 1
    shift.clock.idle = 3600
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["parts"] == 2 and "2 parts" in last["why"]
    work(shift)
    assert len(page(shift)["night"]["nights"]) == 1, "once a night"
    shift.clock.now += 86400
    work(shift)
    assert page(shift)["night"]["read"] == 4, "the next night goes on where this one ended"


def test_good_night_starts_it_and_private_chat_stops_it(shift):
    assert not shift.night.good_night(), "nothing is switched on"
    ready(shift)
    shift.clock.now, shift.clock.idle = datetime(2027, 1, 4, 23, 0).timestamp(), 3
    assert shift.night.good_night()
    assert shift.night.run()["ends"] == datetime(2027, 1, 5, 6, 0).timestamp()
    shift.app.private = True
    work(shift, 3)
    assert shift.night.waits == "Growth is paused" and not shift.night.ask.asked
    assert page(shift) == {"private": True}
    shift.app.private = False
    work(shift)
    assert page(shift)["night"]["read"] == 4


def test_the_money_for_one_night_is_never_passed(shift):
    ready(shift, cents=0)
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["requests"] == 0 and "The most for one night" in last["why"]


def test_a_service_that_refuses_ends_the_night_and_says_what_to_do(shift):
    ready(shift)
    shift.night.ask = PretendAI(error=llm.LLMError("other", "Error code: 401 - invalid api key"))
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["state"] == "failed" and last["why"] == "Claude rejected the key. Paste it again."


def test_too_many_requests_wait_and_nothing_is_lost(shift):
    ready(shift)
    good, shift.night.ask = shift.night.ask, PretendAI(error=llm.LLMUnavailable("limit", "429"))
    work(shift, 2)
    assert len(shift.night.ask.asked) == 1 and "too many requests" in shift.night.waits
    shift.clock.now += night.REST_SECS["limit"] + 1
    shift.night.ask = good
    work(shift)
    assert page(shift)["night"]["read"] == 4


def test_a_finding_that_was_fixed_moves_to_what_changed_and_a_no_stays_a_no(shift):
    ready(shift)
    work(shift)
    (shift.root / "core" / "sums.py").write_text(BROKEN.replace("/ len(numbers)", "/ max(len(numbers), 1)"), encoding="utf-8")
    seen = page(shift)["night"]
    assert not seen["finds"] and seen["changed"][0]["title"] == "An empty list crashes average"
    (shift.root / "core" / "sums.py").write_text(BROKEN + "\n", encoding="utf-8")
    page(shift, "night_decide", {"id": seen["changed"][0]["id"], "state": "no"})
    page(shift, "night_start")
    work(shift)
    seen = page(shift)["night"]
    assert not seen["finds"] and seen["counts"] == {"no": 1}


def test_files_with_errors_come_first_and_only_code_lines_are_told(shift):
    problems.save(shift.db, "error", "voice.say:hello", "The user said my secret plan (KeyError)",
                  'Traceback\n  File "C:\\Users\\somebody\\jarvis\\voice\\say.py", line 1, in hello\nKeyError: my secret plan')
    ready(shift)
    work(shift, 1)
    words = shift.night.ask.asked[0][1]
    assert 'path="voice/say.py"' in words and "hello: KeyError, 1 times. say.py, line 1, in hello" in words
    assert "secret" not in words and "somebody" not in words


def test_an_installed_jarvis_reads_the_source_it_came_with(shift):
    shift.night.packed = night.pack(shift.tmp / "app", shift.root)
    with zipfile.ZipFile(shift.night.packed) as packed:
        assert "core/token_store.py" not in packed.namelist() and "core/sums.py" in packed.namelist()
    shift.watcher.source_root = lambda: None
    ready(shift)
    work(shift)
    find = page(shift)["night"]["finds"][0]
    assert find["path"] == "core/sums.py" and find["commit_"] == "", "there is no checkout to commit to"
    assert "```diff\n-    return sum(numbers) / len(numbers)\n+" in page(shift, "night_copy")["text"]


def test_a_service_is_connected_with_one_key(shift, monkeypatch):
    class Client:
        def __init__(self, **_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass

        def get(self, url, headers):
            seen.append((url, headers["Authorization"]))
            names = ["models/gemini-3.0-flash", "models/gemini-3.5-flash", "models/gemini-3.5-flash-lite", "models/gemini-4-pro",
                     "models/gemini-3.5-flash-image", "models/text-embedding-004", "models/gemini-4.0-flash-preview"]
            return SimpleNamespace(status_code=code[0], json=lambda: {"data": [{"id": name} for name in names]})

    seen, code = [], [401]
    monkeypatch.setattr("httpx.Client", Client)
    with pytest.raises(ValueError, match="rejected this key"):
        page(shift, "night_connect", {"service": "Google Gemini", "key": "AIza-wrong"})
    assert not Settings(shift.db).get("providers"), "a wrong key saves nothing"
    code[0] = 200
    made = page(shift, "night_connect", {"service": "Google Gemini", "key": " AIza-right "})
    assert made["connected"] == {"service": "Google Gemini", "model": "gemini-3.5-flash"}
    assert seen[-1] == ("https://generativelanguage.googleapis.com/v1beta/openai/models", "Bearer AIza-right")
    saved = Settings(shift.db).get("providers")[0]
    assert providers.api_key(saved) == "AIza-right" and "AIza-right" not in str(made)
    assert "gemini-4-pro" in page(shift, "night_models")["models"]
    page(shift, "night_model", {"model": "gemini-4-pro"})
    assert page(shift)["night"]["ai"]["model"] == "gemini-4-pro" and len(providers.accounts(Settings(shift.db).all())) == 1
    page(shift, "night_connect", {"service": "Google Gemini", "key": "AIza-new"})
    assert providers.api_key(Settings(shift.db).get("providers")[1]) == "AIza-new", "one account, one key"


@pytest.mark.parametrize(("service", "names", "best"), [
    ("Grok (xAI)", ["grok-4", "grok-3-mini", "grok-code-fast-1", "grok-2-image"], "grok-code-fast-1"),
    ("Kimi (Moonshot)", ["moonshot-v1-8k", "kimi-k2.5", "kimi-k3", "kimi-latest"], "kimi-k3"),
    ("Qwen (Alibaba)", ["qwen-plus", "qwen3-coder-plus", "qwen-vl-ocr", "qwen3-tts"], "qwen3-coder-plus"),
    ("NVIDIA (Nemotron)", ["meta/llama-3.3-70b", "nvidia/llama-3.3-nemotron-super-49b-v1", "nvidia/nv-embed"], "nvidia/llama-3.3-nemotron-super-49b-v1"),
    ("OpenAI", ["gpt-5-mini", "gpt-5.2", "gpt-5.2-mini", "gpt-4o-mini-tts"], "gpt-5.2-mini"),
    ("Something new", ["a-1", "a-3-preview", "a-2"], "a-2"),
])
def test_a_good_model_is_picked(service, names, best):
    assert providers.good_model(service, [name for name in names if not providers.NOT_FOR_CHAT.search(name)]) == best


def test_every_service_has_a_page_for_its_key():
    assert {name for name, address in providers.PRESETS.items() if address.startswith("https")} == set(providers.KEY_PAGES)
    assert set(providers.GOOD_MODELS) == set(providers.PRESETS)
    assert all(page.startswith("https://") for page in providers.KEY_PAGES.values())


def test_a_long_file_is_cut_where_something_new_begins():
    text = "\n\n".join(f"def f{number}():\n    return {number}" for number in range(400))
    parts = night_text.split(text)
    assert all(len(lines) <= night_text.MOST_LINES for _, lines in parts) and next(first for first, _ in parts) == 1
    assert all(lines[0].startswith("def ") for _, lines in parts)
    assert [line for _, lines in parts for line in lines] == text.splitlines()


def test_changes_are_only_text(tmp_path):
    assert night_text.changed("a.js", "if (a) {\n  b();\n}\n", "  b();", "  b(;")[1]
    assert night_text.changed("a.js", "if (a) {\n  b();\n}\n", "  b();", "  c();") == ("if (a) {\n  c();\n}\n", "")
    assert night_text.changed("a.py", "x = 1\nx = 1\n", "x = 1", "x = 2")[1], "twice: nobody knows which"
    assert night_text.changed("a.py", "x = 1  \ny = 2\n", "x = 1", "") == ("y = 2\n", "")


def test_the_phone_apps_code_may_be_read(shift):
    inside = shift.root / "android/app/src/main/kotlin/app/jarvis/phone/Line.kt"
    assert source_policy.allowed(shift.root, inside, "rules") and source_policy.allowed(shift.root, inside, "manifest")


def test_the_page_never_waits_for_the_minute_timer(shift):
    """A review can hold the watcher's lock for a while; the night's page and its requests don't need it."""
    held, done = threading.Event(), threading.Event()

    def hold():
        with shift.watcher.lock:
            held.set()
            done.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    try:
        answer = {}
        reader = threading.Thread(target=lambda: answer.update(shift.night.page("night")))
        reader.start()
        reader.join(3)
        assert "night" in answer
    finally:
        done.set()
        thread.join()


def test_the_phone_hears_about_the_last_night_only(shift):
    ready(shift)
    work(shift)
    assert "I read 4 parts of my own code" in phone_report.report(shift.watcher, NOW + 3600)["words"]
    assert "I read" not in phone_report.report(shift.watcher, NOW + 3 * 86400)["words"]


# The page (ui/web/growth_night.js), with the real night behind it


def on_the_page(shift, go, width=1280, height=900, called=()):
    """Opens the night shift in the real window; each click reaches the real NightShift, as ui/growth.py does it."""
    app = SimpleNamespace(manager=SimpleNamespace(private=False), plugin=lambda name: SimpleNamespace(watcher=shift.watcher),
                          connect_claude=lambda key: called.append(key) or {"error": None if key == "good-key" else "Claude rejected the key."})
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        page_, errors = open_page(browser, width=width, height=height, room="night")
        page_.set_default_timeout(5000)
        page_.expose_function("growthOnThePc", lambda action, value=None: json.loads(json.dumps(growth(app, action, value))))
        page_.evaluate("sampleAnswers.copy_text = true; pywebview.api = new Proxy(pywebview.api, { get: (api, name) => name === 'growth' ? growthOnThePc : api[name] })")
        press(page_, "#growth-button")
        go(page_)
        browser.close()
    assert errors == []


def test_the_page_sets_the_night_up_and_shows_each_find_before_and_after(shift, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    keys = []

    def go(page):
        expect(page.locator("#night-title")).to_have_text("Let Jarvis improve itself while you sleep")
        assert page.locator("#night-go").is_hidden() and page.locator("#night-plan").is_hidden() and page.locator("#growth-tabs").is_hidden()
        page.click(".night-service:has-text('Claude')")
        page.fill("#night-key-field", "bad-key")
        page.click("#night-connect")
        expect(page.locator("#growth-error")).to_have_text("Claude rejected the key.")
        assert page.input_value("#night-key-field") == ""
        monkeypatch.setenv("ANTHROPIC_API_KEY", "good-key")
        page.fill("#night-key-field", "good-key")
        page.press("#night-key-field", "Enter")
        expect(page.locator("#night-ai-title")).to_have_text("Works with Claude")
        assert keys == ["bad-key", "good-key"] and "good-key" not in page.content()
        page.focus("#night-model")
        expect(page.locator("#night-model option")).to_have_count(3)
        page.select_option("#night-model", night.CLAUDE_MODELS[1])
        page.wait_for_function("() => document.getElementById('night-title').textContent === 'Ready to work'")
        page.select_option("#night-start", "2")
        page.locator("#night-on").check(force=True)
        expect(page.locator("#night-title")).to_have_text("Works tonight from 02:00 to 06:00")
        assert shift.night.choice() | {"start": 2, "on_": 1, "model": night.CLAUDE_MODELS[1]} == shift.night.choice()
        page.click("#night-go")
        expect(page.locator("#night-title")).to_have_text("Working on itself")
        asyncio.run_coroutine_threadsafe(shift.night.step(), loop).result(20)
        asyncio.run_coroutine_threadsafe(shift.night.step(), loop).result(20)
        expect(page.locator("#night-trail li")).to_have_count(2)
        while asyncio.run_coroutine_threadsafe(shift.night.step(), loop).result(20):
            pass
        expect(page.locator("#night-finds-title")).to_have_text("1 thing to fix")
        changed = page.locator(".night-diff tr:has(.new)")
        expect(changed.locator(".code").nth(0)).to_have_text("return sum(numbers) / len(numbers)")
        expect(changed.locator(".code").nth(1)).to_have_text("return sum(numbers) / len(numbers) if numbers else 0.0")
        assert page.locator("#night-areas tbody tr").count() == 3 and page.locator("#night-nights tbody tr").count() == 1
        page.click(".night-find button:has-text('Copy for Claude')")
        expect(page.locator("#night-copied")).to_be_visible()
        assert "core/sums.py" in page.evaluate("calls.find(([name]) => name === 'copy_text')[1]")
        page.click(".night-find button:has-text('Done')")
        expect(page.locator("#night-finds-title")).to_have_text("Nothing to fix right now")
        page.click(".night-change-row summary")
        expect(page.locator(".night-change-row .night-diff")).to_be_visible()

    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    try:
        on_the_page(shift, go, called=keys)
    finally:
        loop.call_soon_threadsafe(loop.stop)


@pytest.mark.parametrize(("width", "height"), [(1440, 900), (1024, 768), (800, 720)])
def test_the_page_fits_and_details_are_one_click_away(shift, width, height):
    ready(shift)
    work(shift)

    def go(page):
        expect(page.locator(".night-find")).to_have_count(1)
        assert page.evaluate("document.getElementById('growth').scrollWidth <= document.getElementById('growth').clientWidth")
        page.click("#growth-rooms [data-room=details]")
        expect(page.locator("#growth-review-now")).to_be_visible()
        assert page.locator("#night").is_hidden()
        press(page, "#home-button")
        press(page, "#growth-button")
        expect(page.locator("#growth-review-now")).to_be_visible()
        page.click("#growth-rooms [data-room=night]")
        expect(page.locator(".night-find")).to_be_visible()

    on_the_page(shift, go, width, height)


class Scripted(PretendAI):
    """Like PretendAI, but `special(system, words, most)` may say otherwise: an exception, or a stop reason."""

    def __init__(self, special):
        super().__init__()
        self.special = special

    async def __call__(self, messages, *, system, **more):
        reply = await super().__call__(messages, system=system, **more)
        said = self.special(system, messages[0]["content"], self.most)
        if isinstance(said, Exception):
            raise said
        reply.stop_reason = said or reply.stop_reason
        return reply


def test_what_was_read_is_not_paid_for_again_when_the_doubting_is_cut_short(shift):
    busy = [True]
    shift.night.ask = Scripted(lambda system, *_: llm.LLMUnavailable("limit", "429") if system == night_text.DOUBT and busy else None)
    ready(shift)
    work(shift, 6)
    assert "too many requests" in shift.night.waits
    busy.clear()
    shift.clock.now += night.REST_SECS["limit"] + 1
    work(shift)
    seen = page(shift)["night"]
    assert seen["read"] == 4 and seen["nights"][0]["found"] == len(seen["finds"]) == 1
    about = [system for system, words, _ in shift.night.ask.asked if "def average" in words]
    assert about.count(night_text.FIND) == 1 and about.count(night_text.DOUBT) == 2


def test_one_part_the_service_refuses_does_not_end_the_night(shift):
    shift.night.ask = Scripted(lambda system, words, most: llm.LLMError("other", "400 - blocked") if "hello" in words else None)
    ready(shift)
    work(shift)
    seen = page(shift)["night"]
    assert seen["nights"][0] | {"state": "done", "parts": 3, "skipped": 1} == seen["nights"][0]
    assert "The AI gave no whole answer for 1." in seen["words"]


def test_a_service_that_refuses_everything_ends_it(shift):
    shift.night.ask = Scripted(lambda *_: llm.LLMError("other", "400 - blocked"))
    ready(shift)
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["state"] == "failed" and len(shift.night.ask.asked) == night.MOST_REFUSED and "refused the request" in last["why"]


def test_an_answer_that_was_cut_off_gets_more_room_once(shift):
    shift.night.ask = Scripted(lambda system, words, most: "max_tokens" if "def average" in words and most == night.ANSWER_TOKENS else None)
    ready(shift)
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["found"] == 1 and last["skipped"] == 0
    shift.night.ask = Scripted(lambda *_: "max_tokens")
    shift.clock.now += night.AGAIN_SECS + 86400
    work(shift)
    last = page(shift)["night"]["nights"][0]
    assert last["parts"] == 0 and last["skipped"] == 4, "cut off twice isn't read"


def test_the_limits_count_for_the_whole_night_however_often_it_is_begun(shift):
    ready(shift, parts=2)
    page(shift, "night_start")
    work(shift)
    assert page(shift)["night"]["nights"][0]["parts"] == 2
    with pytest.raises(ValueError, match="The 2 parts for one night are read"):
        page(shift, "night_start")
    work(shift)
    assert len(page(shift)["night"]["nights"]) == 1, "not by the clock either"


def test_the_branch_rests_while_the_owner_has_it_open_and_follows_their_own_work(shift):
    git(shift.root, "checkout", "-q", "-b", night.BRANCH)
    ready(shift)
    work(shift)
    find = page(shift)["night"]["finds"][0]
    assert find["commit_"] == "" and git(shift.root, "rev-parse", night.BRANCH) == git(shift.root, "rev-parse", "main")
    git(shift.root, "checkout", "-q", "main")
    (shift.root / "voice" / "say.py").write_text("WORDS = ['newer']\n", encoding="utf-8")
    git(shift.root, "commit", "-qam", "my own work")
    assert night.commit_fix(shift.root, find)
    assert git(shift.root, "rev-parse", f"{night.BRANCH}~1") == git(shift.root, "rev-parse", "main"), "it stands on the newest"


def test_a_pause_until_tomorrow_holds_for_the_night_too(shift):
    ready(shift)
    planner.pause(shift.store, shift.clock.now, shift.clock.now + 3600)
    work(shift)
    assert not shift.night.run() and not shift.night.ask.asked
    with pytest.raises(ValueError, match="Growth is paused"):
        page(shift, "night_start")
    shift.clock.now += 3601
    work(shift)
    assert page(shift)["night"]["read"] == 4
