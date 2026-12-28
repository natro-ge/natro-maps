"""Picks the stops, their order and the way, for a trip by car.

1. narrow(): engine times through every candidate place. The far ones are put aside, but the time through the nearest
   of those is kept (the horizon): no plan that uses one can be quicker than it.
2. plans(): whole trips in order of engine time, quickest first, made only as they're asked for.
3. solve(): live traffic for the quickest few, until the next can't win or MOST_CALLS is reached.

Places known to be closed when they'd be passed are left out (hours.Shut), and told apart in Answer.shut.
"""
import heapq
import itertools
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from natro_navigation.errors import TrafficError
from natro_navigation.live import Live
from natro_navigation.places import Place

MOST_CALLS = 12
# Live checks made side by side. A wave can ask for a few more than one at a time would, never past MOST_CALLS.
WAVE = 4
SHOWN = 3
MOST_SHUT = 2  # closed places told of
# Candidates kept, shared between the stops: each one is a search of its own for the engine.
KEEP = 60
# The least a trip could take live, as a share of the engine's time. The engine's roads are empty, but its speeds are
# guesses, so live can beat it. Set under the lowest seen with
# scripts/check_live.py (ten trips, one night): look again if the engine's speeds change.
OPTIMISM = 0.8


class NothingOpen(TrafficError):
    """There would be a way, but only through places that are closed by then."""


@dataclass(frozen=True)
class Plan:
    seconds: float  # the engine's
    stops: tuple[Place, ...]  # in the order they're passed
    slots: tuple[int, ...]  # which of the query's stops each of them is
    legs: tuple[float, ...]


@dataclass(frozen=True)
class Option:
    plan: Plan
    live: Live | None
    extra: float | None  # seconds more than going straight there; None when that isn't known

    @property
    def seconds(self):
        return self.live.seconds if self.live else self.plan.seconds


@dataclass(frozen=True)
class Answer:
    options: tuple[Option, ...]
    stay_seconds: float
    calls: int
    # Live says the first option is the quickest there is. False: the calls ran out, or there's no live provider.
    sure: bool
    shut: tuple[Place, ...] = ()  # closed when they'd be passed, though they'd have done as well as the options


class Times:
    """The engine's matrix, asking once for each pair."""

    def __init__(self, matrix):
        self.matrix, self.known = matrix, {}

    def __call__(self, sources, targets):
        starts, ends = [(p.lat, p.lng) for p in sources], [(p.lat, p.lng) for p in targets]
        if any((a, b) not in self.known for a in starts for b in ends):
            for a, row in zip(starts, self.matrix(sources, targets)):
                self.known.update(((a, b), seconds) for b, seconds in zip(ends, row))
        return [[self.known[a, b] for b in ends] for a in starts]


def narrow(origin, destination, slots, matrix, keep=KEEP, gone=None):
    """The candidates worth looking at for each slot, and the horizon in seconds. gone(place, there, back): whether to
    leave one out, by the seconds from the start to it and from it to the end."""
    everything = [place for slot in slots for place in slot]
    if not everything:
        return [], math.inf
    there = matrix([origin], [*everything, destination])[0]
    back = [row[0] for row in matrix(everything, [destination])]
    kept, horizon, at = [], math.inf, 0
    for slot in slots:
        through = sorted(((there[i] + back[i], place) for i, place in enumerate(slot, at)
                          if there[i] is not None and back[i] is not None
                          and not (gone and gone(place, there[i], back[i]))), key=lambda found: found[0])
        at += len(slot)
        kept.append([place for _, place in through[:keep]])
        if len(through) > keep:
            horizon = min(horizon, through[keep][0])
    return kept, horizon


def plans(origin, destination, slots, matrix, fixed=False):
    """Every way to pass one place of each slot, quickest first. The same place never counts for two stops, and
    entrances of one station (Place.group) are one place: only its quickest is given for each order."""
    nodes = [(number, place) for number, slot in enumerate(slots) for place in slot]
    stops = [place for _, place in nodes]
    # From the origin, to the destination, and between the stops only when there's more than one to pass.
    first = matrix([origin], [*stops, destination])[0]
    last = [row[0] for row in matrix(stops, [destination])] if stops else []
    between = matrix(stops, stops) if len(slots) > 1 else []
    size, full = len(nodes), (1 << len(slots)) - 1

    def cost(start, end):  # nodes by number; -1 the origin, size the destination
        seconds = first[end] if start < 0 else last[start] if end == size else between[start][end]
        return math.inf if seconds is None else seconds

    def onward(done):
        if fixed:
            return [n for n, (slot, _) in enumerate(nodes) if done == (1 << slot) - 1]
        return [n for n, (slot, _) in enumerate(nodes) if not done >> slot & 1]

    nexts = {done: onward(done) for done in range(full)}
    # rest[done][node]: the quickest way to finish from there, letting a place count twice. Never too long, so the
    # search below meets whole plans in the right order.
    rest = {full: [cost(n, size) for n in range(size)] + [cost(-1, size)]}  # the last one is the origin (-1)
    for done in range(full - 1, -1, -1):
        after = [(n, rest[done | 1 << nodes[n][0]][n]) for n in nexts[done]]
        # Only from places whose stop is done: the trip can't be at the others yet. The origin comes before any.
        here = [done >> slot & 1 for slot, _ in nodes] + [done == 0]
        rest[done] = [min((cost(at, n) + left for n, left in after), default=math.inf) if can else math.inf
                      for at, can in zip([*range(size), -1], here)]

    tie = itertools.count()
    queue = [(rest[0][-1], next(tie), 0.0, 0, ())]
    given = set()
    while queue:
        bound, _, spent, done, path = heapq.heappop(queue)
        if bound == math.inf:
            return
        at = path[-1] if path else -1
        if done == full:
            key = tuple((nodes[n][0], nodes[n][1].group) for n in path)
            if key not in given:
                given.add(key)
                ways = itertools.pairwise([-1, *path, size])
                yield Plan(bound, tuple(nodes[n][1] for n in path), tuple(nodes[n][0] for n in path),
                           tuple(cost(a, b) for a, b in ways))
            continue
        used = {nodes[n][1].group for n in path}
        for n in nexts[done]:
            if nodes[n][1].group in used:
                continue
            total, then = spent + cost(at, n), done | 1 << nodes[n][0]
            if total + rest[then][n] < math.inf:
                heapq.heappush(queue, (total + rest[then][n], next(tie), total, then, (*path, n)))


