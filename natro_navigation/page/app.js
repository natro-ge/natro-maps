"use strict";
const $ = id => document.getElementById(id);
const HOME = { home: "Home", work: "Work" };
let setup = { kinds: [], metro_lines: [], reads: false, map_token: null, transit: false, commutes: false, drives: false };
let map, ready = false, pins = [], answer = null, chosen = 0, latest = 0;
let view = "trip", roads = [];  // roads: how they go at the hour chosen under My drives
// An end's value is a place picked from the list; without one, its words go to the server to be looked up.
const ends = { origin: null, destination: null };
let stops = [];

function make(tag, props = {}, ...inside) {
  const one = Object.assign(document.createElement(tag), props);
  one.append(...inside);
  return one;
}

async function call(path, body, method = body ? "POST" : "GET") {
  let reply;
  try {
    // The first header has Cloudflare Access answer 401 when the sign-in has run out, not with its own page.
    reply = await fetch(path, { method, headers: { "X-Requested-With": "XMLHttpRequest",
      ...(body && { "Content-Type": "application/json" }) }, ...(body && { body: JSON.stringify(body) }) });
  } catch {
    throw new Error("Can't reach Natro Navigation. Check your connection and try again.");
  }
  if (reply.status === 401) {
    location.reload();
    throw new Error("Signing in again.");
  }
  const said = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(said.message || "Something broke. Try again.");
  return said;
}

function say(text, bad = false) {
  $("message").textContent = text;
  $("message").classList.toggle("bad", bad);
  if (text) $("message").scrollIntoView({ block: "nearest" });
}

/* Home and work: remembered in this browser only. */
function saved(name) {
  try { return JSON.parse(localStorage.getItem(`place:${name}`)); } catch { return null; }
}
function save(name, place) {
  try { localStorage.setItem(`place:${name}`, JSON.stringify(place)); } catch { /* private window */ }
}
const KINDS = { atm: "ATM", bank: "bank", fuel: "fuel station", flowers: "flower shop", charging: "charging station",
  metro: "metro station", parking: "car park", "fast food": "fast food place", grocery: "grocery shop" };
const kindWords = kind => KINDS[kind] || kind;
const known = text => Object.keys(HOME).find(name => name === text.trim().toLowerCase());

/* Suggestions under a field. choose(option) is given what was picked. */
function suggest(input, options, choose) {
  const list = make("ul", { className: "list", id: `${input.id}-list`, hidden: true });
  list.setAttribute("role", "listbox");
  input.parentElement.append(list);
  for (const [name, value] of [["role", "combobox"], ["aria-expanded", "false"], ["aria-controls", list.id],
    ["aria-autocomplete", "list"]]) input.setAttribute(name, value);
  let found = [], at = -1, asked = 0, wait;
  let old = false;  // the list is still for what was typed before: the keys mustn't pick from it

  const close = () => {
    clearTimeout(wait);
    asked++;
    list.hidden = true;
    at = -1;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  };
  const mark = to => {
    at = to;
    [...list.children].forEach((item, i) => item.setAttribute("aria-selected", i === at));
    if (at < 0) return input.removeAttribute("aria-activedescendant");
    input.setAttribute("aria-activedescendant", list.children[at].id);
    list.children[at].scrollIntoView({ block: "nearest" });
  };
  const pick = i => { const one = found[i]; close(); choose(one); };
  const show = async () => {
    const mine = ++asked;
    const got = await options(input.value.trim()).catch(() => []);
    if (mine !== asked || document.activeElement !== input) return;
    found = got;
    old = false;
    list.replaceChildren(...found.map((one, i) => {
      const item = make("li", { id: `${list.id}-${i}` }, one.label);
      if (one.note) item.append(make("small", {}, one.note));
      item.setAttribute("role", "option");
      item.addEventListener("mousedown", e => { e.preventDefault(); pick(i); });
      return item;
    }));
    list.hidden = !found.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
    mark(-1);
  };
  input.addEventListener("input", () => { clearTimeout(wait); asked++; mark(-1); old = true; wait = setTimeout(show, 150); });
  input.addEventListener("click", show);
  input.addEventListener("blur", close);
  input.addEventListener("keydown", e => {
    if (e.key === "Escape") close();
    else if (!list.hidden && !old && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      mark(at < 0 && step < 0 ? found.length - 1 : (at + step + found.length) % found.length);
    } else if (e.key === "Enter" && !list.hidden && at >= 0) { e.preventDefault(); pick(at); }
    else if (e.key === "ArrowDown" && list.hidden) show();
  });
  return close;
}

