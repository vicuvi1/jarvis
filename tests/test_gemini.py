import asyncio

import pytest

from plugins.gemini import chrome
from plugins.gemini.chrome import GAVE_UP, GaveUp
from plugins.gemini.plugin import first_sentences
from tests.test_first_plugins import jarvis  # noqa: F401

pytestmark = pytest.mark.windows_only


@pytest.fixture
def gemini(jarvis, tmp_path, monkeypatch):  # noqa: F811
    """The gemini plugin with a pretend Gemini that "makes" a file at once."""
    plugin = jarvis.manager.plugins["gemini"].plugin
    plugin.asked = []
    opened = []
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    plugin.opened = opened

    async def make(kind, prompt, title):
        plugin.asked.append((kind, prompt, title))
        path = tmp_path / f"{title}.png"
        path.write_bytes(b"x")
        return path

    plugin.make = make
    return plugin


def test_only_videos_need_a_yes_and_claude_develops_the_prompt(gemini, jarvis):  # noqa: F811
    tools = jarvis.manager.tools()
    picture = tools["gemini__make_picture"][1]
    assert picture.risk == "confirm" and "{prompt}" in picture.confirm_prompt
    video = tools["gemini__make_video"][1]
    assert video.risk == "confirm" and "{prompt}" in video.confirm_prompt
    assert "develop their idea" in video.input_schema["properties"]["prompt"]["description"]
    assert "url" not in str(video.input_schema).lower()


async def test_a_picture_is_made_in_the_background_saved_opened_and_announced(gemini, jarvis):  # noqa: F811
    result = await gemini.make_picture({"prompt": "A blue robot waving, soft light",
                                        "title": "Robot"})
    assert not result.is_error and "Chrome window" in result.content
    assert "The prompt sent: A blue robot waving" in result.content
    await gemini.job
    assert gemini.asked == [("image", "A blue robot waving, soft light", "Robot")]
    assert gemini.opened[0].name == "Robot.png"
    assert jarvis.announced[-1] == "Your picture is ready: Robot.png, in Documents, Jarvis."


async def test_one_job_at_a_time_and_a_prompt_is_needed(gemini):
    assert (await gemini.make_video({"prompt": "  "})).is_error

    async def slow(kind, prompt, title):
        await asyncio.sleep(3600)

    gemini.make = slow
    assert not (await gemini.make_video({"prompt": "A cat surfing"})).is_error
    again = await gemini.make_picture({"prompt": "A dog"})
    assert again.is_error and "still making" in again.content
    gemini.job.cancel()


async def test_gemini_saying_no_is_passed_on(gemini, jarvis):  # noqa: F811
    async def refuse(kind, prompt, title):
        raise GaveUp("Gemini said\nYou've reached your video limit for today. Try again later.")

    gemini.make = refuse
    await gemini.make_video({"prompt": "A cat surfing"})
    await gemini.job
    assert jarvis.announced[-1] == ("Gemini didn't make the video. You've reached your video "
                                    "limit for today. Try again later.")


def test_what_counts_as_giving_up():
    assert GAVE_UP.search("You've reached your limit")
    assert GAVE_UP.search("I can't make videos of real people")
    assert not GAVE_UP.search("Creating your video... this takes a few minutes")
    assert first_sentences("word " * 100).endswith("…")


def test_the_users_own_signed_in_profile_is_used(tmp_path, monkeypatch):
    (tmp_path / "Local State").write_text(
        '{"profile": {"last_used": "Profile 28", "info_cache": {'
        '"Profile 28": {"name": "Victor", "user_name": "me"}, '
        '"Profile 2": {"name": "Work", "user_name": "work"}, '
        '"Default": {"name": "Old"}}}}', encoding="utf-8")
    monkeypatch.setattr(chrome, "USER_DATA", tmp_path)
    assert chrome.main_profile() == "Profile 28"
    assert chrome.main_profile("work") == "Profile 2"
    assert chrome.main_profile("Old") == "Profile 28"
    (tmp_path / "Profile 2").mkdir()
    (tmp_path / "Profile 2" / "Preferences").write_text(
        '{"download": {"default_directory": "D:\\\\Saved"}}', encoding="utf-8")
    assert chrome.download_folder("Profile 2") == chrome.Path("D:\\Saved")
    assert chrome.download_folder("Profile 28") == chrome.Path.home() / "Downloads"


def test_a_finished_download_is_found_and_unfinished_ones_are_not(tmp_path):
    (tmp_path / "old.png").write_bytes(b"x")
    before = {"old.png"}
    (tmp_path / "video.mp4.crdownload").write_bytes(b"x")
    (tmp_path / "video.mp4").write_bytes(b"done")
    (tmp_path / "Invoice.pdf").write_bytes(b"the user's own download")
    assert chrome.new_file(tmp_path, before, "video", secs=5).name == "video.mp4"
    with pytest.raises(GaveUp):
        chrome.new_file(tmp_path, before | {"video.mp4"}, "video", secs=1.5)


async def test_the_picture_is_also_shown_in_the_window(gemini, jarvis):  # noqa: F811
    shown = []

    async def show(media):
        shown.append(media)

    jarvis.manager.bus.subscribe("show_media", show)
    await gemini.make_picture({"prompt": "A blue robot", "title": "Robot"})
    await gemini.job
    assert shown[0]["kind"] == "image" and shown[0]["path"].endswith("Robot.png")


