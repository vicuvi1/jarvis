"""Confirm gate: risky actions run only after the user says yes. Enforced here, not by the LLM."""
import re
import time
from collections.abc import Callable

from brain.unfinished import Unfinished
from core.approvals import VOICE_SECS, Approvals, PendingAction

# Romanian too: "da", "sigur", "de acord", "da, trimite".
YES_WORD = (r"(yes|yeah|yep|yup|sure|ok|okay|of course|absolutely|definitely|do it|do that|go ahead|"
            r"confirm|confirmed|please do|correct|da|sigur|sigur c[ăa] da|desigur|bine[îi]n[țt]eles|de acord|"
            r"fă-o|fa-o|fă asta|fa asta|d[ăa]-?i drumul)")
YES = re.compile(
    rf"{YES_WORD}(,? (please|thanks|thank you|do it|go ahead|go for it|that's right|that's correct|exactly|"
    rf"i'm sure|i am sure|sir|jarvis|te rog|mersi|mul[țt]umesc|po[țt]i|{YES_WORD}))*",
    re.IGNORECASE,
)
# "Da, trimite-l": a yes with its verb. Like the English ones, the verb must mean what was asked.
YES_AND_ROMANIAN_VERB = re.compile(
    rf"{YES_WORD},? (?P<verb>trimite|[șs]terge|salveaz[ăa]|sun[ăa]|[îi]nchide|porne[șs]te|deschide)(?:-(?:l|o|le|i))?"
    r"(?:,? (?:te rog|acum|mersi))?", re.IGNORECASE)
ROMANIAN_VERBS = {"trimite": {"send", "trimit"}, "sterge": {"delete", "sterg"}, "salveaza": {"save", "salvez"},
                  "suna": {"call", "sun"}, "inchide": {"close", "end", "inchid"}, "deschide": {"open", "deschid"},
                  "porneste": {"start", "turn", "unmute", "play", "pornesc"}}
PLAIN_LETTERS = str.maketrans("ăâîșşțţ", "aaisstt")
# "Uh, yes", "um, no", "Jarvis, no": a sound or the name before the answer changes nothing.
BEFORE_AN_ANSWER = re.compile(r"^(?:(?:uh|uhm|um|er|ah|ăă*|jarvis)\b[\s,.…]*)+(?=\w)", re.IGNORECASE)
# "Wait, no", "actually, don't": taking it back.
TAKES_BACK = re.compile(r"^(?:(?:wait|actually|hmm*|please|ba|da|mai bine|a[șs]teapt[ăa]|stai)\b[\s,.…]*)+"
                        r"(?=(?:no|nope|nah|don['’]t|do not|nu)\b)", re.IGNORECASE)
# "Yeah, I said yes": the user repeating their answer.
SAID = re.compile(r"^(?:(?:yeah|yes|ok|okay|no),? )?(?:i )?said,? (?=yes|yeah|ok)", re.IGNORECASE)
# "Yes, save it": a yes that repeats the action. The verb must mean what the question asked,
# so "okay, close it" never confirms sending an email.
YES_AND_VERB = re.compile(
    rf"{YES_WORD},?( please,?)? (?P<verb>\w+) (it|that|this|them|those|these|all|both|all of (it|them))"
    r"( now)?(,? please)?", re.IGNORECASE)
QUESTION_START = {"should", "shall", "do", "want", "you", "me", "i", "to", "okay", "really"}
SAME_ACTION = [
    {"save", "remember", "update", "note", "add"},
    {"close", "quit"},
    {"delete", "remove", "forget", "clear"},
    {"open", "start", "run", "launch"},
    {"call", "make", "place", "ring", "phone"},
]
# "Just close it", "please send the email", "I said delete it": the words of the question itself
# are a yes. What may stand around them, and what may stand for the thing it is about.
LEAD = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "just", "please", "then", "go", "on", "ahead",
        "and", "i", "said", "so", "well", "jarvis", "can", "could", "you", "da", "sigur"}
TRAIL = {"now", "please", "then", "already", "anyway", "thanks", "jarvis"}
STANDS_FOR_IT = {"it", "that", "this", "them", "those", "these", "all", "both", "of", "her", "him", "the", "a", "an", "my"}
NEEDS_A_PLAIN_YES = {"cancel", "stop", "forget", "drop", "decline"}  # "cancel it" alone more often means no

