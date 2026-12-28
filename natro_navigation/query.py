"""What is asked, as one structured object. Natro, the web app and the command line all fill in the same one."""
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

MOST_STOPS = 5
# park_ride: by car to a metro station, and on from there. transit: metro, bus and on foot.
Mode = Literal["car", "transit", "park_ride"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Point(Strict):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    name: str = ""


class Kind(Strict):
    """Any place of a category: "a metro station on the red line", "a pharmacy"."""
    category: str
    name: str | None = Field(None, description="Only those with this in their name or brand.")
    line: str | None = Field(None, description="Metro only: the line's name, or a part of it.")


class Stop(Strict):
    """One thing to pass on the way. any_of: whichever of these suits best, specific places and kinds alike."""
    any_of: tuple[Point | Kind, ...] = Field(min_length=1)
    stay_minutes: float = Field(0, ge=0, le=24 * 60)


class Query(Strict):
    origin: Point
    destination: Point
    stops: tuple[Stop, ...] = Field((), max_length=MOST_STOPS)
    order: Literal["any", "fixed"] = "any"
    depart_at: AwareDatetime | None = Field(None, description="When to leave. Neither time: now.")
    arrive_by: AwareDatetime | None = None
    modes: tuple[Mode, ...] = Field(("car",), min_length=1)
    max_extra_minutes: float | None = Field(
        None, ge=0, description="The most driving the stops may add to going straight there. Stays don't count.")

    @model_validator(mode="after")
    def one_time(self):
        if self.depart_at and self.arrive_by:
            raise ValueError("Give depart_at or arrive_by, not both.")
        return self

    def when(self) -> datetime | None:
        return self.depart_at or self.arrive_by
