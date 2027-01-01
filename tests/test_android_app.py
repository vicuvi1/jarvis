"""The real Android app on an emulator with the screen of a Galaxy S23 Ultra, against the real companion server:
pairing, Jarvis calling the locked phone, answering there, the live line, notes, and what is shown.

Only where adb and the built app are (.github/workflows/android.yml): ANDROID_APK=<the apk> and
ANDROID_PICTURES=<folder>. Everywhere else it is skipped."""
import asyncio
import contextlib
import json
import os
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

import aiohttp
import pytest
from PIL import Image
from pipecat.frames.frames import TTSAudioRawFrame

from tests.test_companion import companion  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_live_call import TONE, DoneAtOnce, Hears, LoudnessVad, all_hung_up, until
from tests.test_phone_app import app  # noqa: F401
from voice.live_call import LiveCall, SocketLine

APK = os.environ.get("ANDROID_APK", "")
APP = "app.jarvis.phone.debug"
PICTURES = Path(os.environ.get("ANDROID_PICTURES", "."))
pytestmark = pytest.mark.skipif(not APK, reason="needs an Android emulator")


WORTH_READING = re.compile(r"jarvis|AndroidRuntime|chromium|ANR in", re.IGNORECASE)


class Android:
    """The phone, through adb: what is on its screen, a finger, and the page inside the app."""

    def __init__(self):
        self.shots = 0
        self.wrong: list[str] = []

    async def adb(self, *args, raw=False):
        process = await asyncio.create_subprocess_exec("adb", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, wrong = await asyncio.wait_for(process.communicate(), 90)
        assert b"no devices" not in wrong and b"device offline" not in wrong, "The emulator is gone."
        return out if raw else (out + wrong).decode("utf-8", "replace")

    async def shell(self, command: str) -> str:
        return await self.adb("shell", command)

    async def picture(self, name: str):
        self.shots += 1
        shown = Image.open(BytesIO(await self.adb("exec-out", "screencap", "-p", raw=True))).convert("RGB")
        shown.resize((shown.width // 2, shown.height // 2)).save(PICTURES / f"{self.shots:02d}-{name}.jpg", quality=70)

    async def nodes(self) -> list[tuple[str, int, int]]:
        """Every text on the screen with the middle of its place."""
        await self.shell("uiautomator dump /sdcard/window.xml")
        try:
            tree = ElementTree.fromstring(await self.shell("cat /sdcard/window.xml"))
        except ElementTree.ParseError:
            return []
        found = []
        for node in tree.iter("node"):
            left, top, right, bottom = map(int, re.findall(r"\d+", node.get("bounds", "0 0 0 0")))
            for words in {node.get("text"), node.get("content-desc")} - {"", None}:
                found.append((words, (left + right) // 2, (top + bottom) // 2))
        return found

    async def sees(self, words: str, seconds=30) -> tuple[int, int]:
        for _ in range(seconds):
            shown = await self.nodes()
            if place := next(((x, y) for text, x, y in shown if text == words), None):
                return place
            await asyncio.sleep(1)
        await self.picture("missing")
        raise AssertionError(f"“{words}” isn't on the screen, but: {[text for text, *_ in shown]}")

    async def press(self, place: tuple[int, int]):
        await self.shell(f"input tap {place[0]} {place[1]}")

    async def page(self, script: str):
        """Runs a script in the page inside the app (the debug build allows it)."""
        pid = (await self.shell(f"pidof {APP}")).strip()
        await self.adb("forward", "tcp:9333", f"localabstract:webview_devtools_remote_{pid}")
        async with aiohttp.ClientSession() as session:
            async with session.get("http://127.0.0.1:9333/json") as tabs:
                address = json.loads(await tabs.text())[0]["webSocketDebuggerUrl"]
            async with session.ws_connect(address) as ws:
                await ws.send_json({"id": 1, "method": "Runtime.evaluate",
                                    "params": {"expression": script, "awaitPromise": True, "returnByValue": True, "userGesture": True}})
                while (answer := await ws.receive_json(timeout=20)).get("id") != 1:
                    pass
        return answer["result"]["result"].get("value") if "exceptionDetails" not in answer["result"] else None

    async def page_until(self, script: str, seconds=30):
        for _ in range(seconds * 2):
            try:
                if value := await self.page(script):
                    return value
            except (aiohttp.ClientError, IndexError, KeyError, TimeoutError):
                pass  # the page is still loading
            await asyncio.sleep(0.5)
        await self.picture("missing")
        raise AssertionError(f"never true in the page: {script}")

    def check(self, right, words: str):
        """Something that isn't right, but doesn't stop the rest: one run takes ten minutes, so it tells everything."""
        if not right:
            self.wrong.append(words)

    async def lock(self):
        """Off and locked with a PIN, like a phone in a pocket."""
        await self.shell("input keyevent HOME")
        await self.shell("input keyevent SLEEP")
        for _ in range(20):
            if "deviceLocked=1" in await self.shell("dumpsys trust"):
                return
            await asyncio.sleep(0.5)
        self.check(False, "the phone didn't lock: " + await self.shell("dumpsys trust | head -12"))

    async def unlock_for_good(self):
        """No PIN and no lock screen from here on: the phone is in somebody's hands."""
        await self.shell("locksettings clear --old 1234")
        await self.shell("locksettings set-disabled true")
        for _ in range(20):
            await self.shell("input keyevent WAKEUP")
            await self.shell("wm dismiss-keyguard")
            await asyncio.sleep(1)
            if "mDreamingLockscreen=true" not in await self.shell("dumpsys window | grep mDreamingLockscreen"):
                return
        self.check(False, "the lock screen stays in front")

    async def in_front(self) -> str:
        return (await self.shell("dumpsys activity activities | grep -m1 topResumedActivity")).strip()

    async def until_front(self, name: str, seconds=20):
        for _ in range(seconds * 2):
            if name in await self.in_front():
                return
            await asyncio.sleep(0.5)
        await self.picture("missing")
        notes = await self.shell(f"dumpsys notification --noredact | grep -A12 'pkg={APP}' | head -60")
        raise AssertionError(f"{name} isn't in front: {await self.in_front()}\n{notes}\n{await self.log()}")

    async def calls_shown(self) -> bool:
        """Is there a notification of a call now?"""
        return "channel=calls" in (await self.shell("dumpsys notification --noredact")).split("Notification List:")[-1].split("mArchive")[0]

    async def log(self) -> str:
        """What the phone wrote down about the app."""
        return "\n".join([line for line in (await self.shell("logcat -d")).splitlines() if WORTH_READING.search(line)][-400:])


STICKS_OUT = """[...document.querySelectorAll("body *")].filter((one) => one.checkVisibility() &&
    (one.getBoundingClientRect().right > innerWidth + 1 || one.getBoundingClientRect().left < -1) &&
    !one.closest("svg, .sheet, #drawer, .chips")).map((one) => one.id || one.outerHTML.slice(0, 80)).slice(0, 5)"""
ANSWER = ("Three hotels fit.\\n---\\n| Hotel | Price | Walk |\\n|---|---|---|\\n| The Grand | 92 € | 4 min |\\n"
          "| Old Town | 78 € | 11 min |\\n\\n**The Grand** is closest to the station.")
# What the phone shows in the last pictures: a chat, the same in the dark, the menu
LOOKS = {
    "chat": f"""addMessage('you', 'Find me a hotel near the station'); addMessage('jarvis', '{ANSWER}')""",
    "chat-dark": "setLook('theme', 'dark')",
    "menu-dark": "document.getElementById('menu-button').click()",
}


async def test_jarvis_calls_the_locked_phone_and_it_is_answered_there(companion, app, monkeypatch):  # noqa: F811
    monkeypatch.setattr("voice.wake_word.SileroVADAnalyzer", LoudnessVad)
    Hears.lines = ["What time is it?"] * 9
    calls, running, first_words = [], [], []

    async def take(event):
        async def cut():
            pass

        call = LiveCall(event["ask"], cut, socket=SocketLine(*event["socket"]) if "socket" in event else None)
        answer = await call.start(event.get("offer"), Hears(), DoneAtOnce())
        event["answer" if "offer" in event else "call"] = answer or call
        calls.append(call)
        running.append(asyncio.create_task(call.run()))
        first_words.append(event["first_words"]() if callable(event.get("first_words")) else "")
        call.play(TTSAudioRawFrame(TONE, 24000, 1))

    companion.manager.bus.subscribe("live_call", take)
    phone, port = Android(), companion.client.port
    companion.hosts = {f"127.0.0.1:{port}"}
    try:
        await phone.adb("reverse", f"tcp:{port}", f"tcp:{port}")
        assert "Success" in await phone.adb("install", "-r", "-g", APK)
        await phone.shell(f"dumpsys deviceidle whitelist +{APP}")
        await phone.shell(f"am start -n {APP}/app.jarvis.phone.MainActivity")
        await phone.until_front("SetupActivity")
        field = None
        for _ in range(20):
            if field := next(((x, y) for text, x, y in await phone.nodes() if ".ts.net" in text), None):
                break
            await asyncio.sleep(0.5)
        await phone.picture("setup")
        assert field, "the field for the address"
        await phone.shell(f"input tap {field[0]} {field[1]}")
        await phone.shell(f"input text http://127.0.0.1:{port}")
        await phone.shell("input keyevent 66")
        await phone.until_front("MainActivity")
        await phone.page_until("document.readyState === 'complete' && typeof token !== 'undefined'")
        await asyncio.sleep(1)
        await phone.picture("pairing")
        await phone.page(f"""localStorage.setItem("jarvis-token", "{companion.devices.pair(companion.devices.new_code(), "1234", "S23")}"); location.reload()""")
        await phone.page_until("!document.getElementById('let-ring').hidden")
        phone.check(not (out := await phone.page(STICKS_OUT)), f"sticks out at the start: {out}")
        await phone.picture("start")
        await phone.page("document.getElementById('let-ring-yes').click()")
        await until(lambda: companion.app_lines, 20)
        await phone.page_until("document.getElementById('let-ring').hidden")
        await phone.picture("allowed")

        # Closed and locked: the call comes over the lock screen, and doesn't say there what it is about
        await phone.shell("locksettings set-pin 1234")
        await phone.lock()
        await until(lambda: not companion.listeners, 30)
        print("BEFORE THE RING", datetime.now(), "lines", list(companion.app_lines.values()), "pages", companion.listeners)
        lines = list(companion.app_lines)
        rings, _ = await companion.ringer.ring("The laundry is done.")

        async def tell():
            for _ in range(10):
                await asyncio.sleep(2)
                print("AFTER IT", datetime.now(), "same lines", lines == list(companion.app_lines), "waiting", [line.qsize() for line in companion.app_lines], companion.ringer.now)

        telling = asyncio.create_task(tell())  # noqa: F841
        assert rings
        await phone.until_front("RingActivity")
        where = {words: await phone.sees(words) for words in ("Answer", "Decline")}
        await phone.picture("rings-locked")
        phone.check("The laundry is done." not in [text for text, *_ in await phone.nodes()], "a locked phone shows why Jarvis calls")
        await phone.press(where["Answer"])
        await until(lambda: companion.ringer.last and companion.ringer.last.state == "answered", 20)
        await phone.until_front("MainActivity")
        await until(lambda: calls and calls[-1].joined.is_set(), 40)
        await phone.page_until("call.on && !document.getElementById('call-screen').hidden && call.live ? 'yes' : ''")
        await asyncio.sleep(2)
        await phone.picture("call-over-the-lock")
        print("joined over", "the socket" if calls[-1].connection.__class__ is SocketLine else "the direct line")
        phone.check(not (out := await phone.page(STICKS_OUT)), f"sticks out in the call: {out}")
        await phone.page("document.getElementById('hang-up').click()")
        await until(lambda: calls[-1].over.is_set(), 20)
        await asyncio.sleep(2)
        await phone.picture("locked-again")
        phone.check(await phone.page("document.hidden"), "the app is left open over the lock screen")

        # Declined in the notification's own screen, and a note while the app is closed
        await phone.lock()
        await until(lambda: not companion.listeners, 30)
        assert (await companion.ringer.ring("Dinner?"))[0]
        await phone.until_front("RingActivity")
        taps = 0
        while companion.ringer.now and taps < 8:  # a tap while the screen still wakes up is lost; a person taps again
            await asyncio.sleep(2)
            await phone.press(where["Decline"])
            taps += 1
            with contextlib.suppress(AssertionError):
                await until(lambda: not companion.ringer.now, 3)
        print("declined after", taps, "taps")
        if companion.ringer.now:
            await phone.picture("still-rings")
        await until(lambda: not companion.ringer.now, 50)
        phone.check(companion.ringer.last.state == "declined", f"declined on the phone, but it was {companion.ringer.last.state}: {await phone.log()}")
        phone.check("RingActivity" not in await phone.in_front(), "the call's screen stays after declining")
        assert await companion.notify("Your timer is over.") == 1
        await phone.unlock_for_good()
        for _ in range(15):
            await phone.shell("cmd statusbar expand-notifications")  # unlocking may close them once more
            if note_shown := "Your timer is over." in " ".join(text for text, *_ in await phone.nodes()):
                break
            await asyncio.sleep(1)
        await phone.picture("notes")
        phone.check(note_shown, "the note isn't among the notifications")
        await phone.shell("cmd statusbar collapse")
        await phone.shell("input keyevent HOME")  # the open page would ring itself
        await until(lambda: not companion.listeners, 30)

        # In use: the call is a banner on top, and the phone's own ringtone plays
        assert (await companion.ringer.ring("Dinner?"))[0]
        await asyncio.sleep(3)
        await phone.picture("rings-in-use")
        shown = await phone.shell("dumpsys notification --noredact")
        phone.check("CallStyle" in shown and "channel=calls" in shown, "no call banner while the phone is in use")
        phone.check("RingActivity" not in await phone.in_front(), "the call takes the whole screen of a phone in use")
        companion.ringer.decline(companion.ringer.now.id)
        await asyncio.sleep(2)
        phone.check(not await phone.calls_shown(), "the call goes on ringing after it was declined")

        # The other way round: the user calls Jarvis
        before = len(calls)
        await phone.shell(f"am start -n {APP}/app.jarvis.phone.MainActivity")
        await phone.until_front("MainActivity")
        await phone.page_until("document.readyState === 'complete' && typeof call !== 'undefined' && !document.hidden")
        await phone.page("document.getElementById('call').click()")
        await until(lambda: len(calls) > before and calls[-1].joined.is_set(), 40)
        await phone.page_until("call.on && call.live ? 'yes' : ''")
        await asyncio.sleep(2)
        await phone.picture("called-jarvis")
        phone.check(not (out := await phone.page(STICKS_OUT)), f"sticks out in the user's own call: {out}")
        await phone.page("document.getElementById('hang-up').click()")
        await until(lambda: calls[-1].over.is_set(), 20)

        # While the page is open it rings itself, and when it goes behind another app the phone goes on
        assert (await companion.ringer.ring("Dinner?"))[0]
        await phone.page_until("ringing ? 'yes' : ''", 10)
        await asyncio.sleep(3)
        phone.check(not await phone.calls_shown(), "the page and the phone ring at the same time")
        await phone.shell("input keyevent HOME")
        for _ in range(10):
            if goes_on := await phone.calls_shown():
                break
            await asyncio.sleep(1)
        phone.check(goes_on, "nobody rings after the page went behind another app")
        companion.ringer.decline(companion.ringer.now.id)
        await phone.shell(f"am start -n {APP}/app.jarvis.phone.MainActivity")
        await phone.until_front("MainActivity")
        await phone.page_until("!document.hidden && !ringing ? 'yes' : ''")

        style = "(css) => { let node = document.getElementById('try') || document.head.appendChild(Object.assign(document.createElement('style'), { id: 'try' })); node.textContent = css; }"
        tries = {
            "a-plain": LOOKS["chat"],
            "b-nothing-changed": "1",
            "c-no-fade": f"({style})('#dock::before {{ display: none !important }}')",
            "d-fade-again": f"({style})('')",
            "e-moved": "document.getElementById('chat').style.paddingTop = '11px'",
            "f-layer": f"({style})('#chat {{ will-change: scroll-position }}')",
            "g-dock-layer": f"({style})('#dock {{ will-change: transform }}')",
            "h-plain": f"({style})('')",
        }
        tries = {"a-plain": LOOKS["chat"]}
        import base64
        pid = (await phone.shell(f"pidof {APP}")).strip()
        await phone.page(LOOKS["chat"])
        await asyncio.sleep(2)
        await phone.picture("strip-screen")
        await phone.adb("forward", "tcp:9333", f"localabstract:webview_devtools_remote_{pid}")
        async with aiohttp.ClientSession() as session:
            async with session.get("http://127.0.0.1:9333/json") as tabs:
                address = json.loads(await tabs.text())[0]["webSocketDebuggerUrl"]
            async with session.ws_connect(address, max_msg_size=0) as ws:
                await ws.send_json({"id": 7, "method": "Page.captureScreenshot", "params": {"format": "png"}})
                while (got := await ws.receive_json(timeout=30)).get("id") != 7:
                    pass
        Image.open(BytesIO(base64.b64decode(got["result"]["data"]))).convert("RGB").resize((540, 1158)).save(PICTURES / "90-strip-webview.jpg")
        await phone.shell("input keyevent HOME")
        await asyncio.sleep(2)
        await phone.shell(f"am start -n {APP}/app.jarvis.phone.MainActivity")
        await asyncio.sleep(3)
        await phone.picture("strip-after-home")
        print("RENDERER", (await phone.shell("getprop debug.hwui.renderer")).strip(), (await phone.shell(f"dumpsys gfxinfo {APP} | grep -i pipeline")).strip())
        tries = {}
        for name, what in tries.items():
            await phone.page(what)
            await asyncio.sleep(1.5)
            await phone.picture("try-" + name)
            print("TRY", name, await phone.page("""JSON.stringify((() => { const chat = document.getElementById('chat'); const p = [...chat.querySelectorAll('p')].pop();
                return { top: chat.scrollTop, all: chat.scrollHeight, seen: chat.clientHeight, chat: chat.getBoundingClientRect(), dock: document.getElementById('dock').getBoundingClientRect(),
                         p: p.getBoundingClientRect(), view: [innerHeight, visualViewport.height, visualViewport.offsetTop], at: document.elementsFromPoint(60, document.getElementById('dock').getBoundingClientRect().top - 8).map((n) => n.id || n.className || n.tagName) }; })())"""))
        for name, look in LOOKS.items():
            await phone.page(look)
            await asyncio.sleep(1)
            await phone.picture(name)
            phone.check(not (out := await phone.page(STICKS_OUT)), f"sticks out in {name}: {out}")

        # The phone starts again: it waits for calls without the app having been opened
        await phone.shell(f"am kill {APP}")
        await phone.shell(f"am broadcast -a android.intent.action.MY_PACKAGE_REPLACED -n {APP}/app.jarvis.phone.BootReceiver")
        await until(lambda: companion.app_lines, 30)
        assert not phone.wrong, "\n".join(phone.wrong)
    except BaseException:
        await phone.picture("when-it-failed")
        raise
    finally:
        print("\n".join(["what isn't right:", *phone.wrong]))
        (PICTURES / "log.txt").write_text(await phone.log())
        await all_hung_up(calls, running)
