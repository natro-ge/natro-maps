/* A trip: its two ends, what's on the way, every way there, and how they look on the map. */
import { $, app, call, capital, clock, doing, h, hold, home, icon, kindIcon, kindWords, line as metroLine, long, metresBetween, open, openWords, panel, placeName,
  redraw, redrawBar, short, store, tbilisi, tell, top, under, wide } from "./core.js";
import { asOwn, field, LABELS, own, pointOf, recent } from "./find.js";
import { badge, clear, css, declutter, dot, feature, fit, looks, onTap, pin, put, stick, whereAmI } from "./map.js";
import { share } from "./extras.js";

const MODES = [["car", "car", "Drive"], ["park_ride", "parking", "Park and ride"], ["transit", "metro", "Metro and bus"]];
const JAMS = { moderate: "--jam-1", heavy: "--jam-2", severe: "--jam-3" };
const fresh = () => ({ ends: [null, null], stops: [], order: "any", when: "now", at: "", extra: null });
let trip = fresh();
let answer = null, ways = {}, mode = store.get("mode", "car"), picks = {}, road = 0;
let busy = false, problem = "", asked = 0, stopAsking = null, askedAt = 0, waiting;

/* Words */
export const choiceWords = one => one.place ? one.place.name || one.place
  : `any ${kindWords(one.category)}${one.name ? ` called ${one.name}` : ""}${one.line ? `, ${metroLine(one.line)} line` : ""}`;
export const stopWords = stop => stop.any_of.map(choiceWords).join(" or ");
export function tripWords({ origin, destination, stops }) {
  const via = stops.map(stopWords).join(", ");
  return `${origin ? `${origin.name} to ${destination.name}` : `To ${destination.name}`}${via ? `, ${via}` : ""}`;
}
const sum = numbers => numbers.reduce((a, b) => a + b, 0);

/* The trip as it's kept and shared. An end that's wherever one is stays that. */
const said = (place, real) => ({ ...pointOf(place), name: real && place.real || place.name });
export function plain(real = false) {
  const [from, to] = trip.ends;
  return { origin: !from || from.here ? null : said(from, real), destination: to.here ? { ...said(to), name: "A place on the map" } : said(to, real),
    stops: trip.stops.map(stop => ({ stay_minutes: stop.stay_minutes, any_of: stop.any_of.map(one => one.place?.name ? { place: said(one.place, real) } : one) })),
    order: trip.stops.length > 1 ? trip.order : "any", max_extra_minutes: trip.stops.length ? trip.extra : null };
}
const spotKey = place => place && [place.lat, place.lng];
const key = one => JSON.stringify([spotKey(one.origin), spotKey(one.destination), one.order,
  one.stops.map(stop => [stop.stay_minutes, stop.any_of.map(choice => choice.place ? spotKey(choice.place) : [choice.category, choice.name || "", choice.line || ""])])]);
const kept = () => trip.ends[1] && app.saved.trips.find(one => key(one) === key(plain()));
export function timing() {
  if (trip.when !== "now") return { when: trip.when, at: trip.at };
  const at = current()?.arrive_at, five = 5 * 60000;  // to be there by about when one would be now
  return { when: "arrive_by", at: tbilisi(at ? new Date(Math.ceil(new Date(at) / five) * five) : new Date()) };
}

/* Starting one */
export function openTrip() {
  if (!under("trip")) { trip = fresh(); forget(); }
  begin();
}
async function begin() {
  open("trip");
  if (!trip.ends[0]) await fromHere();
  plan();
}
let finding = false;
async function fromHere() {
  finding = true;
  redrawBar("trip");
  try { const at = await whereAmI(); trip.ends[0] ??= { ...at, name: "My location", here: true }; } catch { /* the field is there to say it */ }
  finding = false;
  redrawBar("trip");
  if (!trip.ends[0] && trip.ends[1] && top().name === "trip") $("bar").querySelector('[data-key="end-0"]')?.focus();
}
export function goTo(place) {
  if (!under("trip")) { trip = fresh(); forget(); }
  trip.ends[1] = place;
  begin();
}
export function startFrom(place) {
  if (!under("trip")) { trip = fresh(); forget(); }
  trip.ends[0] = place;
  begin().then(() => { if (!trip.ends[1]) $("bar").querySelector('[data-key="end-1"]')?.focus(); });
}
export function stopAt(choice) {
  if (!under("trip")) { trip = fresh(); forget(); }
  if (addStop(choice)) begin().then(() => { if (!trip.ends[1]) $("bar").querySelector('[data-key="end-1"]')?.focus(); });
}
function addStop(choice, at = -1) {
  if (at < 0 && trip.stops.length >= 5) { tell("Five stops is the most.", { bad: true }); return false; }
  if (at < 0) trip.stops.push({ any_of: [choice], stay_minutes: 0 }); else trip.stops[at].any_of = [choice];
  return true;
}
export function reopen(one) {
  trip = { ...fresh(), ends: [one.origin ? { ...one.origin } : null, { ...one.destination }], stops: structuredClone(one.stops || []), order: one.order || "any", extra: one.max_extra_minutes ?? null,
    when: one.depart_at ? "depart_at" : one.arrive_by ? "arrive_by" : "now", at: one.depart_at || one.arrive_by || "" };
  forget();
  begin();
}

