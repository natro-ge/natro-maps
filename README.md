# Natro Navigation

A navigation genie for Tbilisi and Rustavi: you say the goal and the conditions, and it picks the stops, their order, and whether to drive, take the metro and bus, or park at a station and ride. It warns you before a commute that's worse than usual, and learns your roads from your own drives. How it works and why is in [PLAN.md](PLAN.md).

## Starting it

On Windows, double-click `start.cmd`. It starts Docker, the map engine and Natro Navigation, and opens http://127.0.0.1:8093.

Anywhere else:

    docker compose -f deploy/compose.yaml up -d
    uv run python -m natro_navigation

On a server: [deploy/README.md](deploy/README.md).

## Setting up, once

1. `uv sync`
2. Download [Georgia's map](https://download.geofabrik.de/europe/georgia.html) (`.osm.pbf`) into `data/osm/`, then `uv run scripts/build_data.py data/osm/<file>`. It takes about 2 minutes.
3. Copy `.env.example` to `.env` and put in a Mapbox token. Without one, times are for empty roads.
4. Start it. The first start builds the roads, which takes a few minutes. Stop the map engine (`docker compose -f deploy/compose.yaml stop`) before building the data again.

## The page

- **Trip.** Type it as a sentence or fill it in. Each way there is a strip on one scale of minutes, with its steps. For the sentence box, put `NATRO_NAVIGATION_PLAN=login` in `.env` to use your own Claude plan through Claude Code, or an `ANTHROPIC_API_KEY`, needed for friends' sentences. The sentence goes to Claude Haiku, and you check what it understood before anything is looked up.
- **Commutes.** Saved trips that are checked before you leave. You hear of one only when it's at least 10 minutes worse than usual (you can change that), from Natro or on the open page.
- **My drives.** Off until you turn it on. Records your GPS from the page, or from the OwnTracks app in the background, and shows how your roads go by day and hour.

Only this computer can open it. `tailscale serve --bg 8093` passes it on to everyone on your Tailscale network, over https (on a server: [deploy/README.md](deploy/README.md)). There's no sign-in: Tailscale says who each person is, and each sees their own commutes and drives.

## Metro and bus times

There's no official timetable, so they're estimates from how often lines run: [natro_navigation/timetable.json](natro_navigation/timetable.json). Put the real times of the lines you use under `lines`, by number, and restart:

    "lines": {"337": {"every": 15, "opens": "06:00", "closes": "23:55"}}

## From a terminal

    uv run natro-navigation "Rustavi" "Vake" --stop metro
    uv run natro-navigation "Rustavi" "Vake" --stop "metro:line=Saburtalo" --stop fuel --extra 10
    uv run natro-navigation "Rustavi" "Vake" --arrive 10:00 --by all

`uv run python -m natro_navigation.learn` gives the map engine what your drives have shown. `start.cmd` does it when it starts, a server each night. `uv run pytest` runs the tests. `uv run scripts/check_live.py` looks at how good Mapbox's traffic is here.

For Natro: put a secret in `.env` as `NATRO_NAVIGATION_TOKEN`, and the same one in hers ([docs/CONNECT.md](docs/CONNECT.md)).

Map data © OpenStreetMap contributors, ODbL.
