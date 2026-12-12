from tests.test_first_plugins import jarvis, say  # noqa: F401


async def test_open_falls_back_to_well_known_websites(jarvis, monkeypatch):  # noqa: F811
    apps, pages = [], []
    monkeypatch.setattr("os.startfile", apps.append)
    monkeypatch.setattr("webbrowser.open", pages.append)
    assert await say(jarvis, "Open YouTube") == "Opening YouTube."
    assert await say(jarvis, "open youtube.com") == "Opening YouTube."
    assert await say(jarvis, "Open Chrome") == "Opening Google Chrome."
    assert pages == ["https://www.youtube.com"] * 2 and len(apps) == 1

    run = jarvis.manager.run_tool
    opened = await run("system__open_website",
                       {"url": "https://www.youtube.com/results?search_query=lofi"})
    bare = await run("system__open_website", {"url": "bbc.com/news"})
    assert opened.content == "Opened www.youtube.com in the browser." and not bare.is_error
    assert pages[2:] == ["https://www.youtube.com/results?search_query=lofi",
                         "https://bbc.com/news"]
    for bad in ("file:///C:/Windows/system32/calc.exe", "http://example.com",
                "https://user:pw@example.com", "javascript://alert(1)"):
        assert (await run("system__open_website", {"url": bad})).is_error
    assert len(pages) == 4
    unknown = await run("system__open_app", {"name": "no such thing"})
    assert unknown.is_error and "open_website" in unknown.content