/* A whole trip in a sentence */
export async function say(text) {
  tell("Reading it", { stay: true });
  const read = await call("/api/read", { text });
  const end = (words, found) => {
    const label = words?.toLowerCase();
    if (label in LABELS) return own(label) ? asOwn(own(label)) : null;
    return found;
  };
  trip = { ...fresh(), order: read.order, extra: read.max_extra_minutes ?? null, when: read.depart_at ? "depart_at" : read.arrive_by ? "arrive_by" : "now", at: (read.depart_at || read.arrive_by || "").slice(0, 16) };
  trip.stops = read.stops.slice(0, 5).map(stop => ({ ...stop, any_of: stop.any_of.map(one => typeof one.place === "string" && own(one.place.toLowerCase()) ? { place: asOwn(own(one.place.toLowerCase())) } : one) }));
  trip.ends = [end(read.origin, read.places.origin), end(read.destination, read.places.destination)];
  if (read.modes.length && !read.modes.includes(mode)) mode = read.modes[0];
  forget();
  const here = !read.origin || /^(here|my location)$/i.test(read.origin), lost = [!here && !trip.ends[0] && read.origin, !trip.ends[1] && read.destination];
  if (here) await begin(); else { open("trip"); plan(); }
  $("told").replaceChildren();
  const missing = lost.findIndex(Boolean);
  if (missing < 0) return trip.ends[1] || $("bar").querySelector('[data-key="end-1"]').focus();
  const input = $("bar").querySelector(`[data-key="end-${missing}"]`);
  input.focus();
  input.value = lost[missing];
  input.dispatchEvent(new Event("input"));
  tell(lost[missing].toLowerCase() in LABELS ? `Say where ${lost[missing].toLowerCase()} is.` : `"${lost[missing]}" isn't a name I know. Pick the place.`);
}

/* Asking */
function forget() {
  stopAsking?.abort();
  asked++;
  answer = null;
  ways = {};
  picks = {};
  road = 0;
  busy = false;
  problem = "";
  paint();
}
export const later = () => { clearTimeout(waiting); waiting = setTimeout(plan, 600); };
export async function plan() {
  clearTimeout(waiting);
  redrawBar("trip");
  const [from, to] = trip.ends;
  if (!from || !to) { answer = null; ways = {}; paint(); return redraw("trip"); }
  const mine = ++asked;
  stopAsking?.abort();
  stopAsking = new AbortController();
  busy = true;
  problem = "";
  redrawTabs();
  redraw("trip");
  const { origin, destination, stops, order, max_extra_minutes } = plain();
  const body = { origin: origin || said(from), destination, stops, order, modes: app.setup.transit ? MODES.map(([one]) => one) : ["car"] };
  if (trip.when !== "now") body[trip.when] = trip.at;
  if (stops.length && max_extra_minutes !== null) body.max_extra_minutes = max_extra_minutes;
  try {
    const got = await call("/api/route", body, { signal: stopAsking.signal });
    if (mine !== asked) return;
    answer = got;
    askedAt = Date.now();
    ways = compared(got);
    picks = {};
    road = 0;
    if (!ways[mode]?.length) mode = MODES.map(([one]) => one).find(one => ways[one]?.length) || mode;
    recent.add({ trip: plain() });
  } catch (e) {
    if (mine !== asked || e.name === "AbortError") return;
    answer = null;
    ways = {};
    problem = e.message;
  }
  busy = false;
  redrawTabs();
  redraw("trip");
  paint();
  show();
  more();
}
/* What's said of now is old after a while. */
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && top().name === "trip" && answer && trip.when === "now" && Date.now() - askedAt > 5 * 60000) plan();
});

