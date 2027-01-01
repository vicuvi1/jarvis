"""The phone can't reach a PC whose firewall blocks Jarvis. This adds such a rule, and "Let my devices in" takes it
away again, for real. It changes Windows' firewall, so it runs only on GitHub's Windows machines
(.github/workflows/windows.yml), never on the user's PC."""
import os
import subprocess
import sys
import time

import pytest

from plugins.companion import call_check

pytestmark = pytest.mark.skipif(sys.platform != "win32" or "JARVIS_TRY_FIREWALL" not in os.environ,
                                reason="changes Windows' firewall")


def rules_for_jarvis() -> str:
    """Every incoming rule about this program, in Windows' own words."""
    return subprocess.run(["powershell", "-NoProfile", "-Command",
                           "Get-NetFirewallApplicationFilter -Program $env:JARVIS_PROGRAM -ErrorAction SilentlyContinue | "
                           "Get-NetFirewallRule | ForEach-Object { $a = $_ | Get-NetFirewallAddressFilter; "
                           "\"$($_.DisplayName)|$($_.Direction)|$($_.Action)|$($a.RemoteAddress)\" }"],
                          check=True, capture_output=True, text=True, timeout=120,
                          env=os.environ | {"JARVIS_PROGRAM": call_check.program()}).stdout


def test_a_rule_that_blocks_jarvis_is_found_and_taken_away():
    subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", "name=jarvis.exe", "dir=in", "action=block",
                    f"program={call_check.program()}"], check=True, capture_output=True, timeout=60)
    assert call_check.blocked() == ["jarvis.exe"]
    assert call_check.about_firewall()["fix"] == "unblock"

    assert call_check.unblock() is True

    assert call_check.blocked() == []
    assert call_check.about_firewall()["ok"] is True
    end = time.monotonic() + 30  # the rule that allows comes right after the other one went
    while not (left := rules_for_jarvis()) and time.monotonic() < end:
        time.sleep(1)
    assert call_check.RULE in left and "Inbound|Allow" in left and "100.64.0.0/10" in left.replace("255.192.0.0", "10"), left
    assert "Block" not in left and len(left.split("\n")) == 2, left
