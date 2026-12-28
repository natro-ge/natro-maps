/* The metro's trains, where they'd be by the timetable. Nothing says where they really are, so they're drawn hollow, and
   the page works out each one's place by itself: the server is asked about once an hour. */
import { call, h, line as colourOf, metresBetween, tell } from "./core.js";
import { looks, map } from "./map.js";
import { placeOn } from "./moving.js";

const still = matchMedia("(prefers-reduced-motion: reduce)");
const clock = seconds => new Date(seconds * 1000).toLocaleTimeString("en-GB", { timeZone: "Asia/Tbilisi", hour: "2-digit", minute: "2-digit" });
let told = null, ahead = 0, until = 0, asking = null;  // ahead: the server's clock against this one, in seconds
const here = () => Date.now() / 1000 + ahead;

export function bringTrains() {
  return asking ??= call("/api/metro").then(got => {
    for (const one of got.lines) {
      const metres = [0];
      for (let i = 1; i < one.line.length; i++) metres.push(metres[i - 1] + metresBetween(one.line[i - 1], one.line[i]));
      one.track = { points: one.line, metres };
      one.at = one.along.map(share => share * metres.at(-1));
    }
    ahead = got.now - Date.now() / 1000;
    told = got.lines;
    until = here() + got.again;
  }).finally(() => { asking = null; });
}

const trains = new Map();  // "line departure" -> { element, marker }
function appear(key, one, left) {
  const colour = colourOf(one.name);
  const say = () => {
    const next = one.ride.findIndex(at => left + at > here()), stop = next < 0 ? one.ride.length - 1 : next;
    tell(`${colour[0].toUpperCase()}${colour.slice(1)} line to ${one.towards}. ${one.guessed ? "A guess, as only the other way has a timetable" : "By the timetable, not live"}: ${one.stations[stop]} at ${clock(left + one.ride[stop])}.`);
  };
  const element = h("button", { type: "button", class: `bus train ${colour}`, "aria-label": `Metro train to ${one.towards}, by the timetable`, onclick: e => { e.stopPropagation(); say(); } }, h("i"), h("span", {}, "M"));
  const train = { element, marker: new mapboxgl.Marker({ element }), on: false };
  trains.set(key, train);
  return train;
}
function place() {
  const now = here(), there = new Set();
  for (const one of told) for (const left of one.leaves) {
    const gone = now - left;
    if (gone < 0 || gone >= one.ride.at(-1)) continue;
    const next = one.ride.findIndex(at => at > gone), share = (gone - one.ride[next - 1]) / (one.ride[next] - one.ride[next - 1]);
    const { at, turn } = placeOn(one.track, one.at[next - 1] + share * (one.at[next] - one.at[next - 1])), key = `${one.id} ${left}`;
    const train = trains.get(key) || appear(key, one, left);
    there.add(key);
    train.marker.setLngLat(at);
    if (!train.on) { train.marker.addTo(map); train.on = true; }
    train.element.style.setProperty("--turn", `${turn}deg`);
  }
  for (const [key, { marker }] of trains) if (!there.has(key)) { marker.remove(); trains.delete(key); }
}

let timer = null;
function go() {
  clearTimeout(timer);
  if (!map || !looks.trains || !told) { trains.forEach(({ marker }) => marker.remove()); trains.clear(); return; }
  if (document.hidden) return;
  if (here() > until) { until = here() + 60; bringTrains().catch(() => {}); }  // what's there lasts half an hour more
  place();
  timer = setTimeout(go, still.matches ? 5000 : map.getZoom() > 14 ? 50 : 200);  // far away they move less than a pixel
}
addEventListener("looks", go);
document.addEventListener("visibilitychange", go);
