"""Finding Tailscale on this PC and getting the HTTPS certificate for it.

Tailscale is the private network between the user's own devices. It also hands out a real
certificate for this PC's name ("mypc.tail1234.ts.net"), so the phone shows the page without a
warning. The certificate lasts 90 days: asking again gives the same one until it is due, then a new one.
"""
import ipaddress
import json
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
USUAL_PLACE = Path(r"C:\Program Files\Tailscale\tailscale.exe")
ASK_SECS = 5
CERTIFICATE_SECS = 90


def find_tailscale() -> str:
    """The tailscale program, or "" when it isn't installed. It isn't on the PATH of a program
    that was already running while it was installed, so its usual folder is tried too."""
    return shutil.which("tailscale") or (str(USUAL_PLACE) if USUAL_PLACE.is_file() else "")


def tailscale(*args: str, timeout: float = ASK_SECS) -> str | None:
    """Output of a tailscale command, or None when it isn't installed or fails."""
    program = find_tailscale()
    if not program:
        return None
    try:
        done = subprocess.run([program, *args], check=False, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def tailscale_address() -> str | None:
    """This PC's address in the private network, or None while Tailscale is off or signed out."""
    for line in (tailscale("ip", "-4") or "").splitlines():
        try:
            if ipaddress.ip_address(line.strip()) in TAILSCALE_NET:
                return line.strip()
        except ValueError:
            continue
    return None


def tailscale_name() -> str:
    try:
        return json.loads(tailscale("status", "--json") or "{}")["Self"]["DNSName"].rstrip(".")
    except (ValueError, KeyError, TypeError):
        return ""


def fetch_certificate(name: str, folder: Path) -> tuple[Path, Path] | None:
    """(certificate, key) for this PC's name. When Tailscale gives none now (it is still starting, or the
    PC is offline), the one from last time while it is good; else None (HTTPS certificates are off)."""
    folder.mkdir(parents=True, exist_ok=True)
    certificate, key = folder / "phone.crt", folder / "phone.key"
    done = tailscale("cert", "--cert-file", str(certificate), "--key-file", str(key), name,
                     timeout=CERTIFICATE_SECS)
    if done is None and not still_good(certificate, name):
        return None
    return (certificate, key) if certificate.is_file() and key.is_file() else None


def still_good(certificate: Path, name: str) -> bool:
    try:
        saved = x509.load_pem_x509_certificate(certificate.read_bytes())
        names = saved.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (OSError, ValueError, x509.ExtensionNotFound):
        return False
    return (saved.not_valid_after_utc > datetime.now(UTC)
            and name in names.get_values_for_type(x509.DNSName))


def bindable(address: str) -> bool:
    """Only a Tailscale address (or this PC itself, for tests); never 0.0.0.0 or a public one."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip in TAILSCALE_NET or ip.is_loopback