async function findPlaces(text) {
  if (text.length < 2) return [];
  const { places } = await call(`/api/places?q=${encodeURIComponent(text)}`);
  return places.map(({ name, kind, lat, lng }) => ({ label: name, note: kind, place: { name, lat, lng } }));
}

function placeOptions(text) {
  const mine = Object.entries(HOME).filter(([name]) => saved(name) && name.startsWith(text.toLowerCase()))
    .map(([name, label]) => ({ label, note: saved(name).name, place: { ...saved(name), name: label } }));
  return findPlaces(text).then(places => [...mine, ...places]);
}

async function stopOptions(text) {
  const low = text.toLowerCase();
  const found = [];
  for (const kind of setup.kinds) {
    if (kind.startsWith(low) || kindWords(kind).toLowerCase().startsWith(low)) {
      found.push({ label: `Any ${kindWords(kind)}`, choice: { category: kind } });
      if (kind === "metro") for (const line of setup.metro_lines)
        found.push({ label: `Any metro station on the ${line}`, choice: { category: kind, line } });
    } else if (low.startsWith(kind + " ")) {
      const name = text.slice(kind.length + 1).trim();
      found.push({ label: `Any ${kindWords(kind)} called ${name}`, choice: { category: kind, name } });
    }
  }
  const places = text ? await findPlaces(text) : [];
  return [...found.slice(0, text ? 6 : 40), ...places.map(one => ({ ...one, choice: { place: one.place } }))];
}

function setEnd(which, place, text = place ? place.name : "") {
  ends[which] = place;
  $(which).value = text;
}

for (const which of ["origin", "destination", "c-origin", "c-destination"]) {
  $(which).addEventListener("input", () => { ends[which] = null; });
  suggest($(which), placeOptions, one => {
    const teaching = $(which).dataset.teach;
    if (teaching) {
      save(teaching, one.place);
      delete $(which).dataset.teach;
      say(`${HOME[teaching]} is remembered in this browser.`);
      setEnd(which, { ...one.place, name: HOME[teaching] });
    } else setEnd(which, one.place);
  });
}

const choiceWords = one => one.place ? (one.place.name || one.place)
  : `any ${kindWords(one.category)}` + (one.name ? ` called ${one.name}` : "") + (one.line ? ` on the ${one.line}${/line/i.test(one.line) ? "" : " line"}` : "");
const stopWords = stop => {
  const words = stop.any_of.map(choiceWords).join(" or ");
  return words[0].toUpperCase() + words.slice(1);
};

function addStop(choice) {
  $("add").value = "";
  closeAdd();
  if (stops.length >= 5) return say("Five stops is the most.", true);
  stops.push({ any_of: [choice], stay_minutes: 0 });
  drawStops();
}
const closeAdd = suggest($("add"), stopOptions, one => addStop(one.choice));
$("add").addEventListener("keydown", e => {
  if (e.key !== "Enter" || e.defaultPrevented || !$("add").value.trim()) return;
  e.preventDefault();
  addTyped();
});
function addTyped() {
  const text = $("add").value.trim();
  if (!text) return;
  const kind = setup.kinds.find(one => one === text.toLowerCase());
  addStop(kind ? { category: kind } : { place: text });
}

