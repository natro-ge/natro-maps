"""When a place is open, from OpenStreetMap's opening_hours, as far as the shops here use it. What can't be read is
unknown, never guessed. https://wiki.openstreetmap.org/wiki/Key:opening_hours"""
import re
from datetime import timedelta
from functools import cache

from natro_navigation import days

DAY = 24 * 60
WEEK = ("mo", "tu", "we", "th", "fr", "sa", "su")
HOLIDAY = 7  # after the week's days, where PH has a rule of its own
NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
RULE = re.compile(r"(?P<days>(?:mo|tu|we|th|fr|sa|su|ph)(?:[a-z,\- ]*[a-z])?)?\s*:?\s*(?P<times>off|closed|\d[\d:,\- ]*)$")
SPAN = re.compile(r"(\d{1,2}):(\d\d)\s*-\s*(\d{1,2}):(\d\d)")


@cache
def week(text):
    """{day: ((from, to), ...)} in minutes, past DAY for the hours after midnight; None when it can't be read."""
    text = text.strip().lower()
    if text == "24/7":
        return {day: ((0, DAY),) for day in range(7)}
    open_on = {}
    for rule in filter(None, (one.strip() for one in text.split(";"))):
        found = RULE.match(rule)
        which = found and _days(found["days"])
        times = found and _times(found["times"])
        if which is None or times is None:
            return None
        open_on.update(dict.fromkeys(which, times))
    return open_on or None


def _days(text):
    if not text:
        return range(7)
    found = []
    for part in text.replace(" ", "").split(","):
        first, _, last = part.partition("-")
        if part == "ph":
            found.append(HOLIDAY)
        elif first in WEEK and (last in WEEK or not last):
            start = WEEK.index(first)
            found += [(start + n) % 7 for n in range((WEEK.index(last) - start) % 7 + 1 if last else 1)]
        else:
            return None
    return found


def _times(text):
    if text in ("off", "closed"):
        return ()
    spans = []
    for part in text.split(","):
        found = SPAN.fullmatch(part.strip())
        if not found:
            return None
        a, b, c, d = map(int, found.groups())
        start, end = a * 60 + b, c * 60 + d
        spans.append((start, end if end > start else end + DAY))
    return tuple(spans)


def _spans(open_on, day):
    """A date's hours. A holiday without a rule of its own goes by its day of the week."""
    if HOLIDAY in open_on and days.is_holiday(day):
        return open_on[HOLIDAY]
    return open_on.get(day.weekday(), ())


def is_open(text, moment):
    """None: unknown."""
    open_on = week(text or "")
    if open_on is None:
        return None
    here = moment.astimezone(days.TBILISI)
    now = here.hour * 60 + here.minute
    return (any(start <= now < end for start, end in _spans(open_on, here.date()))
            or any(now + DAY < end for _, end in _spans(open_on, here.date() - timedelta(days=1))))


def state(text, moment):
    """What a person wants to know: {"open", "until"} or {"open", "opens"}; None when unknown. until: None all day."""
    now_open = is_open(text, moment)
    if now_open is None:
        return None
    here = moment.astimezone(days.TBILISI)
    if now_open and week(text) == week("24/7"):
        return {"open": True, "until": None}
    open_on, now = week(text), here.hour * 60 + here.minute
    for ahead in range(8):
        day = here.date() + timedelta(days=ahead)
        edges = sorted((end if now_open else start) for start, end in _spans(open_on, day))
        if now_open and ahead == 0:
            edges = sorted(edges + [end - DAY for _, end in _spans(open_on, day - timedelta(days=1)) if end > DAY])
        for edge in edges:
            at = edge + ahead * DAY
            if at > now and is_open(text, _at(here, at)) != now_open:
                clock = f"{edge % DAY // 60:02}:{edge % 60:02}"
                if now_open:
                    return {"open": True, "until": clock}
                on = "" if at < DAY else "tomorrow" if at < 2 * DAY else NAMES[_at(here, at).weekday()]
                return {"open": False, "opens": f"{on} {clock}".strip()}
    return {"open": True, "until": None} if now_open else {"open": False, "opens": None}


def _at(here, minutes):
    """So many minutes after that day began."""
    return here.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=minutes)


class Shut:
    """What's closed when a trip passes it. Only for places picked for the person: one they named is theirs to judge."""
    SLOWER = 2.5  # a drive can take this many times the engine's, at the very worst
    ERRANDS = timedelta(minutes=90)  # and other stops can come first

    def __init__(self, query, now):
        self.query = query
        self.start = query.depart_at or now
        self.stays = timedelta(minutes=sum(stop.stay_minutes for stop in query.stops))

    def gone(self, place, there, back):
        """Whether it's closed however the trip goes. there, back: the engine's seconds from the start and to the end."""
        if week(place.hours) is None:
            return False
        more = self.stays + (self.ERRANDS if len(self.query.stops) > 1 else timedelta(0))
        if self.query.arrive_by:
            first = self.query.arrive_by - timedelta(seconds=back * self.SLOWER) - more
            last = self.query.arrive_by - timedelta(seconds=back * 0.8)
        else:
            first = self.start + timedelta(seconds=there * 0.8)
            last = self.start + timedelta(seconds=there * self.SLOWER) + more
        while first < last:
            if is_open(place.hours, first):
                return False
            first += timedelta(minutes=10)
        return not is_open(place.hours, last)

    def passed(self, stops, slots, legs, slower=1):
        """The places closed when they're reached, or before the time there is over."""
        return [place for place, at, left in self.times(stops, slots, legs, slower) if _shut(place, at, left)]

    def times(self, stops, slots, legs, slower=1):
        """[(place, when it's reached, when it's left)] for a trip by car."""
        stays = [self.query.stops[slot].stay_minutes * 60 for slot in slots]
        legs = [leg * slower for leg in legs]
        at = self.query.arrive_by - timedelta(seconds=sum(legs) + sum(stays)) if self.query.arrive_by else self.start
        found = []
        for place, leg, stay in zip(stops, legs, stays):
            at += timedelta(seconds=leg)
            found.append((place, at, at := at + timedelta(seconds=stay)))
        return found

    def times_on(self, way):
        """The same for a trip by metro and bus (transit.Way)."""
        at = self.query.arrive_by - timedelta(seconds=way.seconds) if self.query.arrive_by else self.start
        found = []
        for leg in way.legs:
            after = at + timedelta(seconds=leg.seconds)
            if leg.place:
                found.append((leg.place, at, after))
            at = after
        return found

    def on_way(self, way):
        return [place for place, at, left in self.times_on(way) if _shut(place, at, left)]


def _shut(place, at, left):
    return is_open(place.hours, at) is False or is_open(place.hours, left) is False


def then(place, at, left):
    """state() for a visit: closed when it closes before the visit is over."""
    said = state(place.hours, at)
    return {"open": False, "opens": None} if said and said["open"] and _shut(place, at, left) else said
