"""As on 7f1579a: the week shows the first sound."""
from core import baseline


def week(turns):
    return {"timings": baseline.stats([baseline.first_sound(turn) for turn in turns])}
