# Natro Maps: a trip genie for Tbilisi and Rustavi

## Status (2026-12-28)

**Milestones 1 to 5 are built, and it runs on the VPS** since 2026-12-28, at https://maps.natro.ge, where anyone with a Google account can sign in (Cloudflare Access), with a day's limits for each and a way to block them (`usage.py`), and for everyone on your Tailscale network. Natro there uses it too. The code is in the public repo `natro-ge/natro-maps`. `start.cmd` still starts it all on the PC. It was called Natro Traffic until then, and Natro Navigation for that day: `nav.natro.ge` still opens it.

Still open:
- **How good Mapbox is here.** It has live traffic and sees the morning peak (checked late on 2026-12-25 and in the peak on Monday 2026-12-28). Not yet compared with Google Maps or your own drives.
- **On a real phone:** recording a drive from the page and from OwnTracks has been tried only with made-up GPS.
- **Tbilisi's buses** work like Rustavi's (`cities.py`), from Tbilisi Transport Company's server, with its key. How much one may ask it isn't written anywhere: ask them. **Through a relay (2026-12-28):** their Cloudflare refuses the VPS's address (403, in Germany), and answers the PC. So the VPS asks through a device in Georgia (`deploy/bus-relay.py`). Better: that they allow the VPS's address. All 277 lines were fetched on 2026-12-28: 20 have timetables that can't be read bus by bus (a stop short of a departure), or none at all (469), and stay estimates in trips.
- **The metro** goes by its timetable (`metro.py`), and its trains are on the map by it, not live. Its times come from the server of Tbilisi's buses, both ways. Ask Tbilisi Transport Company whether live arrivals exist.
- **Rustavi's buses.** The guide and the live buses are built and on the VPS (2026-12-28). Since the same day the VPS also collects when each bus passes each stop (`bus_history.py`). Trips go by the real timetable too (`bus_times.py`). Next: what can be built on 3 or 4 weeks of that history (last-bus warnings, usual delays, slow streets). There's no written word on how much one may ask the city's server, and its key is the public website's: ask the city for both.
- **Natro's history.** She keeps her replies, so a spoken "45 minutes" from Mapbox is kept there. The tool's own result isn't logged, and heads-ups have no times in them. Decide before friends use it.
- **City-wide jams from buses** stay off until Tbilisi Transport Company agrees. Nobody has asked them yet.

What building it showed:
- Rustavi's bus server: 14 of 16 lines work, and their stops are within 9 m of their lines. In a minute of watching 99 buses, none went back or jumped once the direction and the next stop were used to choose between two parts of a line. Timetables reach 7 days ahead, so a kept copy is right for a week.
- Valhalla's default matrix search is wrong for us: over 9 s and 1.2 GB for one place to 860 pharmacies, and up to 4 minutes off its own routes on 5 of 144 pairs. `timedistancematrix` takes 0.6 s and matched all 144. The engine used about 420 MB after a run of five-stop trips. The VPS's free memory hasn't been measured.
- The engine's times aren't a true lower bound: its speeds are estimates. The solver takes 80% of them as the least possible (`solver.OPTIMISM`), under the lowest seen in one night's check.
- Valhalla's averages file wins over any speed on a road, and gave 60-80 km/h highways 35. `scripts/build_data.py` now sets main roads from their speed limits and writes its own file for the small ones. Never from Mapbox's times: its terms forbid that.
- Mapbox takes an arrival time only without live traffic, so "be there by 10:00" goes by what past traffic predicts.
- The limit on extra time is for the whole trip (`max_extra_minutes`), not for each stop.
- Live checks go out in waves of 4, still 12 at most: about 1 s for all of them. A trip with two stops takes about 8 s, 6 of them the engine's times between the candidate stops.
- The metro lines measure 19.5 and 7.8 km from OSM, against 19.6 and 7.7 published. There are 469 bus and metro lines (each direction counted) and 2,965 stops. About 40 of 12,572 gaps between stops look odd.
- A heads-up is worth sending only if it's early enough, so a commute is checked more often as the time to leave gets near, and seldom before that.
- Learned speeds go onto a copy of the engine's tiles, always starting from the ones as built. So a drive you delete is gone from the engine after the next night too. It takes about 15 s.
- The nightly learning needs Docker, and rights over Docker are as good as root. On the VPS it goes through one small root-owned command that can only reach the map engine (`deploy/natro-valhalla`).
- The VPS is shared with a dozen other programs, so this one gives way to them (`deploy/`). The engine's peak was about 330 MB with five-stop trips. Trips take 1.5 to 2 s there, and about 10 s with two kinds of stop.

