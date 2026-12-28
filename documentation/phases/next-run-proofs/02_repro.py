"""Ticket 02: what brain.calls says about uncertain offers. Run from the repository root."""
import sys

sys.path.insert(0, ".")
from brain import calls

CASES = [({"price": "€100 + €25 fee"}, {"max_price": 110}), ({"price": "2 people at 65 each"}, {"max_price": 100}),
         ({"price": "unknown"}, {"max_price": 100}), ({"price": "50"}, {"max_price": 0}),
         ({"price": "€90–110"}, {"max_price": 100})]
for option, limits in CASES:
    line = f"fits({option}, {limits}) -> {calls.fits(option, limits)}"
    if hasattr(calls, "judge"):
        line += f"   judge -> {calls.judge(option, limits)}"
    print(line)
