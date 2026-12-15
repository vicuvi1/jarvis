"""Weather from Open-Meteo: city name -> coordinates (geocoding API) -> forecast API.

Phase 07: what went wrong is told apart with the codes in core/failures.py: no city yet
(no_location), a name several places share (ambiguous_location), no such place (unknown_place)
and the service failing (offline, timeout, rate_limited, service_down, bad_answer). When the
service fails, a forecast fetched in the last STALE_AFTER_SECS is given, said to be from earlier.
"""
import time
from datetime import date

import aiohttp

from core.failures import explain, failure
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = aiohttp.ClientTimeout(total=8)
NO_CITY = "Which city are you in?"
NO_CITY_CARD = "No city yet. Say: my city is, and its name."
OFFLINE = "I can't reach the weather service right now."
WEATHER_WORDS = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle",
    57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain",
    67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "rain showers", 81: "rain showers", 82: "heavy rain showers", 85: "snow showers",
    86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "thunderstorms with hail",
}


RAIN_LINE = "Chance of rain in the next hours:"
SERVICE = "the weather service"
STALE_AFTER_SECS = 3 * 3600
PLACES_ASKED = 5
# A namesake this many times bigger is the place people mean ("Paris" is in France).
CLEARLY_BIGGER = 5


class PlaceNotFound(Exception):
    pass


class Ambiguous(Exception):
    """Several places have the name and none is clearly the one meant."""

    def __init__(self, name: str, options: list[str]):
        super().__init__(name)
        self.name, self.options = name, options


class BadAnswer(Exception):
    """The forecast is missing what we read from it."""


def place_label(found: dict) -> str:
    return ", ".join(part for part in (found["name"], found.get("admin1") or found.get("country")) if part)


def namesakes(asked: str, results: list[dict]) -> list[str]:
    """The places sharing the first result's name when none of them is clearly the one meant;
    empty when the name is clear. "Springfield, Illinois" is never ambiguous."""
    if "," in asked:
        return []
    name = results[0]["name"].lower()
    same = [found for found in results if found["name"].lower() == name]
    labels = list(dict.fromkeys(place_label(found) for found in same))
    if len(labels) < 2:
        return []
    first, second = (found.get("population") or 0 for found in same[:2])
    return [] if second and first >= CLEARLY_BIGGER * second else labels[:3]


def check_forecast(data: dict):
    """Raises BadAnswer when a number we read is missing."""
    try:
        current, daily = data["current"], data["daily"]
        needed = [current["temperature_2m"], current["weather_code"], current["wind_speed_10m"]]
        for index in range(min(2, len(daily["time"]))):
            needed += [daily["weather_code"][index], daily["temperature_2m_max"][index],
                       daily["temperature_2m_min"][index]]
        if not daily["time"]:
            raise BadAnswer
    except (KeyError, IndexError, TypeError) as error:
        raise BadAnswer from error
    if any(not isinstance(value, int | float) for value in needed):
        raise BadAnswer


def weather_reason(error: BaseException) -> str | None:
    """The failure code for an error while asking the weather service."""
    if isinstance(error, BadAnswer | aiohttp.ContentTypeError | ValueError):
        return "bad_answer"
    if isinstance(error, aiohttp.ClientResponseError):
        if error.status == 429:
            return "rate_limited"
        return "service_down" if error.status >= 500 else "refused"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, aiohttp.ClientError | OSError):
        return "offline"
    return None