/* Every way there in one shape, by how one goes */
function compared({ options, ways: others }) {
  const found = { car: [], park_ride: [], transit: [] };
  found.car = options.map(option => {
    const stay = sum(option.stays), minutes = sum(option.legs) + stay, facts = [];
    if (option.extra_minutes) facts.push(`${option.extra_minutes} min more than going straight there`);
    else if (option.stops.length && option.extra_minutes !== null) facts.push("No longer than going straight there");
    if (stay) facts.push(`${option.drive_minutes} min driving and ${stay} min at the stops`);
    return { ...option, kind: "car", minutes, stay, facts, late: option.usual_minutes === null ? null : option.drive_minutes - option.usual_minutes };
  });
  for (const way of others) {
    const rides = way.legs.filter(leg => leg.kind === "metro" || leg.kind === "bus"), parked = way.legs.find(leg => leg.kind === "park"), facts = [];
    if (parked) facts.push(`${way.drive_minutes} min driving`);
    if (way.walk_minutes) facts.push(`${way.walk_minutes} min on foot`);
    if (rides.length > 1) facts.push(`${rides.length - 1} change${rides.length > 2 ? "s" : ""}`);
    if (way.estimated) facts.push("times are estimates");
    const names = rides.map(leg => leg.kind === "bus" ? `bus ${either(leg.lines, 2)}` : "metro").filter((one, i, all) => one !== all[i - 1]).join(", then ");
    found[way.kind === "park_ride" ? "park_ride" : "transit"].push({ ...way, minutes: sum(way.legs.map(leg => leg.seconds)) / 60, stay: 0, facts, late: null,
      title: parked ? `Park at ${parked.from}` : capital(names) || "Walk" });
  }
  for (const one of Object.values(found)) one.sort((a, b) => a.minutes - b.minutes);
  return found;
}
const either = (names, most) => names.slice(0, most).join(", ").replace(/, ([^,]*)$/, " or $1");
const chosen = () => ways[mode]?.[picks[mode] || 0] || null;
const moved = (iso, minutes) => tbilisi(new Date(new Date(iso).getTime() + minutes * 60000));

/* The way that's shown: the chosen one, or the same by another road */
function current() {
  const way = chosen(), other = road && way?.roads?.[road - 1];
  if (!other) return way;
  const minutes = other.minutes + way.stay, arrives = trip.when === "arrive_by";
  return { ...way, ...other, minutes, leave_at: arrives ? moved(way.arrive_at, -minutes) : way.leave_at, arrive_at: arrives ? way.arrive_at : moved(way.leave_at, minutes),
    facts: [`${Math.abs(Math.round(minutes - way.minutes))} min ${minutes < way.minutes ? "less" : "more"} than the first road`], late: null, map: through(way, other) };
}

/* Other roads for the chosen drive, and the times to leave: asked for after the answer, as they're extras */
async function more() {
  const way = chosen();
  if (!way || way.kind !== "car" || way.times || way.asking || !answer) return;
  way.asking = true;
  const from = answer.ends[0], to = answer.ends[1], spots = [...way.stops.map(one => [one.lng, one.lat])];
  try {
    const got = await call("/api/drive", { points: [from, ...spots, to].map(([lng, lat]) => ({ lat, lng })), stay_minutes: way.stay,
      ...(trip.when !== "now" && { leave_at: way.leave_at }), ...(trip.when === "arrive_by" && { arrive_by: way.arrive_at }) });
    way.times = got.times;
    way.roads = got.others.map(one => ({ ...one, minutes: one.seconds / 60, apart: way.line.length ? apart(one.line, way.line) : null }))
      .filter((one, i, all) => one.apart?.metres > 350 && all.findIndex(other => apart(other.line, one.line).metres < 350) === i).slice(0, 2);
  } catch { way.times = []; way.roads = []; }
  if (way !== chosen()) return;
  redraw("trip");
  paint();
}
const thin = (line, most) => line.length <= most ? line : Array.from({ length: most }, (_, i) => line[Math.round(i * (line.length - 1) / (most - 1))]);
/* Where a road is furthest from another one */
function apart(line, other) {
  const ref = thin(other, 160);
  let best = { metres: 0, at: line[0], share: 0 };
  thin(line, 60).forEach((at, i, all) => {
    const metres = Math.min(...ref.map(one => metresBetween(at, one)));
    if (metres > best.metres) best = { metres, at, share: i / all.length };
  });
  return best;
}
/* Google Maps takes the same road when it's told to pass its furthest point. */
function through(way, other) {
  const url = new URL(way.map), near = at => { let best = 0, least = Infinity; other.line.forEach((one, i) => { const m = metresBetween(one, at); if (m < least) { least = m; best = i; } }); return best; };
  const via = near(other.apart.at), stops = way.stops.map(one => [near([one.lng, one.lat]), `${one.lat.toFixed(6)},${one.lng.toFixed(6)}`]);
  url.searchParams.set("waypoints", [...stops, [via, `${other.apart.at[1].toFixed(6)},${other.apart.at[0].toFixed(6)}`]].sort((a, b) => a[0] - b[0]).map(one => one[1]).join("|"));
  return url.href;
}