function drawStops() {
  $("stops").replaceChildren(...stops.map((stop, i) => {
    const words = stopWords(stop);
    const stay = make("input", { type: "number", min: 0, max: 1440, value: stop.stay_minutes });
    stay.setAttribute("aria-label", `Minutes at stop: ${words}`);
    stay.addEventListener("input", () => { stop.stay_minutes = Math.max(0, Number(stay.value) || 0); });
    const remove = make("button", { type: "button", className: "quiet", textContent: "Remove" });
    remove.setAttribute("aria-label", `Remove stop: ${words}`);
    remove.addEventListener("click", () => { stops.splice(i, 1); drawStops(); $("add").focus(); });
    return make("li", {}, make("span", { className: "number", textContent: "Stop" }),
      make("span", { className: "what", textContent: words }),
      make("span", { className: "tail" }, make("span", { className: "stay" }, stay, "min"), remove));
  }));
  $("extra-label").hidden = !stops.length;
  $("fixed-label").hidden = stops.length < 2;
}

/* Tbilisi's clock, whatever this device's is set to. */
const tbilisi = () => new Date().toLocaleString("sv-SE", { timeZone: "Asia/Tbilisi" }).replace(" ", "T").slice(0, 16);
function setWhen(mode, at) {
  $("when").value = mode;
  $("at-label").hidden = mode === "now";
  if (mode !== "now") $("at").value = at || $("at").value || tbilisi();
}
$("when").addEventListener("change", () => setWhen($("when").value));

$("swap").addEventListener("click", () => {
  const [a, b] = [[ends.origin, $("origin").value], [ends.destination, $("destination").value]];
  setEnd("origin", ...b);
  setEnd("destination", ...a);
});

function locate() {
  return new Promise((done, fail) => {
    if (!navigator.geolocation) return fail(new Error("This browser can't give your location. Type where you are."));
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => done({ name: "My location", lat: coords.latitude, lng: coords.longitude }),
      () => fail(new Error("Your location isn't available. Allow it for this page, or type where you are.")),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });
}
$("here").addEventListener("click", async () => {
  say("Finding where you are…");
  try { setEnd("origin", await locate()); say(""); } catch (e) { say(e.message, true); }
});

/* The words left in a field, made into something the server takes. */
async function resolve(which) {
  if (ends[which]) return ends[which];
  const text = $(which).value.trim();
  const problem = message => { $(which).focus(); throw new Error(message); };
  if (!text) problem(which.endsWith("origin") ? "Say where you start." : "Say where you're going.");
  if (/^(here|my location)$/i.test(text)) {
    setEnd(which, await locate());
    return ends[which];
  }
  const name = known(text);
  if (name && saved(name)) return { ...saved(name), name: HOME[name] };
  if (name) {
    $(which).value = "";
    $(which).dataset.teach = name;
    problem(`Where is ${name}? Pick it from the list once and this browser will remember it.`);
  }
  return text;
}

const modeBoxes = () => [...$("modes").querySelectorAll("input")];
$("modes").addEventListener("change", () => save("modes", modeBoxes().filter(box => box.checked).map(box => box.value)));

function resolveStop(stop) {
  return { ...stop, any_of: stop.any_of.map(one => {
    const name = typeof one.place === "string" && known(one.place);
    return name && saved(name) ? { place: { ...saved(name), name: HOME[name] } } : one;
  }) };
}

$("say").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("sentence").value.trim();
  if (!text) return $("sentence").focus();
  const button = $("say").querySelector("button");
  button.disabled = true;
  say("Reading…");
  try {
    const read = await call("/api/read", { text });
    setEnd("origin", null, read.origin || "");
    setEnd("destination", null, read.destination || "");
    stops = read.stops.slice(0, 5);
    drawStops();
    $("fixed").checked = read.order === "fixed";
    $("extra").value = read.max_extra_minutes ?? "";
    if (read.modes.length) modeBoxes().forEach(box => { box.checked = read.modes.includes(box.value); });
    setWhen(read.depart_at ? "depart_at" : read.arrive_by ? "arrive_by" : "now", read.depart_at || read.arrive_by);
    say("Check the trip, then find the best way.");
  } catch (e) { say(e.message, true); }
  button.disabled = false;
});
$("sentence").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("say").requestSubmit(); }
});

