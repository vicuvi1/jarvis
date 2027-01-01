"""Online voices that speak with a key of the user's own: ElevenLabs, Speechify, Microsoft Azure and Amazon Polly.

Each is an OnlineVoice like the others (voice/online_voice.py), so a voice that fails before any sound hands the
phrase to the next one in the user's order. The keys are in the Windows Credential Manager; the knobs and the
chosen voices come from the voice room (voice/room.py); every letter is counted first (voice/letters.py).

No Pipecat here, so the phone's voice and the settings page can use them. Pipecat has services for these too,
but those tell of a wrong key or a used-up amount outside the phrase that failed.
"""
import hashlib
import hmac
import json
from contextlib import aclosing
from datetime import UTC, datetime
from xml.sax.saxutils import escape, quoteattr

import httpx

from brain.romanian import language_of
from voice import letters
from voice.online_voice import (
    SAMPLE_RATE,
    HttpVoice,
    KeyRefused,
    Mp3Decoder,
    Online,
    Refused,
    UsedUp,
)

KEY_REST_SECS = 600.0
USED_UP_REST_SECS = 3600.0
GENDERS = {"male": "male", "female": "female", "masculine": "male", "feminine": "female"}
LOCALES = {"en": "en-US", "ro": "ro-RO", "de": "de-DE", "fr": "fr-FR", "es": "es-ES", "it": "it-IT",
           "pt": "pt-BR", "nl": "nl-NL", "pl": "pl-PL", "ru": "ru-RU", "uk": "uk-UA"}


class KeyVoice(HttpVoice):
    """A service with the user's own key. knobs: its part of the voice room. both: English and Romanian together,
    so each phrase is spoken in its own language."""

    patience = 1.2
    mp3 = False  # the sound comes as MP3, not as plain samples
    any_language = False  # the chosen voice speaks Romanian too, when no other one is chosen for it
    name = about = page = host = ""
    key_form = ""  # how a key looks, shown in the empty field

    def __init__(self, key: str, knobs: dict, language: str = "en", both: bool = False):
        super().__init__(key)
        self.knobs, self.language, self.both = knobs, language, both
        self.online = Online(self.server())
        self.warm_url = f"https://{self.server()}/"

    def server(self) -> str:
        return self.host

    def language_for(self, text: str) -> str:
        return (language_of(text) if self.both else "") or self.language

    def voice_for(self, text: str) -> str:
        """The chosen voice for the language of this text, "" when this service has none for it."""
        if self.language_for(text) == "ro":
            return self.knobs["voice_ro"] or (self.knobs["voice"] if self.any_language else "")
        return self.knobs["voice"]

    def can_say(self, text: str) -> bool:
        return bool(self.voice_for(text)) and letters.fits(self.place, text)

    def sounds(self, text: str = "") -> str:
        turned = " ".join(f"{name}={value}" for name, value in self.knobs.items() if not name.startswith("voice"))
        return f"{self.voice_for(text)} {self.language_for(text)} {turned}"

    async def stream(self, text: str):
        if not letters.take(self.place, text):
            raise UsedUp
        try:
            async with aclosing(super().stream(text)) as pieces:
                async for pcm in pieces:
                    yield pcm
        except Refused as problem:
            letters.give_back(self.place, text)
            if isinstance(problem, KeyRefused):
                self.rest(KEY_REST_SECS)
            elif isinstance(problem, UsedUp):
                self.rest(USED_UP_REST_SECS)
            raise

    def decoder(self):
        return Mp3Decoder() if self.mp3 else None

    def ssml(self, text: str) -> str:
        """The text with the speed (and pitch) the user set, in the markup Azure, Polly and Speechify read."""
        speed, pitch = self.knobs["speed"], self.knobs.get("pitch", 0)
        rate = f"{speed}%" if self.place != "azure" else f"{speed - 100:+d}%"
        turned = f" rate={quoteattr(rate)}" if speed != 100 else ""
        if pitch:
            turned += f" pitch={quoteattr(f'{pitch:+d}%')}"
        return f"<prosody{turned}>{escape(text)}</prosody>" if turned else escape(text)

    def list_voices(self, client: httpx.Client) -> list[dict]:
        """Every voice of the account: [{"id", "name", "language" ("" speaks every one), "gender", "first"}]."""
        raise NotImplementedError


