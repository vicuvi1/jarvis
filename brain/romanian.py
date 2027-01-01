"""Romanian instant commands: each Romanian phrase becomes the English command a plugin already
knows ("pune un cronometru de 5 minute" -> "set a timer for 5 minutes"), and Jarvis answers
in Romanian. Only whole sentences match, and every pattern needs Romanian words, so an English
sentence is never caught here. Time and date are answered here; anything else goes to Claude.
"""
import re
from dataclasses import dataclass
from datetime import datetime

from brain.confirm import words_only
from core.turns import COULD_NOT

NUMBERS = {"un": 1, "una": 1, "unu": 1, "o": 1, "doi": 2, "două": 2, "doua": 2, "trei": 3,
           "patru": 4, "cinci": 5, "șase": 6, "sase": 6, "șapte": 7, "sapte": 7, "opt": 8,
           "nouă": 9, "noua": 9, "zece": 10, "cincisprezece": 15, "douăzeci": 20, "douazeci": 20,
           "treizeci": 30, "patruzeci": 40, "cincizeci": 50}
NUMBER = r"(?P<n>\d+|" + "|".join(NUMBERS) + ")"
UNITS = {"secunde": "seconds", "secundă": "seconds", "secunda": "seconds", "minute": "minutes",
         "minut": "minutes", "ore": "hours", "oră": "hours", "ora": "hours"}
UNIT = r"(?P<unit>" + "|".join(UNITS) + ")"
PLEASE = r"(?: te rog)?"
DAYS = ["luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică"]
MONTHS = ["ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie", "august",
          "septembrie", "octombrie", "noiembrie", "decembrie"]


@dataclass
class Command:
    """pattern: a whole Romanian sentence (lower case, punctuation removed); english: the
    command it becomes ({n}, {unit}, {name} from the pattern); reply: what Jarvis says."""

    pattern: str
    english: str
    reply: str

    def __post_init__(self):
        self.compiled = re.compile(self.pattern)


COMMANDS = [
    Command(rf"(?:pune(?: ?mi)?|setează|seteaza|porneste|pornește) (?:un |o )?"
            rf"(?:cronometru|timer|temporizator|alarmă|alarma) (?:de|pentru) {NUMBER} {UNIT}{PLEASE}",
            "set a timer for {n} {unit}", "Gata, cronometru de {n} {unit_ro}."),
    Command(rf"(?:dă|da|fă|fa|pune)?(?: ?l| ?o)? ?(?:mai tare|volumul mai (?:tare|sus)){PLEASE}",
            "volume up", "Mai tare."),
    Command(rf"(?:dă|da|fă|fa|pune)?(?: ?l| ?o)? ?(?:mai încet|mai incet|volumul mai (?:încet|incet|jos))"
            rf"{PLEASE}", "volume down", "Mai încet."),
    Command(rf"(?:pune |setează |seteaza )?volumul (?:la )?{NUMBER}(?: la sută| la suta| %)?{PLEASE}",
            "set the volume to {n}", "Volumul e la {n}."),
    Command(rf"(?:pune (?:pe )?)?(?:pauză|pauza)(?: la (?:muzică|muzica|melodie))?{PLEASE}",
            "pause music", "Pauză."),
    Command(rf"(?:pornește|porneste|continuă|continua|reia) (?:muzica|melodia){PLEASE}",
            "resume music", "Merge mai departe."),
    Command(rf"(?:pune )?(?:următoarea|urmatoarea|următorul|urmatorul|următoarea melodie|"
            rf"urmatoarea melodie|următorul cântec|urmatorul cantec){PLEASE}", "next song", "Următoarea."),
    Command(rf"(?:pune )?(?:melodia|cântecul|cantecul) (?:anterioară|anterioara|anterior|de dinainte)"
            rf"{PLEASE}", "previous song", "Cea de dinainte."),
    Command(r"(?:oprește|opreste|închide|inchide) sunetul|(?:fă|fa) liniște|(?:fa|fă) liniste",
            "mute", "Am oprit sunetul."),
    Command(rf"(?:pornește|porneste|dă|da) sunetul(?: înapoi| inapoi)?{PLEASE}", "unmute", "Am pornit sunetul."),
    Command(rf"(?:(?:pornește|porneste|rulează|ruleaza|începe|incepe|activează|activeaza|fă|fa) )?protocolul "
            rf"(?P<name>[\w -]{{2,40}}?){PLEASE}", "run the {name} protocol", ""),
    Command(rf"(?:deschide|pornește|porneste)(?: ?mi)? (?P<name>(?!protocolul|sunetul|muzica|melodia)[\w .+-]{{2,30}}?){PLEASE}",
            "open {name}", "Deschid {name}."),
    Command(r"(?:cât|cat) (?:timp )?(?:a mai rămas|a mai ramas|mai e|mai este)(?: din cronometru)?",
            "how much time is left", ""),
    Command(r"(?:cât|cat) (?:timp )?mai are (?:cronometrul|timerul)", "how much time is left", ""),
]
TELL = r"(?:spune ?mi |(?:îmi|imi) spui )?"
TIME = re.compile(rf"{TELL}(?:(?:cât|cat|ce) (?:e|este) (?:ora|ceasul)|ce oră e|ce ora e|ce oră este|"
                  rf"ce ora este|cât e ceasul|cat e ceasul){PLEASE}")
