/* A trip up close: where it's slow, and what to do step by step. A click on either shows that part on the map. */
import { capital, clock, distance, h, icon, kindIcon, line as metroLine, long, openWords, placeName, redraw, wide, busHue } from "./core.js";
import { css, feature, fit, put } from "./map.js";

const SLOW = { moderate: "Slow traffic", heavy: "Heavy traffic", severe: "Hardly moving" };
const MAIN = 400;  // metres: a shorter street isn't told of until every turn is asked for
let seen = null, every = false, unfolded = false;
const total = numbers => numbers.reduce((a, b) => a + b, 0);

/* The part of the way that's being looked at, by what was clicked */
export const looking = () => seen !== null;
export function forgetLook() {
  seen = null;
  put("lit");
}
function look(key, spots) {
  if (!spots.length) return;
  seen = key;
  put("lit", spots.length > 1 ? [feature(spots, { colour: css("--acc") })] : []);
  redraw("trip");
  if (wide.matches) return fit(spots, 16.5);
  dispatchEvent(new CustomEvent("panel", { detail: { size: "mid" } }));  // the map needs some of the screen
  setTimeout(() => fit(spots, 16.5), 260);
}

/* Jams. way.slow: [{ first, last (on the line), level, metres, minutes, street }] */
export const jamAt = (way, one) => way.line[(one.first + one.last) >> 1];
export const lookAtJam = (way, one) => look(`jam-${one.first}`, way.line.slice(one.first, one.last + 1));
export function jams(way) {
  if (!way.line?.length) return null;
  if (!way.slow.length) return h("p", { class: "flow" }, h("i"), "No jams on the way");
  const worst = ["severe", "heavy", "moderate"].find(level => way.slow.some(one => one.level === level));
  return h("section", { class: "jams" },
    h("button", { type: "button", class: "fold", "data-key": "jams", "aria-expanded": String(unfolded), onclick: () => { unfolded = !unfolded; redraw("trip"); } },
      h("i", { class: worst }), h("b", {}, `${way.slow.length} jam${way.slow.length > 1 ? "s" : ""} on the way`), h("span", { class: "tail" }, `+${long(total(way.slow.map(one => one.minutes)))}`), icon("down", 18)),
    unfolded && h("ol", { class: "steps" }, way.slow.map(one => row({ kind: one.level, key: `jam-${one.first}`, words: one.street || "A road without a name",
      note: `${SLOW[one.level]} for ${distance(one.metres)}`, tail: `+${one.minutes} min`, does: () => lookAtJam(way, one) }))));
}

/* { kind: the colour beside it, sign, key, words, note, tail, spots: where it is on the map, does: instead of going there } */
const row = ({ kind, sign, key, words, note, tail, spots, does }) => h("li", {}, h("button", { type: "button", class: "step", "data-key": key, "aria-pressed": String(seen === key), onclick: does || (() => look(key, spots)) },
  h("i", { class: kind }), sign && icon(sign, 18), h("span", { class: "two" }, h("b", {}, words), note && h("small", {}, note)), tail && h("span", { class: "tail" }, tail)));

export function steps(way, ends, names, title) {
  const rows = way.kind === "car" ? drive(way) : legs(way, names[1]), last = way.line?.at(-1);
  rows.push({ kind: "end", sign: "flag", key: "end", words: `Arrive at ${names[1]}`, note: clock(way.arrive_at), spots: [ends[1]] });
  const turns = way.kind === "car" && way.steps.length;
  return h("section", {}, title, h("ol", { class: "steps" }, rows.filter(one => one.spots?.length || last).map(row)),
    turns > 0 && h("button", { type: "button", class: "text", "data-key": "every", onclick: () => { every = !every; redraw("trip"); } }, every ? "Only the main streets" : `Every turn (${turns})`));
}
const turnSign = words => /roundabout/i.test(words) ? "round" : /\bleft\b/i.test(words) ? "left" : /\bright\b/i.test(words) ? "rightward" : "ahead";
const stopRow = (stop, seconds, n) => ({ kind: "stay", sign: kindIcon(stop.kind), key: `stop-${n}`, words: `Stop at ${placeName(stop)}`,
  note: [seconds && long(seconds / 60), stop.kind !== "point" && openWords(stop.open)].filter(Boolean).join(". "), spots: [[stop.lng, stop.lat]] });

/* By car: the streets, or every turn. Then the stop at the end of each leg. */
function drive(way) {
  return way.legs.flatMap((minutes, n) => {
    const own = way.steps.filter(one => one.leg === n), stop = way.stops[n], part = one => way.line.slice(one.first, one.last + 1), note = one => `${distance(one.metres)}, ${long(one.seconds / 60)}`;
    const rows = !own.length ? [{ kind: "car", key: `leg-${n}`, words: stop ? `Drive to ${placeName(stop)}` : "Drive on", note: long(minutes), spots: way.line || [] }]
      : every ? own.map(one => ({ kind: "car", sign: turnSign(one.words), key: `turn-${one.first}-${n}`, words: one.words, note: note(one), spots: part(one) }))
        : streets(own).map(one => ({ kind: "car", key: `street-${one.first}-${n}`, words: one.street || "A road without a name", note: note(one), spots: part(one) }));
    return stop ? [...rows, stopRow(stop, way.stays[n] * 60, n)] : rows;
  });
}
function streets(own) {
  const found = [];
  for (const one of own) {
    const before = found.at(-1);
    if (before?.street === one.street) Object.assign(before, { last: one.last, metres: before.metres + one.metres, seconds: before.seconds + one.seconds });
    else found.push({ ...one });
  }
  const main = found.filter(one => one.metres >= MAIN);
  return main.length ? main : found;
}

/* By anything else: each leg. A wait is told with the ride it's for. */
const either = (names, most) => names.slice(0, most).join(", ").replace(/, ([^,]*)$/, " or $1");
function legs(way, destination) {
  const rows = [];
  let wait = 0, stops = 0, at = null;
  way.legs.forEach((leg, n) => {
    const minutes = long(leg.seconds / 60), key = `leg-${n}`, line = leg.line?.length ? leg.line : leg.kind === "drive" ? way.line || [] : [];
    const add = (kind, words, note, spots = line, sign = null) => rows.push({ kind, sign, key, words, note, spots: spots.length ? spots : at ? [at] : [] });
    if (leg.kind === "wait") { wait = leg.seconds / 60; return; }
    if (leg.kind === "walk") add("walk", `Walk to ${leg.to || destination}`, minutes);
    else if (leg.kind === "drive") add("car", `Drive to ${leg.to || destination}`, minutes);
    else if (leg.kind === "park") add("stay", "Park", `About ${minutes}`, [], "parking");
    else if (leg.kind === "stop") { const stop = way.stops[stops++]; if (stop) rows.push(stopRow(stop, leg.seconds, n)); }
    else {
      const metro = leg.kind === "metro", colour = metro ? metroLine(leg.lines[0]) : `bus ${busHue(leg.lines[0])}`, count = `${leg.stops} stop${leg.stops === 1 ? "" : "s"}`;
      add(colour, metro ? `Metro, ${colour} line to ${leg.to}` : `Bus ${either(leg.lines, 5)} to ${leg.to}`, leg.leave_at ? `Leaves at ${clock(leg.leave_at)}, ${long(wait)} after you get there. ${capital(count)}, ${minutes}`
        : `${metro ? `Towards ${leg.towards}. ` : ""}${capital(count)}, ${minutes}, after a wait of about ${long(wait)}`);
    }
    if (line.length) at = line.at(-1);
  });
  return rows;
}