/* The fields */
function bar() {
  const [from, to] = trip.ends;
  const end = (i, words, want) => h("div", { class: "field" }, h("span", { class: "mark" }, h("i", { class: i ? "end" : "start" })),
    field(want, place => { trip.ends[i] = place; plan(); }, () => trip.ends[i]?.name || "", { "data-key": `end-${i}`, "aria-label": words, placeholder: i === 0 && finding ? "Finding where you are" : words }));
  const stop = (one, i) => h("div", { class: "field" }, h("span", { class: "mark go" }, icon(one.any_of[0].place ? kindIcon(one.any_of[0].place.kind) : kindIcon(one.any_of[0].category), 18)),
    field("stop", choice => { addStop(choice, i); plan(); }, () => capital(stopWords(one)), { "data-key": `stop-${i}`, "aria-label": `Stop ${i + 1}` }),
    h("label", { class: "stay", title: "How long you stay" }, h("span", { class: "unseen" }, `Minutes at stop ${i + 1}`),
      h("select", { "data-key": `stay-${i}`, onchange: e => { one.stay_minutes = Number(e.target.value); later(); } }, [...new Set([0, 5, 10, 15, 20, 30, 45, 60, 90, 120, one.stay_minutes])].sort((a, b) => a - b)
        .map(minutes => h("option", { value: String(minutes), selected: minutes === one.stay_minutes }, minutes ? long(minutes) : "No stay")))),
    h("button", { type: "button", class: "plain-icon small", "aria-label": `Remove stop: ${stopWords(one)}`, onclick: () => { trip.stops.splice(i, 1); plan(); } }, icon("close", 16)));
  return [wide.matches && tabs(), h("div", { class: "fields" }, h("div", { class: "lines" }, end(0, "From", "start"), trip.stops.map(stop), adding && h("div", { class: "field" }, h("span", { class: "mark go" }, icon("plus", 18)),
      field("stop", choice => { adding = false; if (addStop(choice)) plan(); }, () => "", { "data-key": "add", "aria-label": "Stop at", placeholder: "Pharmacy, fuel, or a place" })), end(1, "To", "end"),
    wide.matches && !adding && trip.stops.length < 5 && h("button", { type: "button", class: "add", "data-key": "adder", onclick: add }, h("span", { class: "mark" }, icon("plus", 18)), "Add a stop")),
    h("div", { class: "beside" }, h("button", { type: "button", class: "plain-icon", "aria-label": "Close the trip", title: "Close", onclick: home }, icon("close")),
      h("button", { type: "button", class: "plain-icon", "data-key": "swap", "aria-label": "Swap start and end", title: "Swap", onclick: () => { trip.ends.reverse(); trip.stops.reverse(); plan(); } }, icon("swap"))))];
}
let adding = false;
function add() {
  hold(false);
  adding = true;
  redrawBar("trip");
  const input = $("bar").querySelector('[data-key="add"]');
  input.addEventListener("blur", () => setTimeout(() => { if (adding && document.activeElement !== input) { adding = false; redrawBar("trip"); } }, 150));
  input.focus();
}

/* What's under them */
function tabs() {
  return h("div", { class: "modes", role: "group", "aria-label": "Ways to go" }, MODES.filter(([one]) => one === "car" || app.setup.transit).map(([one, sign, words]) => {
    const best = one === mode ? current() : ways[one]?.[picks[one] || 0], none = answer && !best;
    return h("button", { type: "button", "data-key": `mode-${one}`, "aria-pressed": String(one === mode), disabled: none, onclick: () => take(one) },
      h("b", {}, icon(sign, 18), best ? short(best.minutes) : none ? "None" : busy ? h("span", { class: "bone" }) : "-"), h("small", {}, words));
  }));
}
/* On a wide screen they're in the bar, over the fields: those stay as they are. */
function redrawTabs() {
  if (wide.matches && top().name === "trip") $("bar").querySelector(".modes")?.replaceWith(tabs());
}
export function take(to, pick = null) {
  const same = to === mode;
  mode = to;
  store.set("mode", to);
  road = 0;
  if (pick !== null) picks[to] = pick;
  refresh();
  if (!same) show();
  more();
}
const refresh = () => { redrawTabs(); redraw("trip"); paint(); };
const select = (name, value, options, does, label) => h("label", { class: "pill" }, h("span", { class: "unseen" }, label), h("select", { "data-key": name, onchange: e => does(e.target.value) },
  options.map(([one, words]) => h("option", { value: String(one), selected: String(one) === String(value) }, words))), icon("down", 16));