async def test_the_window_shows_a_light_preview_and_opens_only_what_it_showed(tmp_path,
                                                                            monkeypatch):
    from PIL import Image

    from tests.test_desktop_app import make_app
    from ui.app import Api, preview_url

    picture = tmp_path / "big.png"
    Image.new("RGB", (3000, 2000), "blue").save(picture)
    assert preview_url(picture).startswith("data:image/jpeg;base64,")
    app = make_app(tmp_path, monkeypatch)
    sent, opened = [], []
    monkeypatch.setattr(app, "send", sent.append)
    monkeypatch.setattr(app, "visible", True, raising=False)
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    await app.show_media({"path": str(picture), "kind": "image"})
    await app.show_media({"path": str(tmp_path / "gone.mp4"), "kind": "video"})
    assert len(sent) == 1 and sent[0]["type"] == "media" and sent[0]["number"] == 0
    api = Api(app)
    api.open_media(0)
    api.open_media(5)
    api.open_media("C:\\Windows\\notepad.exe")
    assert opened == [picture]


async def test_a_short_video_plays_in_the_window(tmp_path, monkeypatch):
    from tests.test_desktop_app import make_app
    from ui.app import video_url

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 100)
    assert video_url(video).startswith("data:video/mp4;base64,AAAAGGZ0eXBtcDQy")
    other = tmp_path / "clip.avi"
    other.write_bytes(b"x")
    assert video_url(other) is None
    monkeypatch.setattr("ui.made_files.LARGEST_VIDEO_BYTES", 50)
    assert video_url(video) is None
    monkeypatch.undo()
    app = make_app(tmp_path, monkeypatch)
    sent = []
    monkeypatch.setattr(app, "send", sent.append)
    monkeypatch.setattr(app, "visible", True, raising=False)
    await app.show_media({"path": str(video), "kind": "video"})
    assert sent[0]["kind"] == "video" and sent[0]["src"].startswith("data:video/mp4")


def test_the_gemini_window_is_always_closed_even_when_gemini_gives_up(monkeypatch):
    closed = []

    def refuse(page, kind, prompt, profile, user_window):
        raise GaveUp("You've reached your limit")

    monkeypatch.setattr(chrome, "open_gemini", lambda profile: 42)
    monkeypatch.setattr(chrome, "Page", lambda window: window)
    monkeypatch.setattr(chrome, "ask", refuse)
    monkeypatch.setattr(chrome, "close", closed.append)
    with pytest.raises(GaveUp):
        chrome.make("video", "A cat", "Profile 28")
    assert closed == [42]


def test_the_prompt_goes_to_the_window_letter_by_letter_without_the_keyboard(monkeypatch):
    sent = []
    monkeypatch.setattr(chrome.ctypes.windll.user32, "PostMessageW",
                        lambda window, message, code, _: sent.append((window, message, code)))
    chrome.send_text(7, "é😀")
    assert sent == [(7, chrome.WM_CHAR, 0xE9), (7, chrome.WM_CHAR, 0xD83D),
                    (7, chrome.WM_CHAR, 0xDE00)]


def test_a_video_that_never_shows_up_is_found_by_reloading_the_page(monkeypatch, tmp_path):
    clock = [0.0]

    class HiddenPage:
        """Gemini's page in the hidden window: the video only shows after a reload."""
        reloads = 0

        def wait_for(self, name, *kinds, secs=0):
            return name

        def press(self, element):
            pass

        def type_prompt(self, prompt, user_window):
            pass

        def texts_after(self, prompt):
            return "Generating your video"

        def chat_is_saved(self):
            return clock[0] > chrome.FIRST_RELOAD_SECS + 20

        def reload(self):
            self.reloads += 1

        def named(self, name, *kinds):
            return ["Download video"] if self.reloads else []

    page = HiddenPage()
    monkeypatch.setattr(chrome.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(chrome.time, "sleep", lambda secs: clock.__setitem__(0, clock[0] + secs))
    monkeypatch.setattr(chrome, "download_folder", lambda profile: tmp_path)
    monkeypatch.setattr(chrome, "new_file", lambda folder, before, kind: tmp_path / "Fox.mp4")
    assert chrome.ask(page, "video", "A fox", "Profile 28", 1) == tmp_path / "Fox.mp4"
    assert page.reloads == 1
    assert chrome.FIRST_RELOAD_SECS + 20 < clock[0] < chrome.FIRST_RELOAD_SECS + 24


def test_only_a_saved_chat_is_reloaded(monkeypatch):
    titles = {1: "Google Gemini - Google Chrome - Victor",
              2: "Winter Fox Morning - Google Gemini - Google Chrome - Victor"}

    def title_of(window, buffer, size):
        buffer.value = titles[window]
        return len(buffer.value)

    monkeypatch.setattr(chrome.ctypes.windll.user32, "GetWindowTextW", title_of)
    page = chrome.Page.__new__(chrome.Page)
    page.window = 1
    assert not page.chat_is_saved()
    page.window = 2
    assert page.chat_is_saved()


def test_a_button_that_vanishes_while_pressed_is_a_plain_gave_up(monkeypatch):
    class Gone:
        def GetCurrentPattern(self, pattern_id):
            raise OSError("element not available")

        @property
        def CurrentName(self):
            raise OSError("element not available")

    page = chrome.Page.__new__(chrome.Page)
    with pytest.raises(GaveUp, match="a button"):
        page.press(Gone())


def test_a_slow_or_signed_out_page_says_which(monkeypatch):
    class SlowPage:
        signed_out = False
        waited = 0

        def wait_for(self, name, *kinds, secs=0):
            self.waited = secs
            raise chrome.GaveUp("wasn't there")

        def named(self, name, *kinds):
            return ["Sign in"] if self.signed_out else []

    page = SlowPage()
    with pytest.raises(chrome.GaveUp, match="didn't finish loading in 90 seconds"):
        chrome.first_button(page)
    assert page.waited == chrome.LOAD_SECS == 90
    page.signed_out = True
    with pytest.raises(chrome.GaveUp, match="isn't signed in"):
        chrome.first_button(page)