# Small things that are easy to take back: the user's own words are the yes, so no question. The
# setting confirm_simple ("Ask before small things too") brings the question back. Everything that
# sends, deletes, pays, calls or shuts down always asks; tests/test_ask_once.py keeps this list.
SMALL_THINGS = frozenset({
    "system__set_volume", "system__set_mute", "system__apply_volume", "system__apply_mute",
    "lights__switch", "money__log", "notion__save",
})
# These too, but only for words said or typed at the PC, and never for "everything" at once.
SMALL_AT_THE_PC = frozenset({
    "system__close_app", "system__close_intent", "windows__close_front", "windows__close_intent",
    "system__lock_pc", "system__lock",
})
EVERYTHING = re.compile(r"\b(?:everything|every|all)\b", re.IGNORECASE)
AWAY = ("phone", "telegram")


def from_away(manager) -> bool:
    """Whether what is being answered now was asked from the phone or Telegram, not at the PC."""
    return (getattr(manager, "current_request", None) or {}).get("channel") in AWAY


def is_small(name: str, about: dict, manager, tool=None) -> bool:
    """Whether this action (a tool or an intent, by full name) runs without a question. about: its
    arguments, or what the user's sentence named. tool: the Tool, when Claude calls one."""
    settings = getattr(manager, "app_settings", None)
    if settings and settings.get("confirm_simple"):
        return False
    if name in SMALL_THINGS:
        return True
    if tool and tool.no_question and not from_away(manager) and tool.no_question(about):
        return True
    return (name in SMALL_AT_THE_PC and not from_away(manager)
            and not any(EVERYTHING.search(str(value)) for value in about.values()))


# "Okay, don't send it" is a no; "don't forget to add milk" and "No problem, ..." are new requests.
NO = re.compile(
    r"^(no|nope|nah|cancel|stop|not now|decline|reject|refuse|"
    r"nu|las-o|lasă|lasa|anulează|anuleaza|renunță|renunta|"
    r"not yet|(i'd |i would )?rather not|better not|let['’]s not|i said no|"
    r"(i changed my mind|(leave|skip|drop) it|opre[șs]te(-te)?)(?=[\s.!]*$)|"
    r"((yes|yeah|sure|ok|okay|da),? (but )?)?(never ?mind|forget (about )?(it|that)(?=[\s.!]*$)|"
    r"(don['’]t|do not)(?! (let me )?forget\b)))(\b|$)",
    re.IGNORECASE,
)
NO_FALSE_START = re.compile(
    r"^(?:no (?:problem|worries|way|idea|need to|wonder|doubt|matter|longer|one)\b|"
    r"nu(?:-i)? (?:știu|stiu|am|pot|cred|e nevoie|are rost|contează|conteaza|nimic|vrei|poți|poti|ai)\b)",
    re.IGNORECASE,
)
# Words around a stop command that don't change it: "Okay, just stop talking and listen."
FILLER = re.compile(
    r"\b(oh|uh|um|ah|okay|ok|yeah|no|hey|jarvis|just|please|now|already|can you|could you|"
    r"would you|will you|i said|i mean|yourself|my god|the fuck|fucking|and listen( to me)?|"
    r"for a (second|minute|moment|bit)|thanks|thank you|te rog|acum|hai|bine|mersi|mulțumesc|multumesc)\b"
)
STOP_PHRASE = (r"(stop(ped|s| it| that)?( talking| speaking| listening| reading)?|still|stove|"
               r"(wait|hold on|hang on)( a (second|sec|minute|moment))?|((be|go|keep|stay) )?quiet|silence|shush|"
               r"shut( up)?|never ?mind|cancel|(that's )?enough|"
               r"gata|opre[sșş]te( te)?|taci( din gur[aă])?|stai|destul|ajunge|termin[aă]|nu mai (vorbi|citi)|"
               r"(a[sșş]teapt[aă]|stai)( (o secund[aă]|un moment|pu[tțţ]in|un pic))?|las[aă] m[aă] s[aă] vorbesc)")
# More than being quiet: nothing is said to Jarvis any more until the key or the name.
STOP_LISTENING = re.compile(r"(?:(?:okay|ok|please|now|jarvis) )*(?:stop|don't|do not|nu mai) "
                            r"(?:listen|listening|asculta)(?: to me)?(?: (?:now|please|jarvis|anymore|any more))*")