class ElevenLabsVoice(KeyVoice):
    place, name, host = "elevenlabs", "ElevenLabs", "api.elevenlabs.io"
    about = "Very natural and expressive. Free: about 20 minutes of speech a month, no card needed."
    page, key_form = "https://elevenlabs.io/app/settings/api-keys", "sk_…"
    any_language = True
    model = "eleven_flash_v2_5"

    def headers(self) -> dict:
        return {"xi-api-key": self.key}

    def request(self, text: str) -> dict:
        knobs = self.knobs
        return {"url": f"https://{self.host}/v1/text-to-speech/{self.voice_for(text)}/stream",
                "params": {"output_format": f"pcm_{SAMPLE_RATE}"}, "headers": self.headers(),
                "json": {"text": text, "model_id": self.model, "language_code": self.language_for(text),
                         "voice_settings": {"stability": knobs["steady"] / 100, "similarity_boost": 0.75,
                                            "style": knobs["style"] / 100, "speed": knobs["speed"] / 100}}}

    def refusal(self, reply: httpx.Response) -> Refused:
        words = reply.text
        if "quota_exceeded" in words or reply.status_code == 402:
            return UsedUp()
        return KeyRefused() if reply.status_code in (401, 403) else Refused()

    def list_voices(self, client: httpx.Client) -> list[dict]:
        page = client.get(f"https://{self.host}/v2/voices", params={"page_size": 100}, headers=self.headers())
        return [{"id": one["voice_id"], "name": one["name"], "language": "", "first": one.get("category") == "premade",
                 "gender": (one.get("labels") or {}).get("gender", "")} for one in page.raise_for_status().json()["voices"]]


class SpeechifyVoice(KeyVoice):
    place, name, host = "speechify", "Speechify", "api.speechify.ai"
    about = "Natural, with a big free amount: 500,000 letters a month (about 10 hours), no card needed."
    page, key_form = "https://console.speechify.ai/api-keys", "sk_…"
    mp3 = True
    model = "simba-3.5"

    def request(self, text: str) -> dict:
        words = self.ssml(text)
        return {"url": f"https://{self.host}/v1/audio/stream", "headers": self.headers() | {"Accept": "audio/mpeg"},
                "json": {"input": f"<speak>{words}</speak>" if words.startswith("<prosody") else text, "model": self.model,
                         "language": LOCALES.get(self.language_for(text), "en-US"), "voice_id": self.voice_for(text)}}

    def refusal(self, reply: httpx.Response) -> Refused:
        if reply.status_code == 402:
            return UsedUp()
        return KeyRefused() if reply.status_code in (401, 403) else Refused()

    def list_voices(self, client: httpx.Client) -> list[dict]:
        found = client.get(f"https://{self.host}/v1/voices", headers=self.headers()).raise_for_status().json()
        found = found if isinstance(found, list) else found["voices"]
        return [{"id": one["id"], "name": one["display_name"], "language": one.get("locale", "")[:2], "gender": one.get("gender", ""),
                 "first": one.get("staff_pick_rank") or False} for one in found]


class AzureVoice(KeyVoice):
    place, name = "azure", "Microsoft Azure"
    about = ("The same family as Microsoft's free voices, through your own Azure account: 500,000 letters a month with the "
             "F0 (free) price tier. Azure may ask for a card when you sign up; the free voices above need nothing.")
    page, key_form = "https://portal.azure.com/#create/Microsoft.CognitiveServicesSpeechServices", "Key 1 of your Speech resource"
    any_language = True

    def server(self) -> str:
        return f"{self.knobs['region']}.tts.speech.microsoft.com"

    def headers(self) -> dict:
        return {"Ocp-Apim-Subscription-Key": self.key}

    def request(self, text: str) -> dict:
        language = LOCALES.get(self.language_for(text), "en-US")
        words = (f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{language}'>"
                 f"<voice name={quoteattr(self.voice_for(text))}>{self.ssml(text)}</voice></speak>")
        return {"url": f"https://{self.server()}/cognitiveservices/v1", "content": words.encode(),
                "headers": self.headers() | {"Content-Type": "application/ssml+xml", "User-Agent": "assistant",
                                             "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm"}}

    def refusal(self, reply: httpx.Response) -> Refused:
        if "quota" in reply.text.lower():  # a 429 alone is only "not so fast"
            return UsedUp()
        return KeyRefused() if reply.status_code in (401, 403) else Refused()

    def list_voices(self, client: httpx.Client) -> list[dict]:
        found = client.get(f"https://{self.server()}/cognitiveservices/voices/list", headers=self.headers()).raise_for_status().json()
        return [{"id": one["ShortName"], "name": one.get("DisplayName") or one["ShortName"], "language": one["Locale"][:2],
                 "gender": one.get("Gender", ""), "first": "Multilingual" in one["ShortName"]} for one in found]