$("trip").addEventListener("submit", async e => {
  e.preventDefault();
  addTyped();
  const mine = ++latest, button = $("trip").querySelector(".go");
  button.disabled = true;
  try {
    const body = { origin: await resolve("origin"), destination: await resolve("destination"),
      stops: stops.map(resolveStop), order: stops.length > 1 && $("fixed").checked ? "fixed" : "any" };
    const when = $("when").value;
    if (when !== "now") {
      if (!$("at").value) throw new Error("Give a time, or choose Leave now.");
      body[when] = $("at").value;
    }
    if (stops.length && $("extra").value !== "") body.max_extra_minutes = Number($("extra").value);
    if (setup.transit) {
      body.modes = modeBoxes().filter(box => box.checked).map(box => box.value);
      if (!body.modes.length) throw new Error("Choose at least one way to go.");
    }
    say("Checking the roads…");
    const got = await call("/api/route", body);
    if (mine !== latest) return;
    answer = { ...got, ways: compared(got) };
    chosen = 0;
    say("");
    drawAnswer();
  } catch (e) {
    answer = null;
    $("answer").hidden = true;
    drawMap();
    say(e.message, true);
  } finally { button.disabled = false; }
});

const clock = iso => iso.slice(11, 16);
const sum = numbers => numbers.reduce((a, b) => a + b, 0);
const rounded = minutes => Math.max(1, Math.round(minutes));
const metroLine = name => /saburtalo/i.test(name) ? "green" : "red";
const either = (names, most) => names.slice(0, most).join(", ").replace(/, ([^,]*)$/, " or $1");
const rideName = leg => leg.kind === "bus" ? `bus ${either(leg.lines, 3)}` : "metro";

/* Every way there in one shape, quickest first: its strip (kinds and minutes), and what's said of it. */
function compared({ options, ways, stay_minutes }) {
  const cars = options.map(option => {
    const via = option.stops.map(stop => stop.name).join(", then ");
    const strip = option.legs.flatMap((leg, n) => [{ kind: "drive", minutes: leg },
      ...(option.stays[n] ? [{ kind: "stay", minutes: option.stays[n] }] : [])]);
    const facts = [];
    if (option.extra_minutes) facts.push(`${option.extra_minutes} min more driving than going straight there`);
    else if (option.stops.length && option.extra_minutes !== null) facts.push("No longer than going straight there");
    if (stay_minutes) facts.push(`${option.drive_minutes} min driving and ${stay_minutes} min at the stops`);
    const late = option.usual_minutes === null ? null : option.drive_minutes - option.usual_minutes;
    return { ...option, kind: "car", title: via ? `Drive, via ${via}` : "Drive", strip, facts, late,
      minutes: sum(strip.map(one => one.minutes)), straight: option.extra_minutes ? option.drive_minutes - option.extra_minutes : null };
  });
  const others = ways.map(way => {
    const rides = way.legs.filter(leg => leg.kind === "metro" || leg.kind === "bus");
    const names = rides.map(rideName).filter((name, i, all) => name !== all[i - 1]).join(", then ");
    const parked = way.legs.find(leg => leg.kind === "park");
    const title = parked ? `Park at ${parked.from}, then ${names}` : names ? names[0].toUpperCase() + names.slice(1) : "Walk";
    const strip = way.legs.map(leg => ({ minutes: leg.seconds / 60, kind: leg.kind === "metro" ? metroLine(leg.lines[0])
      : leg.kind === "park" || leg.kind === "stop" ? "stay" : leg.kind }));
    const facts = [];
    if (parked) facts.push(`${way.drive_minutes} min driving`);
    if (rides.length && way.walk_minutes) facts.push(`${way.walk_minutes} min on foot`);
    if (rides.length > 1) facts.push(`${rides.length - 1} change${rides.length > 2 ? "s" : ""}`);
    if (way.estimated) facts.push("estimated");
    return { ...way, title, strip, facts, late: null, minutes: sum(strip.map(one => one.minutes)), straight: null };
  });
  return [...cars, ...others].sort((a, b) => a.minutes - b.minutes);
}