DATE = re.compile(rf"{TELL}(?:ce (?:zi|dată|data) (?:e|este)(?: azi| astăzi| astazi)?|"
                  rf"(?:în|in) ce (?:zi|dată|data) suntem(?: azi| astăzi| astazi)?){PLEASE}")
SWITCH = re.compile(r"(?:(?:speak|talk|switch to|answer in|reply in) (?P<en>romanian|english)(?: please)?|"
                    r"(?:vorbește|vorbeste|vorbim|răspunde|raspunde|treci)(?: ?mi)? (?:în|in|pe) "
                    r"(?P<ro>română|romana|romaneste|românește|engleză|engleza|englezește|englezeste)"
                    r"(?: te rog)?)")


def number(said: str) -> int:
    return int(said) if said.isdigit() else NUMBERS[said]


RO_COURTESY = re.compile(
    r"^(?:(?:te rog|te rog frumos),? )?(?:(?:poți|poti|ai putea|vrei) (?:să|sa)(?: ?mi)? |(?:te rog )?(?:să|sa) )+",
    re.IGNORECASE,
)
# After "poți să / te rog să", Romanian uses the 2nd-person subjunctive ("pui", "setezi",
# "deschizi") instead of the imperative ("pune", "setează", "deschide").
RO_SUBJUNCTIVE = {
    "pui": "pune", "setezi": "setează", "pornești": "pornește", "pornesti": "pornește",
    "oprești": "oprește", "opresti": "oprește", "deschizi": "deschide", "dai": "dă",
    "faci": "fă", "închizi": "închide", "inchizi": "închide", "continui": "continuă",
    "reiei": "reia",
}


def translate(text: str) -> tuple[str, str] | None:
    """(English command, Romanian reply template) for a Romanian instant command, or None."""
    cleaned = words_only(text)
    said = RO_COURTESY.sub("", cleaned).strip()
    if said != cleaned and said:
        first, *rest = said.split(" ", 1)
        if first in RO_SUBJUNCTIVE:
            said = " ".join([RO_SUBJUNCTIVE[first], *rest])
    for command in COMMANDS:
        found = command.compiled.fullmatch(said)
        if not found:
            continue
        groups = found.groupdict()
        values = {}
        if groups.get("n"):
            values["n"] = number(groups["n"])
        if groups.get("unit"):
            values["unit"], values["unit_ro"] = UNITS[groups["unit"]], groups["unit"]
            if values.get("n") == 1:
                values["unit"] = values["unit"].rstrip("s")
        if groups.get("name"):
            values["name"] = groups["name"].strip().title()
        return command.english.format(**values), command.reply.format(**values)
    return None


CONFIRM_VOLUME = re.compile(
    r"^(?P<unmute>Turn the sound back on and set|Set) the volume to (?P<n>\d+) percent\?",
    re.IGNORECASE,
)


def confirm_for(english_prompt: str) -> str:
    """Romanian wording for a confirmation prompt triggered by a Romanian command."""
    if match := CONFIRM_VOLUME.match(english_prompt):
        prefix = "Pornesc sunetul și pun" if match["unmute"].lower().startswith("turn") else "Pun"
        return f"{prefix} volumul la {match['n']}%? Spune da sau nu."
    lower = english_prompt.lower()
    if lower.startswith("mute the speakers"):
        return "Opresc sunetul? Spune da sau nu."
    if lower.startswith("unmute the speakers"):
        return "Pornesc sunetul? Spune da sau nu."
    return english_prompt


def reply_for(template: str, english_reply: str) -> str:
    """The Romanian reply, unless the plugin couldn't do it or nothing needed doing ("The
    sound is already off."): then its own words, which say why."""
    if not template:
        if english_reply.strip().lower() in ("no timers running.", "you have no running timers."):
            return "Nu ai niciun cronometru activ."
        return english_reply
    if COULD_NOT.search(english_reply) or " already " in english_reply:
        return english_reply
    return template


def time_or_date(text: str, now: datetime | None = None) -> str | None:
    said = words_only(text)
    now = now or datetime.now()
    if TIME.fullmatch(said):
        return f"Este ora {now:%H:%M}."
    if DATE.fullmatch(said):
        return f"Azi e {DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}."
    return None


def language_wanted(text: str) -> str | None:
    """ "Speak Romanian" / "vorbește în engleză": the language code, or None."""
    found = SWITCH.fullmatch(words_only(text))
    if not found:
        return None
    return "ro" if (found["en"] or found["ro"]).startswith(("rom", "româ")) else "en"