function pills() {
  const extras = [...new Set([5, 10, 15, 20, 30, ...(trip.extra === null ? [] : [trip.extra])])].sort((a, b) => a - b);
  return h("div", { class: "pills" }, !wide.matches && !adding && trip.stops.length < 5 && h("button", { type: "button", class: "pill", "data-key": "adder", onclick: add }, icon("plus", 16), "Add a stop"),
    select("when", trip.when, [["now", "Leave now"], ["depart_at", "Leave at"], ["arrive_by", "Arrive by"]], to => {
      if (to !== "now") trip.at = (to === "arrive_by" ? current()?.arrive_at : current()?.leave_at)?.slice(0, 16) || trip.at || tbilisi();
      trip.when = to;
      plan();
    }, "When"),
    trip.when !== "now" && h("input", { class: "pill", type: "datetime-local", "data-key": "at", value: trip.at, "aria-label": "Day and time", onchange: e => { if (e.target.value) { trip.at = e.target.value; plan(); } } }),
    trip.stops.length > 0 && select("extra", trip.extra ?? "", [["", "Any extra time"], ...extras.map(one => [one, `Up to ${one} min extra`])], to => { trip.extra = to === "" ? null : Number(to); plan(); }, "The most the stops may add"),
    trip.stops.length > 1 && h("button", { type: "button", class: "pill", "data-key": "order", "aria-pressed": String(trip.order === "fixed"), onclick: () => { trip.order = trip.order === "fixed" ? "any" : "fixed"; plan(); } }, "Keep this order"));
}

function draw() {
  const way = answer && current(), small = !wide.matches;
  if (!trip.ends[0] || !trip.ends[1]) return [h("div", { class: "words" }, h("p", { class: "soft" }, trip.ends[1] ? "Say where you start." : "Say where you're going, or press and hold the map there."))];
  if (problem) return [small && tabs(), pills(), h("div", { class: "words" }, h("p", { class: "wrong" }, problem), h("button", { type: "button", class: "side", onclick: plan }, "Try again"))];
  if (!way) return [small && tabs(), pills(), h("div", { class: "bones", role: "status", "aria-label": "Checking the roads" }, h("span", { class: "bone big" }), h("span", { class: "bone" }), h("span", { class: "bone tall" }), h("span", { class: "bone tall" }))];
  const notes = [];
  if (mode === "car" && answer.traffic === "none") notes.push("Driving times are for empty roads: traffic isn't counted.");
  if (mode === "car" && answer.traffic === "predicted") notes.push("Arrival goes by past traffic, not by what's on the road now.");
  if (mode === "car" && answer.traffic !== "none" && !answer.sure) notes.push("A slightly quicker drive may exist: the limit on traffic checks was reached.");
  const facts = way.facts.join(", "), acts = actions(way);
  const result = h("div", { class: "result" }, h("div", {}, h("strong", {}, long(way.minutes)), h("span", { class: "times" }, `${clock(way.leave_at)} to ${clock(way.arrive_at)}`)),
    h("p", { class: "soft" }, facts && `${capital(facts)}${way.late === null ? "" : ". "}`, way.late !== null && h("span", { class: way.late > 2 ? "bad" : "" }, way.late ? `${long(Math.abs(way.late))} ${way.late > 0 ? "slower" : "quicker"} than usual` : "As long as usual")));
  return h("div", { class: `trip${busy ? " old" : ""}`, "aria-busy": String(busy) }, small && tabs(), !small && pills(), result, small && acts, small && pills(),
    mode === "car" ? [stops(way), roads(), leaving()] : [others(), steps(way)], notes.map(one => h("p", { class: "tip" }, one)), !small && acts);
}

const pickRow = (props, title, note, tail) => h("button", { type: "button", class: "pick", ...props }, h("i"), h("span", { class: "two" }, h("b", {}, title), note && h("small", {}, note)), h("span", { class: "tail" }, tail));
const extra = minutes => minutes ? `+${minutes} min` : "No extra";
function stops() {
  const cars = ways.car, first = trip.stops[0]?.any_of;
  if (!cars[0]?.stops.length) return null;
  const title = trip.stops.length === 1 && first.length === 1 && first[0].category ? `Which ${kindWords(first[0].category)}` : cars.length > 1 ? "Which way" : "On the way";
  return h("section", {}, h("h2", {}, title), cars.map((one, i) => pickRow({ "data-key": `car-${i}`, "aria-pressed": String(i === (picks.car || 0)), onclick: () => take("car", i) },
    one.stops.map(placeName).join(", then "), one.stops.map(stop => stop.kind === "point" ? "" : (one.stops.length > 1 && stop.open ? `${placeName(stop)}: ` : "") + openWords(stop.open)).filter((words, n, all) => words && all.indexOf(words) === n).join(". "), extra(one.extra_minutes))),
    answer.shut.map(one => pickRow({ disabled: true }, placeName(one), openWords(one.open), "Closed")));
}
function roads() {
  const way = chosen();
  if (!way.roads?.length) return null;
  const row = (i, minutes) => pickRow({ "data-key": `road-${i}`, "aria-pressed": String(i === road), onclick: () => { road = i; refresh(); } }, i ? `Another road` : "The first road",
    i ? difference(minutes - way.minutes) : "The quickest found", short(minutes));
  return h("section", {}, h("h2", {}, "Which road"), row(0, way.minutes), way.roads.map((one, i) => row(i + 1, one.minutes + way.stay)));
}
const difference = minutes => Math.round(minutes) ? `${Math.abs(Math.round(minutes))} min ${minutes > 0 ? "longer" : "shorter"}` : "Just as long";

