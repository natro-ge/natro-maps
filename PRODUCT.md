# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

The owner and a few invited friends who live and drive in Tbilisi and Rustavi. They use it as much on a phone as on a desktop: to look a place up, to plan a trip before leaving, and to choose between driving, metro and bus, or parking at a station and riding.

## Product Purpose

An everyday map of Tbilisi and Rustavi that also answers trips with conditions: "Rustavi to Vake, any pharmacy on the way, at most 10 minutes extra". The map comes first; the advanced search is a feature inside it, not the whole tool. It works when someone opens it for an ordinary lookup and finds the advanced part without being taught.

## Positioning

A stop can be a kind of place, not only an address. It picks which one, in what order, and by what transport, and says what each choice costs in minutes.

## Operating Context

- Private: https://maps.natro.ge behind Cloudflare Access, or Tailscale. Each person sees only their own commutes and drives.
- Driving itself is handed to Google Maps by link. Mapbox needs an extra licence for navigation in a vehicle, so this stays a planner.
- Natro, the owner's assistant, asks the same engine through its own connector (docs/CONNECT.md).

## Capabilities and Constraints

Works: places, streets and house numbers found in either alphabet; trips with up to 5 stops, each a place or a kind of place; any order or a fixed one; a limit on extra minutes; time spent at a stop; leave now, leave at, arrive by; car, transit, and park and ride side by side; a sentence read into a trip; places closed when they'd be passed left out; other roads for a drive; the best time to leave; warnings about a saved trip; recorded drives and road speeds by hour; saved places and trips kept on the server; the buses of Rustavi and Tbilisi, with the next ones at a stop, the city's timetable and where each bus is now.

Chosen for the redesign, and built (2026-12-28): one search box in a card on the left (on a phone, a bar with a pull-up sheet), as Google Maps has it.
- On the map: place cards, satellite, light, dark and automatic, live traffic colours, saved places and recents, "how far can I get".
- On trips: best time to leave, the other choices for a stop with their extra minutes, sharing by link, minutes shown on the roads, building a trip by right-click or long-press. Measuring a distance.
- Second round, the same day: only the search box shows until it's clicked. Up to three different roads for the same stops, compared in a list and drawn when ticked; before that only the person's own route is on the map. Jams with the minutes they cost. Steps with street names that show their part of the map. "Any cafe (its name)", with a button that keeps that one. Roads, ends and stops that can be dragged. An open trip that checks its traffic again and says when something got quicker. A ruler button.
- Rustavi's buses, chosen and built the same day: a Buses button and the search box lead to them. The open line's buses every 10 seconds. Following a bus until the map is dragged. Sharing a stop or a line. Stop names as the city has them: 162 of its 336 have only a Georgian one. The first timetable, minutes beside the hour as on a bus stop's post, wasn't clear: it's how often, the next departures as whole times, and one bus's arrivals along the list of stops.
- Each kind of transport has its own colour, in search, lists, trips and on the map: Rustavi's buses amber, Tbilisi's violet, Tbilisi's minibuses teal, the metro red and green by its line. The number tells which (`busHue` in core.js). The list of buses has a box for a number, a switch between the three, and a button for each of Rustavi's lines.
- It can go on a phone's home screen, and still needs the internet.
- The page is in English only. Place names come in both languages.
- Commutes became a warning on a trip. My drives moved to the profile menu, and its road speeds are a map layer.
- The Layers menu, chosen from four designs (2026-12-29): a picture for each layer of what it draws. Removed as layers: only the jams, metro and bus lines, and all of Rustavi's buses. Light and dark is the button in the corner, or in the profile menu on a phone.
- 3D, the first step of what was taken from nokro (2026-12-29): Mapbox's own terrain and buildings on the same map, not nokro's engine, so routes, traffic, buses and places stay as they are. Standard flattens its hills up close, so the page sets its own at their real height, with shading. Off by default. Next: how much a walk climbs, then walking times by the slope, a flight along the route, following a bus.

Limits:
- Mapbox results are shown and never stored: not on disk, not in logs.
- What a jam is caused by can't be told: Mapbox gave no incidents for any trip tried here. Jams are known only for a trip that starts now.
- Mapbox knows two roads at most here, and names a stretch by its first metres. More roads, and the street of every piece, come from our own map engine.
- Mapbox's Raster Tiles API answers 429 for this account. Satellite works through its Static Tiles API (512 px tiles of `satellite-v9`), free up to 200,000 tiles a month. Tilted, a view takes about twice as many.
- Places are OpenStreetMap's: no photos, reviews or ratings, and about a quarter of shops have opening hours. Google's can't be shown on another company's map.
- The metro's waits go by how often its timetable has trains at that hour. Nothing says where trains really are: the ones on the map are drawn by the timetable, hollow. Buses go by their city's timetable, which doesn't allow for traffic: a bus can come some minutes early or late.
- Tbilisi's buses are on the map a line at a time: its server is asked about each line by itself, and there are 280.
- Bus data comes from the two cities' bus servers, which nobody has described or promised. Their keys and shape may change without notice. Rustavi's has no data for lines 10 and 10ა.
- How late a bus is isn't shown: the server's own scheduled minutes were off by an hour or more for some buses.
- A bus on the map is about 10 seconds behind, and never ahead of what's known. The server gives no time with a place, so a stuck GPS looks like a parked bus: the page only says how long it hasn't moved.

## Evidence on Hand

About 20,000 places, 45,000 house numbers, 469 bus and metro lines (each direction counted) and 2,965 stops, all from OpenStreetMap. No testimonials, user counts or ratings exist, and none may be invented.

## Product Principles

1. The map is the page. Everything else floats on it and gets out of the way.
2. Someone who knows Google Maps should need no explanation.
3. Say what a choice costs in minutes, next to the choice.
4. Say what is estimated or unknown instead of guessing.
