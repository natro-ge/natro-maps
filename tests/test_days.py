from datetime import date, datetime

import pytest

from natro_navigation import days


@pytest.mark.parametrize("year, sunday", [(2024, (5, 5)), (2025, (4, 20)), (2026, (4, 12)), (2027, (5, 2))])
def test_easter(year, sunday):
    assert days.easter(year) == date(year, *sunday)


@pytest.mark.parametrize("day, kind", [
    ((2026, 12, 28), "working"), ((2026, 12, 26), "saturday"), ((2026, 12, 27), "sunday"), ((2027, 1, 1), "holiday"),
    ((2027, 4, 29), "working"), ((2027, 4, 30), "holiday"), ((2027, 5, 3), "holiday"), ((2027, 5, 4), "working"),
    ((2027, 10, 14), "holiday")])
def test_kinds(day, kind):
    assert days.kind(date(*day)) == kind


@pytest.mark.parametrize("day, clock, part", [
    ((2026, 12, 28), (9, 0), "peak"), ((2026, 12, 28), (13, 0), "day"), ((2026, 12, 28), (18, 30), "peak"),
    ((2026, 12, 28), (21, 0), "evening"), ((2026, 12, 28), (23, 0), "late"), ((2026, 12, 28), (5, 0), "late"),
    ((2026, 12, 27), (9, 0), "day"), ((2027, 1, 1), (9, 0), "day")])
def test_parts(day, clock, part):
    assert days.part(datetime(*day, *clock, tzinfo=days.TBILISI)) == part


def test_a_holiday_goes_by_a_sunday():
    assert days.like(datetime(2026, 12, 28, 9, tzinfo=days.TBILISI)).day == 28
    then = days.like(datetime(2027, 5, 1, 9, tzinfo=days.TBILISI))  # Easter and Victory Day are Sundays themselves
    assert (then.month, then.day, then.hour) == (5, 16, 9)