/* When to leave: a bar for each quarter of an hour, as tall as the drive is long */
function leaving() {
  const way = chosen(), times = way.times;
  if (!times) return h("div", { class: "bones" }, h("span", { class: "bone tall" }));
  if (times.length < 3) return null;
  const most = Math.max(...times.map(one => one.minutes)), at = way.leave_at.slice(0, 16);
  const now = Math.max(0, trip.when === "now" ? times.findIndex(one => one.now) : times.reduce((best, one, i) => Math.abs(new Date(one.at) - new Date(way.leave_at)) < Math.abs(new Date(times[best].at) - new Date(way.leave_at)) ? i : best, 0));
  const good = times.filter(one => !one.late), best = good.reduce((a, b) => b.minutes < a.minutes ? b : a, good[0] || times[now]), worst = times.reduce((a, b) => b.minutes > a.minutes ? b : a);
  const saves = times[now].minutes - best.minutes;
  return h("section", {}, h("h2", {}, "When to leave"), h("div", { class: "bars", role: "group", "aria-label": "Minutes of driving by when you leave" }, times.map((one, i) => {
    const words = `Leave ${one.now ? "now" : `at ${clock(one.at)}`}: ${long(one.minutes)}${one.late ? ", too late" : ""}`;
    return h("button", { type: "button", "data-key": `bar-${i}`, title: words, "aria-label": words, "aria-pressed": String(i === now), class: one.late ? "late" : "",
      onclick: () => { trip.when = one.now ? "now" : "depart_at"; trip.at = one.now ? "" : one.at.slice(0, 16); plan(); } },
      h("em", {}, String(one.minutes)), h("i", { style: { height: `${Math.round(44 * one.minutes / most)}px` } }), h("span", {}, one.now ? "Now" : i % 2 === (times[0].now ? 1 : 0) ? clock(one.at) : ""));
  })), h("p", { class: "soft" }, saves > 2 ? `Leave at ${clock(best.at)} instead and drive ${saves} min less.` : worst.minutes - times[now].minutes > 4 ? `A good time to leave. At ${clock(worst.at)} it takes ${long(worst.minutes)}.` : "It takes about as long whenever you leave."));
}

function others() {
  const list = ways[mode];
  return list.length > 1 && h("section", {}, h("h2", {}, mode === "park_ride" ? "Where to park" : "Which way"), list.map((one, i) => pickRow({ "data-key": `${mode}-${i}`, "aria-pressed": String(i === (picks[mode] || 0)), onclick: () => take(mode, i) },
    one.title, `There at ${clock(one.arrive_at)}`, short(one.minutes))));
}
/* What to do, step by step. A wait is told with the ride it's for. */
function steps(way) {
  const list = [], step = (kind, words, note) => list.push(h("li", {}, h("i", { class: kind }), h("span", { class: "two" }, h("b", {}, words), note && h("small", {}, note))));
  let wait = 0;
  for (const leg of way.legs) {
    const minutes = long(leg.seconds / 60), count = `${leg.stops} stop${leg.stops === 1 ? "" : "s"}`;
    if (leg.kind === "wait") { wait = leg.seconds / 60; continue; }
    if (leg.kind === "walk") step("walk", `Walk to ${leg.to || answer.destination}`, minutes);
    else if (leg.kind === "drive") step("car", `Drive to ${leg.to || answer.destination}`, minutes);
    else if (leg.kind === "park") step("stay", "Park", `About ${minutes}`);
    else if (leg.kind === "stop") { const at = way.stops.find(one => one.name === leg.to); step("stay", `Stop at ${at ? placeName(at) : leg.to}`, [leg.seconds && minutes, at && at.kind !== "point" && openWords(at.open)].filter(Boolean).join(". ")); }
    else {
      const metro = leg.kind === "metro", colour = metro ? metroLine(leg.lines[0]) : "bus";
      step(colour, metro ? `Metro, ${colour} line to ${leg.to}` : `Bus ${either(leg.lines, 5)} to ${leg.to}`, `${metro ? `Towards ${leg.towards}. ` : ""}${count}, ${minutes}, after a wait of about ${long(wait)}`);
    }
  }
  return h("section", {}, h("h2", {}, "Step by step"), h("ol", { class: "steps" }, list));
}

