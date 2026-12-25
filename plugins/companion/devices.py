"""Paired phones: one-time pairing codes, device tokens (only their hashes are stored), PINs.

A phone pairs once with a 6-digit code shown on the PC (valid 5 minutes, one use) and a PIN
it chooses. It gets a random 32-byte token that it keeps in the browser; the PC keeps only
the token's SHA-256, so a copy of the database can't be used to log in. The PIN is needed
for every approval; 5 wrong PINs in a row lock the device until it is paired again.
"""
import hashlib
import hmac
import re
import secrets
import time

CODE_SECS = 5 * 60
PIN = re.compile(r"^\d{4,6}$")
WRONG_PINS_ALLOWED = 5
NAME_LIMIT = 40


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def pin_hash(pin: str, salt: bytes) -> str:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1).hex()


class Devices:
    """Table devices in the plugin's own database."""

    def __init__(self, db):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS devices (id INTEGER PRIMARY KEY, name TEXT, "
                   "token_hash TEXT UNIQUE, pin_salt TEXT, pin_hash TEXT, created REAL, "
                   "last_seen REAL, can_approve INTEGER DEFAULT 1, revoked INTEGER DEFAULT 0, "
                   "wrong_pins INTEGER DEFAULT 0)")
        self.code: tuple[str, float] | None = None

    def new_code(self, now: float | None = None) -> str:
        """A one-time pairing code; the previous one stops working."""
        code = f"{secrets.randbelow(10**6):06d}"
        self.code = (code, (now or time.time()) + CODE_SECS)
        return code

    def pair(self, code: str, pin: str, name: str, now: float | None = None) -> str | None:
        """The device token, or None when the code is wrong, used or too old, or the PIN
        isn't 4-6 digits. A wrong code also ends the current one (no guessing)."""
        now = now or time.time()
        if not self.code:
            return None
        expected, until = self.code
        self.code = None
        if now > until or not hmac.compare_digest(str(code).encode(), expected.encode()) or not PIN.match(str(pin)):
            return None
        token = secrets.token_urlsafe(32)
        salt = secrets.token_bytes(16)
        name = " ".join(str(name).split())[:NAME_LIMIT] or "Phone"
        self.db.execute(
            "INSERT INTO devices (name, token_hash, pin_salt, pin_hash, created, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)", (name, token_hash(token), salt.hex(), pin_hash(pin, salt),
                                          now, now))
        return token

    def find(self, token: str) -> dict | None:
        """The device for a token, if it is paired and not revoked."""
        if not token:
            return None
        row = self.db.execute(
            "SELECT id, name, can_approve, wrong_pins FROM devices WHERE token_hash=? AND revoked=0",
            (token_hash(token),)).fetchone()
        if not row:
            return None
        self.db.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), row[0]))
        return {"id": row[0], "name": row[1], "can_approve": bool(row[2]), "wrong_pins": row[3]}

    def check_pin(self, device_id: int, pin: str) -> bool:
        """True for the right PIN. Each wrong one counts; the fifth revokes the device."""
        row = self.db.execute("SELECT pin_salt, pin_hash, wrong_pins FROM devices WHERE id=? "
                              "AND revoked=0", (device_id,)).fetchone()
        if not row:
            return False
        salt, stored, wrong = row
        if PIN.match(str(pin)) and hmac.compare_digest(pin_hash(str(pin), bytes.fromhex(salt)), stored):
            self.db.execute("UPDATE devices SET wrong_pins=0 WHERE id=?", (device_id,))
            return True
        wrong += 1
        self.db.execute("UPDATE devices SET wrong_pins=?, revoked=? WHERE id=?",
                        (wrong, int(wrong >= WRONG_PINS_ALLOWED), device_id))
        return False

    def all(self) -> list[dict]:
        rows = self.db.execute("SELECT id, name, created, last_seen, revoked FROM devices "
                               "ORDER BY id").fetchall()
        return [dict(zip(("id", "name", "created", "last_seen", "revoked"), row, strict=True))
                for row in rows]

    def revoke(self, device_id: int | None = None) -> int:
        """Unpair one device, or all of them. How many were unpaired."""
        if device_id is None:
            return self.db.execute("UPDATE devices SET revoked=1 WHERE revoked=0").rowcount
        return self.db.execute("UPDATE devices SET revoked=1 WHERE id=? AND revoked=0",
                               (device_id,)).rowcount
