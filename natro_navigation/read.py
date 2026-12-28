"""A trip said in a sentence, made into the fields of the page by Claude. The page shows them to be checked before
anything is looked up, so a misreading is seen.

On the owner's own Claude plan through the Claude Agent SDK (PlanReader), or with an API key (Reader). A plan is for its
owner's use only: before friends use the sentence box, it needs an API key."""
import asyncio
import os
import tempfile
from typing import Literal

import anthropic
from pydantic import BaseModel, ValidationError

from natro_navigation.errors import Unavailable

MODEL = "claude-haiku-5-5"

SYSTEM = """You turn one sentence about a trip in Tbilisi or Rustavi, Georgia, into fields. The sentence may be in \
English or Georgian, or Georgian in Latin letters.

- origin, destination: the place as the person names it, without "from", "to" or case endings. "here" for where they \
are now, "home" and "work" for those. null when not said: never guess.
- stops: what to pass on the way, not the origin or destination. Each stop's any_of lists what would do for it: more \
than one only for "a pharmacy or a supermarket". Each is either a specific place (place) or a kind of place \
(category, exactly one of the kinds below), never both. name narrows a kind to a brand or name; line narrows metro to \
"Saburtalo" (the green line, 2) or "Akhmeteli-Varketili" (the red line, 1).
- stay_minutes: how long they stay at the stop, 0 when not said.
- order: "fixed" only when they give the order of the stops, otherwise "any".
- time: local, as YYYY-MM-DDTHH:MM, the next such time after now. time_is: "leave" or "arrive". Both null when no time \
is said or they leave now.
- modes: how they want to go. "car", "transit" (metro, bus, on foot) or "park_ride" (by car to a metro station, then \
the metro). Only what they say: "by metro" is transit alone, "drive or park and ride?" is both of those. Empty when \
they don't say. Dropping someone at a metro station is a stop on a car trip, not park_ride.
- max_extra_minutes: the most time the stops may add, null when not said.

Kinds: """


class ReadChoice(BaseModel):
    place: str | None
    category: str | None
    name: str | None
    line: str | None


class ReadStop(BaseModel):
    any_of: list[ReadChoice]
    stay_minutes: int


class Reading(BaseModel):
    origin: str | None
    destination: str | None
    stops: list[ReadStop]
    order: Literal["any", "fixed"]
    time: str | None
    time_is: Literal["leave", "arrive"] | None
    modes: list[Literal["car", "transit", "park_ride"]]
    max_extra_minutes: int | None


class Reader:
    def __init__(self, client):
        self.client = client

    @classmethod
    def from_env(cls):
        key = os.environ.get("ANTHROPIC_API_KEY")
        return cls(anthropic.Anthropic(api_key=key, timeout=20, max_retries=1)) if key else None

    def read(self, text, kinds, now):
        """The page's fields: the sentence's own words for places, looked up only when the trip is asked."""
        try:
            answer = self.client.messages.parse(
                model=MODEL, max_tokens=4000, output_config={"effort": "low"}, output_format=Reading,
                system=SYSTEM + ", ".join(kinds),
                messages=[{"role": "user", "content": asked(text, now)}])
        except (anthropic.APIError, ValidationError, ValueError):
            raise Unavailable("I couldn't read that just now. Fill in the trip below.") from None
        if answer.stop_reason != "end_turn" or answer.parsed_output is None:
            raise Unavailable("I couldn't read that. Fill in the trip below.")
        return told(answer.parsed_output, kinds)


class PlanReader:
    """Claude Code with no tools, settings or files, started for each sentence and signed in as the owner. token: from
    `claude setup-token`; without one, Claude Code's own sign-in on this computer."""
    SECONDS = 45
    owners_only = True

    def __init__(self, token="", ask=None):
        self.token, self.ask = token, ask

    def read(self, text, kinds, now):
        try:
            found = asyncio.run(asyncio.wait_for(self._read(text, kinds, now), self.SECONDS))
            return told(Reading.model_validate(found), kinds)
        except Exception:  # the sign-in, a limit, the process: all the same to the page, and the sentence isn't told
            raise Unavailable("Claude couldn't read that just now. Fill in the trip below.") from None

    async def _read(self, text, kinds, now):
        import claude_agent_sdk as sdk
        env = {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": "",  # they'd be used, and paid for, before the plan
               "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
        if self.token:
            env["CLAUDE_CODE_OAUTH_TOKEN"] = self.token
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
            options = sdk.ClaudeAgentOptions(
                model=MODEL, effort="low", system_prompt=SYSTEM + ", ".join(kinds), tools=[], skills=[],
                setting_sources=[], strict_mcp_config=True, permission_mode="dontAsk", max_turns=4, cwd=empty, env=env,
                output_format={"type": "json_schema", "schema": Reading.model_json_schema()},
                extra_args={"no-session-persistence": None}, stderr=lambda line: None)
            found = None
            async for message in (self.ask or sdk.query)(prompt=asked(text, now), options=options):
                if isinstance(message, sdk.ResultMessage) and not message.is_error:
                    found = message.structured_output
        return found


def reader_from_env():
    """The plan when it's set up, else an API key, else None: the page then has no sentence box."""
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")
    if token or os.environ.get("NATRO_NAVIGATION_PLAN") == "login":
        return PlanReader(token)
    return Reader.from_env()


def asked(text, now):
    return f"Now: {now:%A %Y-%m-%dT%H:%M}\n\n{text}"


def told(reading, kinds):
    stops = []
    for stop in reading.stops:
        choices = []
        for one in stop.any_of:
            if one.category in kinds:
                choices.append({"category": one.category} | {key: value for key in ("name", "line")
                                                             if (value := getattr(one, key))})
            elif said := one.place or one.name or one.category:
                choices.append({"place": said})
        if choices:
            stops.append({"any_of": choices, "stay_minutes": max(stop.stay_minutes, 0)})
    timed = reading.time if reading.time_is else None
    return {"origin": reading.origin, "destination": reading.destination, "stops": stops, "order": reading.order,
            "depart_at": timed if reading.time_is == "leave" else None,
            "arrive_by": timed if reading.time_is == "arrive" else None,
            "modes": list(dict.fromkeys(reading.modes)), "max_extra_minutes": reading.max_extra_minutes}