## Context

Map apps find the fastest road between fixed points. They do badly when the stop itself is a condition: "A to B, but pass any metro station that's near the way". You have to pick the station yourself and compare by hand.

**The idea in one sentence:** you say the goal and the conditions, and the tool picks the stops, the order, the roads and the transport together, using traffic expected at the time you reach each part, then shows the best few and why.

Requests it must answer:
- "Rustavi to Vake, drop someone at whichever metro station costs me least."
- "Be at work by 10:00. Drive all the way, or park at a metro station and ride?"
- "Home, with a pharmacy and fuel on the way, any order, at most 10 minutes extra."
- "Tell me if my morning drive is worse than usual before I leave."

**Decided with you:** hybrid approach, for you and friends, Tbilisi and Rustavi only, a web app plus Natro, all of car, metro, bus and walking.

## What the research found

| Finding | Effect on the plan |
|---|---|
| Google's terms ban storing travel times, building a substitute, and use with a non-Google map | "Poll Google and keep a history" is out |
| TomTom and Azure have no live traffic for Georgia; HERE doesn't list it (one of its tables was unreadable) | Not usable |
| Mapbox lists Georgia with live and typical traffic. 100,000 free route requests a month. Each answer has both `duration` and `duration_typical` | Live provider. Results are shown, **never stored** (its terms, 2.10.1) |
| Yandex's extended licence allows storing results | Paid fallback if we ever want bought history |
| OSM here: 23 metro stations, 48 entrances, about 1,550 turn restrictions, 499 bus route entries (496 with stops, Rustavi's included) | Roads, places and the transit network are free to copy and keep |
| Only 18 of those 499 bus entries carry intervals or hours. No official timetable feed found then (Rustavi's was found later) | Bus waiting times start as estimates |
| Natro already has Google trips (`travel.py`) and a pattern for talking to a separate program (`finance.py`) | Same connector pattern; `travel.py` stays for plain trips |

### Ways to build it

| Way | For | Against |
|---|---|---|
| API-only: ask a traffic API about every candidate | Quickest to build | No history, few conditions, many calls per question |
| **Hybrid (chosen)**: own engine narrows down, live API checks the finalists | Any condition, very few calls, own history | More to build |
| Own engine + licensed traffic data | Jam patterns from day one | Contract and budget first |

## How it works

```
Natro (voice/chat) ─┐                      ┌─ Valhalla (OSM roads, own speeds)
                    ├─> Query ─> Solver ───┼─ Transit network (metro, bus, walk)
Web app (text/map) ─┘             │        └─ Places index (OSM)
                                  └─> Live check of finalists (Mapbox, not stored)
```

1. **Query.** Every request becomes one structured object: origin, destination, `depart_at` or `arrive_by`, stops, allowed modes, limits. A stop is a specific place, a category with filters ("metro station, red line"), or an either/or, with optional `max_detour_min`, `stay_minutes` and fixed or free order.
2. **Narrow down.** Valhalla's matrix gives the no-traffic time through each candidate. This is an optimistic bound, so anything already too slow is dropped.
3. **Solve.** Earliest-arrival search over (place, stops done, still has car). It covers any order for up to 5 stops, and park-and-ride: once the car is parked, only walking and transit remain.
4. **Check live.** Finalists go to Mapbox best-first. It stops when the next one's optimistic time can't beat the best live time, or at 12 calls. If the cap is hit, the answer says so.
5. **Explain.** Top 3 with total time, extra time against going direct, delay against usual, and what is estimated.

Turn-by-turn driving is handed to Google Maps by link, as Natro does now. Mapbox needs an extra licence for in-vehicle apps, so this stays a planner.

## Stack

- Python 3.13 with uv, FastAPI, SQLite. Same language as Natro, light enough for the shared VPS (documented as 2 vCPU, 4 GB).
- Valhalla in Docker as its own HTTP service. Map data is built on the PC and copied to the VPS.
- Web page: plain JS and Mapbox GL JS, no build step, like Natro's dashboard. Reached over Tailscale.
- Web text box: Claude Haiku 5.5 with structured outputs fills the Query, shown as editable chips so a misreading is visible. Natro needs no extra model; its own fills the tool's fields.

## New project: `C:\Users\Tuxa\Desktop\natro-maps`

| File | Job |
|---|---|
| `natro_maps/query.py` | The Query model shared by Natro, web and command line |
| `natro_maps/solver.py`, `hours.py` | Narrowing, search, live-check stopping rule; what's open when it's passed |
| `natro_maps/engine.py` | Valhalla client |
| `natro_maps/live.py` | Provider interface and Mapbox. Results have no save path |
| `natro_maps/roads.py` | A drive up close: its jams, its streets in English, and up to three different roads for it |
| `natro_maps/places.py` | OSM places and house numbers, Georgian and English names; metro stops use entrances, not station centres |
| `natro_maps/transit.py` | Metro, bus and walking search over a network built from OSM: by the clock, and by usual waits for park and ride |
| `natro_maps/timetable.json`, `days.py` | How often lines run; working days, holidays and hours |
| `natro_maps/buses.py`, `bus_api.py`, `track.py` | Rustavi's buses: the guide kept on disk and what's live; asking the city's server gently; where a bus is along its line |
| `natro_maps/bus_ask.py` | The next buses and where they are, as Natro asks for them |
| `natro_maps/cities.py` | Rustavi's and Tbilisi's buses as one, for the page and Natro |
| `natro_maps/bus_times.py` | The cities' bus lines and departures put into the trip network, in the place of OSM's |
| `natro_maps/metro.py` | The metro's timetable, fetched weekly: how often trains go at each hour, and where they'd be by it |
| `natro_maps/bus_history.py` | When each bus passed each stop, kept with the day's timetable and the times nobody looked |
| `natro_maps/planner.py` | Car, metro and bus, and park and ride, compared |
| `natro_maps/watch.py`, `saved.py` | Saved commutes and heads-ups; each person's places and trips |
| `natro_maps/history.py`, `learn.py` | GPS trips to road speeds to weekly patterns; those into the engine each night |
| `natro_maps/usage.py` | How much each person uses, a day's limits, and whom the owner blocked |
| `natro_maps/people.py`, `access.py` | Who is asking: by Tailscale, or by Cloudflare Access on the public address |
| `natro_maps/connect.py`, `web.py`, `read.py`, `ask.py`, `page/` | Natro's connector; web API, sentence box and page |
| `natro_maps/__main__.py`, `start.cmd` | Everything in one process; one click on Windows |
| `scripts/build_data.py`, `build_transit.py`, `docs/CONNECT.md`, `deploy/`, `tests/` | Data build, contract, server files, tests |

## Changes in Natro: `C:\Users\Tuxa\Desktop\projects\natro` (done, in `dev` and on the VPS)

- **New `server/natro_agent/traffic.py`**, modelled on `FinanceAPI` in `finance.py`: `/connect/v1`, bearer token, loopback only, errors as `{"error","message","choices"}`. Tools: `route_genie` (a trip with conditions) and `traffic_watch` (add, list, remove a commute).
- **Reuse `Travel._place`, `_point` and `home`** in `travel.py`, so your saved places and "from here" become coordinates before they are sent.
- **Heads-ups:** `TrafficEvents` beside `FinanceEvents` (`finance_events.py`). Told in quiet hours too, as you set the time yourself. It passes on only the line without times. The apps needed no change.
- **Wiring:** `setup.py` (tools), `server.py` (the clocks list), `.env.example` (`NATRO_MAPS_URL`, `NATRO_MAPS_TOKEN`). Off when no token is set.

## Milestones

**0. Prove the unknowns first**
- Valhalla built for the area (box about 41.35–41.95 N, 44.45–45.25 E); measure its memory against what's free on the VPS.
- Mapbox tried on trips you know, at rush hour and off-peak. **If it's poor here, switch the provider to Google and the web map to Google's**, since Google results can't be shown with another map.
- *Needs from you:* a Mapbox account and token, and VPS access when we deploy.

**1. Car engine.** Query, places, solver, live check, and a command line to try it.

**2. Natro and the web app.** Connector and `route_genie`; the page with text box, chips, map and side-by-side comparison. Usable from here.

**3. Metro, walking and bus.** This completes the first version.
- Metro: two lines, with running times and intervals entered by hand from published ones.
- Bus: lines and stops from OSM with an assumed interval, always marked "estimated". Real intervals entered for lines you use. Rustavi's go by the city's timetable since 2026-12-28.
- Park-and-ride compared against driving all the way.

**4. Heads-ups.** Before each saved commute, check live against typical from the same Mapbox answer. Tell you if it's at least 10 minutes worse (adjustable), with the better alternative. Events live in memory only, because live results can't be stored.

**5. History and jam patterns**
- *Your GPS, opt-in per person:* from the page while it's open, or the OwnTracks app posting over Tailscale. Later, recording inside Natro's Android app. Trips are matched to roads by Valhalla.
- Speeds are kept by OSM way and direction (Valhalla's own ids change on each rebuild), by hour and day type, with Georgian holidays separate. They are loaded into Valhalla as predicted speeds nightly.
- The web app gets a jam map by day and hour.
- *City-wide:* your GPS covers only roads you drive. Tbilisi's bus positions would cover the main streets all day, but the only access found is an undocumented API. But we already have the permission for it and can start working.

## Limits to expect

- City-wide jam patterns won't come from a few phones. Until buses or bought data are added, future trips rely on Mapbox's typical traffic.
- Each hour of the week gets one sample per week per road, so patterns sharpen over weeks, not days.
- Opening hours are patchy in OSM: about one shop in four has them. Those known to be closed when passed are left out, and the rest say "hours unknown".
- Before any public launch, Mapbox's rule against competing products and its vehicle licence need a proper look.

## Verification

Tests are split into independent groups and run in parallel, so the checks stay quick. Done on 2026-12-28 except the last two of these: 580 tests here on Windows (485 of them on Ubuntu too, before the new page) and Natro's own 1,364. The four example requests were asked of the real Natro. For the first three, her tool and the page gave the same answers to the same trips.

- **Solver is right:** on random Tbilisi and Rustavi queries, its answer equals brute force over every candidate, using the same engine.
- **Stopping rule:** a fake live provider proves it never stops before the true best within the cap, and never exceeds 12 calls.
- **Nothing live is stored:** after a full run, the database and logs contain no Mapbox durations.
- **Contract:** `/connect/v1` fields checked against a saved list, as Finance Planner does.
- **Natro:** new `server/tests/test_traffic.py` in the style of `test_finance.py`, a golden case for `route_genie`, then the full existing suite.
- **End to end:** ask each of the four example requests in Natro and in the web app, and check both give the same answer.
- **Transit (not done):** trips such as Rustavi to Rustaveli station by bus and metro, compared with Natro's existing `travel_routes`.
- **Real life (not done):** compare the engine's own predicted time with your actual GPS time on recorded drives, by hour.
