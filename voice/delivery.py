"""What is spoken differently from how it is written. The transcript and tools keep the original words.

for_the_voice works for every voice, the other delivery controls only for the local ones."""
import re

LINK = re.compile(r"!?\[([^\]\n]+)\]\([^)\s]+\)")
ADDRESS = re.compile(r"<?(?:https?://|\bwww\.)[^\s<>]+>?", re.IGNORECASE)
AFTER_ADDRESS = re.compile(r"[.,;:!?)'\"]+$")
LINE_SIGNS = re.compile(r"^[ \t]*(?:#{1,6}|[-•*+]|>)[ \t]+", re.MULTILINE)
# Not the star between two numbers: "2*3" is no "23".
TEXT_SIGNS = re.compile(r"`|(?<!\d)(?<!\d\*)\*(?=\S)|(?<=\S)\*(?!\*?\d)|~~|(?<!\w)__|__(?!\w)")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3\U000E0020-\U000E007F]+")


def _site(match) -> str:
    """The site of a web address, with the punctuation that belongs to the sentence."""
    address = match[0].strip("<>")
    after = AFTER_ADDRESS.search(address)
    ending = after[0] if after and not ("(" in address and after[0].startswith(")")) else ""
    return re.split(r"[/?#:]", re.sub(r"^(?:https?://)?(?:www\.)?", "", address, flags=re.IGNORECASE))[0].rstrip(
        ".,;:!?)'\"") + ending


def for_the_voice(text: str) -> str:
    """The words without what only makes sense on a screen: a link by its name, a web address by its
    site ("kayak.com"), no signs for bold, code, headings or lists, and no emoji."""
    text = ADDRESS.sub(_site, LINK.sub(r"\1", text))
    text = TEXT_SIGNS.sub("", LINE_SIGNS.sub("", text))
    if EMOJI.search(text):
        text = re.sub(r"[ \t]+(?=[.,!?;:]|$)", "", EMOJI.sub("", text), flags=re.MULTILINE)
        text = re.sub(r"[ \t]{2,}", " ", text).lstrip(" ")
    return text

RATES = {"friendly": 1.0, "professional": .98, "cinematic": .93, "minimal": 1.08,
         "cheeky": 1.03, "calm": .94, "formal": .98}
WORD = re.compile(r"[^\W\d_][^\W\d_ '-]{0,25}(?:[ '-][^\W\d_]{1,25}){0,3}")


def dictionary(value):
    """Only literal name pairs. Reject markup, regexes, digits and excessive length."""
    names = {}
    for item in value[:1000].split(",")[:24]:
        name, _, sound = item.partition("=")
        name, sound = name.strip(), sound.strip()
        if WORD.fullmatch(name) and WORD.fullmatch(sound):
            names[name.casefold()] = sound
    return names


def speak_names(value):
    names = dictionary(value)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                         + r")(?!\w)", re.IGNORECASE) if names else None

    async def transform(text, text_type):
        if not pattern or "://" in text or "@" in text:
            return text
        return pattern.sub(lambda m: names.get(m[0].casefold(), m[0]), text)
    return transform


