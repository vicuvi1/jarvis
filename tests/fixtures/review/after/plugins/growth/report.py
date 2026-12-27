"""The week shows the useful answer, and the first sound second."""
from core import baseline, latency


def useful(turns):
    return [latency.useful_result(turn)["ms"] for turn in turns]


def week(turns):
    return {"useful": useful(turns), "timings": baseline.stats([baseline.first_sound(turn) for turn in turns])}
