"""Asking a city's bus server, gently: Rustavi's or Tbilisi's, which are the same program (by AzRy) at two addresses.

There's no description of it and no word on how much one may ask, so requests go one at a time, never more than one a second, and further apart each time it fails.
"""
import logging
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from natro_navigation.errors import Unavailable

# httpx logs each address it asks for: a line every few seconds here, for nothing.
logging.getLogger("httpx").setLevel(logging.WARNING)

RUSTAVI = "https://rustavi-bus.azrycloud.com/pis-gateway/api"
TBILISI = "https://transit.ttc.com.ge/pis-gateway/api"
APART = 1.0  # seconds between the starts of two requests, whoever asks
FIRST_REST, LONGEST_REST = 10, 15 * 60  # seconds without asking after a failure: twice as long after each more


class Broken(Unavailable):
    """The server answers, but not this question: other ones may still work."""


def rest(fails):
    return min(FIRST_REST * 2 ** (fails - 1), LONGEST_REST)


class Api:
    def __init__(self, key, client=None, clock=time.monotonic, sleep=time.sleep, url=RUSTAVI):
        self.url, self.key, self.clock, self.sleep = url, key, clock, sleep
        self.client = client or httpx.Client(timeout=8)
        self.turns, self.busy, self.hurried = threading.Condition(), False, 0  # hurried: how many of those wait
        self.last, self.fails, self.quiet_until = -APART, 0, 0.0

    @classmethod
    def from_env(cls, name="RUSTAVI_BUS_KEY", url=RUSTAVI):
        key = os.environ.get(name)
        return cls(key, url=url) if key else None

    def get(self, path, hurry=True, **params):
        """hurry: someone waits for it, so it goes before those nobody does."""
        with self._turn(hurry):
            now = self.clock()
            if now < self.quiet_until:
                raise Unavailable("The city's bus server isn't answering.")
            if self.last + APART > now:
                self.sleep(self.last + APART - now)
            self.last = self.clock()
            try:
                answer = self.client.get(self.url + path, params=params, headers={"X-api-key": self.key})
            except httpx.HTTPError:
                self._quiet()
                raise Unavailable("The city's bus server isn't answering.") from None
            if answer.status_code in (401, 403, 429, 502, 503, 504):  # it's not about this one question
                self._quiet(answer.headers.get("retry-after"))
                raise Unavailable(f"The city's bus server refused ({answer.status_code}).")
            self.fails = 0
        if answer.status_code != 200:
            raise Broken(f"The city's bus server has no answer to this ({answer.status_code}).")
        try:
            return answer.json()
        except ValueError:
            raise Broken("The city's bus server sent something unreadable.") from None

    @contextmanager
    def _turn(self, hurry):
        with self.turns:
            self.hurried += hurry
            while self.busy or self.hurried and not hurry:
                self.turns.wait()
            self.hurried -= hurry
            self.busy = True
        try:
            yield
        finally:
            with self.turns:
                self.busy = False
                self.turns.notify_all()

    def _quiet(self, retry_after=None):
        self.fails += 1
        self.quiet_until = self.clock() + max(rest(self.fails), seconds_in(retry_after))


def seconds_in(retry_after):
    """Retry-After is a number of seconds or a date."""
    if not retry_after:
        return 0
    try:
        return max(float(retry_after), 0)
    except ValueError:
        pass
    try:
        return max((parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds(), 0)
    except (ValueError, TypeError):
        return 0


@dataclass
class Kept:
    """The newest answer to one question. at: when it came, on the clock. failing: the last try got nothing."""
    value: object = None
    at: float | None = None
    failing: bool = False
    fails: int = 0
    not_before: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)


class Shared:
    """One fetch for everyone who asks the same thing at about the same time: ten people cost what one does."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.all, self.lock = clock, {}, threading.Lock()

    def peek(self, key):
        with self.lock:
            return self.all.setdefault(key, Kept())

    def age(self, one):
        return None if one.at is None else self.clock() - one.at

    def get(self, key, every, fetch):
        """The Kept one, fetched anew when it's at least `every` seconds old. When that fails the old one stays."""
        one = self.peek(key)
        if self._old(one, every) and self.clock() >= one.not_before:
            # While someone else fetches it, what's there will do, unless it's far too old.
            if one.lock.acquire(blocking=self._old(one, 3 * every)):
                try:
                    if self._old(one, every) and self.clock() >= one.not_before:
                        self._fetch(one, fetch)
                finally:
                    one.lock.release()
        return one

    def _old(self, one, every):
        return one.at is None or self.clock() - one.at >= every

    def _fetch(self, one, fetch):
        try:
            one.value = fetch()
            one.at, one.failing, one.fails = self.clock(), False, 0
        except Broken:
            one.failing = True
            one.fails += 1
            one.not_before = self.clock() + rest(one.fails)
        except Unavailable:
            one.failing = True  # the Api itself knows how long to wait