PROTOCOL_STOP = re.compile(r"(?:abort|halt|stop|cancel)(?: (?:the )?protocol)?")
STOP = re.compile(rf"{STOP_PHRASE}( {STOP_PHRASE})*")
NO_NO_NO = re.compile(r"no( no){2,}")
# Said to show you heard the answer: a person says nothing back (English and Romanian).
ACKNOWLEDGED = re.compile(
    r"(okay|ok|alright|all right|very|good|great|nice|cool|perfect|fine|thanks|thank you|so much|"
    r"got it|i see|sounds good|jarvis|mersi|mulțumesc|multumesc|bine|super|am înțeles|am inteles|"
    r"în regulă|in regula|mult|frumos|excelent| )+")
# The start of a sentence that never came: wait for the rest.
UNFINISHED = re.compile(r"(okay|ok|and|but|so|well|um|uh|then|i mean|because|would you|can you|"
                        r"could you| )+")
# "Now search for lofi beats and": these words don't end a sentence. Not "an": Romanian for "year".
CUT_SHORT = re.compile(r".+ (and|or|but|the|a|my|your|because|if|and put it|set it to)")
# "Vitamin A", "plan A": a name, not an "a" before something that never came.
NAMED_A = re.compile(r"\bA\W*$")
# Said while Jarvis talks, only to show the user is listening (Romanian "da", "aha", "bine" too).
LISTENING = r"(okay|ok|mm hmm|mhm|mm|hmm|uh huh|yeah|yep|right|sure|i see|got it|aha|ah|da|bine)"
BACKCHANNEL = re.compile(rf"{LISTENING}( {LISTENING})*")
# "Go on", "what were you saying?": the user wants the rest of the answer they cut off.
GO_ON = re.compile(r"((sorry|okay|ok|yes|yeah|please|jarvis|so) )*(go on|continue|carry on|keep going|"
                   r"what were you saying|you were saying|finish what you were saying|"
                   r"continuă|continua|zi mai departe|mai departe)( please| then)?")
# "Cancel the job" while a yes waits: the user means the job, not "no" (goes on to Claude).
CANCEL_JOB = re.compile(r"\b(cancel|stop|abort|kill)\b.*\b(job|task|research|briefing|background|"
                        r"report|work)\b", re.IGNORECASE)
# "Yes to the email", "approve the dentist one", "da la email", "no to the file cleanup".
# "Okay, what does the email say?" and "okay, don't send the email" are not a yes (named_yes).
NAMED_YES = re.compile(
    r"^(?:(?:(?:yes|yeah|ok|okay|da),? )?(?:approve|go ahead with|aprobă|aproba)|"
    r"(?:yes|yeah|ok|okay|da),? (?:to|for|la|pentru)|"
    r"(?:yes|yeah),?(?= the \w+(?:(?: \w+){0,3} one)?[.!]?$))"
    r" (?P<words>.+?)(?: one)?[.!]?$", re.IGNORECASE)
NOT_QUITE_YES = re.compile(r"\b(?:no|not|never|don't|do not|doesn't|isn't|but|wait|mind|unless|except|"
                           r"until|without|instead|cancel|stop|change|nu|anuleaz[ăa]|opre[sș]te)\b")
NAMED_NO = re.compile(
    r"^(?:no|decline|reject|refuse|don't do|nu|anulează|anuleaza|refuză|refuza)(?:,)? "
    r"(?:to |for |la |pentru )?(?P<words>.+?)(?: one)?[.!]?$",
    re.IGNORECASE,
)
WHATS_WAITING = re.compile(r"^(?:what(?:'s| is| are)|which (?:things|approvals) are) "
                           r"(?:waiting|pending|open)(?: for (?:me|my (?:yes|approval)))?\??$|"
                           r"^what needs my (?:yes|approval)\??$", re.IGNORECASE)


