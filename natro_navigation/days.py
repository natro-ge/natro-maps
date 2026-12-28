"""What kind of day it is in Georgia, and the part of it: traffic and buses follow both."""
from datetime import date, timedelta
from functools import cache
from zoneinfo import ZoneInfo

TBILISI = ZoneInfo("Asia/Tbilisi")
# The Labour Code's holidays, but for Easter's four days, which move.
HOLIDAYS = {(1, 1), (1, 2), (1, 7), (1, 19), (3, 3), (3, 8), (4, 9), (5, 9), (5, 12), (5, 17), (5, 26), (8, 28),
            (10, 14), (11, 23)}
KINDS = ("working", "saturday", "sunday", "holiday")


@cache
def easter(year):
    """Orthodox Easter Sunday (Meeus's way for the Julian calendar, 13 days behind until 2100)."""
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month, day = divmod(d + e + 114, 31)
    return date(year, month, day + 1) + timedelta(days=13)


def is_holiday(day):
    return (day.month, day.day) in HOLIDAYS or -2 <= (day - easter(day.year)).days <= 1


def kind(day):
    if is_holiday(day):
        return "holiday"
    return {5: "saturday", 6: "sunday"}.get(day.weekday(), "working")


class Part(str):
    """A part of the day that knows the moment it was asked for. The metro's timetable goes by that (metro.py)."""
    moment = None


def part(moment):
    """peak, day, evening or late, as natro_navigation/timetable.json has them. moment: any zone."""
    told = Part(_part(moment.astimezone(TBILISI)))
    told.moment = moment
    return told


def _part(here):
    at = here.hour + here.minute / 60
    if at < 7 or at >= 22:
        return "late"
    if kind(here.date()) == "working" and (7.5 <= at < 10.5 or 17 <= at < 20):
        return "peak"
    return "evening" if at >= 20 else "day"


def like(moment):
    """The local time in an ordinary week that a time is like: a holiday goes by the next Sunday."""
    here = moment.astimezone(TBILISI)
    while kind(here.date()) == "holiday":
        here += timedelta(days=(6 - here.weekday()) or 7)
    return here
