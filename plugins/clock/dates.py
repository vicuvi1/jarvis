"""Days people name ("March 5th", "Christmas", "Friday", "in 6 weeks") and the time in other cities."""
import re
from datetime import date, datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from core.numbers import NUMBER_WORDS, spoken_number

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# Fixed days only. Easter goes to Claude: it moves, and the Orthodox one is another day.
HOLIDAYS = {"christmas eve": (12, 24), "christmas day": (12, 25), "christmas": (12, 25),
            "new year's eve": (12, 31), "new year's day": (1, 1), "new year's": (1, 1),
            "new year": (1, 1), "the new year": (1, 1), "valentine's day": (2, 14),
            "halloween": (10, 31)}
ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
            "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
            "seventeenth", "eighteenth", "nineteenth", "twentieth", "twenty first",
            "twenty second", "twenty third", "twenty fourth", "twenty fifth", "twenty sixth",
            "twenty seventh", "twenty eighth", "twenty ninth", "thirtieth", "thirty first"]


def any_of(names) -> str:
    return "(?:" + "|".join(sorted(names, key=len, reverse=True)) + ")"


ORDINAL = any_of(name.replace(" ", "[ -]") for name in ORDINALS)
DAY_NUMBER = rf"(?:\d{{1,2}}(?:st|nd|rd|th)?|{ORDINAL})"
YEAR = r"(?:,? \d{4})?"
DAY = (rf"(?:{any_of(HOLIDAYS)}|{any_of(MONTHS)} (?:the )?{DAY_NUMBER}{YEAR}"
       rf"|(?:the )?{DAY_NUMBER} (?:of )?{any_of(MONTHS)}{YEAR})")
FROM_NOW = rf"(?:\d{{1,4}}|{NUMBER_WORDS}|a) (?:day|week)s?"

# Cities people ask about whose time zone has another city's name, and countries with one zone.
PLACES = {
    "America/New_York": "new york|new york city|nyc|washington|boston|miami|atlanta|philadelphia",
    "America/Los_Angeles": "los angeles|la|san francisco|seattle|las vegas|san diego|california",
    "America/Chicago": "chicago|houston|dallas|austin|texas",
    "America/Toronto": "toronto|ottawa|montreal",
    "America/Sao_Paulo": "sao paulo|são paulo|rio|rio de janeiro",
    "Europe/London": "london|england|the uk|uk|scotland|manchester|edinburgh",
    "Europe/Paris": "paris|france|lyon|nice", "Europe/Berlin": "berlin|germany|munich|frankfurt|hamburg",
    "Europe/Rome": "rome|italy|milan|venice|naples", "Europe/Madrid": "madrid|barcelona|valencia",
    "Europe/Amsterdam": "amsterdam|the netherlands|netherlands|holland",
    "Europe/Zurich": "zurich|geneva|switzerland", "Europe/Vienna": "vienna|austria",
    "Europe/Athens": "athens|greece", "Europe/Istanbul": "istanbul|turkey|ankara",
    "Europe/Bucharest": "bucharest|romania|cluj|iasi|iași|timisoara|timișoara|brasov|brașov",
    "Europe/Chisinau": "chisinau|chișinău|moldova", "Europe/Kyiv": "kyiv|kiev|ukraine|odesa",
    "Europe/Dublin": "dublin|ireland", "Europe/Warsaw": "warsaw|poland|krakow",
    "Europe/Stockholm": "stockholm|sweden", "Europe/Oslo": "oslo|norway",
    "Asia/Dubai": "dubai|abu dhabi", "Asia/Kolkata": "india|mumbai|delhi|new delhi|bangalore|kolkata",
    "Asia/Shanghai": "china|beijing|shanghai|shenzhen", "Asia/Tokyo": "tokyo|japan|osaka|kyoto",
    "Asia/Seoul": "seoul|south korea|korea", "Asia/Jerusalem": "israel|tel aviv|jerusalem",
    "Asia/Bangkok": "bangkok|thailand", "Asia/Ho_Chi_Minh": "vietnam|hanoi|saigon",
    "Australia/Sydney": "sydney|canberra", "Pacific/Auckland": "auckland|new zealand|wellington",
}


@cache
def zones() -> dict[str, str]:
    """Every place we know -> its time zone. Windows has no zone list, so it comes from tzdata."""
    found = {name.rsplit("/", 1)[1].replace("_", " ").lower(): name
             for name in sorted(available_timezones())
             if name.split("/")[0] in ("Africa", "America", "Asia", "Atlantic", "Australia",
                                       "Europe", "Indian", "Pacific")}
    for zone, names in PLACES.items():
        found |= dict.fromkeys(names.split("|"), zone)
    return found


def time_in(place: str, now: datetime | None = None) -> datetime | None:
    """The time there, or None for a place we don't know."""
    zone = zones().get(" ".join(place.lower().split()))
    return (now or datetime.now()).astimezone(ZoneInfo(zone)) if zone else None


def next_day(month: int, day: int, today: date, year: int | None = None) -> date | None:
    """The coming 5 March (today counts), or the one of that year; None when it doesn't exist."""
    for candidate in ([year] if year else range(today.year, today.year + 5)):
        try:
            found = date(candidate, month, day)
        except ValueError:
            continue
        if year or found >= today:
            return found
    return None


def read_day(text: str, today: date) -> date | None:
    """ "Christmas", "March 5th", "the fifth of March 2027", "friday" -> the date."""
    text = " ".join(text.lower().replace("’", "'").replace(",", " ").split())
    if text in HOLIDAYS:
        return next_day(*HOLIDAYS[text], today)
    if text in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS.index(text) - today.weekday()) % 7 or 7)
    words = text.replace("-", " ").split()
    month = next((MONTHS.index(word) + 1 for word in words if word in MONTHS), None)
    year = next((int(word) for word in words if re.fullmatch(r"\d{4}", word)), None)
    rest = " ".join(word for word in words
                    if word not in ("the", "of", *MONTHS) and not re.fullmatch(r"\d{4}", word))
    if month is None:
        return None
    if rest in ORDINALS:
        number = ORDINALS.index(rest) + 1
    elif found := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", rest):
        number = int(found[1])
    else:
        return None
    return next_day(month, number, today, year)


def read_from_now(text: str, today: date) -> date | None:
    """ "45 days", "six weeks" -> that many days after today."""
    count, _, unit = text.lower().rpartition(" ")
    number = spoken_number(count)
    return today + timedelta(days=number * (7 if unit.startswith("week") else 1)) if number else None


def full_date(day: date, today: date) -> str:
    """ "Friday, December 25", with the year when it isn't this one."""
    return f"{day:%A}, {day:%B} {day.day}" + (f", {day.year}" if day.year != today.year else "")
