# The connector

How Natro asks Natro Navigation. A contract: fields are only ever added (`tests/test_connect.py` checks them).

- `http://127.0.0.1:8092/connect/v1`, reachable from the same computer only. `NATRO_NAVIGATION_PORT` changes the port.
- Every request needs `Authorization: Bearer <NATRO_NAVIGATION_TOKEN>`.
- It starts with the rest: `uv run python -m natro_navigation`. The map engine must be running too.
- It speaks for the owner: the commutes are the ones the owner sees on the page.
- **Times must not be stored.** They come from Mapbox, whose terms forbid it. Whoever asks shows them and keeps them out of logs and files. An event's `line` has none in it.

## POST /route

```json
{
  "origin": "Rustavi",
  "destination": {"lat": 41.7094, "lng": 44.755, "name": "Work"},
  "stops": [
    {"any_of": [{"category": "metro", "line": "Saburtalo"}]},
    {"any_of": [{"category": "pharmacy", "name": "Aversi"}, {"place": "Tbilisi Mall"}], "stay_minutes": 10}
  ],
  "order": "any",
  "arrive_by": "2026-12-28T10:00",
  "modes": ["car", "transit", "park_ride"],
  "max_extra_minutes": 10
}
```

- A place is a name, an address, `"lat,lng"`, or an object with `lat`, `lng` and `name`.
- A stop is whichever of `any_of` suits best: places, and kinds of place (`GET /kinds`), narrowed by `name` or a metro `line`. At most 5 stops.
- `order`: `any` (the best one is found) or `fixed`.
- `depart_at` or `arrive_by`, not both; neither is now. A time without a zone is Tbilisi's.
- `modes`: what to compare. `car` (the default), `transit` (metro, bus and on foot), `park_ride` (by car to a metro station, and on from there).
- `max_extra_minutes`: the most driving that all the stops together may add. By car only.
- A place known to be closed when it would be passed is left out, unless every one of its kind is. `opening_hours` says what's known.

The answer:

| Field | |
|---|---|
| `origin`, `destination` | The places as they were understood: say them if they aren't what was asked |
| `traffic` | `live`; `predicted` (from past traffic, for `arrive_by`); `none` (empty roads, or not by car) |
| `sure` | `false`: a slightly quicker option may exist |
| `stay_minutes` | Time at the stops, not in `drive_minutes` |
| `options[]` | By car: up to 3, quickest first |
| `.drive_minutes`, `.extra_minutes`, `.usual_minutes` | Driving; how much more than going straight there; what the same road usually takes (or null) |
| `.leave_at`, `.arrive_at` | Stays included |
| `.stops[]` | In the order they're passed: `name`, `kind`, `line`, `opening_hours` (empty: unknown), `lat`, `lng` |
| `.map` | A Google Maps link |
| `ways[]` | The other modes, quickest first |
| `.kind` | `transit`, `park_ride` or `walk` |
| `.minutes` | Door to door, stays included. `.drive_minutes` and `.walk_minutes` are parts of it |
| `.estimated` | `true`: some of it goes by how often lines run, as the metro does, and buses without a timetable |
| `.traffic` | For `park_ride`, as above; otherwise null |
| `.legs[]` | `kind` (`walk`, `wait`, `metro`, `bus`, `drive`, `park`, `stop`), `minutes`, `from`, `to`, `lines` (any of them will do), `towards`, `stops` (how many), `leave_at` (when that very bus leaves, by its timetable; otherwise null) |
| `.leave_at`, `.arrive_at`, `.stops[]`, `.map` | As for `options` |

## POST /buses

The city buses of Rustavi and Tbilisi: the next ones by a place or at a stop, and where a line's buses are now. Give `near`, `line` or both.

- `near`: a stop by its name, or a place as in `/route`. By a place, the nearest stop of each line and direction is told of, up to 4 within 700 m; when none is that near, the nearest one.
- `line`: a number (`"23"`). When both cities have it, the one that stops nearer to `near` is taken, or else Rustavi's; `"23 Tbilisi"` says which.

| Field | |
|---|---|
| `near`, `line` | What the place and the line were taken for (or null) |
| `city`, `also_in` | Whose the line is, `Rustavi` or `Tbilisi` (null without a line), and the other cities with that number |
| `stops[]` | `name`, `lat`, `lng`, `metres` (as the crow flies; null for a stop asked by name), `lines` (all that stop there), `next[]`, `first_tomorrow` (when no more come today; otherwise null) |
| `.next[]` | `line`, `to`, `town` (when it goes to the other town; otherwise empty), `minutes`, `at`, `live` (`true`: from where the bus is; `false`: by the timetable), `last` (none after it today). Only the asked line's, when there's one |
| `more_stops` | How many more stops have that name |
| `directions[]` | Of the asked line, today: `to`, `town`, `first`, `last` (from its first stop), `every` (the least and most minutes between two) |
| `buses[]` | Where the asked line's are: `to`, `town`, `next_stop` (null at the end of the line), `stops_away` (from the nearest of `stops` that it has yet to pass, or null), `standing_minutes`, `lat`, `lng`. Null instead of a list: the city's server doesn't say now |
| `timetable_from` | The day the timetable is from, when it's an old copy; otherwise null |

Stop and line names come as the city has them, some only in Georgian. How late a bus is isn't told, as the city's server is wrong about it.

## Commutes

`GET /commutes`, `POST /commutes`, `DELETE /commutes/{id}`. Before each one, the traffic is checked against what's usual.

`POST` takes `origin`, `destination`, `stops` and `order` as `/route` does, and:

| Field | |
|---|---|
| `name` | Optional |
| `at`, `at_is` | `HH:MM` in Tbilisi; `arrive` (be there by, the default) or `leave` |
| `days` | `"working"` (Monday to Friday without Georgia's holidays, the default), or a list of `mon` to `sun` |
| `worse_by_minutes` | How much worse than usual is worth telling. Default 10 |

Each answers with `id`, `name`, `origin`, `destination`, `stops` (in words), `at`, `at_is`, `days`, `worse_by_minutes`, `on`; `GET` and `DELETE` with all of them, as `commutes`.

## GET /events

`?since=<cursor>` gives `events` after it, and the `cursor` for next time. Without `since`, all there are now. Asked every minute.

An event: `id` (only ever goes up, over a restart too), `kind` (`traffic`), `commute` (its id), `line` (what to tell, with no times in it), `detail` (the minutes: may be shown, must not be stored) and `until` (after this it's no use). Events are kept in memory only, until then.

## When it can't

`{"error", "message", "choices"}`: the message is fit to tell the person, and `choices` is what would have been taken. 400: something in the question. 401: the token. 503: the map engine or Mapbox isn't answering, or the buses are switched off.
