"""Slow goes by the useful answer."""
from core.latency import useful_result

SLOW_MS = 2500


def is_slow(turn):
    return (useful_result(turn)["ms"] or 0) > SLOW_MS


def find_problems(turn):
    return ["Slow"] if is_slow(turn) else []
