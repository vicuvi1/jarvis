"""Local smoke check. Run python tests/check_signal.py with Chrome installed."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def check_signal():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1280, "height": 820})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((Path(__file__).resolve().parents[1] / "ui/web/index.html").as_uri())
        page.evaluate("""() => {
            window.pywebview = {api: {set_big_screen() {}, async player() {return null}}};
            refreshDashboard = async () => {}; // No live dashboard in this isolated stage test.
            $("stage").inert = false;
            setStatus("idle");
            setStage(true);
            document.addEventListener("stage-activity", e => window.activity = e.detail);
        }""")
        label = page.locator("#stage-state")
        step = page.locator("#signal-step")

        def work(status, title="Research", job="one", kind="now"):
            page.evaluate("""([status, title, id, kind]) => jarvis.onEvent({
                type: "work", work: {id, kind, status, goal: "Brief", secs: 2,
                    steps: [{title, detail: "", status: status === "working" ? "running" : "ok"}]}
            })""", [status, title, job, kind])

        work("done", job="old", kind="background")
        expect(label).to_have_text("Mic ready")
        work("working")
        expect(label).to_have_text("Working")
        expect(step).to_have_text("Research")
        page.click("#dismiss-chat")
        step.click()
        expect(page.locator(".main")).to_be_visible()
        page.evaluate('showConfirm("Save the draft?")')
        expect(label).to_have_text("Waiting for your approval")
        expect(step).to_be_hidden()
        page.evaluate('showConfirm("")')
        expect(step).to_be_visible()
        page.emulate_media(reduced_motion="reduce")
        work("working", title="Write code")
        assert page.evaluate("window.activity.title") == "Write code"
        work("verifying")
        expect(label).to_have_text("Checking the results")
        work("done")
        expect(label).to_have_text("Done")
        expect(label).to_have_text("Mic ready")
        work("working", job="two")
        work("failed", job="two")
        expect(label).to_have_text("Failed")
        work("working", job="three")
        work("working", job="four", kind="background")
        expect(label).to_have_text("2 tasks running")
        page.evaluate("() => { state = {settings: {}}; showPrivacy(true); }")
        expect(step).to_be_hidden()
        expect(label).to_have_text("Mic ready")
        assert page.evaluate("window.activity.title") == ""
        def switch(view):
            page.locator("#stage-views:visible, #drawer-views:visible").first.click()
            page.locator(f'[data-view="{view}"]').click()

        page.evaluate("""() => {
            showPrivacy(false);
            for (let i=0; i<30; i++) addMessage('user', 'Message ' + i + ' test'.repeat(40));
            carry({files:[{name:'notes.txt', path:'notes.txt'}]});
            window.pywebview.api.enter_mini = () => 'shown';
        }""")
        page.fill("#ask-input", "Keep my draft")
        switch("workspace")
        divider = page.locator("#signal-divider")
        divider.focus()
        page.keyboard.press("Shift+ArrowLeft")
        expect(page.locator("#signal-width")).to_have_value("57")
        page.click("#swap-panes")
        expect(page.locator("#signal-side")).to_have_value("right")
        page.evaluate("""() => {
            const node = document.querySelectorAll('.message.user')[14];
            node.scrollIntoView({block:'start', behavior:'instant'});
            window.readingNode = node;
            window.readingTop = node.getBoundingClientRect().top;
        }""")
        switch("conversation")
        expect(divider).to_be_hidden()
        page.wait_for_function("Math.abs(readingNode.getBoundingClientRect().top - readingTop) < 3")
        switch("ambient")
        expect(page.locator("#ambient-clock")).to_be_visible()
        switch("workspace")
        page.wait_for_function("Math.abs(readingNode.getBoundingClientRect().top - readingTop) < 3")
        switch("mini")
        expect(page.locator("#ask-input")).to_have_value("Keep my draft")
        expect(page.locator("#carried")).to_contain_text("notes.txt")
        switch("ambient")
        page.evaluate('showConfirm("Ready to save?")')
        expect(page.locator("#confirm")).to_be_visible()
        page.set_viewport_size({"width": 780, "height": 600})
        page.locator("#confirm button").first.click(trial=True)
        page.reload()
        expect(page.locator("#signal-side")).to_have_value("right")
        expect(page.locator("#signal-width")).to_have_value("57")

        page.evaluate("""() => {
            window.cancelled = [];
            window.opened = [];
            window.pywebview = {api: {
                set_big_screen() {}, async player() {return null},
                cancel_task(id) {cancelled.push(id)}, open_link(url) {opened.push(url)}
            }};
            $("stage").inert = false;
            setStatus("idle");
            setStage(true);
        }""")
        work("working", "Research", "task-1", "background")
        work("working", "Write code", "task-2", "background")
        work("waiting", job="task-3", kind="background")
        work("queued", job="task-4", kind="background")
        page.click("#task-toggle")
        expect(page.locator("#task-picker h3")).to_have_text(["In progress · 2", "Waiting · 1", "Queued · 1"])
        page.click('[data-job="task-2"]')
        expect(step).to_have_text("Write code")
        page.locator(".selected-task .stop-task").click()
        assert page.evaluate("window.cancelled") == ["task-2"]
        work("cancelled", job="task-2", kind="background")
        expect(step).to_have_text("Research")
        page.evaluate("""() => {
            const job = backgroundJobs.get("task-1");
            job.plan = [{text:"Review sources", done:true}, {text:"Write", done:false}];
            job.steps[0] = {id:"search", title:"Search", status:"ok", sources:[
                {title:"Release notes", url:"https://example.org/release"},
                {title:"Invalid", url:"javascript:void(0)"}]};
            showWork(job);
        }""")
        page.click("#task-toggle")
        page.click('[data-job="task-1"]')
        card = page.locator(".selected-task")
        expect(card.locator("progress")).to_have_attribute("value", "1")
        expect(card.locator("progress")).to_have_attribute("max", "2")
        card.locator("summary").click()
        page.evaluate("showWork(backgroundJobs.get('task-1'))")
        expect(card.locator(".step-source")).to_have_count(1)
        card.locator(".step-source").click()
        assert page.evaluate("window.opened") == ["https://example.org/release"]
        page.click("#task-toggle")
        page.keyboard.press("Escape")
        expect(page.locator("#task-picker")).to_be_hidden()
        expect(page.locator(".main")).to_be_visible()

        page.evaluate("""() => {
            window.requests = [];
            window.answers = [];
            window.pywebview.api.review_result = async (kind, draft) => {
                requests.push({kind, draft});
                return {id:'rev-1'};
            };
            window.pywebview.api.answer_approval = (id, yes) => answers.push({id, yes});
            addMessage("jarvis","First result");
            addMessage("jarvis","Second result");
        }""")
        launch = page.locator(".message.jarvis .result-launch").last
        launch.click()
        page.fill("#result-body", "Revised document")
        page.click('[data-result="compare"]')
        expect(page.locator("#result-paper article")).to_have_count(2)
        page.click('[data-result="email"]')
        expect(page.locator("#result-action")).to_have_value("draft")
        page.fill("#result-to", "team@example.org")
        page.fill("#result-title", "Preview")
        page.fill("#result-body", "Revised message")
        page.keyboard.press("Escape")
        launch.click()
        expect(page.locator("#result-body")).to_have_value("Revised message")
        page.click('[data-result="document"]')
        expect(page.locator("#result-body")).to_have_value("Revised document")
        page.click('[data-result="email"]')
        assert not page.evaluate("requests.length")
        page.click("#result-review")
        assert page.evaluate("requests[0].draft.body") == "Revised message"
        assert not page.evaluate("answers.length")
        page.evaluate("""showApprovals([{id:"rev-1", summary:"Save draft?", preview:"Revised message",
                                        source:"workspace"}])""")
        expect(page.locator("#confirm-preview")).to_have_text("Revised message")
        page.click("#confirm-no")
        assert page.evaluate("answers") == [{"id": "rev-1", "yes": False}]
        page.evaluate('showApprovals([])')
        page.evaluate("""addMessage("jarvis","\x60\x60\x60diff\\n@@ -1 +1 @@\\n-old\\n+new\\n\x60\x60\x60")""")
        launch.click()
        expect(page.locator(".result-patch .added")).to_have_count(1)
        expect(page.locator("#result-review")).to_be_hidden()
        page.click("#result-close")
        page.evaluate("""() => {
            for (let i=0; i<2; i++) showMedia({kind:'image',name:'Image '+i,number:i,
                src:'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg"/>'});
        }""")
        launch.click()
        page.keyboard.press("ArrowLeft")
        expect(page.locator("#result-paper > img")).to_have_attribute("alt", "Image 0")
        page.click("#result-close")


        page.set_viewport_size({"width": 1440, "height": 920})
        page.evaluate("""() => {
            window.pywebview.api.save_appearance = async snapshot => {
                window.savedAppearance = snapshot;
                return true;
            };
            openDrawer(null);
        }""")
        page.click("#signal-options")
        page.click('[data-look="Iris"]')
        expect(page.locator("#signal-geometry")).to_have_value("helix")
        expect(page.locator("#signal-speed")).to_be_disabled()
        page.emulate_media(reduced_motion="no-preference")
        expect(page.locator("#signal-speed")).to_be_enabled()
        page.fill("#studio-name", "Evening")
        page.click("#studio-save button")
        page.wait_for_function("window.savedAppearance?.presets.length === 1")
        page.click('[data-look="Glacier"]')
        expect(page.locator("#signal-geometry")).to_have_value("facets")
        page.select_option("#studio-presets", "Evening")
        expect(page.locator("#signal-tint")).to_have_value("violet")
        page.select_option("#signal-motion", "still")
        expect(page.locator("#signal-strength")).to_be_disabled()
        page.click("#studio-reset")
        expect(page.locator("#signal-width")).to_have_value("62")
        expect(page.locator("#signal-motion")).to_have_value("auto")
        page.reload()
        expect(page.locator("#studio-presets option")).to_have_count(2)
        expect(page.locator("#signal-geometry")).to_have_value("rings")


        # Test the handoff during input, and verify that reports cover an open workspace.
        page.set_viewport_size({"width": 1280, "height": 820})
        page.emulate_media(reduced_motion="no-preference")
        page.evaluate("""() => {
            window.pywebview = {api:{board_closed(){},set_big_screen(){},async player(){return null}}};
            $("stage").inert = false;
            setStatus("idle");
            setStage(true);
            addMessage("user","Preview");
            window.handoffs = () => document.getAnimations().filter(a => a.id === 'signal-handoff');
            window.sampleBoard = {title:"Review", sources:[], cards:[{kind:"number", value:"3", title:"Items"}]};
            openDrawer(null);
        }""")
        page.wait_for_function("handoffs().length === 0")
        page.fill("#ask-input", "Keep my draft")
        page.evaluate('openDrawer("chat")')
        page.wait_for_function("handoffs().length > 0")
        page.evaluate("showBoard(sampleBoard)")
        expect(page.locator("#conversation-pane")).to_be_hidden()
        expect(page.locator("#board-title")).to_have_text("Review")
        page.evaluate('showConfirm("Approve?", "Review the draft")')
        page.locator("#confirm-no").click(trial=True)
        assert page.evaluate("handoffs().length") == 0
        page.evaluate("showConfirm(null)")
        page.click("#board-close")
        expect(page.locator("#ask-input")).to_have_value("Keep my draft")
        page.evaluate("""() => { document.body.dataset.motion = 'still'; openDrawer(null); }""")
        assert page.evaluate("handoffs().length") == 0
        page.evaluate("""() => { document.body.dataset.motion = 'auto'; jarvis.onEvent({type:"open_mini_chat"}); }""")
        expect(page.locator("#conversation-pane")).to_be_visible()
        page.wait_for_function("handoffs().length === 0")
        page.emulate_media(reduced_motion="reduce")
        page.evaluate("openDrawer(null)")
        assert page.evaluate("handoffs().length") == 0
        # Keyboard navigation keeps the draft and yields immediately to approval and privacy.
        page.evaluate("""() => {
            state = {settings:{}, private:false};
            window.queries = [];
            Object.assign(window.pywebview.api, {
                dashboard: () => ({timers:[],pins:[],today:{},setup:[],routines:[]}),
                find_requests(q) {
                    queries.push(q);
                    if(q === "slow") return new Promise(resolve => window.late = resolve);
                    return [{conversation:77, text:"Launch meeting"}];
                },
                things: () => ({projects:[{name:"Launch", items:[
                    {kind:"file",title:"Notes.pdf",text:"local"},
                    {kind:"file",title:"Launch.docx",text:"local"}
                ]}]})
            });
            openDrawer("chat");
        }""")
        query = page.locator("#command-query")
        options = page.locator("#command-list [role=option]")
        page.focus("#ask-input")
        page.keyboard.press("Control+Space")
        expect(query).to_be_focused()
        page.keyboard.press("ArrowDown")
        expect(query).to_have_attribute("aria-activedescendant", "command-option-1")
        page.keyboard.press("Escape")
        expect(page.locator("#ask-input")).to_be_focused()
        expect(page.locator("#ask-input")).to_have_value("Keep my draft")
        page.keyboard.press("Control+Space")
        query.fill("ambient")
        page.keyboard.press("Enter")
        assert page.evaluate('document.body.classList.contains("ambient")')
        page.keyboard.press("Control+Space")
        query.fill("slow")
        page.wait_for_function("!!window.late")
        query.fill("launch")
        expect(options.filter(has_text="Launch.docx")).to_be_visible()
        page.evaluate('late([{conversation:88,text:"Old result"}])')
        expect(options.filter(has_text="Old result")).to_have_count(0)
        expect(options.filter(has_text="Launch meeting")).to_be_visible()
        page.keyboard.press("End")
        page.keyboard.press("Enter")
        expect(page.locator("#project-files .memory-text:focus")).to_have_text("Launch.docx")
        page.keyboard.press("Escape")
        page.keyboard.press("Control+Space")
        expect(query).to_be_visible()
        page.evaluate('showConfirm("Approve?", "Review")')
        expect(query).to_be_hidden()
        page.keyboard.press("Control+Space")
        expect(query).to_be_hidden()
        page.evaluate('showConfirm(null)')
        page.keyboard.press("Control+Space")
        query.fill("slow")
        page.wait_for_function("queries.filter(q => q==='slow').length === 2")
        page.evaluate('showPrivacy(true); late([{conversation:1,text:"Private leak"}])')
        expect(query).to_be_hidden()
        page.keyboard.press("Control+Space")
        expect(query).to_have_value("")
        query.fill("launch")
        expect(page.locator("#command-status")).to_have_text("No matches · Views only")
        page.wait_for_timeout(240)
        assert page.evaluate("queries.filter(q => q==='launch').length") == 1
        expect(options).to_have_count(0)
        page.keyboard.press("Escape")

        page.goto((Path(__file__).resolve().parents[1] / "ui/web/mini.html").as_uri())
        page.evaluate('mini.onEvent({type:"arrive", still:true})')
        expect(page.locator("body")).to_have_attribute("data-motion", "still")
        page.evaluate('mini.onEvent({type:"confirm",prompt:"Approve?",preview:"Check text"})')
        expect(page.locator("#look")).to_be_visible()
        expect(page.locator("#yes")).to_be_hidden()

        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check_signal()
    print("Signal activity checks passed.")
