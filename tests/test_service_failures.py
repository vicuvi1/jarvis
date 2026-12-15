# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Phase 07: Google, weather and app-launch failures get a stable reason and a recovery step.

Everything here runs on fake Google services, fake weather answers and a fake Start menu: no
account, network, browser or real app is touched. Fixture texts are synthetic."""
import asyncio
import json
import sys
import threading
import time
from types import SimpleNamespace

import aiohttp
import httplib2
import pytest
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.errors import HttpError

from core.failures import REASONS, explain, failure, log_status
from core.plugin import ToolResult
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_plugins_more import FakeCredentials, FakeSecrets

SECRET_BITS = ("synthetic.person@example.invalid", "ya29.SYNTHETIC-TOKEN", "Subject line 7731")


def google_module():
    return sys.modules["jarvis_plugin_google"]


def http_error(status: int, reason: str = "", headers: dict | None = None, extra: str = "") -> HttpError:
    """An HttpError as googleapiclient raises it, with Google's JSON error body."""
    resp = httplib2.Response({"status": status, **(headers or {})})
    resp.reason = "synthetic"
    body = {"error": {"code": status, "message": f"Raw provider text {extra}",
                      "errors": [{"reason": reason, "message": extra}] if reason else [],
                      "status": {403: "PERMISSION_DENIED", 429: "RESOURCE_EXHAUSTED"}.get(status, "")}}
    return HttpError(resp, json.dumps(body).encode(), uri=f"https://www.googleapis.com/x?q={extra}")


