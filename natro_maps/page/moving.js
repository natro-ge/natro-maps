/* The buses on the map, as they go. The server says where along its line each one is, every 10 seconds for the
   line that's open and every 30 for all of Rustavi's. In between a bus glides along the line from where it was to where it
   is by the newest word. So it's always a little behind, and never at a place it hasn't been. */
import { $, busHue, call, h, metresBetween, tell } from "./core.js";
import { looks, map, room } from "./map.js";

const still = matchMedia("(prefers-reduced-motion: reduce)");
const FASTEST = 25;  // metres a second: further than that is a jump, not a drive
const OLD = 60, GONE = 300;  // seconds without news after which a bus fades, and goes
const CLOSED = 80;  // metres between a loop's two ends

/* The lines and stops, asked for once. { version, old, lines, stops } */
let known = null, asked = null, near = null;
export function guide(again = false) {
  if (again || !asked) asked = call("/api/buses").then(got => { known = got; near = null; tracks.clear(); return got; }, e => { asked = null; throw e; });
  return asked;
}
/* Tbilisi's lines come without their shapes, as there are too many: each is learnt when it's opened. */
const shapes = new Map();
export function learnt({ id, directions }) {
  for (const one of directions) { shapes.set(`${id} ${one.id}`, one.line); tracks.delete(`${id} ${one.id}`); }
}
export const lineOf = id => known?.lines.find(one => one.id === id);
export const patternOf = (id, pattern) => lineOf(id)?.patterns.find(one => one.id === pattern);
export const cityStops = () => known?.stops || [];
/* Whether the city's own stops cover one of the map's. rustavi: only Rustavi's buses stop there. */
export function cityStop([lng, lat], rustavi) {
  if (!known) return false;
  near ??= new Set(known.stops.flatMap(one => around(one.lng, one.lat)));
  return rustavi || near.has(around(lng, lat)[4]) && known.stops.some(one => metresBetween([one.lng, one.lat], [lng, lat]) < 30);
}
const CELL = 0.0005;
const around = (lng, lat) => [-1, 0, 1].flatMap(a => [-1, 0, 1].map(b => `${Math.floor(lng / CELL) + a} ${Math.floor(lat / CELL) + b}`));

/* A line as points and the metres to each */
const tracks = new Map();
export function unpack(text) {
  const spots = [], here = [0, 0];
  for (let at = 0; at < text.length;) {
    for (const side of [0, 1]) {
      let value = 0, shift = 0, byte;
      do { byte = text.charCodeAt(at++) - 63; value |= (byte & 31) << shift; shift += 5; } while (byte >= 32);
      here[side] += value & 1 ? ~(value >> 1) : value >> 1;
    }
    spots.push([here[1] / 1e5, here[0] / 1e5]);
  }
  return spots;
}
function trackOf(line, pattern) {
  const key = `${line} ${pattern}`, shape = patternOf(line, pattern)?.line || shapes.get(key);
  if (!shape) return null;
  if (!tracks.has(key)) {
    const points = unpack(shape), metres = [0];
    for (let i = 1; i < points.length; i++) metres.push(metres[i - 1] + metresBetween(points[i - 1], points[i]));
    tracks.set(key, { points, metres, long: metres.at(-1), closed: metresBetween(points[0], points.at(-1)) < CLOSED });
  }
  return tracks.get(key);
}
/* at: a point's number and the share of the way to the next one. */
function metresOf({ points, metres }, at) {
  const i = Math.min(Math.floor(at), points.length - 2);
  return metres[i] + (at - i) * (metres[i + 1] - metres[i]);
}
export function placeOn({ points, metres }, at) {
  let low = 0, high = points.length - 2;
  while (low < high) { const middle = (low + high + 1) >> 1; if (metres[middle] <= at) low = middle; else high = middle - 1; }
  const [a, b] = [points[low], points[low + 1]], long = metres[low + 1] - metres[low], share = long ? Math.min((at - metres[low]) / long, 1) : 0;
  return { at: [a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])], turn: Math.atan2((b[0] - a[0]) * Math.cos(a[1] * Math.PI / 180), b[1] - a[1]) * 180 / Math.PI };
}

/* What's looked at: a line's direction, and one of its buses to stay with */
let chosen = null, followed = null, onBus = () => {};
export const whenTapped = does => { onBus = does; };
export function choose(line = null, pattern = null) {
  if (chosen?.line === line && chosen?.pattern === pattern) return;
  chosen = line && { line, pattern };
  if (!line) followed = null;
  watch();
}
export const following = () => followed;
export function follow(key) {
  followed = key;
  tidy();
  const bus = buses.get(key);
  if (bus && map) keepUp(bus, true);
}

/* Asking for them, only while they're shown and the page is seen */
const buses = new Map();  // "line pattern vehicle" -> the bus
const news = { lines: {}, failed: false };
let timer = null, round = 0, fails = 0;
export const busesOf = (line, pattern) => [...buses.values()].filter(one => one.line === line && one.pattern === pattern);
export const busBy = key => buses.get(key);
/* null: not known yet */
export const lineNews = line => news.failed ? { failing: true, buses: [] } : news.lines[line] || null;
export async function watch() {
  clearTimeout(timer);
  const mine = ++round;
  tidy();
  if (!map || document.hidden || !chosen && !looks.fleet) return;
  let again = 5;
  try {
    await guide();
    const got = await call(`/api/buses/live?line=${encodeURIComponent(chosen?.line || "")}&everything=${looks.fleet}`);
    if (mine !== round) return;
    if (got.version !== known.version) await guide(true);
    if (mine !== round) return;
    Object.assign(news, { lines: got.lines, failed: false });
    fails = 0;
    take(got.lines);
    again = got.again;
  } catch {
    if (mine !== round) return;
    news.failed = true;
    again = Math.min(5 * 2 ** fails++, 60);
  }
  tidy();
  dispatchEvent(new Event("buses"));
  timer = setTimeout(watch, again * 1000);
}
document.addEventListener("visibilitychange", watch);
addEventListener("looks", watch);
still.addEventListener("change", () => buses.forEach(bus => { if (bus.glide) { bus.metres = bus.glide.from + bus.glide.gone; bus.glide = null; show(bus); } }));

