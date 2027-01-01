# Voices: what is free, and where that was read

Read on 2027-01-01. Prices change: look at the page before you rely on a number. Jarvis counts letters itself
(`voice/letters.py`, `FREE`; Cartesia in `voice/cartesia.py`), because most services don't tell a normal key what is left.

| Service | Free each month | A card? | After that | Read at |
|---|---|---|---|---|
| Microsoft's online voice (edge-tts) | no stated limit | no, no account either | it can be slow or refuse; the next voice speaks | `voice/edge.py` |
| ElevenLabs | 10,000 credits. Its Flash model takes half a credit per letter: about 20,000 letters | no | it stops | elevenlabs.io/pricing/api, elevenlabs.io/docs/overview/models |
| Speechify | 500,000 letters | no | it stops | speechify.ai/pricing |
| Cartesia | 20,000 credits, one per letter | no | it stops | docs.cartesia.ai |
| Microsoft Azure, tier F0 | 500,000 letters (neural voices) | Azure can ask for one at sign-up; "Azure for Students" may not (not checked) | F0 stops; another tier bills | azure.microsoft.com/pricing/details/speech |
| Amazon Polly | 1 million letters (neural) for the first 12 months | most new accounts don't need one, says AWS' FAQ | it bills | aws.amazon.com/polly/pricing, aws.amazon.com/free/free-tier-faqs |
| OpenAI | nothing | yes | about 1.5 US cents a minute | openai.com/api/pricing |

Not built in: Google Cloud's voices (need a card) and Gemini's speech (about ten requests a day for free, users report).

## On this PC

| Voice | Languages | Starts after | Size | Licence |
|---|---|---|---|---|
| Kokoro | English | 0.4 s | 325 MB | Apache 2.0 |
| Supertonic 3 | English, Romanian and 29 more | 0.3 s (English), 0.6 s (Romanian) | 400 MB | code MIT, model OpenRAIL-M |
| Piper | many, one voice each | 0.1 s | 60 MB a voice | MIT |

The times are from one Linux computer with four processors and only say which one is quicker. Press Play in the voice
room to see them for your PC.

The requests to ElevenLabs, Speechify, Azure and Polly were written from the services' documentation and tested against a
stand-in (`tests/test_voice_room.py`); nobody has tried them with a real key yet.