/* What to do, step by step. A wait is told with the ride it's for. */
function steps(way) {
  const list = make("ol", { className: "steps" });
  let wait = 0;
  for (const leg of way.legs) {
    if (leg.kind === "wait") { wait = leg.seconds / 60; continue; }
    const step = (kind, text, note) => {
      const item = make("li", {}, make("i", { className: kind }), make("span", {}, text));
      if (note) item.append(make("small", {}, note));
      list.append(item);
    };
    const minutes = rounded(leg.seconds / 60), stopsWord = `${leg.stops} stop${leg.stops === 1 ? "" : "s"}`;
    if (leg.kind === "walk") step("walk", `Walk ${minutes} min to ${leg.to || "the destination"}`);
    else if (leg.kind === "drive") step("drive", `Drive ${minutes} min to ${leg.to}`);
    else if (leg.kind === "park") step("stay", `Park, about ${minutes} min`);
    else if (leg.kind === "stop") { if (leg.seconds) step("stay", `${leg.to}, ${minutes} min`); }
    else {
      const metro = leg.kind === "metro", line = metro ? metroLine(leg.lines[0]) : "bus";
      step(line, metro ? `Metro, ${line} line towards ${leg.towards}, to ${leg.to}`
        : `Bus ${either(leg.lines, 6)}, to ${leg.to}`,
        `${stopsWord}, ${minutes} min, after a wait of about ${rounded(wait)}`);
    }
  }
  return list;
}

function drawAnswer() {
  const { ways } = answer;
  $("answer").hidden = false;
  $("summary").textContent = `${answer.origin} to ${answer.destination}`;
  const longest = Math.max(...ways.map(way => way.minutes));
  $("options").replaceChildren(...ways.map((way, i) => {
    const pick = make("button", { type: "button", className: "pick" },
      make("span", { className: "times", textContent: `${clock(way.leave_at)} to ${clock(way.arrive_at)}` }),
      make("strong", { textContent: `${Math.round(way.minutes)} min` }), make("span", { className: "via", textContent: way.title }));
    pick.setAttribute("aria-pressed", String(i === chosen));

    // Each part by its minutes, on the longest way's scale. The mark: going straight there.
    const strip = make("div", { className: "strip" }, ...way.strip.map(({ kind, minutes }) => {
      const one = make("i", { className: kind });
      one.style.width = `${100 * minutes / longest}%`;
      return one;
    }));
    strip.setAttribute("aria-hidden", "true");
    if (way.straight) {
      const straight = make("b");
      straight.style.left = `${100 * way.straight / longest}%`;
      strip.append(straight);
    }

    const why = make("p", { className: "why" }), said = way.facts.join(", ");
    if (said) why.append(said[0].toUpperCase() + said.slice(1));
    if (way.late !== null) {
      if (said) why.append(". ");
      why.append(make("span", { className: way.late > 0 ? "slow" : "", textContent: way.late
        ? `${Math.abs(way.late)} min ${way.late > 0 ? "slower" : "quicker"} than usual` : "As long as usual" }));
    }
    const item = make("div", { className: `option${i === chosen ? " chosen" : ""}` }, pick, strip, why);
    if (i === chosen) {
      if (way.kind !== "car" && way.kind !== "walk") item.append(steps(way));
      const hours = way.stops.filter(stop => stop.kind !== "point").map(stop =>
        `${stop.name}: ${stop.opening_hours ? `open ${stop.opening_hours}` : "hours unknown"}`);
      if (hours.length) item.append(make("p", { className: "why", textContent: hours.join(". ") }));
      const link = { car: "Drive it in Google Maps", park_ride: "Drive to the station in Google Maps",
        transit: "Look it up in Google Maps", walk: "Walk it in Google Maps" }[way.kind];
      item.append(make("p", { className: "more" }, make("a", { href: way.map, target: "_blank", rel: "noopener", textContent: link })));
    }
    item.addEventListener("click", e => {
      if (e.target.closest("a") || i === chosen) return;
      chosen = i;
      drawAnswer();
      $("options").children[i].querySelector(".pick").focus({ preventScroll: true });
    });
    return make("li", {}, item);
  }));
  const notes = [], cars = ways.some(way => way.kind === "car");
  if (ways.some(way => way.straight)) notes.push("The dark mark on a strip is where you'd arrive going straight there.");
  if (ways.some(way => way.estimated)) notes.push("Metro and bus times are estimates: there's no timetable to go by.");
  if (cars && answer.traffic === "none") notes.push("Driving times are for empty roads: there's no Mapbox token, so traffic isn't counted.");
  if (cars && answer.traffic === "predicted") notes.push("Arrival times go by past traffic, not by what's on the road now.");
  if (cars && answer.traffic !== "none" && !answer.sure) notes.push("A slightly quicker drive may exist: the limit on traffic checks was reached.");
  $("notes").textContent = notes.join(" ");
  $("often").hidden = !setup.commutes;
  drawMap();
}