class ConfirmGate:
    """The voice side of the approval inbox (core/approvals.py): many actions can wait at once.
    A bare yes or no answers pending: the newest from this conversation, or the only one open.
    on_change(prompt, preview) is called with the newest open question, and with None when
    nothing waits any more (the window shows Yes / No buttons meanwhile)."""

    def __init__(self, on_change: Callable[[str | None, str], None] | None = None,
                 approvals: Approvals | None = None):
        self.approvals = approvals if approvals is not None else Approvals()
        self.on_change = on_change
        self.shown = None
        self.request_id = ""
        # Words of the last spoken sentence the recogniser was unsure of (voice/parakeet.py)
        self.unsure: list[str] = []
        # The "safe" tools Claude ran for this sentence, as (name, args, result) (core/instant.py)
        self.ran: list[tuple] = []
        self.unfinished = Unfinished()  # what runs right now, and goes on when the user talks
        self.approvals.listeners.append(self.refresh)

    def with_doubt(self, prompt: str, details: str = "") -> str:
        """The question, beginning with the words that may have been misheard and that this
        action would use. "I'm not sure I heard “Dana” right. Send the email to Dana?" """
        text = f"{prompt} {details}".lower()
        doubtful = [word for word in self.unsure if re.search(rf"(?<!\w){re.escape(word.lower())}(?!\w)", text)]
        if not doubtful:
            return prompt
        words = " and ".join(f"“{word}”" for word in doubtful[:3])
        return f"I'm not sure I heard {words} right. {prompt}"

    def make_room(self, tool: str) -> str:
        """A new request has a question too: the one still open from an earlier sentence is dropped,
        never run. Returns what to say about it before the new question; nothing when it is the
        same action, asked again or in other words. Two questions of the same request never
        replace each other."""
        waiting = self.voice_waiting
        if not waiting or not self.request_id or waiting.request_id == self.request_id:
            return ""
        self.take(waiting, "cancelled")
        if waiting.tool == tool:
            return ""
        return f"I left this undone: {waiting.summary.rstrip('?.')}. "

    def detach(self):
        """This gate's pipeline is gone: stop telling the window."""
        if self.refresh in self.approvals.listeners:
            self.approvals.listeners.remove(self.refresh)

    def refresh(self):
        newest = self.approvals.newest()
        if (newest.id if newest else None) == self.shown:
            return
        self.shown = newest.id if newest else None
        if self.on_change:
            self.on_change(newest.prompt if newest else None, newest.preview if newest else "")

    def ask(self, action: PendingAction) -> bool:
        """Open an approval. One spoken question at a time: a second voice one is refused."""
        if action.source == "voice" and self.voice_waiting:
            return False
        self.approvals.add(action)
        return True

    @property
    def pending(self) -> PendingAction | None:
        """What a bare yes or no answers; None when nothing or several background ones wait.
        A background one is never the answer while a spoken question ended unanswered in the
        last minute: that yes may be meant for the question that is gone."""
        voice = self.approvals.newest("voice")
        if voice:
            return voice
        if time.monotonic() - self.approvals.voice_unanswered_at < VOICE_SECS:
            return None
        return self.approvals.open[0] if len(self.approvals.open) == 1 else None

    @property
    def voice_waiting(self) -> PendingAction | None:
        return self.approvals.newest("voice")

    def waiting(self) -> list[PendingAction]:
        self.approvals.expire_due()
        return list(self.approvals.open)

    def take(self, action: PendingAction | None = None, state: str = "yes",
             via: str = "voice") -> PendingAction | None:
        """Close an approval (pending when none is given) and return it; the caller runs it on
        a yes. Other states tell whoever waits that it won't run."""
        action = action or self.pending
        return self.approvals.take(action.id, state, via) if action else None

    def drop_conversation(self):
        """A fresh conversation: the questions from the old one can't be answered any more."""
        self.approvals.cancel(lambda action: action.source == "voice")


def waiting_list(actions: list[PendingAction]) -> str:
    """ "Two things are waiting: the email to Alex and moving 12 files. Which one?" """
    names = [action.summary.rstrip("?") for action in actions]
    count = {2: "Two", 3: "Three"}.get(len(names), str(len(names)))
    joined = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]
    return f"{count} things are waiting: {joined}. Which one?" if len(names) > 1 else (
        f"One thing is waiting: {joined}.")


# How with_doubt begins a question: not a part of what is asked.
DOUBT = re.compile(r"^I'm not sure I heard .+? right\. ")


def is_yes(text: str, question: str = "") -> bool:
    """Only a plain yes ("yes", "okay, do it"): "okay, never mind, don't" is not a yes.
    question: what was asked; then "yes, save it" counts too when it asked about saving."""
    text = SAID.sub("", BEFORE_AN_ANSWER.sub("", text.strip().replace("’", "'")).rstrip(".!…"))
    if YES.fullmatch(text):
        return True
    if match := YES_AND_ROMANIAN_VERB.fullmatch(text):
        verb = match["verb"].lower().translate(PLAIN_LETTERS)
        if verb == "porneste" and re.search(r"\boff\b", question, re.IGNORECASE):  # "Turn off ...?"
            return False
        verbs = ROMANIAN_VERBS[verb]
        return not question or any(same_action(verb, question.lower().translate(PLAIN_LETTERS)) for verb in verbs)
    match = YES_AND_VERB.fullmatch(text)
    if match:
        return same_action(match["verb"].lower(), question)
    return says_the_question(text, question)


