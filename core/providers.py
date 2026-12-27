"""AI providers the user added (OpenAI, Gemini, Groq, a local Ollama...), one of which can answer
instead of Claude. Anything that speaks the OpenAI "chat completions" API works: that is a
web address, a model name and usually a key.

The list is in the settings (key "providers"); the API keys are in the Windows Credential
Manager. The setting "brain" says who answers: "claude" or a provider's id.

An entry of the list is one exact model. Its account is the address and the key: entries with the
same "account" share one key, kept once under that account's id (the id of the entry it was first
saved with). An entry from before accounts has no "account" and is its own. Two entries are never
taken for one account because they have the same name or address: only the saved link counts.
"""
import re
import time
from urllib.parse import urlparse
from uuid import uuid4

from core.secrets import Secrets
from core.settings import Settings

CLAUDE = "claude"
PAUSE = "pause"  # in place of a removed model: nobody takes that role until the owner chooses
ROLES = {"brain": "answers your questions", "jobs_brain": "does background jobs"}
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


class InUse(ValueError):
    """Removing this would change who does something, and the owner hasn't said who does it instead."""

    def __init__(self, roles: list[str]):
        super().__init__("Choose who " + " and who ".join(ROLES[role] for role in roles) + " instead, or pause it.")
        self.roles = roles


def secret_name(account_id: str) -> str:
    return f"provider.{account_id}"


def account_of(provider: dict) -> str:
    return provider.get("account") or provider["id"]


def api_key(provider: dict) -> str:
    """The saved key of the entry's account. Never empty: the OpenAI library would use
    OPENAI_API_KEY instead and send that key to this provider."""
    return Secrets("app").get(secret_name(account_of(provider))) or "no-key"


def accounts(settings: dict) -> list[dict]:
    """The saved accounts with their models: {id, name, base_url, has_key, models}. Never a key."""
    found: dict[str, dict] = {}
    for provider in settings.get("providers", []):
        account = found.setdefault(account_of(provider), {
            "id": account_of(provider), "name": provider["name"], "base_url": provider["base_url"],
            "has_key": api_key(provider) != "no-key", "models": []})
        account["models"].append(provider)
    return list(found.values())


def uses(settings: dict, provider_ids) -> list[str]:
    """The roles (ROLES) one of these entries has now."""
    return [role for role in ROLES if settings.get(role) in provider_ids]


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
    """Check the form and save the model. With "account" it is one more model of a saved account:
    the address and the key are that account's. Nothing is sent anywhere. Raises ValueError with a
    message for the user."""
    name, address, model = (str(values.get(key) or "").strip()
                            for key in ("name", "base_url", "model"))
    account = None
    if values.get("account"):
        account = next((one for one in accounts(settings.all()) if one["id"] == values["account"]), None)
        if not account:
            raise ValueError("That account is no longer saved. Add the service again.")
        if address and address.rstrip("/") != account["base_url"]:
            raise ValueError("Another address is another account, with its own key. Add it as a new service.")
        name, address = name or account["name"], account["base_url"]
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
    if account:
        provider["account"] = account["id"]
    elif key:
        Secrets("app").set(secret_name(provider["id"]), key)
    settings.set("providers", [*settings.get("providers"), provider])
    return provider


def replace_key(settings: Settings, account_id: str, key: str):
    """Another key for an account: every model of it uses the new one from its next request on."""
    if not any(one["id"] == account_id for one in accounts(settings.all())):
        raise ValueError("That account is no longer saved.")
    if not str(key or "").strip():
        raise ValueError("Paste the new key.")
    Secrets("app").set(secret_name(account_id), str(key).strip())


def remove(settings: Settings, provider_id: str, instead: dict | None = None):
    """Forget one model; the account's key goes with its last model. A role the model has (ROLES)
    is never handed on silently: `instead` says for each who takes it, "claude", another model's
    id or PAUSE. Raises InUse, with nothing changed, when it doesn't."""
    _forget(settings, {provider_id}, instead)