/* The map */
const dark = matchMedia("(prefers-color-scheme: dark)");
const COLOURS = { moderate: "#e08a00", heavy: "#c8321f", severe: "#7d1414" };
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
function startMap() {
  const note = text => $("map").replaceChildren(make("p", { className: "map-note", textContent: text }));
  if (!setup.map_token) return note("The map needs a public Mapbox token (pk.) in .env. Times still work.");
  if (!window.mapboxgl) return note("The map didn't load. Check the connection and reload. Times still work.");
  mapboxgl.accessToken = setup.map_token;
  const style = () => `mapbox://styles/mapbox/${dark.matches ? "dark" : "light"}-v11`;
  try {
    map = new mapboxgl.Map({ container: "map", style: style(), center: [44.83, 41.69], zoom: 10.6 });
  } catch {
    map = null;
    return note("This browser can't draw the map. Times still work.");
  }
  map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), "bottom-right");
  map.on("style.load", () => { ready = true; drawMap(); });
  dark.addEventListener("change", () => { ready = false; map.setStyle(style()); });
}

function pieces(option, picked) {
  // Neighbouring pieces with the same jam are one line.
  const plain = picked ? (dark.matches ? "#6ea8ee" : "#0b4c9c") : (dark.matches ? "#6b7d90" : "#8fa1b4");
  const found = [];
  let last = null;
  for (let i = 1; i < option.line.length; i++) {
    const colour = picked && COLOURS[option.jams[i - 1]] || plain;
    if (!last || last.properties.colour !== colour) {
      last = { type: "Feature", properties: { colour }, geometry: { type: "LineString", coordinates: [option.line[i - 1]] } };
      found.push(last);
    }
    last.geometry.coordinates.push(option.line[i]);
  }
  return found;
}

/* A way's lines: the car's with its jams, the rest leg by leg. Walks are dotted (a layer of their own). */
function linesOf(way, picked) {
  if (way.kind === "car") return pieces(way, picked);
  const found = way.line.length ? pieces(way, picked) : [];
  for (const leg of way.legs) {
    if (!leg.line.length) continue;
    const kind = leg.kind === "metro" ? metroLine(leg.lines[0]) : leg.kind;
    const colour = picked ? css(kind === "walk" ? "--ink" : `--${kind}`) : css("--road-off");
    found.push({ type: "Feature", properties: { colour, walk: leg.kind === "walk" },
      geometry: { type: "LineString", coordinates: leg.line } });
  }
  return found;
}

