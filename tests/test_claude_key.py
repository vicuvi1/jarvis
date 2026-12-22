"""The Claude key pasted in the window: checked, kept in the credential store, used at once."""
import anthropic
import httpx2
import pytest

from core import llm
from core.secrets import Secrets
from core.settings import CLAUDE_KEY, env_var
from tests.test_desktop_app import make_app

playwright_api = pytest.importorskip("playwright.sync_api")
from tests.desktop_page import chromium, initial_state, open_page


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv(CLAUDE_KEY, raising=False)
    app = make_app(tmp_path, monkeypatch)
    app.restarts = []
    monkeypatch.setattr(app, "restart_engine", lambda: app.restarts.append(app.api_key))
    return app


def test_a_good_key_is_saved_and_starts_the_engine(app, monkeypatch):
    monkeypatch.setattr(llm, "key_problem", lambda key: None)
    assert app.someone_can_answer() is False
    assert app.connect_claude("  sk-new \n") == {"error": None, "restart": False}
    assert app.restarts == ["sk-new"] and app.someone_can_answer() is True
    assert Secrets("app").get(CLAUDE_KEY) == "sk-new"


def test_a_rejected_key_changes_nothing(app, monkeypatch):
    monkeypatch.setattr(llm, "key_problem", lambda key: "No.")
    assert app.connect_claude("sk-bad") == {"error": "No."}
    assert app.restarts == [] and app.api_key is None and Secrets("app").get(CLAUDE_KEY) is None


def test_the_pasted_key_comes_before_the_environment_variable(monkeypatch):
    monkeypatch.setenv(CLAUDE_KEY, "from-windows")
    assert env_var(CLAUDE_KEY) == "from-windows"
    Secrets("app").set(CLAUDE_KEY, "pasted")
    assert env_var(CLAUDE_KEY) == "pasted"


@pytest.mark.parametrize("status, said", [(200, None), (401, "rejected"), (500, "right now")])
def test_the_answer_of_the_server_becomes_one_sentence(monkeypatch, status, said):
    real = anthropic.Anthropic

    def answer(request):
        body = {"data": [], "has_more": False, "first_id": None, "last_id": None}
        return httpx2.Response(status, json=body, request=request)

    def client(**options):
        options["max_retries"] = 0
        return real(**options, http_client=httpx2.Client(transport=httpx2.MockTransport(answer)))

    monkeypatch.setattr(llm.anthropic, "Anthropic", client)
    problem = llm.key_problem("sk-test")
    assert problem is None if said is None else said in problem


def test_without_a_key_the_window_asks_for_it():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        try:
            page, errors = open_page(browser, state=initial_state(error="Paste your key."))
            assert page.locator("#connect-claude").is_visible()
            page.evaluate("window.sampleAnswers = {connect_claude: {error: null, restart: false}}")
            page.fill("#claude-key", "sk-test")
            page.click("#claude-form button")
            page.wait_for_function("document.querySelector('#claude-note').textContent.startsWith('Saved')")
            assert page.input_value("#claude-key") == ""
            assert ["connect_claude", "sk-test"] in page.evaluate("window.calls")
            assert page.locator("#banner").is_hidden()
            assert errors == []
        finally:
            browser.close()
