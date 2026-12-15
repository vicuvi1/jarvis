"""Repair plan phase 01: the benchmark corpus through the real zero-AI router (all plugins, a
temporary database, fake speakers, no network), and the fixture against the app's own tables."""
from brain import romanian
from core import baseline
from core.db import connect
from tests.test_first_plugins import jarvis  # noqa: F401


async def route(jarvis, item: dict) -> str:  # noqa: F811
    """Where the pipeline sends it: "instant" (no AI) or "ai". Romanian goes the way
    brain/pipeline.py romanian() takes it."""
    text = item["text"]
    if item["language"] == "ro":
        if romanian.time_or_date(text):
            return "instant"
        if command := romanian.translate(text):
            text = command[0]
    return "instant" if await jarvis.router.answer(text) is not None else "ai"


async def test_every_corpus_prompt_takes_its_expected_route(jarvis):  # noqa: F811
    corpus = baseline.load_corpus()
    observed = {item["id"]: await route(jarvis, item) for item in corpus["items"]}
    score = baseline.score_routes(corpus, observed)
    assert score["failed"] == [] and score["missing"] == []
    assert len(score["passed"]) == 30
    assert not jarvis.gate.voice_waiting


def test_the_fixture_has_the_apps_turn_columns(tmp_path):
    app = connect(tmp_path / "jarvis.db")
    have = baseline.columns_of(app, "turns")
    app.close()
    fixture = baseline.open_read_only(baseline.write_fixture(tmp_path / "fixture.db"))
    assert baseline.columns_of(fixture, "turns") == have
    assert set(baseline.READ_COLUMNS) <= have