def same_action(verb: str, question: str) -> bool:
    """Whether the verb means what the question asked about."""
    same = next((group for group in SAME_ACTION if verb in group), {verb})
    asked_verb = next((word for word in re.findall(r"\w+", DOUBT.sub("", question).lower())
                       if word not in QUESTION_START), "")
    if verb == "forget" and asked_verb != "forget":  # "okay, forget it" means no
        return False
    return asked_verb in same


def says_the_question(text: str, question: str) -> bool:
    """ "Just close it", "yes, send the email", or the command once more: a yes in the words of the
    question. One word that isn't in the question ("send it tomorrow") makes it something else."""
    words = words_only(text).split()
    if not question or text.endswith("?") or NOT_QUITE_YES.search(" ".join(words)):
        return False
    while words and words[0] in LEAD:
        words.pop(0)
    while words and words[-1] in TRAIL:
        words.pop()
    if len(words) < 2 or words[0] in NEEDS_A_PLAIN_YES:
        return False
    asked = set(words_only(DOUBT.sub("", question)).split()) | STANDS_FOR_IT
    return same_action(words[0], question) and all(word in asked for word in words[1:])


def named_yes(text: str) -> re.Match | None:
    """A yes that names one of the waiting actions. Any doubt in the sentence makes it no yes."""
    text = text.strip()
    if text.endswith("?") or NOT_QUITE_YES.search(text.lower().replace("’", "'")):
        return None
    return NAMED_YES.match(text)


def words_only(text: str) -> str:
    return " ".join(re.sub(r"[^\w']+", " ", text.lower().replace("’", "'")).split())


def is_backchannel(text: str) -> bool:
    """ "Mm-hmm", "okay", "yeah, right": alone, while Jarvis speaks, it means "go on"."""
    return bool(BACKCHANNEL.fullmatch(words_only(text)))


def wants_the_rest(text: str) -> bool:
    return bool(GO_ON.fullmatch(words_only(text)))


def is_no(text: str) -> bool:
    cleaned = TAKES_BACK.sub("", BEFORE_AN_ANSWER.sub("", text.strip()))
    if not cleaned or cleaned.endswith("?") or NO_FALSE_START.match(cleaned):
        return False
    return bool(NO.match(cleaned))


def is_stop(text: str) -> bool:
    """A whole sentence that only asks Jarvis to be quiet: "stop the timer" is not. "Still" and
    "stove" alone count: that is how a short "stop" is often heard."""
    words = words_only(text)
    command = " ".join(FILLER.sub(" ", words).split())
    return bool(STOP.fullmatch(command) or PROTOCOL_STOP.fullmatch(command)
                or NO_NO_NO.fullmatch(words) or STOP_LISTENING.fullmatch(words))


def stops_listening(text: str) -> bool:
    """ "Stop listening": quiet, and the microphone waits for the key or the name again."""
    return bool(STOP_LISTENING.fullmatch(words_only(text)))


def interruption_stop(text: str) -> bool:
    """Known Parakeet mistakes for a short "stop" only when interrupting actual speech."""
    return words_only(text) in {
        "okay it's not", "ok it's not", "it's not", "top", "okay top", "ok top",
        "stuff", "stock", "slot", "let me finish", "wait a sec",
        "hold that thought", "one moment", "hang on a sec",
        "o secundă", "un moment", "lasă mă să termin", "stai așa",
    }


def needs_no_answer(text: str, jarvis_asked: bool, typed: bool = False) -> bool:
    """ "Okay, very good, thank you" a lone "Okay, so" or "Open the": better to stay quiet and listen.
    jarvis_asked: Jarvis's last words were a question, so "okay" is an answer to it.
    typed: a sentence the user wrote and sent is never one that broke off."""
    words = words_only(text)
    if not words or text.strip().endswith("?"):
        return False
    if ACKNOWLEDGED.fullmatch(words):
        return not jarvis_asked
    if typed:
        return False
    return bool(UNFINISHED.fullmatch(words) or (CUT_SHORT.fullmatch(words) and not NAMED_A.search(text)))
