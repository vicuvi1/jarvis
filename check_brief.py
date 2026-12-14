"""Offline desktop state and briefing checks. Run with python check_brief.py."""

from pathlib import Path
from tempfile import mkdtemp

from playwright.sync_api import sync_playwright

from ui.offline_brief import Brief

root = Path(__file__).resolve().parent
out = root / "data" / "offline-checks"
out.mkdir(parents=True, exist_ok=True)
brief = Brief(Path(mkdtemp(prefix="run-", dir=out)))
errors = []


def shot(name):
    page.wait_for_timeout(450)
    page.screenshot(path=out / f"{name}.png", full_page=True)


with sync_playwright() as p:
    browser = p.chromium.launch(
        channel="msedge", headless=True, args=["--disable-background-networking", "--disable-sync"]
    )
    page = browser.new_page(viewport={"width": 1120, "height": 810}, offline=True)
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith("file:") else r.abort())
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(9000)
    page.expose_function("bridge", lambda *args: brief.command(*args))
    page.goto((root / "ui/web/brief.html").as_uri())
    page.evaluate("""() => {
      window.pywebview = {api:{command:bridge}};
      dispatchEvent(new Event("pywebviewready"));
    }""")
    page.wait_for_selector("#primary:enabled")
    shot("brief-ready")
    page.locator("#fail").check()
    page.locator("#primary").focus()
    page.evaluate("""() => {
      const mark = () => performance.now() - window.started;
      document.querySelector('#primary').addEventListener('click', () => {
        window.started = performance.now();
      }, {capture:true, once:true});
      new MutationObserver(() => {
        if (!window.ack) window.ack = mark();
        if (!window.firstRead && document.querySelector('#count').textContent.startsWith('3 /'))
          window.firstRead = mark();
      }).observe(document.querySelector('#note'), {childList:true});
    }""")
    page.keyboard.press("Enter")
    page.wait_for_selector('[data-status="running"]')
    page.wait_for_function("window.firstRead")
    ack, progress = page.evaluate("[ack,firstRead]")
    print(f"Acknowledgment {ack:.0f} ms, first batch {progress:.0f} ms", flush=True)
    assert ack < 300 and progress < 1000
    page.locator("#scope").press("Enter")
    page.locator("#ask").fill("Include university messages")
    page.keyboard.press("Enter")
    page.wait_for_function(
        """document.querySelector('#chat').textContent.includes("I'll include")"""
    )
    page.locator("#ask").fill("What time is it?")
    page.keyboard.press("Enter")
    page.wait_for_selector('[data-status="partial"]')
    assert page.locator("article").count() == 3
    shot("brief-partial")
    original = brief.path
    brief = Brief(brief.folder)
    page.reload()
    page.evaluate("""() => {
      window.pywebview = {api:{command:bridge}};
      dispatchEvent(new Event("pywebviewready"));
    }""")
    page.wait_for_selector('[data-status="partial"]')
    assert brief.path == original
    page.locator("#primary").press("Enter")
    page.wait_for_selector('[data-status="done"]')
    shot("brief-done")
    assert list(brief.folder.glob("*.docx")) == [original]
    for width in (390, 768, 1120):
        page.set_viewport_size({"width": width, "height": 810})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#primary").press("Enter")
    page.locator("#stop").press("Enter")
    page.wait_for_selector('[data-status="cancelled"]')
    print("Verified briefing, reminder retry, cancellation and widths.", flush=True)
    page.goto((root / "ui/web/index.html").as_uri())
    page.evaluate("""() => {
        setStage(true);
        $('stage').inert = $('talk').inert = false;
        lastStatus = 'idle';
        setStatus('idle');
    }""")
    shot("idle")
    page.evaluate("setStatus('listening')")
    shot("listening")
    page.evaluate("""() => {
      setStatus('idle');
      window.job = {id:1, goal:'Inbox briefing', kind:'background', status:'running',
        started: Date.now()/1000, secs:5, counts:{steps:40,step:1}, plan:[],
        steps:[{title:'Reading messages',status:'running'}]};
      showWork(job);
    }""")
    shot("running")
    page.evaluate(
        "showConfirm('Send the sample reply to Alex?', 'Sample draft · Confirming the studio booking.')"
    )
    shot("approval")
    page.evaluate("showConfirm(null); openDrawer(null)")
    for status in ("failed", "cancelled", "partial", "incomplete", "review", "done"):
        page.evaluate(
            """s => {job.status=s; job.steps[0].status=s==='done'?'ok':'error';
          showWork(job);
          if ($('stage-job').querySelector('.stage-job-step').textContent!==TASK_STATUS[s])
            throw Error('Incorrect stage status');
        }""",
            status,
        )
        if status in ("failed", "done"):
            shot(status)
    page.evaluate("""() => {
      const sample = (id,goal,status) => ({...job,id:'task-'+id,goal,status,
        started:Date.now()/1000-60*id,steps:[],priority:0});
      const jobs = [
        sample(4,'Prepare the university briefing','queued'),
        {...sample(3,'Compare laptop prices','running'),step:'Checking sources'},
        sample(2,'Review the studio booking reply','asking'),
        {...sample(1,'Summarize yesterday’s notes','review'),board:true,
          result:'Three decisions and two follow-ups are ready to review.'}
      ];
      const data = {jobs, quiet:{available:false}};
      window.actions = [];
      window.pywebview = {api:{
        automation:async()=>data,
        prioritize_task:async id=>{actions.push(['priority',id]);return data},
        cancel_task:async id=>{actions.push(['cancel',id]);return data},
        show_report:async id=>{actions.push(['report',id]);return true}
      }};
      jobs.forEach(showWork);
      openPanel('activity');
      renderAutomation(data);
    }""")
    assert page.locator("#job-summary").inner_text() == "2 active · 1 queued · 1 recent"
    shot("queue")
    assert "undefined" not in page.locator("#stage-job").text_content()
    assert page.locator("#stage-job h3").text_content() == "Review the studio booking reply"
    for name in ("Prioritize · Prepare", "Cancel · Compare", "Open report · Summarize"):
        page.get_by_role("button", name=name).press("Enter")
    assert page.evaluate("actions") == [
        ["priority", "task-4"], ["cancel", "task-3"], ["report", "task-1"]]
    page.evaluate("""() => {
      openPanel('about');
      const about = {name:'Victor', suggestions:[], tidied:[], lessons:[], facts:[
        {id:1,text:'Keep weekly briefings to one page',pinned:true},
        {id:2,text:'I prefer afternoon meetings',pinned:false}
      ]};
      refreshDashboard = () => {};
      window.pywebview.api.change_about_you = async (action, id) => {
        about.facts.find(f => f.id === id).pinned = action === 'pin';
        return about;
      };
      renderAbout(about);
    }""")
    assert page.locator('#facts .job-pin[aria-pressed=true]').count() == 1
    shot("memory")
    page.locator('#facts .job-pin[aria-pressed=false]').press("Enter")
    assert page.locator('#facts .job-pin[aria-pressed=true]').count() == 2
    page.evaluate("""() => {
      offersFrom({today:{questions:0}, briefing:'task-9'})[0].run();
    }""")
    assert "same format as task-9" in page.locator("#ask-input").input_value()
    browser.close()
    assert not errors, errors
    print("Desktop states passed.")
