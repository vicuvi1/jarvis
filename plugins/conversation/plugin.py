"""Starts and ends an open conversation by voice, and answers "hi" and "can you hear me?" at once. The voice
engine does the listening: it and this plugin tell each other on the bus topic "conversation" (True or False)."""
from core.plugin import BasePlugin, Intent, IntentMatch

THANKS = r"(?:,? (?:thanks|thank you|jarvis|for now))*"
NAME = r"(?:,? (?:jarvis|my friend|friend|buddy|bro|man))?"
# "Okay, wait, can you hear me well?", also asked twice in one breath.
FIRST = r"(?:(?:hello|hi|hey|okay|ok|well|so|and|but|now|wait)[,.!]? )*"
HEAR_ME = r"(?:can|do) you (?:still )?hear me(?: (?:well|now|okay|clearly|properly))?" + NAME
# Both are kept as sound (COMMON in voice/reply_cache.py), so they are heard at once.
HELLO = "Hey, what can I do for you?"
I_HEAR_YOU = "Yes, I can hear you."


class ConversationPlugin(BasePlugin):
    """ "Let's talk" and "That's all"."""

    async def setup(self):
        self.on = False
        self.ctx.bus.subscribe("conversation", self.changed)

    async def changed(self, on: bool):
        self.on = on

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"let's (?:talk|chat|have a (?:chat|conversation|talk))" + THANKS,
                             r"(?:start (?:a |an )?(?:open )?|open )conversation(?: mode)?",
                             r"i want to (?:talk|chat)(?: (?:to|with) you)?", r"keep listening"],
                   handler=self.start, examples=["Let's talk"]),
            Intent(patterns=[r"(?:okay )?(?:that's (?:all|it)|we're done|i'm done|"
                             r"(?:good)?bye|talk to you later|see you(?: later)?)" + THANKS,
                             r"(?:end|stop) (?:the |this |our )?conversation"],
                   handler=self.end, examples=["That's all"]),
            Intent(patterns=[rf"(?:hi|hello|hey|hey there|hi there|hello there){NAME}"],
                   handler=self.greet, examples=["Hi"]),
            Intent(patterns=[rf"{FIRST}{HEAR_ME}(?:[?.!,]* {HEAR_ME})*",
                             rf"{FIRST}are you (?:still )?(?:there|listening|awake){NAME}"],
                   handler=self.hear, examples=["Can you hear me?", "Are you there?"]),
        ]

    async def greet(self, match: IntentMatch) -> str:
        return HELLO

    async def hear(self, match: IntentMatch) -> str:
        return I_HEAR_YOU

    async def start(self, match: IntentMatch) -> str:
        await self.ctx.bus.publish("conversation", True)
        return "I'm listening. Just talk, and say that's all when you're done."

    async def end(self, match: IntentMatch) -> str | None:
        """Outside a conversation, "that's all" is for Claude."""
        if not self.on:
            return None
        await self.ctx.bus.publish("conversation", False)
        return "Okay, talk to you later."