function actions(way) {
  const words = { car: "Drive in Google Maps", park_ride: "Drive to the station", transit: "See it in Google Maps", walk: "Walk in Google Maps" }[way.kind], is = kept();
  const watched = app.commutes.some(one => one.trip.origin && key(one.trip) === key(plain()));
  return h("div", { class: "acts" }, h("a", { class: "main", "data-key": "main", href: way.map, target: "_blank", rel: "noopener", title: way.kind === "park_ride" ? "Opens Google Maps" : null }, words),
    app.setup.commutes && h("button", { type: "button", class: "quiet", "data-key": "bell", "aria-pressed": String(watched), "aria-label": "Warn me when this trip is slow", title: "Warn me when it's slow", onclick: () => open("warn", { trip: plain(), from: said(trip.ends[0]), ...timing() }) }, icon("bell")),
    app.setup.saves && h("button", { type: "button", class: "quiet", "data-key": "star", "aria-pressed": String(!!is), "aria-label": is ? "Saved. Remove this trip" : "Save this trip", title: is ? "Saved" : "Save", onclick: doing(async () => {
      app.saved = is ? await call(`/api/saved/${is.id}`, null, { method: "DELETE" }) : await call("/api/saved/trips", { ...plain(), name: tripWords(plain()).slice(0, 200) });
      tell(is ? "The trip isn't saved any more." : "Trip saved.");
      redraw("trip");
    }) }, icon("star")),
    h("button", { type: "button", class: "quiet", "aria-label": "Share this trip", title: "Share", onclick: doing(() => share({ trip: { ...plain(true), ...(trip.when !== "now" && { [trip.when]: trip.at }) } }, tripWords(plain()))) }, icon("share")));
}

panel("trip", { draw, bar, enter: () => { paint(); }, gone: () => { adding = false; trip = fresh(); forget(); } });

/* On the map */
function linesOf(way, picked, takes = "") {
  const found = [], shade = css("--case"), grey = css("--alt");
  const add = (coordinates, kind, colour) => found.push(feature(coordinates, { kind, colour: picked ? colour : grey, case: shade, take: takes }));
  if (way.line?.length) {
    let last = null;  // neighbours with the same jam are one line
    for (let i = 1; i < way.line.length; i++) {
      const colour = css(picked && JAMS[way.jams[i - 1]] || "--route");
      if (!last || last.colour !== colour) { last = { colour, points: [way.line[i - 1]] }; found.push(last); }
      last.points.push(way.line[i]);
    }
    for (let i = 0; i < found.length; i++) found[i] = feature(found[i].points, { kind: "drive", colour: picked ? found[i].colour : grey, case: shade, take: takes });
  }
  if (way.kind !== "car") for (const leg of way.legs) {
    if (leg.line.length < 2) continue;
    if (leg.kind === "walk") add(leg.line, "walk", looks.sat ? "#ffffff" : css("--ink"));
    else add(leg.line, leg.kind, css(leg.kind === "metro" ? `--${metroLine(leg.lines[0])}` : leg.kind === "bus" ? "--bus" : "--route"));
  }
  return found;
}
const path = way => way.line?.length ? way.line.concat(way.kind === "car" ? [] : way.legs.flatMap(leg => leg.line)) : (way.legs || []).flatMap(leg => leg.line || []);