class Script:
    """The outcomes of the next requests, in order: an exception is raised, anything else is
    the answer. The last one repeats. `calls` counts the requests that reached "Google"."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def execute(self):
        self.calls += 1
        outcome = self.outcomes[0] if len(self.outcomes) == 1 else self.outcomes.pop(0)
        if callable(outcome) and not isinstance(outcome, type):
            outcome = outcome()
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class FakeGoogle:
    """Calendar and Gmail in one fake API client. Reads and writes have their own scripts."""

    def __init__(self, reads: Script | None = None, writes: Script | None = None):
        self.reads = reads or Script({"items": []})
        self.writes = writes or Script({"id": "e1"})
        self.got = Script({"id": "e1", "summary": "Synthetic", "status": "confirmed",
                           "labelIds": ["SENT"], "payload": {"headers": []}})

    def events(self):
        return self

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **query):
        return SimpleNamespace(execute=self.reads.execute)

    def get(self, **query):
        return SimpleNamespace(execute=self.got.execute)

    def insert(self, **query):
        return SimpleNamespace(execute=self.writes.execute)

    def send(self, **query):
        return SimpleNamespace(execute=self.writes.execute)


@pytest.fixture
def google(jarvis, monkeypatch):
    """The google plugin with an OAuth client, a saved (fake) token and no real sign-in."""
    plugin = jarvis.manager.plugins["google"].plugin
    monkeypatch.setattr(plugin.ctx, "settings", {"client_id": "id", "client_secret": "secret"})
    monkeypatch.setattr(plugin.ctx, "secrets", FakeSecrets())
    plugin.ctx.secrets.set("token", '{"token": "saved"}')
    plugin.sign_ins = []
    monkeypatch.setattr(plugin, "sign_in", lambda: plugin.sign_ins.append("browser"))
    slept = []

    async def no_wait(seconds):
        slept.append(seconds)

    monkeypatch.setattr(google_module(), "pause", no_wait)
    plugin.slept = slept
    return plugin


def use(google, monkeypatch, api):
    monkeypatch.setattr(google, "credentials", lambda: "creds")
    monkeypatch.setattr(google_module(), "build",
                        lambda name, version, credentials, cache_discovery: api)


def no_private_bits(result: ToolResult):
    for bit in SECRET_BITS:
        assert bit not in result.content
    assert "Raw provider text" not in result.content and "googleapis" not in result.content


# ---------- the shared list ----------

def test_every_reason_has_a_sentence_and_a_recovery_step():
    names = {"service": "Gmail", "place": "Springfield", "options": "a, b", "name": "Notepad",
             "age": "5 minutes"}
    for code, reason in REASONS.items():
        assert reason.say and reason.fix, code
        result = failure(code, **names)
        assert result.is_error and result.reason == code
        assert result.content == explain(code, **names)
        assert "{" not in result.content
    assert log_status(ToolResult("No events.", empty=True)) == "empty"
    assert log_status(ToolResult("x", is_error=True, reason="timeout")) == "error"
    assert log_status(ToolResult("x", reason="not_verified")) == "unverified"
    assert log_status(ToolResult("x")) == "ok"


@pytest.mark.parametrize(("error", "code"), [
    (lambda: http_error(401), "sign_in_needed"),
    (lambda: http_error(403, "insufficientPermissions"), "permission_denied"),
    (lambda: http_error(403, "forbidden"), "permission_denied"),
    (lambda: http_error(403, "rateLimitExceeded"), "rate_limited"),
    (lambda: http_error(403, "userRateLimitExceeded"), "rate_limited"),
    (lambda: http_error(403, "dailyLimitExceeded"), "rate_limited"),
    (lambda: http_error(403, "accessNotConfigured"), "not_set_up"),
    (lambda: http_error(429), "rate_limited"),
    (lambda: http_error(404, "notFound"), "not_found"),
    (lambda: http_error(400, "badRequest"), "refused"),
    (lambda: http_error(500), "service_down"),
    (lambda: http_error(503), "service_down"),
    (lambda: RefreshError("synthetic", {"error": "invalid_grant"}), "sign_in_needed"),
    (lambda: RefreshError("synthetic", {"error": "invalid_client"}), "not_set_up"),
    (lambda: RefreshError("synthetic", {"error": "invalid_scope"}), "permission_denied"),
    (lambda: RefreshError("synthetic"), "sign_in_needed"),
    (lambda: TransportError("synthetic"), "offline"),
    (lambda: httplib2.ServerNotFoundError("synthetic"), "offline"),
    (lambda: TimeoutError(), "timeout"),
    (lambda: ConnectionResetError(), "offline"),
])
def test_google_errors_are_classified_from_structured_data(jarvis, error, code):
    assert google_module().google_reason(error()) == code


def test_permission_and_quota_403s_are_told_apart_by_the_reason_not_the_text():
    reason = google_module().google_reason
    quota = http_error(403, "rateLimitExceeded", extra="permission denied")
    denied = http_error(403, "insufficientPermissions", extra="rate limit quota")
    assert reason(quota) == "rate_limited" and reason(denied) == "permission_denied"


def test_unknown_errors_are_not_classified():
    assert google_module().google_reason(ValueError("bug")) is None


# ---------- calendar: inaccessible is never "empty" ----------

INACCESSIBLE = [
    (lambda: http_error(401), "sign_in_needed"),
    (lambda: http_error(403, "insufficientPermissions", extra=SECRET_BITS[0]), "permission_denied"),
    (lambda: http_error(429, extra=SECRET_BITS[1]), "rate_limited"),
    (lambda: http_error(503, extra=SECRET_BITS[2]), "service_down"),
    (lambda: TransportError("synthetic"), "offline"),
]


@pytest.mark.parametrize(("error", "code"), INACCESSIBLE)
async def test_an_inaccessible_calendar_never_says_the_day_is_empty(google, monkeypatch, error, code):
    use(google, monkeypatch, FakeGoogle(Script(error)))
    result = await google.calendar_today({})
    assert result.is_error and result.reason == code
    assert "No events" not in result.content and not result.empty
    assert REASONS[code].fix in result.content
    no_private_bits(result)


async def test_a_successful_empty_day_says_so_and_is_counted_apart(google, monkeypatch, jarvis):
    use(google, monkeypatch, FakeGoogle(Script({"items": []})))
    result = await jarvis.manager.run_tool("google__calendar_today", {})
    assert result.content == "No events." and result.empty and not result.is_error
    error_api = FakeGoogle(Script(http_error(403, "insufficientPermissions")))
    use(google, monkeypatch, error_api)
    await jarvis.manager.run_tool("google__calendar_today", {})
    rows = jarvis.manager.db.execute(
        "SELECT status, reason FROM tool_calls WHERE tool='calendar_today' ORDER BY id").fetchall()
    assert rows == [("empty", ""), ("error", "permission_denied")]


async def test_valid_events_stay_untrusted(google, monkeypatch):
    events = {"items": [{"summary": "Synthetic meeting", "start": {"dateTime": "2026-12-15T10:00:00"}}]}
    use(google, monkeypatch, FakeGoogle(Script(events)))
    result = await google.calendar_today({})
    assert "Synthetic meeting" in result.content and result.untrusted and not result.is_error


async def test_empty_and_failed_email_searches_differ(google, monkeypatch):
    use(google, monkeypatch, FakeGoogle(Script({"messages": []})))
    empty = await google.gmail_search({})
    use(google, monkeypatch, FakeGoogle(Script(http_error(403, "insufficientPermissions"))))
    failed = await google.gmail_search({})
    assert empty.content == "No emails found." and empty.empty and not empty.is_error
    assert failed.is_error and failed.reason == "permission_denied" and "Gmail" in failed.content


async def test_three_google_errors_in_a_row_do_not_disable_the_plugin(google, monkeypatch, jarvis):
    use(google, monkeypatch, FakeGoogle(Script(http_error(403, "insufficientPermissions"))))
    for _ in range(4):
        result = await jarvis.manager.run_tool("google__calendar_today", {})
        assert result.reason == "permission_denied"
        no_private_bits(result)
    assert jarvis.manager.plugins["google"].status == "loaded"
    logged = jarvis.manager.db.execute("SELECT args FROM tool_calls").fetchall()
    assert not any(bit in row[0] for row in logged for bit in SECRET_BITS)


# ---------- sign-in ----------

async def test_missing_configuration_is_not_set_up_and_starts_no_sign_in(google, monkeypatch):
    monkeypatch.setattr(google.ctx, "settings", {})
    result = await google.calendar_today({})
    assert result.reason == "not_set_up" and result.is_error and google.sign_ins == []
    assert REASONS["not_set_up"].fix in result.content


async def test_sign_in_pending_is_not_data(google):
    google.ctx.secrets.delete("token")
    result = await google.calendar_today({})
    await asyncio.sleep(0.05)
    assert result.is_error and result.reason == "sign_in_pending" and not result.empty
    assert google.sign_ins == ["browser"]


async def test_two_simultaneous_requests_share_one_sign_in(google, monkeypatch):
    google.ctx.secrets.delete("token")
    started = threading.Event()

    def slow_sign_in():
        google.sign_ins.append("browser")
        started.wait(0.3)

    monkeypatch.setattr(google, "sign_in", slow_sign_in)
    first, second = await asyncio.gather(google.calendar_today({}), google.gmail_search({}))
    await asyncio.sleep(0.05)
    assert {first.reason, second.reason} == {"sign_in_pending"}
    assert google.sign_ins == ["browser"]
    started.set()


async def test_background_checks_never_prompt(google, jarvis):
    google.ctx.secrets.delete("token")
    for name, args in [("google__calendar_today", {}), ("google__calendar_events", {"days": 2}),
                       ("google__gmail_search", {"count": 3}), ("google__gmail_read", {"email_id": "1"}),
                       ("google__gmail_draft", {"to": "a@example.invalid", "subject": "s", "body": "b"}),
                       ("google__calendar_add_event", {"title": "t", "start": "2026-12-16"})]:
        result = await jarvis.manager.run_tool(name, args | {"background": True})
        assert result.is_error and result.reason == "sign_in_needed", name
    await asyncio.sleep(0.05)
    assert google.sign_ins == []


async def test_a_cancelled_sign_in_is_not_offered_again_until_connect(google, monkeypatch):
    google.ctx.secrets.delete("token")

    def closed_browser():
        google.sign_ins.append("browser")
        raise TimeoutError("synthetic: the user closed the page")

    real = type(google).sign_in
    monkeypatch.setattr(google, "sign_in", lambda: real(google))
    monkeypatch.setattr(google_module().InstalledAppFlow, "from_client_config",
                        lambda client, scopes: SimpleNamespace(run_local_server=lambda **o: closed_browser()))
    first = await google.calendar_today({})
    for _ in range(50):
        if not google.signing_in:
            break
        await asyncio.sleep(0.02)
    second = await google.calendar_today({})
    third = await google.gmail_search({})
    assert first.reason == "sign_in_pending"
    assert second.reason == third.reason == "sign_in_cancelled"
    assert google.sign_ins == ["browser"]
    assert google.connect(None) is None
    for _ in range(50):
        if not google.signing_in:
            break
        await asyncio.sleep(0.02)
    assert google.sign_ins == ["browser", "browser"]


async def test_a_refused_refresh_keeps_the_saved_login_and_offers_sign_in_once(google, monkeypatch):
    module = google_module()

    class Revoked(FakeCredentials):
        def refresh(self, request):
            raise module.RefreshError("synthetic", {"error": "invalid_grant"})

    monkeypatch.setattr(module, "Credentials", Revoked)
    monkeypatch.setattr(module, "Request", lambda: None)
    Revoked.saved = Revoked(valid=False, refresh_token="old")
    background = await google.calendar_today({"background": True})
    assert background.reason == "sign_in_needed" and google.sign_ins == []
    assert google.ctx.secrets.get("token") == '{"token": "saved"}'
    assert google.not_ready() and google.problem()
    first = await google.calendar_today({})
    second = await google.gmail_search({})
    await asyncio.sleep(0.05)
    assert first.reason == "sign_in_pending" and second.reason == "sign_in_pending"
    assert google.sign_ins == ["browser"]
    assert google.ctx.secrets.get("token") == '{"token": "saved"}'


# ---------- bounded retries ----------

async def test_rate_limited_reads_wait_as_told_then_succeed(google, monkeypatch):
    events = {"items": [{"summary": "Synthetic", "start": {"date": "2026-12-15"}}]}
    reads = Script(http_error(429, headers={"retry-after": "2"}), events)
    use(google, monkeypatch, FakeGoogle(reads))
    result = await google.calendar_today({})
    assert not result.is_error and reads.calls == 2 and google.slept == [2.0]


async def test_a_retry_delay_past_the_deadline_is_not_waited_for(google, monkeypatch):
    reads = Script(http_error(429, headers={"retry-after": "3600"}))
    use(google, monkeypatch, FakeGoogle(reads))
    result = await google.calendar_today({})
    assert result.reason == "rate_limited" and reads.calls == 1 and google.slept == []


async def test_an_outage_is_retried_a_fixed_number_of_times(google, monkeypatch):
    reads = Script(http_error(503))
    use(google, monkeypatch, FakeGoogle(reads))
    result = await google.gmail_search({})
    assert result.reason == "service_down" and result.transient
    assert reads.calls == google_module().READ_TRIES
    assert len(google.slept) == google_module().READ_TRIES - 1


async def test_permission_errors_are_not_retried(google, monkeypatch):
    reads = Script(http_error(403, "insufficientPermissions"))
    use(google, monkeypatch, FakeGoogle(reads))
    result = await google.calendar_today({})
    assert reads.calls == 1 and not result.transient and google.slept == []


async def test_a_hanging_read_stops_at_the_overall_deadline(google, monkeypatch):
    monkeypatch.setattr(google_module(), "READ_DEADLINE", 0.3)
    release = threading.Event()
    reads = Script(lambda: release.wait(5) and {"items": []})
    use(google, monkeypatch, FakeGoogle(reads))
    started = time.monotonic()
    result = await google.calendar_today({})
    release.set()
    assert result.reason == "timeout" and time.monotonic() - started < 2


async def test_a_read_can_be_cancelled_while_it_waits_to_retry(google, monkeypatch):
    monkeypatch.setattr(google_module(), "pause", asyncio.sleep)
    reads = Script(http_error(429, headers={"retry-after": "5"}))
    use(google, monkeypatch, FakeGoogle(reads))
    task = asyncio.create_task(google.calendar_today({}))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert reads.calls == 1


@pytest.mark.parametrize("tool", ["calendar_add_event", "gmail_send"])
async def test_writes_are_never_repeated(google, monkeypatch, tool):
    args = ({"title": "Synthetic", "start": "2026-12-16"} if tool == "calendar_add_event"
            else {"to": "a@example.invalid", "subject": "s", "body": "b"})
    writes = Script(http_error(503))
    use(google, monkeypatch, FakeGoogle(writes=writes))
    unknown = await getattr(google, tool)(args)
    assert writes.calls == 1 and unknown.reason == "unknown_outcome" and unknown.transient
    writes = Script(TransportError("synthetic"))
    use(google, monkeypatch, FakeGoogle(writes=writes))
    unknown = await getattr(google, tool)(args)
    assert writes.calls == 1 and unknown.reason == "unknown_outcome"
    writes = Script(http_error(403, "insufficientPermissions"))
    use(google, monkeypatch, FakeGoogle(writes=writes))
    refused = await getattr(google, tool)(args)
    assert writes.calls == 1 and refused.reason == "permission_denied" and not refused.transient
    assert google.slept == []


async def test_a_write_that_worked_but_cannot_be_read_back_is_not_an_error(google, monkeypatch):
    api = FakeGoogle()
    api.got = Script(http_error(503))
    use(google, monkeypatch, api)
    result = await google.calendar_add_event({"title": "Synthetic", "start": "2026-12-16"})
    assert not result.is_error and api.writes.calls == 1
    assert result.receipt["verified"] is False


# ---------- what the user sees ----------

async def test_the_briefing_says_the_calendar_could_not_be_read(google, monkeypatch, jarvis):
    use(google, monkeypatch, FakeGoogle(Script(http_error(503))))
    brief = await jarvis.manager.run_tool("briefing__today", {})
    assert "Calendar today:" in brief.content and "couldn't be read" in brief.content
    assert "No events" not in brief.content
    use(google, monkeypatch, FakeGoogle(Script({"items": []})))
    brief = await jarvis.manager.run_tool("briefing__today", {})
    assert "Calendar today:\nNo events." in brief.content


def test_the_window_gets_one_short_reason_and_one_action():
    from ui.app import google_card

    calendar = failure("sign_in_needed", service="Google Calendar")
    inbox = ToolResult("No emails found.", empty=True)
    card = google_card(calendar, inbox)
    assert card == {"events": [], "emails": [], "error": "Google needs you to sign in.",
                    "action": "connect"}
    outage = google_card(ToolResult("x", empty=True), failure("service_down", service="Gmail"))
    assert outage["error"] == "Gmail is having problems right now." and outage["action"] == "retry"
    fine = google_card(ToolResult("No events.", empty=True), inbox)
    assert fine == {"events": [], "emails": []}


# ---------- weather ----------

FORECAST = {
    "current": {"temperature_2m": 7.4, "weather_code": 3, "wind_speed_10m": 10},
    "daily": {"time": ["2026-12-15", "2026-12-16"], "weather_code": [3, 61],
              "temperature_2m_max": [9, 8], "temperature_2m_min": [3, 2],
              "precipitation_probability_max": [40, 70]},
}
PLACE = {"results": [{"name": "Testville", "latitude": 1, "longitude": 2, "country": "Nowhere"}]}


def weather_with(jarvis, monkeypatch, *forecasts, places=PLACE):
    plugin = jarvis.manager.plugins["weather"].plugin
    answers = list(forecasts)

    async def fake_get_json(url, params):
        if "geocoding" in url:
            return places
        answer = answers[0] if len(answers) == 1 else answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(plugin, "get_json", fake_get_json)
    return plugin


def response_error(status: int, headers: dict | None = None) -> aiohttp.ClientResponseError:
    return aiohttp.ClientResponseError(SimpleNamespace(real_url="https://example.invalid"), (),
                                       status=status, headers=headers or {})


async def test_weather_without_a_city_is_missing_location(jarvis):
    result = await jarvis.manager.run_tool("weather__forecast", {})
    assert result.reason == "no_location" and result.is_error


@pytest.mark.parametrize(("error", "code"), [
    (response_error(429, {"Retry-After": "30"}), "rate_limited"),
    (response_error(503), "service_down"),
    (TimeoutError(), "timeout"),
    (aiohttp.ClientConnectionError(), "offline"),
])
async def test_weather_service_failures_have_their_own_reason(jarvis, monkeypatch, error, code):
    await jarvis.manager.update_setting("weather", "city", "Testville")
    weather_with(jarvis, monkeypatch, error)
    result = await jarvis.manager.run_tool("weather__forecast", {})
    assert result.is_error and result.reason == code
    assert await say(jarvis, "what's the weather") == explain(code, service="the weather service")


async def test_a_broken_forecast_is_a_bad_answer_not_a_plugin_crash(jarvis, monkeypatch):
    await jarvis.manager.update_setting("weather", "city", "Testville")
    broken = json.loads(json.dumps(FORECAST))
    broken["daily"]["temperature_2m_max"][0] = None
    weather_with(jarvis, monkeypatch, broken)
    for _ in range(4):
        result = await jarvis.manager.run_tool("weather__forecast", {})
        assert result.reason == "bad_answer"
        assert await say(jarvis, "what's the weather") == explain("bad_answer",
                                                                  service="the weather service")
    assert jarvis.manager.plugins["weather"].status == "loaded"


async def test_an_ambiguous_place_asks_which_one(jarvis, monkeypatch):
    places = {"results": [
        {"name": "Springfield", "latitude": 1, "longitude": 2, "country": "United States", "admin1": "Illinois"},
        {"name": "Springfield", "latitude": 3, "longitude": 4, "country": "United States", "admin1": "Missouri"},
    ]}
    weather_with(jarvis, monkeypatch, FORECAST, places=places)
    result = await jarvis.manager.run_tool("weather__forecast", {"city": "Springfield"})
    assert result.reason == "ambiguous_location"
    assert "Springfield, Illinois" in result.content and "Springfield, Missouri" in result.content
    reply = await say(jarvis, "what's the weather in Springfield")
    assert reply.startswith("There's more than one Springfield")


async def test_a_much_bigger_namesake_is_not_ambiguous(jarvis, monkeypatch):
    places = {"results": [
        {"name": "Paris", "latitude": 1, "longitude": 2, "country": "France", "population": 2_100_000},
        {"name": "Paris", "latitude": 3, "longitude": 4, "country": "United States", "population": 25_000},
    ]}
    weather_with(jarvis, monkeypatch, FORECAST, places=places)
    result = await jarvis.manager.run_tool("weather__forecast", {"city": "Paris"})
    assert not result.is_error and result.content.startswith("Paris now:")


async def test_an_unknown_place_has_its_own_reason(jarvis, monkeypatch):
    weather_with(jarvis, monkeypatch, FORECAST, places={"results": []})
    result = await jarvis.manager.run_tool("weather__forecast", {"city": "Qqqzzz"})
    assert result.reason == "unknown_place"


async def test_a_recent_forecast_is_given_as_stale_when_the_service_fails(jarvis, monkeypatch):
    await jarvis.manager.update_setting("weather", "city", "Testville")
    plugin = weather_with(jarvis, monkeypatch, FORECAST, response_error(503))
    fresh = await jarvis.manager.run_tool("weather__forecast", {})
    assert not fresh.is_error and "earlier" not in fresh.content
    stale = await jarvis.manager.run_tool("weather__forecast", {})
    assert not stale.is_error and stale.reason == "stale"
    assert "The weather service isn't answering" in stale.content
    spoken = await say(jarvis, "what's the weather")
    assert spoken.startswith("It's 7 degrees") and "from earlier" in spoken
    module = sys.modules["jarvis_plugin_weather"]
    for key, (when, data) in list(plugin.last_good.items()):
        plugin.last_good[key] = (when - module.STALE_AFTER_SECS - 1, data)
    old = await jarvis.manager.run_tool("weather__forecast", {})
    assert old.is_error and old.reason == "service_down"


# ---------- apps ----------

async def test_an_unknown_app_has_its_own_reason(jarvis):
    result = await jarvis.manager.run_tool("system__open_app", {"name": "no such thing"})
    assert result.is_error and result.reason == "unknown_app"


async def test_a_launch_that_windows_refuses_is_a_launch_failure(jarvis, monkeypatch):
    def refuse(target):
        raise OSError(2, "synthetic: file not found")

    monkeypatch.setattr("os.startfile", refuse, raising=False)
    result = await jarvis.manager.run_tool("system__open_app", {"name": "Notepad"})
    assert result.is_error and result.reason == "launch_failed"
    assert "Windows couldn't start Notepad" in result.content
    assert await say(jarvis, "Open Notepad") == explain("launch_failed", name="Notepad")
    assert jarvis.manager.plugins["system"].status == "loaded"


async def test_a_launch_without_a_window_is_not_reported_as_open(jarvis, monkeypatch):
    started = []
    monkeypatch.setattr("os.startfile", started.append, raising=False)
    module = sys.modules["jarvis_plugin_system"]
    plugin = jarvis.manager.plugins["system"].plugin

    async def never_seen(name, before):
        return module.NOT_SEEN

    monkeypatch.setattr(plugin, "show", never_seen)
    result = await jarvis.manager.run_tool("system__open_app", {"name": "Notepad"})
    assert started and not result.is_error and result.reason == "not_verified"
    assert "is open" not in result.content
    status = jarvis.manager.db.execute(
        "SELECT status FROM tool_calls WHERE tool='open_app' ORDER BY id DESC").fetchone()[0]
    assert status == "unverified"


async def test_a_launch_with_its_window_in_front_is_verified(jarvis, monkeypatch):
    monkeypatch.setattr("os.startfile", lambda target: None, raising=False)
    module = sys.modules["jarvis_plugin_system"]
    plugin = jarvis.manager.plugins["system"].plugin

    async def in_front(name, before):
        return module.IN_FRONT

    monkeypatch.setattr(plugin, "show", in_front)
    result = await jarvis.manager.run_tool("system__open_app", {"name": "Notepad"})
    assert result.content == "Notepad is open and in front." and not result.reason


# ---------- the optional smoke check ----------

async def test_the_smoke_check_never_signs_in_and_prints_no_content(monkeypatch):
    import runpy
    from pathlib import Path

    script = runpy.run_path(str(Path(__file__).parent.parent / "scripts" / "smoke_services.py"),
                            run_name="smoke")
    assert (await script["check_google"]())[0].startswith("google: not checked")
    secret = ToolResult("09:00: Synthetic private meeting", untrusted=True)
    assert script["outcome"]("calendar today", secret) == "calendar today: ok (1 lines)"
    assert script["outcome"]("x", failure("timeout", service="Gmail")) == "x: error timeout (0 lines)"