# Which of the two languages a text is in (setting both_languages): the voice changes with it.
ROMANIAN_LETTERS = re.compile(r"[ăâîșşțţ]", re.IGNORECASE)
ROMANIAN_WORDS = {
    "și", "este", "sunt", "ești", "suntem", "aveți", "ce", "cum", "când", "cand", "unde", "pentru", "din", "cu",
    "nu", "da", "ai", "pe", "sau", "dar", "dacă", "către", "despre", "după", "îți", "iti", "îmi", "imi", "vă",
    "mă", "ne", "azi", "astăzi", "mâine", "maine", "ieri", "acum", "aici", "acolo", "bine", "gata", "vreau",
    "poți", "poti", "ora", "fost", "în", "bună", "seara", "ziua", "noapte", "revedere", "salut", "mersi",
    "mulțumesc", "multumesc", "plăcere", "sigur", "desigur", "nimic", "toate", "tot", "foarte", "poate", "unu",
    "doi", "două", "trei", "patru", "cinci", "șase", "șapte", "opt", "nouă", "zece", "luni", "marți",
    "miercuri", "joi", "vineri", "duminică", "trimis", "pornit", "oprit", "notat", "anulat", "salvat", "setat",
    "închis", "deschis", "adăugat", "găsit", "făcut", "pus", "scris", "terminat", "trimit", "pornesc", "opresc",
    "deschid", "închid", "caut", "verific", "imediat", "vremea", "muzica", "melodie", "melodia", "alarma",
    "alarmă", "următoarea", "urmatoarea", "următorul", "tare", "încet", "pauză", "pauza", "regula", "regulă",
    "mesaj", "emailuri", "nou", "noi", "cea", "cel",
    "dinainte", "înainte",
}
# Also English ("take care", "Wi-Fi", "a 10 minute timer"), or part of a name ("Rio de Janeiro", "La La Land"): they
# count only next to a word that is surely Romanian, or when there are two of them and nothing is English.
SHARED_WORDS = {"care", "fi", "grade", "minute", "merge", "la", "de", "un", "o", "ca", "mi", "ma", "sa", "si", "se", "te", "mai",
                "are", "am", "a", "in"}
ENGLISH_WORDS = {
    "the", "is", "and", "you", "your", "to", "of", "it", "that", "this", "for", "on", "with", "was", "what",
    "have", "has", "at", "be", "will", "can", "not", "i", "do", "my", "me", "or", "but", "from", "let", "set",
    "done", "here", "there", "today", "tomorrow", "new", "got", "all", "by", "up", "out", "so", "if", "as",
    "we", "they", "he", "she", "his", "her", "just", "about", "would", "been", "one", "two", "next", "open",
    "opening", "playing", "check", "sent", "weather", "thanks", "sorry", "good", "okay", "yes", "until",
    "degrees", "means",
}
# English too, but Romanian has the same words ("am" is "I have", "are" is "has"): only when nothing is Romanian.
WEAK_ENGLISH = {"a", "in", "are", "am"}
# "i-am trimis", "dă-i", "spune-mi": a short word joined with a hyphen is Romanian grammar.
CLITIC = re.compile(r"(?:i|mi|ți|ti|ne|v|le|l|s|n|m|te)-(?:a|am|ai|au|o|ați|ati)|[^\W\d_]+-(?:mi|ți|i|l|o|le|ne|te|vă|se)")
# "The" is at the end of a Romanian word: "emailul", "trenului", "prietenilor", "setările".
WITH_THE = re.compile(r"[^\W\d_]{3,}(?:(?<!f)ul|ului|ilor|elor|ările|erile|ește|ează)")
CLOCK_HALF = re.compile(r"\d\s*[ap]m\b", re.IGNORECASE)


def language_of(text: str) -> str:
    """ "ro" or "en" when the text is clearly in one of the two, "" for a number, a name or a few
    words that could be either ("15.", "Brașov.", "OK"). A sentence with both gets the language
    most of its known words are in."""
    romanian = english = weak_english = 0
    shared = set()
    found = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", CLOCK_HALF.sub(" ", text))
    i_said = "I" in found or "i" in found
    for spoken in found:
        if CLITIC.fullmatch(spoken.lower()):
            romanian += 1
            continue
        for part in spoken.split("-"):
            word = part.lower()
            if len(part) > 1 and part.isupper() and not text.isupper():  # "AI", "LA", "PE": initials, not words
                continue
            if word in ENGLISH_WORDS:
                english += 1
            elif word == "am" and not i_said and spoken is not found[-1]:  # "am trimis"; not "at seven am"
                romanian += 1
            elif word in WEAK_ENGLISH:
                weak_english += 1
            elif (word in ROMANIAN_WORDS or (part == word and ROMANIAN_LETTERS.search(word))
                    or (len(found) > 1 and WITH_THE.fullmatch(word))):
                romanian += 1
            if word in SHARED_WORDS:
                shared.add(word)
    if romanian:
        romanian += len(shared)
    elif not english and len(shared - WEAK_ENGLISH) > 1:
        return "ro"
    else:
        english += weak_english
    if romanian != english:
        return "ro" if romanian > english else "en"
    if not english and len(found) > 1 and ROMANIAN_LETTERS.search(text):
        return "ro"
    return ""


def is_romanian(text: str) -> bool:
    """True when the text is Romanian and not English. A name with ș in an English sentence
    ("Take the train to Brașov") doesn't make it Romanian."""
    language = language_of(text)
    return language == "ro" or (not language and bool(ROMANIAN_LETTERS.search(text)))
