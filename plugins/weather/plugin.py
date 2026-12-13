"""Weather from Open-Meteo: city name -> coordinates (geocoding API) -> forecast API."""
from datetime import date

import aiohttp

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


class PlaceNotFound(Exception):
    pass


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

    def not_ready(self) -> str | None:
        return None if self.ctx.settings.get("city") else NO_CITY

    async def set_city(self, city: str) -> str | None:
        """Save the user's city if the weather service knows it; returns the official name."""
        try:
            name, _, _ = await self.place(city)
        except PlaceNotFound:
            return None
        self.ctx.settings.set("city", name)
        return name

    async def city_intent(self, match: IntentMatch) -> str | None:
        """Not a known place: None lets Claude work out which city was meant."""
        if not await self.set_city(match.groups["city"]):
            return None
        return f"Got it. {await self.weather_intent(IntentMatch(match.text, {}))}"

    async def set_city_tool(self, args: dict) -> ToolResult:
        name = await self.set_city(args["city"])
        if not name:
            return ToolResult(f"No place called {args['city']} was found.", is_error=True)
        forecast = await self.forecast_tool({})
        return ToolResult(f"Saved {name} as the user's city.\n{forecast.content}")

    async def get_json(self, url: str, params: dict) -> dict:
        async with (
            aiohttp.ClientSession(timeout=TIMEOUT) as session,
            session.get(url, params=params) as response,
        ):
            response.raise_for_status()
            return await response.json()

    async def place(self, city: str) -> tuple[str, float, float]:
        key = city.strip().lower()
        if key not in self.places:
            data = await self.get_json(GEOCODING_URL, {"name": city, "count": 1})
            if not data.get("results"):
                raise PlaceNotFound(city)
            found = data["results"][0]
            self.places[key] = (found["name"], found["latitude"], found["longitude"])
        return self.places[key]

    async def forecast(self, city: str) -> tuple[str, dict]:
        name, latitude, longitude = await self.place(city)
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
        return name, data

    async def summary(self) -> dict:
        """Current weather for the user's city, for the dashboard card."""
        city = self.ctx.settings.get("city")
        if not city:
            return {"error": NO_CITY_CARD}
        try:
            name, data = await self.forecast(city)
        except PlaceNotFound:
            return {"error": f"I couldn't find {city}."}
        except (aiohttp.ClientError, TimeoutError):
            return {"error": OFFLINE}
        current, daily = data["current"], data["daily"]
        return {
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
            _, data = await self.forecast(city)
        except PlaceNotFound:
            if match.groups.get("place"):
                return None
            return f"I couldn't find {city}. Check the city in the weather settings."
        except (aiohttp.ClientError, TimeoutError):
            return OFFLINE
        daily = data["daily"]
        if match.groups.get("day") == "tomorrow":
            return f"Tomorrow: {describe_day(daily, 1)}."
        current = data["current"]
        words = WEATHER_WORDS.get(current["weather_code"], "mixed weather")
        return (f"It's {round(current['temperature_2m'])} degrees and {words}. "
                f"Today: {describe_day(daily, 0)}.")

    async def forecast_tool(self, args: dict) -> ToolResult:
        city = args.get("city") or self.ctx.settings.get("city")
        if not city:
            return ToolResult("Jarvis doesn't know the user's city. Ask which city they are in, "
                              "then save it with weather__set_city.", is_error=True)
        try:
            name, data = await self.forecast(city)
        except PlaceNotFound:
            return ToolResult(f"No place called {city} was found.", is_error=True)
        except (aiohttp.ClientError, TimeoutError):
            return ToolResult(OFFLINE, is_error=True)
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
        return ToolResult("\n".join(lines))