const LEVELS = [["As on an empty road", 0], ["Slower", 1.25], ["Slow", 1.75], ["Jammed", 2.5]];
const level = slower => LEVELS.findLastIndex(([, from]) => slower >= from);

function drawMap() {
  if (!map || !ready) return;
  const ways = answer && view === "trip" ? answer.ways : [], way = ways[chosen];
  const picked = way ? linesOf(way, true) : [];
  const jams = view === "drives" ? [...roads].sort((a, b) => a.slower - b.slower).map(road => ({
    type: "Feature", properties: { colour: css(`--jam-${level(road.slower)}`), about: roadWords(road) },
    geometry: { type: "LineString", coordinates: road.line } })) : [];
  const layers = [["others", ways.filter(one => one !== way).flatMap(one => linesOf(one, false)), { "line-width": 4 }],
    ["chosen", picked.filter(one => !one.properties.walk), { "line-width": 7 }],
    ["walks", picked.filter(one => one.properties.walk), { "line-width": 4, "line-dasharray": [0.1, 1.8] }],
    ["jams", jams, { "line-width": 5 }]];
  for (const [id, features, paint] of layers) {
    const data = { type: "FeatureCollection", features };
    if (map.getSource(id)) map.getSource(id).setData(data);
    else {
      map.addSource(id, { type: "geojson", data, tolerance: 0 });
      map.addLayer({ id, type: "line", source: id, layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": ["get", "colour"], ...paint } });
    }
  }
  pins.forEach(pin => pin.remove());
  pins = [];
  const show = (spots, padding) => {
    const bounds = new mapboxgl.LngLatBounds();
    spots.forEach(at => bounds.extend(at));
    map.fitBounds(bounds, { padding, maxZoom: 15, duration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 600 });
  };
  if (jams.length) return show(jams.flatMap(one => one.geometry.coordinates), 60);
  if (!way) return;
  const pin = (text, at, className) => pins.push(new mapboxgl.Marker({
    element: make("div", { className: `pin ${className}`, textContent: text }), anchor: "bottom" }).setLngLat(at).addTo(map));
  pin(answer.origin, answer.ends[0], "end");
  pin(answer.destination, answer.ends[1], "end");
  way.stops.forEach(stop => pin(stop.name, [stop.lng, stop.lat], ""));
  const lines = picked.flatMap(one => one.geometry.coordinates);
  const parked = way.kind === "park_ride" && way.legs.find(leg => leg.kind === "walk" && leg.line.length);
  if (parked) pin(`Park at ${way.legs.find(leg => leg.kind === "park").from}`, parked.line[0], "");
  show([...answer.ends, ...lines, ...way.stops.map(stop => [stop.lng, stop.lat])], 60);
}

/* The three parts of the page */
const opened = {};  // what each part does when it's shown
function show(name) {
  view = name;
  for (const button of $("tabs").children) {
    if (button.dataset.view === name) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
    $(`${button.dataset.view}-view`).hidden = button.dataset.view !== name;
  }
  say("");
  drawMap();
  opened[name]?.();
}
$("tabs").addEventListener("click", e => { if (e.target.dataset.view) show(e.target.dataset.view); });

call("/api/setup").then(got => {
  setup = got;
  $("say").hidden = !setup.reads;
  $("modes").hidden = !setup.transit;
  const kept = saved("modes");
  if (Array.isArray(kept) && kept.length) modeBoxes().forEach(box => { box.checked = kept.includes(box.value); });
  $("tabs").hidden = !setup.commutes && !setup.drives;
  for (const button of $("tabs").children) if (setup[button.dataset.view] === false) button.hidden = true;
  startMap();
  if (setup.commutes) listen();
}).catch(e => say(e.message, true));
