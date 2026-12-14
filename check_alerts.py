"""Offline UI smoke checks with a stub desktop bridge."""
from pathlib import Path

from playwright.sync_api import sync_playwright

from core.settings import DEFAULTS

root = Path(__file__).resolve().parent
out = root / "data" / "offline-checks"
out.mkdir(parents=True, exist_ok=True)
errors = []


def shot(name):
    page.wait_for_timeout(450)
    page.screenshot(path=out / f"{name}.png")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True,
                                args=["--disable-background-networking", "--disable-sync"])
    page = browser.new_page(viewport={"width": 1180, "height": 800}, offline=True)
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort())
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(3500)
    page.goto((root / "ui/web/index.html").as_uri())
    page.evaluate("""prefs => {
      state = {settings:prefs};
      window.modes = [];
      window.pywebview = {api:{
        set_alert:async(k,v)=> k==='alerts_until' && v ? Date.now()/1000 + v*60 : v,
        player:async()=>null, set_big_screen:on=>modes.push(on)
      }};
      $('talk').inert = false;
      lastStatus = 'idle';
      setStatus('idle');
      fillAlerts();
    }""", DEFAULTS)
    assert page.locator("#stage").is_hidden()
    shot("window")
    page.locator("#stage-button").click()
    shot("full")
    page.locator("#stage-exit").click()
    page.keyboard.press("F11")
    page.keyboard.press("Escape")
    assert page.evaluate("modes") == [True, False, True, False], errors
    page.locator("#alerts-button").click()
    shot("notifications")
    page.locator("#alerts_voice").select_option("timers")
    page.locator('[data-pause="60"]').click()
    page.locator('[data-pause="0"]').click()
    page.locator("#mini_corner").select_option("top-left")
    assert page.evaluate("state.settings.mini_corner") == "top-left"
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 760, "height": 560})
    page.keyboard.press("F11")
    shot("small-full")
    page.locator("#stage-alerts").click()
    assert page.locator(".settings-footer").is_hidden()
    page.keyboard.press("Escape")
    assert page.evaluate("stageOn")
    page.locator("#stage-exit").click()
    page.locator("#stage-button").click()
    page.locator("#stage-chat").click()
    page.wait_for_timeout(450)
    page.locator("#stage-exit").click()
    assert page.locator("#settings-button").bounding_box()["y"] < 535
    shot("small-window")
    page.set_viewport_size({"width": 396, "height": 176})
    page.goto((root / "ui/web/mini.html").as_uri())
    page.evaluate("""() => {
      window.actions = [];
      window.pywebview = {api:{dismiss:()=>actions.push('dismiss'),open:()=>actions.push('open')}};
      mini.onEvent({type:'user',text:'When is the design review?'});
      mini.onEvent({type:'status',value:'speaking'});
      mini.onEvent({type:'assistant',text:'Tomorrow at 10 AM. You have 30 minutes free beforehand to review your notes.'});
    }""")
    shot("mini")
    page.locator("#dismiss").click()
    page.evaluate("ask('Move the design review to tomorrow at 10 AM?')")
    shot("approval-mini")
    assert page.locator("#yes").is_visible()
    page.evaluate("ask('Long request '.repeat(60))")
    assert page.locator("#yes").is_hidden()
    page.locator("#look").click()
    assert page.evaluate("actions") == ["dismiss", "open"]
    browser.close()
    assert not errors, errors
    print("Window, full screen, notifications and Mini Jarvis passed.")
