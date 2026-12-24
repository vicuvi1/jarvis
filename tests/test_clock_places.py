"""The time in other cities, and how far away a day is."""
from datetime import UTC, date, datetime

import pytest

from plugins.clock.dates import full_date, read_day, read_from_now, time_in

TODAY = date(2026, 12, 24)  # a Thursday


@pytest.mark.parametrize(("said", "day"), [
    ("Christmas", date(2026, 12, 25)), ("christmas eve", TODAY), ("New Year's", date(2027, 1, 1)),
    ("March 5th", date(2027, 3, 5)), ("the fifth of March", date(2027, 3, 5)),
    ("december twenty-fourth", TODAY), ("14 January 2028", date(2028, 1, 14)),
    ("February 29", date(2028, 2, 29)), ("friday", date(2026, 12, 25)), ("thursday", date(2026, 12, 31)),
    ("February 30th", None), ("February 29, 2027", None), ("my exam", None)])
def test_named_days(said, day):
    assert read_day(said, TODAY) == day


def test_days_from_now_and_how_a_date_is_said():
    assert read_from_now("six weeks", TODAY) == date(2027, 2, 4)
    assert read_from_now("a day", TODAY) == date(2026, 12, 25)
    assert full_date(date(2026, 12, 25), TODAY) == "Friday, December 25"
    assert full_date(date(2027, 1, 1), TODAY) == "Friday, January 1, 2027"


@pytest.mark.parametrize(("place", "clock"), [
    ("Tokyo", "Friday 07:30"), ("new york", "Thursday 17:30"), ("San Francisco", "Thursday 14:30"),
    ("Bucharest", "Friday 00:30"), ("Mumbai", "Friday 04:00"), ("Kathmandu", "Friday 04:15")])
def test_the_time_in_other_cities(place, clock):
    assert f"{time_in(place, datetime(2026, 12, 24, 22, 30, tzinfo=UTC)):%A %H:%M}" == clock


def test_places_with_several_zones_or_none_are_left_to_claude():
    assert time_in("the US") is None
    assert time_in("my calendar") is None
