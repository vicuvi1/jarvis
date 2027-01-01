"""The connection to Claude opens while the user talks, and stays open between two questions."""

import asyncio

from aiohttp import web

from voice import speech


async def claude_at_home(monkeypatch, refuses=False):
    """A stand-in for Claude's server on this PC. Gives the service, and the client port of each request."""
    asked = []

    async def model(request):
        asked.append((request.path, request.transport.get_extra_info("peername")[1]))
        if refuses:
            return web.json_response({"type": "error", "error": {"type": "authentication_error", "message": "no"}}, status=401)
        return web.json_response({"type": "model", "id": speech.LLM_MODEL, "display_name": "Haiku",
                                  "created_at": "2026-10-01T00:00:00Z"})

    app = web.Application()
    app.router.add_get("/v1/models/{name}", model)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}")
    return speech.make_llm("test-key"), asked, runner


async def test_one_connection_serves_the_user_while_they_talk_and_the_question_after(monkeypatch):
    llm, asked, runner = await claude_at_home(monkeypatch)
    llm.prepare()
    llm.prepare()
    await asyncio.wait_for(llm.opening, 5)
    assert asked == [(f"/v1/models/{speech.LLM_MODEL}", asked[0][1])], "only once, and it only looks the model up"

    llm.prepare()
    assert llm.opening.done(), "used a moment ago: surely still open"

    await llm._client.models.retrieve(speech.LLM_MODEL)
    assert asked[1][1] == asked[0][1], "the same connection"
    await llm._client.close()
    await runner.cleanup()


async def test_it_opens_again_after_a_while_and_no_problem_is_told(monkeypatch):
    llm, asked, runner = await claude_at_home(monkeypatch, refuses=True)
    for _ in range(2):
        llm.prepare()
        await asyncio.wait_for(llm.opening, 5)
        assert llm.opening.exception() is None
    assert len(asked) >= 2, "one that failed is tried with the next sentence"
    await llm._client.close()
    await runner.cleanup()


def test_the_connection_outlives_the_pause_between_two_questions():
    pool = speech.claude_line("test-key")._client._transport._pool
    assert pool._keepalive_expiry == speech.KEEP_LINE_SECS > 60
