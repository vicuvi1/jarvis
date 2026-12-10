"""Secrets (API keys, passwords) in the Windows Credential Manager via keyring. Never in files."""
import keyring

SERVICE = "jarvis"


class Secrets:
    """Secrets for one owner (a plugin name, or "app"), stored as "<owner>.<key>"."""

    def __init__(self, owner: str):
        self.owner = owner

    def get(self, key: str) -> str | None:
        return keyring.get_password(SERVICE, f"{self.owner}.{key}")

    def set(self, key: str, value: str):
        keyring.set_password(SERVICE, f"{self.owner}.{key}", value)

    def delete(self, key: str):
        try:
            keyring.delete_password(SERVICE, f"{self.owner}.{key}")
        except keyring.errors.PasswordDeleteError:
            pass
