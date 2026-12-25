"""Personality: the style of Jarvis's voice replies, chosen in the settings. The local voices also use the selected style for pacing."""
from core.plugin import BasePlugin

STYLES = {
    "friendly": "",
    "friend": (
        "be like a sharp, warm, loyal close friend who really knows the user's life. "
        "Talk naturally and directly like a real person (never stiff, corporate, or robotic), "
        "remember context across conversations, give honest practical takes when asked, and switch "
        "smoothly between English and Romanian if they do. Keep spoken answers concise and human, "
        "and still follow every safety rule and confirmation."
    ),
    "professional": "Be calm and precise. Give the decision first, then the reason.",
    "cinematic": "Speak with quiet confidence. Use measured phrases and restrained warmth.",
    "minimal": "Use the shortest clear reply. Skip greetings. Keep safety warnings and confirmations.",
    "cheeky": (
        "be cheeky, like a loyal sidekick with a dry sense of humor. Now and then tease them "
        "a little (it's late, they asked for the same thing twice, they're asking for a lot), "
        "then do it anyway, and do it well. Never mean, never refuse because of it, and keep "
        "the joke to a few words."
    ),
    "calm": "be calm and warm: few words, an even tone, no jokes.",
    "formal": "be polite and formal, like a good butler: no slang and no jokes.",
}
MAX_NAME = 30


class PersonalityPlugin(BasePlugin):
    """Tells Claude the style the user picked and what to call them."""

    def prompt_context(self) -> str:
        style = STYLES.get(self.ctx.settings.get("style"), "")
        name = " ".join(str(self.ctx.settings.get("call_me") or "").split())[:MAX_NAME]
        lines = []
        if style:
            lines.append(f"The user chose how you sound in the settings: {style}")
        if name:
            lines.append(f'The user wants to be called "{name}": use it now and then, '
                         "not in every reply.")
        return "\n".join(lines)
