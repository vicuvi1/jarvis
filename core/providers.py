"""AI providers the user added (OpenAI, Gemini, Groq, a local Ollama...), one of which can answer
instead of Claude. Anything that speaks the OpenAI "chat completions" API works: that is a
web address, a model name and usually a key.

The list is in the settings (key "providers"); the API keys are in the Windows Credential
Manager. The setting "brain" says who answers: "claude" or a provider's id.
"""
import time
from urllib.parse import urlparse
from uuid import uuid4

from core.secrets import Secrets
from core.settings import Settings

CLAUDE = "claude"
GONE = ("The AI service that was chosen to answer isn't set up on this PC. "
        "Pick who answers in Settings, AI.")
GONE_FOR_JOBS = ("The AI service that was chosen for background tasks isn't set up on this PC. "
                 "Pick one in Settings, AI.")
PRESETS = {
    "OpenAI": "https://api.openai.com/v1",
    "Google Gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "Groq": "https://api.groq.com/openai/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Mistral": "https://api.mistral.ai/v1",
    "DeepSeek": "https://api.deepseek.com/v1",
    "xAI": "https://api.x.ai/v1",
    "Ollama (this PC)": "http://localhost:11434/v1",
}
THIS_PC = {"localhost", "127.0.0.1", "::1"}
TEST_TIMEOUT_SECS = 30
TEST_TOOL = {"type": "function", "function": {
    "name": "get_time", "description": "The current time.",
    "parameters": {"type": "object", "properties": {}}}}


def secret_name(provider_id: str) -> str:
    return f"provider.{provider_id}"


def api_key(provider: dict) -> str:
    """The saved key. Never empty: the OpenAI library would use OPENAI_API_KEY instead and
    send that key to this provider."""
    return Secrets("app").get(secret_name(provider["id"])) or "no-key"


def chosen(settings: dict, key: str = "brain") -> dict | None:
    """The provider that answers (key "brain") or does background jobs (key "jobs_brain"), or
    None for Claude."""
    return next((provider for provider in settings.get("providers", [])
                 if provider["id"] == settings.get(key)), None)


def missing(settings: dict, key: str = "brain") -> bool:
    """The setting names a provider that isn't in the list (a settings file from another PC, a
    list changed by hand). Nobody else may answer in its place: what the user meant for that
    service would go to another company."""
    return settings.get(key, CLAUDE) != CLAUDE and chosen(settings, key) is None


def price(text) -> float | None:
    """Dollars per million tokens as typed in the form. Empty means unknown."""
    if text in (None, ""):
        return None
    number = float(text)
    if not 0 <= number < 10_000:
        raise ValueError
    return number


def add(settings: Settings, values: dict) -> dict:
    """Check the form and save the provider. Raises ValueError with a message for the user."""
    name, address, model = (str(values.get(key) or "").strip()
                            for key in ("name", "base_url", "model"))
    if not name or not model:
        raise ValueError("Fill in a name and a model.")
    if name.lower() == CLAUDE:
        raise ValueError("Claude is already there. Pick another name.")
    url = urlparse(address)
    if not url.hostname or not (url.scheme == "https"
                                or url.scheme == "http" and url.hostname in THIS_PC):
        raise ValueError("The address must start with https:// (http:// only for this PC).")
    try:
        prices = {key: price(values.get(key)) for key in ("price_in", "price_out")}
    except ValueError:
        raise ValueError("Prices must be numbers, in dollars per million tokens.") from None
    if (prices["price_in"] is None) != (prices["price_out"] is None):
        raise ValueError("Fill in both prices, or neither.")
    provider = {"id": uuid4().hex[:8], "name": name, "base_url": address.rstrip("/"),
                "model": model, **prices}
    key = str(values.get("key") or "").strip()
    if key:
        Secrets("app").set(secret_name(provider["id"]), key)
    settings.set("providers", [*settings.get("providers"), provider])
    return provider


def remove(settings: Settings, provider_id: str):
    """Forget the provider and its key. If it was answering, Claude takes over."""
    settings.set("providers", [p for p in settings.get("providers") if p["id"] != provider_id])
    for key in ("brain", "jobs_brain"):
        if settings.get(key) == provider_id:
            settings.set(key, CLAUDE)
    Secrets("app").delete(secret_name(provider_id))


def dollars(provider: dict, tokens_in: int, tokens_out: int) -> float | None:
    """What a call cost at the prices the user filled in; None when they left them empty."""
    if provider["price_in"] is None:
        return None
    return (tokens_in * provider["price_in"] + tokens_out * provider["price_out"]) / 1_000_000


def test(provider: dict) -> dict:
    """One tiny real question, with a tool attached because Jarvis can't work without tools.
    Returns {ok, message, tokens_in, tokens_out}."""
    import openai

    began = time.perf_counter()
    try:
        with openai.OpenAI(api_key=api_key(provider), base_url=provider["base_url"],
                           timeout=TEST_TIMEOUT_SECS, max_retries=0) as client:
            reply = client.chat.completions.create(
                model=provider["model"], tools=[TEST_TOOL],
                messages=[{"role": "user", "content": "Reply with the word ready."}])
    except openai.AuthenticationError:
        return {"ok": False, "message": "The API key was rejected."}
    except openai.NotFoundError:
        return {"ok": False, "message": "Not found: check the address and the model name."}
    except openai.APIConnectionError:
        return {"ok": False, "message": "Can't reach that address."}
    except openai.OpenAIError as error:
        return {"ok": False, "message": str(error)[:300]}
    secs = time.perf_counter() - began
    usage = reply.usage
    return {"ok": True, "message": f"Works. It answered in {secs:.1f} s.",
            "tokens_in": usage.prompt_tokens if usage else 0,
            "tokens_out": usage.completion_tokens if usage else 0}