function take(lines) {
  const now = performance.now();
  for (const [line, told] of Object.entries(lines)) {
    const there = new Set();
    for (const one of told.buses) {
      const key = `${line} ${one.pattern} ${one.id}`;
      there.add(key);
      const bus = buses.get(key) || appear(key, line, one);
      bus.heard = now - told.age * 1000;
      if (bus.stamp === told.stamp) continue;  // the same word as before
      move(bus, one, told.stamp);
    }
    if (told.age !== null) for (const [key, bus] of buses) if (bus.line === line && !there.has(key)) vanish(key);
  }
  step();
}
function appear(key, line, { pattern, id }) {
  const number = lineOf(line)?.number || "", told = patternOf(line, pattern);
  const element = h("button", { type: "button", role: "button", class: `bus ${busHue(number)}`, "aria-label": `Bus ${number}${told ? ` to ${told.town || told.to}` : ""}`, onclick: e => { e.stopPropagation(); onBus(key, line, pattern); } }, h("i"), h("span", {}, number));
  const bus = { key, line, pattern, id, number, element, marker: new mapboxgl.Marker({ element }), metres: null, stamp: null, glide: null };
  buses.set(key, bus);
  return bus;
}
function vanish(key) {
  buses.get(key).marker.remove();
  buses.delete(key);
}
function move(bus, told, stamp) {
  const track = trackOf(bus.line, bus.pattern), goal = told.at === null || !track ? null : metresOf(track, told.at);
  const passed = bus.stamp === null ? Infinity : stamp - bus.stamp;
  let gone = goal === null || bus.metres === null ? NaN : goal - bus.metres;
  if (track?.closed && Math.abs(gone) > track.long / 2) gone -= Math.sign(gone) * track.long;
  // Behind what's shown, too far on, or not heard of for long: it's placed there.
  const glides = !still.matches && passed < 90 && gone >= 0 && gone < passed * FASTEST + 200;
  Object.assign(bus, { told, stamp, glide: glides ? { from: bus.metres, gone, began: performance.now(), lasts: Math.min(Math.max(passed, 10), 40) * 1000 } : null });
  if (!glides) { bus.metres = goal; show(bus); }
}
function show(bus) {
  const track = trackOf(bus.line, bus.pattern), { at, turn } = bus.metres === null || !track ? { at: [bus.told.lng, bus.told.lat], turn: bus.told.heading } : placeOn(track, bus.metres);
  bus.at = at;
  bus.marker.setLngLat(at);
  if (!bus.on) { bus.marker.addTo(map); bus.on = true; }
  bus.element.classList.toggle("lost", turn === null);
  bus.element.style.setProperty("--turn", `${turn ?? 0}deg`);
  if (bus.key === followed) keepUp(bus);
}

/* The gliding: a few pixels a second, so 20 frames of it are plenty. */
let frame = 0, last = 0;
function step(now = performance.now()) {
  cancelAnimationFrame(frame);
  if (now - last >= 48) {
    last = now;
    for (const bus of buses.values()) {
      if (!bus.glide) continue;
      const { from, gone, began, lasts } = bus.glide, share = Math.min((performance.now() - began) / lasts, 1), track = trackOf(bus.line, bus.pattern);
      if (track) bus.metres = from + share * gone;
      if (track?.closed) bus.metres = (bus.metres + track.long) % track.long;
      if (share === 1) bus.glide = null;
      show(bus);
    }
  }
  if ([...buses.values()].some(bus => bus.glide)) frame = requestAnimationFrame(step);
}

/* Who's shown, and how: faded when there's no word of it, away when there's been none for long. */
function tidy() {
  const now = performance.now();
  for (const [key, bus] of buses) {
    const mine = chosen?.line === bus.line && chosen.pattern === bus.pattern, silent = (now - bus.heard) / 1000;
    if (!mine && !looks.fleet || silent > GONE) { vanish(key); continue; }
    bus.element.classList.toggle("old", silent > OLD);
    bus.element.classList.toggle("mine", mine);
    bus.element.classList.toggle("aside", !mine && !!chosen);
    bus.element.classList.toggle("on", key === followed);
  }
}

/* Staying with one, until the map is dragged */
let moving = 0;
function keepUp(bus, now = false) {
  const { left, right, top, bottom } = room(), offset = [(left - right) / 2, (top - bottom) / 2], at = map.project(bus.at), box = map.getContainer();
  const away = Math.hypot(at.x - box.clientWidth / 2 - offset[0], at.y - box.clientHeight / 2 - offset[1]);
  if (!now && (away < 60 || performance.now() < moving)) return;
  moving = performance.now() + 1000;
  map.easeTo({ center: bus.at, offset, duration: still.matches ? 0 : 900, ...(now && { zoom: Math.max(map.getZoom(), 14.5) }) });
}
export function startMoving() {
  if (!map) return;
  const far = () => $("map").classList.toggle("far", map.getZoom() < 11.8);
  map.on("zoom", far);
  far();
  map.on("dragstart", () => {
    if (!followed) return;
    followed = null;
    tidy();
    dispatchEvent(new Event("buses"));
    tell("The map stays here now. The bus goes on.");
  });
  watch();
}
