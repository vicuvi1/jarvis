"""Telnyx Call Control, the one real phone provider: four REST calls, no SDK.

place() dials and asks Telnyx to stream the call's audio both ways to our WebSocket (through
the Tailscale Funnel address); hangup(), transfer() and send_dtmf() act on the live call.
The API key lives in the keyring (calls plugin setting telnyx_api_key).
"""
import httpx

API = "https://api.telnyx.com/v2/calls"
TIMEOUT = 15


class ProviderError(Exception):
    """Telnyx refused or couldn't be reached; the text is safe to say (no key in it)."""


async def post(key: str, url: str, body: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            answer = await client.post(url, json=body, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as error:
        raise ProviderError("I couldn't reach Telnyx.") from error
    if answer.status_code >= 400:
        try:
            detail = answer.json()["errors"][0]["detail"]
        except (ValueError, KeyError, IndexError, TypeError):
            detail = f"status {answer.status_code}"
        raise ProviderError(f"Telnyx refused: {detail}")
    try:
        return answer.json().get("data") or {}
    except ValueError:
        return {}


async def place(key: str, connection_id: str, from_number: str, to: str, stream_url: str) -> str:
    """Dials; returns the call_control_id."""
    data = await post(key, API, {
        "connection_id": connection_id, "to": to, "from": from_number,
        "stream_url": stream_url, "stream_track": "inbound_track",
        "stream_bidirectional_mode": "rtp", "stream_bidirectional_codec": "PCMU",
        "timeout_secs": 45})
    call_id = data.get("call_control_id")
    if not call_id:
        raise ProviderError("Telnyx didn't say which call it started.")
    return call_id


async def hangup(key: str, call_id: str):
    await post(key, f"{API}/{call_id}/actions/hangup", {})


async def transfer(key: str, call_id: str, to: str):
    await post(key, f"{API}/{call_id}/actions/transfer", {"to": to})


async def send_dtmf(key: str, call_id: str, digits: str):
    await post(key, f"{API}/{call_id}/actions/send_dtmf", {"digits": digits})


async def answer(key: str, call_id: str, stream_url: str = ""):
    """Answer an inbound Telnyx Call Control call (optionally attaching bidirectional RTP audio)."""
    body: dict = {}
    if stream_url:
        body.update({
            "stream_url": stream_url,
            "stream_track": "inbound_track",
            "stream_bidirectional_mode": "rtp",
            "stream_bidirectional_codec": "PCMU",
        })
    await post(key, f"{API}/{call_id}/actions/answer", body)


async def reject(key: str, call_id: str, cause: str = "CALL_REJECTED"):
    """Immediately reject an unauthorized or busy inbound call."""
    await post(key, f"{API}/{call_id}/actions/reject", {"cause": cause})


async def speak(key: str, call_id: str, text: str, language: str = "en-US"):
    """Speak a brief greeting or reply on an answered Telnyx call."""
    await post(key, f"{API}/{call_id}/actions/speak", {
        "payload": text[:1000],
        "voice": "male",
        "language": language,
    })
