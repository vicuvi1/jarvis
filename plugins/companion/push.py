"""Notifications on the paired phones, also while the page is closed (the Web Push standard).

The phone's browser gives us an address at its maker's push service (Google, Apple, Mozilla or
Microsoft) and a public key. We encrypt each message for that key (RFC 8291), so the service only
passes on bytes it can't read, and sign the request with our own key (RFC 8292, "VAPID"), so nobody
else can send to that address.
"""
import base64
import json
import os
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# Only the browsers' own push services: the phone names the address, so it could name any.
SERVICES = ("fcm.googleapis.com", "push.apple.com", "push.services.mozilla.com", "notify.windows.com")
# The standard wants somebody to write to. This one is reserved for examples, so it tells nothing about the user.
CONTACT = "mailto:jarvis@example.com"
KEPT_SECS = 6 * 3600  # how long the service keeps a message for a phone that is off
SIGNED_SECS = 12 * 3600
LONGEST_TEXT = 300
GONE = (404, 410)


def to_text(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def to_bytes(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_key() -> str:
    """Our own signing key as text, for the keyring."""
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    return to_text(number.to_bytes(32, "big"))


def read_key(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(to_bytes(text), "big"), ec.SECP256R1())


def public_bytes(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def good_subscription(data: dict) -> dict | None:
    """What the phone's browser sent, checked: {endpoint, p256dh, auth}, or None."""
    try:
        parts = urlsplit(str(data["endpoint"]))
        keys = {name: str(data["keys"][name]) for name in ("p256dh", "auth")}
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), to_bytes(keys["p256dh"]))
        right_length = len(to_bytes(keys["auth"])) == 16
        host, port = parts.hostname or "", parts.port
    except (KeyError, TypeError, ValueError):
        return None
    known = any(host == one or host.endswith(f".{one}") for one in SERVICES)
    if parts.scheme != "https" or port not in (None, 443) or parts.username or not known or not right_length:
        return None
    return {"endpoint": parts.geturl(), **keys}


def derive(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def encrypt(message: bytes, p256dh: str, auth: str, salt: bytes | None = None,
            ours: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """The message as only this phone can read it. salt and ours are new each time (tests fix them)."""
    salt = salt or os.urandom(16)
    ours = ours or ec.generate_private_key(ec.SECP256R1())
    theirs = to_bytes(p256dh)
    shared = ours.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    secret = derive(to_bytes(auth), shared, b"WebPush: info\0" + theirs + public_bytes(ours), 32)
    key = derive(salt, secret, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(salt, secret, b"Content-Encoding: nonce\0", 12)
    header = salt + (4096).to_bytes(4, "big") + bytes([65]) + public_bytes(ours)
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)


def signature(endpoint: str, key: ec.EllipticCurvePrivateKey, now: float | None = None) -> str:
    """The Authorization header: who sends it, for which service, until when."""
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + SIGNED_SECS), "sub": CONTACT}
    signed = ".".join(to_text(json.dumps(part, separators=(",", ":")).encode())
                      for part in ({"typ": "JWT", "alg": "ES256"}, claims))
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={signed}.{to_text(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={to_text(public_bytes(key))}"


async def send(client: httpx.AsyncClient, subscription: dict, note: dict, key: ec.EllipticCurvePrivateKey,
               keep_secs: int = KEPT_SECS) -> str:
    """Send {title, body, tab} to one phone. "sent", "gone" (that phone doesn't want it any more) or "failed"."""
    body = encrypt(json.dumps(note).encode(), subscription["p256dh"], subscription["auth"])
    try:
        answer = await client.post(subscription["endpoint"], content=body, headers={
            "Authorization": signature(subscription["endpoint"], key), "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream", "TTL": str(keep_secs), "Urgency": "high"})
    except httpx.HTTPError:
        return "failed"
    if answer.status_code in GONE:
        return "gone"
    return "sent" if answer.is_success else "failed"