# Local speech only. Explicit pronunciation overrides have already run.
SOUNDS = {
    "Chișinău": "Kee shee now", "Chişinău": "Kee shee now", "Chisinau": "Kee shee now",
    "București": "Boo koo resht", "Iași": "Yash", "Bălți": "Belts",
    "Bună ziua": "Boo nuh zee wah", "Mulțumesc": "Mool tsoo mesk",
    "Andrei": "Ahn dray", "Mihai": "Mee high", "Ștefan": "Shteh fahn",
    "GitHub": "Git Hub", "ChatGPT": "Chat G P T", "Wi-Fi": "why fi",
    "APIs": "A P I's", "UTM": "U T M", "VPN": "V P N", "RAM": "ram",
    "DNS": "D N S", "IP": "I P", "USB": "U S B", "CPU": "C P U",
    "GPU": "G P U", "API": "A P I", "GPT": "G P T", "AI": "A I",
    "PDF": "P D F", "SSD": "S S D", "HTML": "H T M L", "URL": "U R L",
}
TERMS = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(SOUNDS, key=len, reverse=True))) + r")(?!\w)")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = ["zero", "ten", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
DATE = re.compile(r"(?<![\w./-])(\d{4})-(\d{2})-(\d{2})(?![\w/-])")
CLOCK = re.compile(r"(?<![\w:.])([01]?\d|2[0-3]):([0-5]\d)(?![:\w])(?:\s*([ap]m\b|[ap]\.m\.))?", re.IGNORECASE)
# "Dinner is at 4:15 in the afternoon", "this evening at 8:00": the words already say which half.
DAY_PART_AFTER = re.compile(r"\s*(?:in the (?:morning|afternoon|evening)|at night|tonight|"
                            r"(?:this|tomorrow) (?:morning|afternoon|evening))\b", re.IGNORECASE)
DAY_PART_BEFORE = re.compile(r"\b(?:morning|afternoon|evening|tonight) (?:at |around |by |from )?$",
                             re.IGNORECASE)
NUMBER = re.compile(r"(?<![\w./:+$€£-])(?<!\d,)(\d{1,3}(?:,\d{3})+|\d{1,6})(?:\.(\d+))?(%|°C|°F|GB|MB|km)?"
                    r"(?!\w|[.:/]\d|,\d{3}|\s?[$€£])")  # the voices read money themselves


def _number(n):
    if n < 20:
        return SMALL[n]
    if n < 100:
        return TENS[n // 10] + (" " + SMALL[n % 10] if n % 10 else "")
    unit, label = next((size, name) for size, name in (
        (10**9, " billion"), (10**6, " million"), (1000, " thousand"), (100, " hundred")) if n >= size)
    return _number(n // unit) + label + (" " + _number(n % unit) if n % unit else "")


def _date(match):
    from datetime import date
    try:
        d = date.fromisoformat(match[0])
    except ValueError:
        return match[0]
    return f"{MONTHS[d.month-1]} {d.day}{'th' if 10 <= d.day <= 20 else {1:'st',2:'nd',3:'rd'}.get(d.day%10,'th')}, {d.year}"


def _time(match):
    hour, minute = int(match[1]), int(match[2])
    suffix = match[3]
    sentence, end = match.string, match.end()
    day_part = not suffix and (DAY_PART_AFTER.match(sentence, end)
                               or DAY_PART_BEFORE.search(sentence, 0, match.start()))
    if suffix and not 1 <= hour <= 12:
        return match[0]
    if not (suffix or day_part) and hour == minute == 0:
        return "midnight"
    if not (suffix or day_part) and hour == 12 and minute == 0:
        return "noon"
    minutes = (" oh " if minute < 10 else " ") + _number(minute) if minute else ""
    clock = _number(hour % 12 or 12) + minutes
    if day_part:
        return clock
    period = (suffix or ("pm" if hour >= 12 else "am")).upper()
    ends = period.endswith(".") and not re.match(r"\s*[^\sA-Z]", sentence[end:])
    return f"{clock} {period[0]} M" + ("." if ends else "")


def _quantity(match):
    raw, decimals, unit = match.groups()
    if not decimals and not unit and "," not in raw:
        return raw  # Preserve years, identifiers and phone numbers.
    if raw.startswith("0") and len(raw) > 1:
        return match[0]
    result = _number(int(raw.replace(",", "")))
    if decimals:
        result += " point " + " ".join(SMALL[int(c)] for c in decimals)
    return result + {None: "", "%": " percent", "°C": " degrees Celsius",
                     "°F": " degrees Fahrenheit", "GB": " gigabytes",
                     "MB": " megabytes", "km": " kilometres"}[unit]


def spoken_english(text):
    if "://" in text or "@" in text or chr(92) in text:
        return text
    text = TERMS.sub(lambda m: SOUNDS[m[0]], text)
    text = DATE.sub(_date, text)
    text = CLOCK.sub(_time, text)
    return NUMBER.sub(_quantity, text)


GENTLE = re.compile(r"\b(?:sorry|tough|rough|worried|exhausted|that hurts|take your time|here for you|no rush|it's okay)\b", re.IGNORECASE)
BRIGHT = re.compile(r"\b(?:good news|well done|great job|congratulations|you did it|fantastic|that's great)\b", re.IGNORECASE)


def rate_for(text, style):
    rate = RATES.get(style, 1.0)
    if re.search(r"\d|say yes or no|is that right|confirm|delete|permission|are you sure", text, re.IGNORECASE):
        return min(rate, .94)
    if GENTLE.search(text):
        return max(.87, min(.94, round(rate * .92, 3)))
    if text.rstrip().endswith("?"):
        return round(rate * .97, 3)
    if BRIGHT.search(text) or text.rstrip().endswith("!"):
        return min(1.09, round(rate * 1.045, 3))
    return min(rate, .97) if len(text.split()) > 22 else rate


def delivery(text, style):
    """Shape pauses and emphasis without inserting stage directions."""
    text = re.sub(r"\s+[—–]\s+", ", ", text)
    if style in ("friendly", "cheeky", "cinematic") and BRIGHT.search(text) and not GENTLE.search(text):
        text = re.sub(r"^(Good news|Well done|Congratulations|Fantastic)\.", r"\1!", text, flags=re.IGNORECASE)
    return text
