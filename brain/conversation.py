"""Short-lived local speech repairs. Never construct approvals from fragments."""
import re
import time

from brain.confirm import words_only

APP = r"[\w+.-]+(?: [\w+.-]+){0,3}"
OPEN = r"(?:open|launch|deschide|abre|\u043e\u0442\u043a\u0440\u043e\u0439)"
REPAIR = r"(?:actually(?: no)?|i mean|sorry i meant|no i meant|rather|de fapt|mejor)"
HESITATION = {"let me think", "let me see", "i'm thinking", "just thinking aloud",
              "hmm", "uh let me think", "one second please", "stai sa ma gandesc"}
SHORT = {
    "quieter": ("a little quieter", "a bit quieter", "slightly quieter", "mai incet",
                "mai \u00eencet", "mas bajo", "m\u00e1s bajo", "\u0442\u0438\u0448\u0435"),
    "louder": ("a little louder", "a bit louder", "slightly louder", "mai tare",
               "mas alto", "m\u00e1s alto", "\u0433\u0440\u043e\u043c\u0447\u0435"),
    "pause music": ("pause the song", "pauza", "pauz\u0103", "pausa la musica"),
    "what time is it": ("cat e ora", "c\u00e2t e ora", "que hora es", "qu\u00e9 hora es"),
}
MOOD = re.compile(r"(?:put on|put|play) something (energetic|relaxing|upbeat|calm|chill)")
# The common forms in the user's talk log: "No, I meant open YouTube", "I mean, what's your name?"
LEADING_REPAIR = re.compile(r"^(?:no[,.]? |sorry[,.]? |actually[,.]? )*(?:i mean|i meant|i said|what i meant "
                            r"(?:was|is))[,.]? +(?:i said[,.]? +)?", re.IGNORECASE)
JUST_REPAIR = {"no i mean", "no i meant", "sorry i mean", "i meant", "actually"}
NUMBER = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|fifty|sixty)"
DURATION = rf"{NUMBER} (?:seconds?|minutes?|hours?)"
# "Set a timer for five minutes, no, ten minutes": the last amount counts.
DURATION_REPAIR = re.compile(rf"(?P<command>.*?)(?P<old>{DURATION}),? (?:no|actually|sorry|i mean),? "
                             rf"(?:make it )?(?P<new>{DURATION})", re.IGNORECASE)
# "What's the weather in Bucharest, actually Cluj".
CITY_REPAIR = re.compile(r"(?P<command>.*\bweather (?:in|for)) [\w .'-]+?(?:,? (?:actually|i mean)|, (?:no|sorry)),? "
                         r"(?:in )?(?P<city>[A-Za-z\u00c0-\u024f .'-]{2,40})", re.IGNORECASE)
BLOCKED = re.compile(r"\b(?:yes|no|cancel|stop|never mind|actually|don't|not|and|or|then|"
                     r"delete|send|buy|pay|close|open|launch|instead|please|wait|forget)\b")


def without_repair(text: str) -> str:
    """ "No, I meant open YouTube" -> "open YouTube": the new request alone, to try as an
    instant command. Claude still gets the whole sentence when no command matches."""
    return LEADING_REPAIR.sub("", text.strip(), count=1)


class Conversation:
    def __init__(self):
        self.reset()

    def reset(self):
        self.slot = ""
        self.until = 0

    def repair(self, text):
        """Empty means listen quietly. Only resume a narrow, harmless command."""
        words = words_only(text)
        now = time.monotonic()
        slot = self.slot if now < self.until else ""
        self.reset()
        if words in HESITATION or words.startswith(("just thinking aloud ", "thinking out loud ")):
            return ""
        if words in ("no scratch that", "scratch that", "actually never mind", "never mind that"):
            return ""
        if words in JUST_REPAIR:
            return ""
        if repaired := DURATION_REPAIR.fullmatch(text.strip().rstrip(".!")):
            return repaired["command"] + repaired["new"]
        if repaired := CITY_REPAIR.fullmatch(text.strip().rstrip(".!?")):
            return f"{repaired['command']} {repaired['city'].strip()}"
        if re.fullmatch(rf"{OPEN}(?: the)?", words):
            self.slot, self.until = "open", now + 6
            return ""
        if words in ("what's the weather in", "weather in", "what is the weather in"):
            self.slot, self.until = "weather", now + 8
            return ""
        if (slot and re.fullmatch(APP, words) and not BLOCKED.search(words)
                and not words.startswith(("what ", "why ", "when ", "how ", "who ", "where ", "is "))):
            if slot == "weather" and re.fullmatch(r"[a-zA-Z\u00c0-\u024f ]{2,45}", words):
                return "weather in " + words
            if slot == "open" and words in ("youtube", "spotify", "chrome", "firefox", "notepad",
                                            "gmail", "discord", "calculator", "edge", "vscode"):
                return "open " + words
        for command, variants in SHORT.items():
            if words in variants:
                return command
        if re.fullmatch(r"(?:no |actually |sorry )?(?:i meant |make it )(?:a little )?(quieter|louder)", words):
            return words.split()[-1]
        if mood := MOOD.fullmatch(words):
            return f"play {mood[1]} music on youtube"
        if re.fullmatch(rf"{OPEN} .+ (?:actually no|never mind|cancel that|actually never mind|no wait|no)", words):
            return ""
        correction = re.fullmatch(rf"{OPEN} {APP} {REPAIR} (?:{OPEN} )?({APP})", words)
        if correction:
            return "" if BLOCKED.search(correction[1]) else "open " + correction[1]
        foreign = re.fullmatch(rf"{OPEN} ({APP})", words)
        if foreign and not words.startswith(("open ", "launch ")) and not BLOCKED.search(foreign[1]):
            return "open " + foreign[1]
        return text
