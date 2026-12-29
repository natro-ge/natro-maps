# Natro Maps

A trip genie for Tbilisi and Rustavi: you say the goal and the conditions, and it picks the stops, their order, and whether to drive, take the metro and bus, or park at a station and ride. It warns you before a commute that's worse than usual, and learns your roads from your own drives. How it works and why is in [PLAN.md](PLAN.md).

## Starting it

On Windows, double-click `start.cmd`. It starts Docker, the map engine and Natro Maps, and opens http://127.0.0.1:8093.

Anywhere else:

    docker compose -f deploy/compose.yaml up -d
    uv run python -m natro_maps

On a server: [deploy/README.md](deploy/README.md).

## Setting up, once

1. `uv sync`
2. Download [Georgia's map](https://download.geofabrik.de/europe/georgia.html) (`.osm.pbf`) into `data/osm/`, then `uv run scripts/build_data.py data/osm/<file>`. It takes about 2 minutes. Places and house numbers both come from it.
3. Copy `.env.example` to `.env` and put in a Mapbox token. Without one, times are for empty roads.
4. Start it. The first start builds the roads, which takes a few minutes. Stop the map engine (`docker compose -f deploy/compose.yaml stop`) before building the data again.

## The page

A map to look places up on, with the trip planner inside it. It works the same on a computer and on a phone, where it can go on the home screen (the person button, "Put it on the home screen").

- **Search.** Places, streets and house numbers, in either alphabet. The buttons beside it show every pharmacy, fuel station and so on in view, with what's open now.
- **Limits and blocking.** Each person has a day's share of live traffic and sentences, so nobody uses up what's free. The owner sees who's using it, and can block them.
- **A whole trip in the search box.** "Rustavi to work by 10, with a pharmacy on the way". For that, put `NATRO_MAPS_PLAN=login` in `.env` to use your own Claude plan through Claude Code, or an `ANTHROPIC_API_KEY`, needed for friends' sentences. The sentence goes to Claude Haiku.
- **Trips.** Driving, park and ride, and metro and bus side by side, with their minutes on the roads. A stop can be a kind of place: it picks one that's open when you pass, and the others are there to take instead. "Keep this one" makes that place the stop, whatever the traffic does. Below it, step by step and the best time to leave.
- **Roads.** The chosen road is blue, orange and red where it's slow, with the minutes each jam costs. A click on a jam or a step shows that part of the way. "Compare 3 routes" lists different roads with the same stops, and draws the ones you tick. With a mouse, pull the road onto another street, or drag the start, the end or a stop. On a phone, press and hold the map: "Drive through here".
- **Kept fresh.** A trip that starts now is checked again every 5 minutes while it's open. If something is at least 3 minutes quicker by then, it says so. It never switches by itself.
- **Right-click the map** (on a phone, press and hold) to go there, start there, stop there, see how far you get in 30 minutes, save it or measure from it. The ruler button measures too: click to add points, drag to move them, right-click (or hold) to remove them.
- **Buses, of Rustavi and Tbilisi.** The Buses button lists every line of either city and the stops near you; "bus 5" or a stop's name in the search box works too. A stop shows its next buses, each marked live or scheduled. A line shows how often it runs, its next departures, when that bus gets to each stop, and its buses moving on the map. Tap another departure to see its arrivals. Tap a bus to follow it. Stops and lines can be shared by link.
- **Layers.** Satellite, live traffic on the main roads, the metro's trains by the timetable, and your own road speeds, each with a picture of what it draws.
- **3D.** The 3D button tilts the map onto Tbilisi's hills at their real height, with its buildings and landmarks. Turn it with the right mouse button or two fingers; the compass turns north up again. A route shows faintly through the buildings in front of it. On satellite the pictures lie on the hills. It takes about twice the work of the flat map to draw, so it's off until it's pressed.
- **Saved.** Home, work, places and trips are kept on the server, each person's own. What you looked for lately stays in the browser.
- **Warnings.** The bell on a trip: it's checked before you leave, and you hear of it only when it's at least 10 minutes worse than usual (you can change that), from Natro or on the open page.
- **My drives.** Off until you turn it on. Records your GPS from the page, or from the OwnTracks app in the background, and shows how your roads go by day and hour.

Only this computer can open it. `tailscale serve --bg 8093` passes it on to everyone on your Tailscale network, over https (on a server: [deploy/README.md](deploy/README.md)). There's no sign-in: Tailscale says who each person is, and each sees their own saved places, warnings and drives.

## The buses

Put the keys of the cities' bus servers in `.env` as `RUSTAVI_BUS_KEY` and `TBILISI_BUS_KEY` and restart. Either works without the other. The lines and timetables are fetched each night after 4:00 into `data/buses.json` and `data/buses-tbilisi.json`, one request a second at most to each server, and go on working when it doesn't. The first time takes a few minutes for Rustavi and about half an hour for Tbilisi, which has 280 lines; after that a fifth of Tbilisi's are fetched anew each night. Where the buses are is asked only while someone looks: every 10 seconds for the line that's open, every 30 for all of Rustavi's, once for everyone. Tbilisi's are shown a line at a time: all of them would be 280 requests. Without a key there are no buses on the page, and the rest is the same.

Rustavi's key is the one in the city's own bus website, so it may stop working without notice.

`RUSTAVI_BUS_HISTORY=1` collects when each of Rustavi's buses passes each stop, into `data/bus_history.db`, to learn usual delays and slow streets from later. It looks at every line each half minute while its buses run, whether or not someone has the page open. Put it on one computer only, the one that's always on. To see what there is:

    uv run python -m natro_maps.bus_history

It says how many of the timetable's passes were seen each day, and how long nobody could look. A pass is right to some 10 or 20 seconds. Nothing on the page uses it yet.

## Metro and bus times in trips

Buses go by their city's own timetable, with its lines, stops and riding times: a trip says which bus to take and when it leaves, and has you at the stop 3 minutes before. The timetable doesn't allow for traffic. A line without a timetable, or a city without its key, goes by estimates.

The metro's waits go by how often trains run at that hour, from its timetable. That's fetched once a week into `data/metro.json` from the server of Tbilisi's buses. "Metro trains" under Layers shows where the trains would be by it, drawn hollow, because nothing public says where they really are. A station's card shows the next trains each way. Without `TBILISI_BUS_KEY` the timetable comes from the [GTFS file](https://jbb.ghsq.de/gtfs/ge-tbilisi.gtfs.zip) volunteers make for Transitous, which has each line one way only: the trains going back are then a guess, and marked so.

Without any of these, or when the metro's is 60 days old, times are estimates from how often lines run: [natro_maps/timetable.json](natro_maps/timetable.json). Put the real times of the lines you use under `lines`, by number, and restart:

    "lines": {"337": {"every": 15, "opens": "06:00", "closes": "23:55"}}

## From a terminal

    uv run natro-maps "Rustavi" "Vake" --stop metro
    uv run natro-maps "Rustavi" "Vake" --stop "metro:line=Saburtalo" --stop fuel --extra 10
    uv run natro-maps "Rustavi" "Vake" --arrive 10:00 --by all

`uv run python -m natro_maps.learn` gives the map engine what your drives have shown. `start.cmd` does it when it starts, a server each night. `uv run pytest` runs the tests. `uv run scripts/check_live.py` looks at how good Mapbox's traffic is here.

For Natro: put a secret in `.env` as `NATRO_MAPS_TOKEN`, and the same one in hers ([docs/CONNECT.md](docs/CONNECT.md)).

Map data © OpenStreetMap contributors, ODbL.