def disconnect(settings: Settings, account_id: str, instead: dict | None = None):
    """Forget an account: its key and every model of it. Roles as in remove()."""
    _forget(settings, {p["id"] for p in settings.get("providers") if account_of(p) == account_id}, instead)


def _forget(settings: Settings, going: set, instead: dict | None):
    before = settings.get("providers")
    staying = [p for p in before if p["id"] not in going]
    allowed = {CLAUDE, PAUSE} | {p["id"] for p in staying}
    roles = uses(settings.all(), going)
    if any((instead or {}).get(role) not in allowed for role in roles):
        raise InUse(roles)
    settings.set("providers", staying)
    for role in roles:
        if instead[role] != PAUSE:
            settings.set(role, instead[role])
    kept = {account_of(p) for p in staying}
    for account_id in {account_of(p) for p in before if p["id"] in going} - kept:
        Secrets("app").delete(secret_name(account_id))


def dollars(provider: dict, tokens_in: int, tokens_out: int) -> float | None:
    """What a call cost at the prices the user filled in; None when they left them empty."""
    if provider["price_in"] is None:
        return None
    return (tokens_in * provider["price_in"] + tokens_out * provider["price_out"]) / 1_000_000


SECRET_LIKE = re.compile(r"(?i)\b(?:sk|gsk|pk|key|xai|or)[-_][\w-]{12,}|(?<=Bearer )\S{8,}|(?<=key=)[\w-]{12,}")


def redact(text: str, key: str) -> str:
    """What a service answered, without the key or anything that looks like one."""
    if key and key != "no-key":
        text = text.replace(key, "…")
    return SECRET_LIKE.sub("…", text)


def test(provider: dict) -> dict:
    """One tiny real question to the service, with a tool attached because Jarvis can't work
    without tools. The only thing here that sends anything. Returns {ok, message, tokens_in, tokens_out}."""
    import openai

    began = time.perf_counter()
    key = api_key(provider)
    try:
        with openai.OpenAI(api_key=key, base_url=provider["base_url"],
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
        return {"ok": False, "message": redact(str(error), key)[:300]}
    secs = time.perf_counter() - began
    usage = reply.usage
    return {"ok": True, "message": f"Works. It answered in {secs:.1f} s.",
            "tokens_in": usage.prompt_tokens if usage else 0,
            "tokens_out": usage.completion_tokens if usage else 0}


SEND_KINDS = {401: "unauthorized", 403: "unauthorized", 404: "model_gone", 408: "timeout", 429: "rate_limited"}


def send(provider: dict, payload: dict, timeout: float = 60) -> dict:
    """One ready chat request to a saved service, for a caller that must never hold the key (Growth's
    reviewer): the key is read here, used for this one request and not returned. No tools, no retry, no
    other address. Returns {"kind", "body", "words"}: kind "ok" with the answer's JSON in body, else
    unauthorized, rate_limited, model_gone, no_vision, timeout, offline, service_down, refused or
    bad_answer, with the service's words (without the key) for the log, never for a model."""
    import httpx

    key = api_key(provider)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            answer = client.post(provider["base_url"].rstrip("/") + "/chat/completions", json=payload,
                                 headers={"Authorization": f"Bearer {key}"})
    except httpx.TimeoutException:
        return {"kind": "timeout", "body": None, "words": "The service didn't answer in time."}
    except httpx.HTTPError as error:
        return {"kind": "offline", "body": None, "words": f"No connection to the service ({type(error).__name__})."}
    words = redact(answer.text[:300], key)
    if answer.status_code != 200:
        kind = SEND_KINDS.get(answer.status_code, "service_down" if answer.status_code >= 500 else "refused")
        if kind in ("refused", "model_gone") and "image" in words.lower():
            kind = "no_vision"
        return {"kind": kind, "body": None, "words": words}
    try:
        body = answer.json()
    except ValueError:
        return {"kind": "bad_answer", "body": None, "words": "The service's answer was no JSON."}
    return {"kind": "ok" if isinstance(body, dict) else "bad_answer", "body": body if isinstance(body, dict) else None, "words": ""}