/* A tag's spot: on its own road, clear of the other ones and of the other tags. dot: metres in a pixel, about. */
const covers = (a, b, dot) => Math.abs(a[0] - b[0]) * 83000 / dot < 96 && Math.abs(a[1] - b[1]) * 111000 / dot < 42;
function spot(way, others, taken, dot) {
  const ref = others.flatMap(one => thin(path(one), 90)), mine = thin(path(way), 110).slice(8, -8);
  let best = mine[mine.length >> 1], most = -1;
  for (const at of mine) {
    const from = all => Math.min(...all.map(one => metresBetween(at, one))) / dot;
    const free = from(ref), room = from(taken);
    // First where it's the only one there, then with room around the tag.
    const good = Math.min(free, 8) * 25 + Math.min(free, 40) * 2 + Math.min(room, 130) - (taken.some(one => covers(one, at, dot)) ? 400 : 0);
    if (good > most) { most = good; best = at; }
  }
  return best;
}
function tag(at, sign, words, label, does, looksLike = "") {
  stick("trip", h("button", { type: "button", class: `tag ${looksLike}`, "aria-label": label, disabled: !does, onclick: e => { e.stopPropagation(); does?.(); } }, sign && icon(sign, 17), words), at);
}
export function paint() {
  clear("trip");
  const way = answer && current();
  if (!way) { put("chosen"); put("others"); if (trip.ends[0]) dot("trip", [trip.ends[0].lng, trip.ends[0].lat], trip.ends[0].name); if (trip.ends[1]) pin("trip", [trip.ends[1].lng, trip.ends[1].lat], trip.ends[1].name); return; }
  const first = chosen(), greys = [];
  if (mode === "car") [first, ...(first.roads || [])].forEach((one, i) => { if (i !== road) greys.push({ way: { ...one, kind: "car" }, minutes: one.minutes + (i ? first.stay : 0), sign: "car", take: `road:${i}`, words: "another road" }); });
  for (const [one, sign, words] of MODES) if (one !== mode && ways[one]?.length) greys.push({ way: ways[one][picks[one] || 0], minutes: ways[one][picks[one] || 0].minutes, sign, take: `mode:${one}`, words });
  put("others", greys.flatMap(one => linesOf(one.way, false, one.take)));
  put("chosen", linesOf(way, true));

  const all = [way, ...greys.map(one => one.way)].flatMap(one => thin(path(one), 60)), side = i => all.reduce((most, one) => Math.max(most, one[i]), -999) - all.reduce((least, one) => Math.min(least, one[i]), 999);
  const metres = Math.max(side(0) * 83000 / Math.max(240, innerWidth - (wide.matches ? 560 : 90)), side(1) * 111000 / Math.max(240, innerHeight - (wide.matches ? 140 : 480)), 1);
  const taken = [answer.ends[0], answer.ends[1], ...way.stops.map(one => [one.lng, one.lat])];
  const place = (one, but) => { const at = spot(one, but, taken, metres); taken.push(at); return at; };
  if (path(way).length) tag(place(way, greys.map(one => one.way)), MODES.find(([one]) => one === mode)[1], short(way.minutes), `Chosen: ${long(way.minutes)}`, null, "on");
  for (const one of greys) if (path(one.way).length) tag(place(one.way, [way, ...greys.filter(other => other !== one).map(other => other.way)]), one.sign, short(one.minutes), `${capital(one.words)}, ${long(one.minutes)}. Take it`, () => takeIt(one.take));

  if (mode === "car") {
    const here = new Set(first.stops.map(one => `${one.lat},${one.lng}`));
    ways.car.forEach((one, i) => {
      const differs = one.stops.filter(stop => !here.has(`${stop.lat},${stop.lng}`));
      if (i === (picks.car || 0) || differs.length !== 1) return;
      here.add(`${differs[0].lat},${differs[0].lng}`);
      tag([differs[0].lng, differs[0].lat], "", `+${one.extra_minutes || 0} min`, `Stop at ${placeName(differs[0])} instead: ${extra(one.extra_minutes)}`, () => take("car", i), "small");
    });
    for (const one of answer.shut) tag([one.lng, one.lat], "", "Closed", `${placeName(one)}: ${openWords(one.open)}`, null, "small shut");
  }
  for (const one of way.stops) badge("trip", [one.lng, one.lat], kindIcon(one.kind), placeName(one));
  if (way.kind === "park_ride") {
    const n = way.legs.findIndex(leg => leg.kind === "park"), next = way.legs.slice(n).find(leg => leg.line?.length);
    if (next) badge("trip", next.line[0], "parking", `Park at ${way.legs[n].from}`);
  }
  dot("trip", answer.ends[0], answer.origin);
  pin("trip", answer.ends[1], answer.destination);
  declutter();
}
function takeIt(what) {
  const [kind, which] = what.split(":");
  if (kind === "mode") return take(which);
  road = Number(which);
  refresh();
}
onTap((at, what) => {
  if (what?.layer !== "others" || !what.take || !under("trip")) return false;
  takeIt(what.take);
  return true;
}, true);
/* All of the way, clear of the panels */
export function show() {
  const way = answer && current();
  if (way && top().name === "trip") fit([...answer.ends, ...path(way), ...way.stops.map(one => [one.lng, one.lat])]);
}
addEventListener("paint", () => { if (under("trip")) paint(); });
addEventListener("looks", () => { if (under("trip")) paint(); });
wide.addEventListener("change", () => { redrawBar(); redraw(); });
