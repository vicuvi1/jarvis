"""Why the phone and this PC don't reach each other, in plain words: "Check the calls" in the window's
panel "Your phone". Each line is something that was really tried just now.

The usual reason on Windows: somebody once closed the firewall's question about Jarvis. Windows then keeps
a rule that blocks Jarvis, and that one wins over every rule that allows (also Tailscale's own). `unblock`
takes those rules away and lets in the user's own Tailscale devices only, after Windows asked the user.
"""
import ctypes
import subprocess
import sys
import time

import psutil

from plugins.companion import connect

PING_SECS = 5
RULES_SECS = 25
UNBLOCK_SECS = 90  # the user reads Windows' question first
TAILSCALE_ONLY = "100.64.0.0/10"
RULE = "Jarvis phone calls"
# Names of the rules that keep other devices out of this program (Direction 1 = in, Action 0 = block)
BLOCK_RULES = """$app = '{program}'
foreach ($rule in (New-Object -ComObject HNetCfg.FwPolicy2).Rules) {{
  if ($rule.Enabled -and $rule.Direction -eq 1 -and $rule.Action -eq 0 -and $rule.ApplicationName -and
      [Environment]::ExpandEnvironmentVariables($rule.ApplicationName) -eq $app) {{ $rule.Name }}
}}"""
WAYS = {
    "direct": "The last call had a direct line, the fastest way.",
    "relay": "The last call went over the page's own connection, because the direct line didn't get through. "
             "That works too, a little slower.",
    "turns": "The last call took turns: you speak, then Jarvis answers. No live line got through.",
}
RANG = {"answered": "you answered", "declined": "you declined", "missed": "nobody answered"}


def program() -> str:
    """The file Windows' firewall knows Jarvis by; from source that is Python itself."""
    return psutil.Process().exe()


def blocked() -> list[str] | None:
    """The firewall's rules against Jarvis; None when Windows didn't tell (or this isn't Windows)."""
    if sys.platform != "win32":
        return None
    script = BLOCK_RULES.format(program=program().replace("'", "''"))
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=False,
                              capture_output=True, text=True, timeout=RULES_SECS, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.split("\n")[:-1] if done.returncode == 0 else None


def unblock_command() -> str:
    """For cmd: the rules about Jarvis go, and one comes that lets in the user's own devices only."""
    path = program()
    return (f'/c netsh advfirewall firewall delete rule name=all dir=in program="{path}" & '
            f'netsh advfirewall firewall add rule name="{RULE}" dir=in action=allow program="{path}" '
            f"remoteip={TAILSCALE_ONLY} profile=any")


def unblock() -> bool:
    """Windows asks the user first (its blue "Do you want to allow..." question). True: nothing blocks Jarvis now."""
    if sys.platform != "win32":
        return False
    asked = ctypes.WinDLL("shell32").ShellExecuteW(None, "runas", "cmd.exe", unblock_command(), None, 0)
    if asked <= 32:  # Windows' own way of saying no: the user declined
        return False
    end = time.monotonic() + UNBLOCK_SECS
    while time.monotonic() < end:
        if blocked() == []:
            return True
        time.sleep(1)
    return False


def reach(address: str) -> str:
    """How Tailscale reaches a phone: "direct", "relay" (through Tailscale's own servers) or "" (not at all)."""
    said = connect.tailscale("ping", "--until-direct=false", "--c=1", f"--timeout={PING_SECS - 1}s", address, timeout=PING_SECS + 1)
    if not said or "pong" not in said:
        return ""
    return "relay" if "DERP" in said else "direct"


def line(ok: bool | None, text: str, fix: str = "") -> dict:
    """ok: True, False, or None for "I can't tell". fix: the action behind a button ("unblock")."""
    return {"ok": ok, "text": text, "fix": fix}


def about_phone(name: str, address: str, open_now: bool, push: bool) -> dict:
    if open_now:
        return line(True, f"{name} has Jarvis open now, so it can ring.")
    how = reach(address) if address else ""
    if not push:
        where = "is reachable" if how else "doesn't answer"
        return line(False, f"{name} {where}, but its notifications are off. Then it can ring only while Jarvis is open. "
                           "On the phone: Settings, Notifications.")
    if how:
        return line(True, f"{name} is reachable{' through Tailscale’s relay' if how == 'relay' else ''}, and notifications are on.")
    return line(None, f"{name} doesn't answer now. It rings by notification, but to talk it needs Tailscale switched on.")


def about_firewall() -> dict:
    rules = blocked()
    if rules is None:
        return line(None, "I couldn't read Windows' firewall rules.")
    if rules:
        return line(False, "Windows' firewall blocks Jarvis, so the phone can't get through. Windows asks you before it lets "
                           "your own devices in.", "unblock")
    return line(True, "Windows' firewall doesn't block Jarvis.")
