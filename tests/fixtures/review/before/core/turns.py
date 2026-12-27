"""As on 7f1579a: slow goes by the first sound."""
SLOW_MS = 2500


def find_problems(turn):
    return ["Slow"] if (turn["audio_ms"] or 0) > SLOW_MS else []