def solve(query, slots, matrix, provider=None, most_calls=MOST_CALLS, keep=None, optimism=OPTIMISM, shown=SHOWN, hours=None):
    """slots: the candidate places for each of the query's stops, in its order (Places.candidates). hours: hours.Shut,
    to leave out what's closed."""
    shut = {}  # by group: (engine seconds through it, place)

    def note(place, seconds):
        shut[place.group] = min(shut.get(place.group, (math.inf, place)), (seconds, place), key=lambda one: one[0])

    def gone(place, there, back):
        if hours.gone(place, there, back):
            note(place, there + back)
            return True
        return False

    def still_open(found):
        """Traffic can only make a trip longer, so a plan goes when it's closed on empty roads and on slow ones."""
        for plan in found:
            closed = hours.passed(plan.stops, plan.slots, plan.legs)
            if closed and (provider is None or hours.passed(plan.stops, plan.slots, plan.legs, 1.5)):
                for place in closed:
                    note(place, plan.seconds)
            else:
                yield plan

    matrix = Times(matrix)
    keep = keep or KEEP // max(len(slots), 1)
    kept, horizon = narrow(query.origin, query.destination, slots, matrix, keep, gone if hours else None)
    if not all(kept):
        if shut:
            raise NothingOpen("Every one of those is closed when you'd pass.")
        raise TrafficError(f"There's no way by car through stop {kept.index([]) + 1}.")
    found = plans(query.origin, query.destination, kept, matrix, query.order == "fixed")
    if hours:
        found = still_open(found)
    stay = sum(stop.stay_minutes * 60 for stop in query.stops)
    limit = math.inf if query.max_extra_minutes is None else query.max_extra_minutes * 60
    straight = matrix([query.origin], [query.destination])[0][0] if slots else None

    def answer(options, calls, sure):
        if not options and shut:
            raise NothingOpen("Nothing that's open by then fits.")
        options = _some(options, query)
        last = max(option.plan.seconds for option in options)
        near = sorted((one for one in shut.values() if one[0] <= last), key=lambda one: one[0])
        return Answer(options, stay, calls, sure, tuple(place for _, place in near[:MOST_SHUT]))

    if provider is None:
        most = math.inf if straight is None else straight + limit
        options = [Option(plan, None, None if straight is None else plan.seconds - straight)
                   for plan in _different(itertools.takewhile(lambda p: p.seconds <= most, found), shown)]
        return answer(options, 0, False)

    def ask(points):
        return provider.route(points, depart_at=query.depart_at, arrive_by=query.arrive_by)

    calls, direct, most = 0, None, math.inf
    options, best, sure = [], math.inf, False
    plan = next(found, None)
    with ThreadPoolExecutor(WAVE) as side:
        while True:
            # Past the horizon, a plan through a place put aside could be as quick as this one.
            least = min(plan.seconds if plan else math.inf, horizon) * optimism
            if least >= best or least > most:
                sure = True
                break
            if plan is None or calls == most_calls:
                break
            # Going straight there is asked with the first wave, to compare with.
            straight_too = bool(slots) and not calls
            calls += straight_too
            wave = []
            while plan and calls < most_calls and len(wave) + straight_too < WAVE and (
                    not wave or plan.seconds * optimism < best and plan.seconds * optimism <= most):
                wave.append(plan)
                calls += 1
                plan = next(found, None)
            trips = [[query.origin, *one.stops, query.destination] for one in wave]
            lives = list(side.map(ask, [[query.origin, query.destination]] * straight_too + trips))
            if straight_too and (direct := lives.pop(0)):
                most = direct.seconds + limit
            for one, live in zip(wave, lives):
                if live and hours and (closed := hours.passed(one.stops, one.slots, live.legs)):
                    for place in closed:
                        note(place, one.seconds)
                elif live and live.seconds <= most:
                    options.append(Option(one, live, None if direct is None else live.seconds - direct.seconds))
                    best = min(best, live.seconds)
    options.sort(key=lambda option: option.seconds)
    return answer(list(_different(options, shown, lambda o: o.plan)), calls, sure)


def _different(found, most, plan=lambda p: p):
    """The first so many with different places: another order of the same ones isn't another choice."""
    seen = set()
    for one in found:
        key = frozenset(zip(plan(one).slots, (place.group for place in plan(one).stops)))
        if key not in seen:
            seen.add(key)
            yield one
            if len(seen) == most:
                return


def _some(options, query):
    if options:
        return tuple(options)
    if query.max_extra_minutes is not None:
        raise TrafficError(f"Nothing fits within {query.max_extra_minutes:g} extra minutes.")
    raise TrafficError("There's no way there by car.")