def age_words(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 90:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"{round(minutes / 60)} hours"


def describe_day(daily: dict, index: int) -> str:
    """One forecast day, e.g. "light rain, high 8, low 2, 70 percent chance of rain"."""
    words = WEATHER_WORDS.get(daily["weather_code"][index], "mixed weather")
    high = round(daily["temperature_2m_max"][index])
    low = round(daily["temperature_2m_min"][index])
    rain = daily["precipitation_probability_max"][index]
    text = f"{words}, high {high}, low {low}"
    if rain is not None:
        text += f", {rain} percent chance of rain"
    return text


def rain_by_hour(hourly: dict) -> str:
    """ "15:00 10%, 16:00 80%": the chance of rain for each of the next hours."""
    chances = zip(hourly.get("time", []), hourly.get("precipitation_probability", []), strict=False)
    return ", ".join(f"{hour[11:16]} {chance}%" for hour, chance in chances if chance is not None)


class WeatherPlugin(BasePlugin):
    """Answers weather questions for the user's city instantly, and any city via Claude."""

    async def setup(self):
        self.places: dict[str, tuple] = {}
        self.last_good: dict[str, tuple[float, tuple[str, dict]]] = {}

    def not_ready(self) -> str | None:
        return None if self.ctx.settings.get("city") else NO_CITY

    async def set_city(self, city: str) -> str | None:
        """Save the user's city if the weather service knows it; returns the official name."""
        try:
            name, _, _ = await self.place(city, saved=True)
        except PlaceNotFound:
            return None
        self.ctx.settings.set("city", name)
        return name

    async def city_intent(self, match: IntentMatch) -> str | None:
        """Not a known place: None lets Claude work out which city was meant."""
        try:
            if not await self.set_city(match.groups["city"]):
                return None
        except Ambiguous as found:
            return explain("ambiguous_location", place=found.name, options=" or ".join(found.options))
        except Exception as error:
            if weather_reason(error) is None:
                raise
            return explain(weather_reason(error), service=SERVICE)
        return f"Got it. {await self.weather_intent(IntentMatch(match.text, {}))}"

    async def set_city_tool(self, args: dict) -> ToolResult:
        try:
            name = await self.set_city(args["city"])
        except Exception as error:
            if weather_reason(error) is None:
                raise
            return failure(weather_reason(error), service=SERVICE)
        if not name:
            return ToolResult(f"No place called {args['city']} was found.", is_error=True,
                              reason="unknown_place")
        forecast = await self.forecast_tool({})
        return ToolResult(f"Saved {name} as the user's city.\n{forecast.content}")

    async def get_json(self, url: str, params: dict) -> dict:
        async with (
            aiohttp.ClientSession(timeout=TIMEOUT) as session,
            session.get(url, params=params) as response,
        ):
            response.raise_for_status()
            return await response.json()

    async def place(self, city: str, saved: bool = False) -> tuple[str, float, float]:
        """saved: the user's own city, or one they are saving: the first match is it."""
        key = city.strip().lower()
        if key not in self.places:
            data = await self.get_json(GEOCODING_URL, {"name": city, "count": PLACES_ASKED})
            results = [found for found in data.get("results") or []
                       if isinstance(found, dict) and found.get("name")
                       and found.get("latitude") is not None and found.get("longitude") is not None]
            if not results:
                raise PlaceNotFound(city)
            options = [] if saved else namesakes(city, results)
            if options:
                raise Ambiguous(results[0]["name"], options)
            found = results[0]
            self.places[key] = (found["name"], found["latitude"], found["longitude"])
        return self.places[key]

    async def forecast(self, city: str) -> tuple[str, dict]:
        name, latitude, longitude = await self.place(city, saved=city == self.ctx.settings.get("city"))
        data = await self.get_json(FORECAST_URL, {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max",
            "hourly": "precipitation_probability",
            "forecast_hours": 12,
            "temperature_unit": self.ctx.settings.get("units"),
            "timezone": "auto",
            "forecast_days": 7,
        })
        check_forecast(data)
        self.last_good[city.strip().lower()] = (time.time(), (name, data))
        return name, data

    async def forecast_or_earlier(self, city: str) -> tuple[str, dict, str]:
        """(place, forecast, stale note). When the service fails, a forecast from the last
        STALE_AFTER_SECS comes back with a note saying it is from earlier; otherwise the
        error is raised. PlaceNotFound and Ambiguous are raised as they are."""
        try:
            name, data = await self.forecast(city)
            return name, data, ""
        except (PlaceNotFound, Ambiguous):
            raise
        except Exception as error:
            if weather_reason(error) is None:
                raise
            fetched_at, found = self.last_good.get(city.strip().lower(), (0.0, None))
            age = time.time() - fetched_at
            if not found or age > STALE_AFTER_SECS:
                raise
            self.ctx.log.warning(f"Weather: {weather_reason(error)}, giving the forecast from earlier")
            return *found, explain("stale", service=SERVICE, age=age_words(age))

    async def summary(self) -> dict:
        """Current weather for the user's city, for the dashboard card."""
        city = self.ctx.settings.get("city")
        if not city:
            return {"error": NO_CITY_CARD}
        try:
            name, data, stale = await self.forecast_or_earlier(city)
        except PlaceNotFound:
            return {"error": f"I couldn't find {city}."}
        except Exception as error:
            code = weather_reason(error)
            if code is None:
                raise
            return {"error": OFFLINE if code == "offline" else explain(code, service=SERVICE)}
        current, daily = data["current"], data["daily"]
        return {
            **({"stale": True} if stale else {}),
            "city": name,
            "unit": "F" if self.ctx.settings.get("units") == "fahrenheit" else "C",
            "temp": round(current["temperature_2m"]),
            "now": WEATHER_WORDS.get(current["weather_code"], "mixed weather"),
            "high": round(daily["temperature_2m_max"][0]),
            "low": round(daily["temperature_2m_min"][0]),
            "rain": daily["precipitation_probability_max"][0],
            "tomorrow": describe_day(daily, 1),
        }

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[
                    (r"(?:(?:what(?:'s| is)|how(?:'s| is)) the )?weather(?: like)? in "
                    r"(?P<place>[^\W\d_]+(?:[ '-][^\W\d_]+){0,3}?)(?: (?P<day>today|tomorrow|now))?"),
                    r"what(?:'s| is) the weather(?: like)?(?: (?P<day>today|now|tomorrow))?",
                    r"(?:how(?:'s| is) the )?weather(?: (?P<day>today|now|tomorrow))?",
                    r"(?:what(?:'s| is) the )?(?:temperature|forecast)(?: (?P<day>today|now|tomorrow))?",
                    r"(?:will|is) it (?:going to )?(?:rain|snow)(?: (?P<day>today|tomorrow))?",
                ],
                handler=self.weather_intent,
                examples=["What's the weather?", "Will it rain tomorrow?"],
            ),
            Intent(
                patterns=[r"(?:my city is|set my city to|change my city to) (?P<city>.+)"],
                handler=self.city_intent,
                examples=["My city is Chisinau"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="forecast",
                description="Current weather and 7-day forecast. Without a city it uses the "
                            "user's own city.",
                input_schema={
                    "type": "object",
                    "properties": {"city": {"type": "string"}},
                },
                handler=self.forecast_tool,
            ),
            Tool(
                name="set_city",
                description="Save the user's own city, when they say where they are or live "
                            "(for example after Jarvis asked \"Which city are you in?\"). Use "
                            "the real city name, not a misheard one (Kishino is Chisinau). "
                            "Returns the weather there.",
                input_schema={"type": "object", "properties": {"city": {"type": "string"}},
                              "required": ["city"]},
                handler=self.set_city_tool,
            ),
        ]

    async def weather_intent(self, match: IntentMatch) -> str | None:
        place = match.groups.get("place")
        if place and any(word in place.lower().split() for word in
                         ("and", "then", "or", "next", "last", "this", "today", "tomorrow")):
            return None
        city = place or self.ctx.settings.get("city")
        if not city:
            return NO_CITY
        try:
            _, data, stale = await self.forecast_or_earlier(city)
        except PlaceNotFound:
            if match.groups.get("place"):
                return None
            return f"I couldn't find {city}. Check the city in the weather settings."
        except Ambiguous as found:
            return explain("ambiguous_location", place=found.name, options=" or ".join(found.options))
        except Exception as error:
            if weather_reason(error) is None:
                raise
            return explain(weather_reason(error), service=SERVICE)
        daily = data["daily"]
        note = f" {stale}" if stale else ""
        if match.groups.get("day") == "tomorrow":
            return f"Tomorrow: {describe_day(daily, 1)}.{note}"
        current = data["current"]
        words = WEATHER_WORDS.get(current["weather_code"], "mixed weather")
        return (f"It's {round(current['temperature_2m'])} degrees and {words}. "
                f"Today: {describe_day(daily, 0)}.{note}")

    async def forecast_tool(self, args: dict) -> ToolResult:
        city = args.get("city") or self.ctx.settings.get("city")
        if not city:
            return ToolResult("Jarvis doesn't know the user's city. Ask which city they are in, "
                              "then save it with weather__set_city.", is_error=True,
                              reason="no_location")
        try:
            name, data, stale = await self.forecast_or_earlier(city)
        except PlaceNotFound:
            return ToolResult(f"No place called {city} was found.", is_error=True,
                              reason="unknown_place")
        except Ambiguous as found:
            return failure("ambiguous_location", place=found.name, options=" or ".join(found.options))
        except Exception as error:
            if weather_reason(error) is None:
                raise
            return failure(weather_reason(error), service=SERVICE)
        current = data["current"]
        unit = "F" if self.ctx.settings.get("units") == "fahrenheit" else "C"
        words = WEATHER_WORDS.get(current["weather_code"], "mixed")
        now = f"{current['temperature_2m']}°{unit}, {words}, wind {current['wind_speed_10m']} km/h"
        lines = [f"{name} now: {now}"]
        for index, day in enumerate(data["daily"]["time"]):
            weekday = date.fromisoformat(day).strftime("%A %Y-%m-%d")
            lines.append(f"{weekday}: {describe_day(data['daily'], index)}")
        rain = rain_by_hour(data.get("hourly") or {})
        if rain:
            lines.append(f"{RAIN_LINE} {rain}")
        if stale:
            return ToolResult("\n".join([stale, *lines]), reason="stale")
        return ToolResult("\n".join(lines))