class PollyVoice(KeyVoice):
    place, name = "polly", "Amazon Polly"
    about = ("Amazon's voices: 1 million letters a month for the first 12 months of an AWS account. Make an access key that may "
             "only use Polly (AmazonPollyReadOnlyAccess).")
    page, key_form = "https://console.aws.amazon.com/iam/home#/security_credentials", "Access key ID : Secret access key"
    mp3 = True

    def server(self) -> str:
        return f"polly.{self.knobs['region']}.amazonaws.com"

    def signed(self, method: str, path: str, body: bytes = b"", query: str = "") -> dict:
        user, _, secret = self.key.partition(":")
        return aws_headers(method, self.server(), path, query, body, user.strip(), secret.strip(), self.knobs["region"], "polly")

    def request(self, text: str) -> dict:
        voice, _, engine = self.voice_for(text).partition(":")
        body = json.dumps({"Engine": engine or "neural", "OutputFormat": "mp3", "SampleRate": "24000" if engine != "standard" else "22050",
                           "Text": f"<speak>{self.ssml(text)}</speak>", "TextType": "ssml", "VoiceId": voice}).encode()
        return {"url": f"https://{self.server()}/v1/speech", "content": body, "headers": self.signed("POST", "/v1/speech", body)}

    def refusal(self, reply: httpx.Response) -> Refused:
        return KeyRefused() if reply.status_code in (401, 403) else Refused()

    def list_voices(self, client: httpx.Client) -> list[dict]:
        found = client.get(f"https://{self.server()}/v1/voices", headers=self.signed("GET", "/v1/voices")).raise_for_status().json()
        return [{"id": f"{one['Id']}:{'neural' if 'neural' in one['SupportedEngines'] else 'standard'}", "name": one["Name"],
                 "language": one["LanguageCode"][:2], "gender": one.get("Gender", ""), "first": "neural" in one["SupportedEngines"]}
                for one in found["Voices"] if {"neural", "standard"} & set(one["SupportedEngines"])]


SERVICES = {one.place: one for one in (ElevenLabsVoice, SpeechifyVoice, AzureVoice, PollyVoice)}


def aws_headers(method: str, host: str, path: str, query: str, body: bytes, user: str, secret: str, region: str,
                service: str, now: datetime | None = None, more: dict | None = None) -> dict:
    """The headers Amazon wants: the request signed with the secret key (Signature Version 4), which itself is never sent."""
    now = now or datetime.now(UTC)
    at, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    headers = {"host": host, "x-amz-date": at} | ({"content-type": "application/json"} if more is None else more)
    names = ";".join(sorted(headers))
    lines = "".join(f"{name}:{headers[name]}\n" for name in sorted(headers))
    whole = f"{method}\n{path}\n{query}\n{lines}\n{names}\n{hashlib.sha256(body).hexdigest()}"
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = f"AWS4-HMAC-SHA256\n{at}\n{scope}\n{hashlib.sha256(whole.encode()).hexdigest()}"
    key = f"AWS4{secret}".encode()
    for part in (day, region, service, "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    mark = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return {name: value for name, value in headers.items() if name != "host"} | {
        "authorization": f"AWS4-HMAC-SHA256 Credential={user}/{scope}, SignedHeaders={names}, Signature={mark}"}


OPENAI_VOICES = {"marin": "Marin (female)", "cedar": "Cedar (male)", "ash": "Ash (male)", "ballad": "Ballad (male)", "coral": "Coral (female)",
                 "sage": "Sage (female)", "verse": "Verse (male)", "alloy": "Alloy", "echo": "Echo (male)", "fable": "Fable", "nova": "Nova (female)",
                 "onyx": "Onyx (male, deep)", "shimmer": "Shimmer (female)"}


# The voice room: both only read, so they use nothing of the free amount.

def voices(place: str, key: str, knobs: dict) -> dict[str, dict[str, str]]:
    """{"en": {id: name}, "ro": {...}}: the voices of one service, the recommended ones first. Raises httpx.HTTPError,
    ValueError or KeyError when it can't be asked."""
    if place == "openai":  # its voices are fixed; the list of models only shows whether the key is right
        httpx.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"}, timeout=15).raise_for_status()
        return {"en": OPENAI_VOICES, "ro": OPENAI_VOICES}
    service = SERVICES[place]
    with httpx.Client(timeout=15) as client:
        found = service(key, knobs).list_voices(client)
    found.sort(key=lambda one: (not one["first"], one["first"] if type(one["first"]) is int else 0, one["name"].lower()))
    lists = {}
    for language in ("en", "ro"):
        lists[language] = {one["id"]: one["name"] + (f" ({GENDERS[one['gender'].lower()]})" if one["gender"].lower() in GENDERS else "")
                           for one in found if one["language"] in ("", language)}
    return lists


def key_problem(place: str, key: str, knobs: dict) -> tuple[str, dict]:
    """(Why this key doesn't work in plain words or "", the service's voices)."""
    name = SERVICES[place].name if place in SERVICES else "OpenAI"
    try:
        found = voices(place, key, knobs)
    except httpx.HTTPStatusError as error:
        code = error.response.status_code
        if "missing_permissions" in error.response.text:
            return f"{name} says this key may not do that. Make one with access to Text to Speech and Voices.", {}
        if code in (400, 401, 403):
            return f"{name} doesn't accept that key. Copy it again{' and check the region' if 'region' in knobs else ''}.", {}
        return f"{name} had a problem (code {code}). Try again in a minute.", {}
    except httpx.HTTPError:
        return f"{name} couldn't be reached. Check the internet{' and the region' if 'region' in knobs else ''}, then try again.", {}
    except (ValueError, KeyError, TypeError, UnicodeError):  # letters a header can't have, or an answer of another shape
        return f"{name} doesn't accept that key. Copy it again.", {}
    return ("" if found["en"] else f"{name} has no voices for this account."), found
