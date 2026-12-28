/* The rest: the map's layers, measuring, warnings about a trip, recorded drives, heads-ups and sharing. */
import { $, app, call, clock, close, distance, doing, h, icon, into, long, menu, metresBetween, open, panel, redraw, store, tell, top, wide, busColour } from "./core.js";
import { head } from "./places.js";
import { clear, css, feature, fit, look, looks, onTap, put, stick } from "./map.js";
import { reopen, stopWords } from "./trip.js";
import { cityStop, guide } from "./moving.js";
import { bringTrains } from "./trains.js";

/* Sharing: the place or the trip is in the link itself, nothing is kept for it. */
const packed = what => btoa(String.fromCharCode(...new TextEncoder().encode(JSON.stringify(what)))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
export const unpacked = text => JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), one => one.charCodeAt(0))));
export async function share(what, title) {
  const [kind] = Object.keys(what), url = `${location.origin}/?${kind}=${packed(what[kind])}`;
  if (navigator.share && matchMedia("(pointer: coarse)").matches) {
    try { await navigator.share({ title, url }); } catch (e) { if (e.name !== "AbortError") throw new Error("Sharing didn't work here."); }
    return;
  }
  try { await navigator.clipboard.writeText(url); } catch { throw new Error("The link couldn't be copied. Allow the clipboard for this page."); }
  tell(what.trip && !what.trip.origin ? "Link copied. It starts from wherever the person who opens it is." : "Link copied. Whoever opens it signs in with Google first.");
}

/* What's on the map */
const token = () => app.setup.map_token;
const picture = sat => `https://api.mapbox.com/styles/v1/mapbox/${sat ? "satellite-v9" : theme.dark ? "navigation-night-v1" : "streets-v12"}/static/44.7995,41.6935,12.5/120x80@2x?attribution=false&logo=false&access_token=${token()}`;
export function layersButton() {
  const image = h("img", { src: picture(!looks.sat), alt: "", onerror: e => { e.target.hidden = true; } });
  into($("layers"), h("span", { class: "face" }, token() && image, icon("layers"), h("b", {}, "Layers")));
}
const INSTEAD = { traffic: "jams", jams: "traffic" };  // one or the other
function layers() {
  const type = (sat, words) => h("button", { type: "button", "aria-pressed": String(looks.sat === sat), onclick: () => { look("sat", sat); layersButton(); fill(); } },
    h("img", { src: picture(sat), alt: "", width: 120, height: 80 }), words);
  const flip = (name, words, note) => h("button", { type: "button", role: "switch", class: "switch", "aria-checked": String(looks[name]), onclick: async () => {
    if (bring[name] && !looks[name]) try { await bring[name](); } catch (e) { return tell(e.message, { bad: true }); }
    look(name, !looks[name]);
    if (looks[name] && name in INSTEAD) look(INSTEAD[name], false);
    overlay();
    fill();
  } }, h("span", { class: "two" }, h("b", {}, words), h("small", {}, note)), h("i"));
  const shade = (to, words) => h("button", { type: "button", "aria-pressed": String(theme.kept === to), onclick: () => { theme.set(to); fill(); } }, words);
  return [h("div", { class: "types", role: "group", "aria-label": "Kind of map" }, type(false, "Map"), type(true, "Satellite")),
    h("div", {}, flip("traffic", "Live traffic", "Main roads, right now"), flip("jams", "Traffic jams only", "Just where it's slow"), app.setup.transit && flip("lines", "Metro and bus", "Lines, stations and stops"), app.setup.buses && flip("fleet", "Rustavi's buses, live", "Where each one is, every half a minute"),
      app.setup.trains && flip("trains", "Metro trains", "By the timetable, not live"),
      app.setup.drives && flip("speeds", "My road speeds", "Learnt from your drives, at this hour")),
    h("div", { class: "segments", role: "group", "aria-label": "Light or dark" }, shade("light", "Light"), shade("dark", "Dark"), shade("auto", "Auto"))];
}
function fill() {
  const box = $("layers-panel"), at = [...box.querySelectorAll("button")].indexOf(document.activeElement);
  into(box, layers());
  if (at >= 0) box.querySelectorAll("button")[at]?.focus();
}
export function toggleLayers(to = $("layers-panel").hidden) {
  $("layers-panel").hidden = !to;
  $("layers").setAttribute("aria-expanded", String(to));
  if (!to) return;
  fill();
  // Beside the card where it reaches this low, or else beside the button.
  const box = $("layers-panel"), card = $("side").getBoundingClientRect();
  box.style.left = wide.matches ? `${Math.max($("layers").offsetLeft + $("layers").offsetWidth + 12, card.bottom > box.offsetTop - 12 ? card.right + 16 : 0)}px` : "";
  box.querySelector("button").focus({ preventScroll: true });
}
/* The button is in the corner, unless the card is there. */
new ResizeObserver(() => document.body.classList.toggle("tall", $("side").getBoundingClientRect().bottom > innerHeight - 110)).observe($("side"));
document.addEventListener("pointerdown", e => { if (!$("layers-panel").hidden && !e.target.closest("#layers-panel, #layers")) toggleLayers(false); });
$("layers-panel").addEventListener("keydown", e => { if (e.key === "Escape") { e.stopPropagation(); toggleLayers(false); $("layers").focus(); } });

let network = null, speeds = [];
const bring = {
  async lines() {
    network ??= await call("/api/lines");
    if (app.setup.buses) await guide().catch(() => {});  // its stops take the place of the map's own in Rustavi
  },
  fleet: () => guide(),
  async trains() {
    network ??= await call("/api/lines");
    await bringTrains();
  },
  async speeds() {
    const now = new Date(tbilisiDay()), day = now.getDay() === 0 ? "sunday" : now.getDay() === 6 ? "saturday" : "working";
    speeds = (await call(`/api/jams?day=${day}&hour=${now.getHours()}`)).roads;
    if (!speeds.length) throw new Error("There's nothing learnt for this hour yet. Record some drives under My drives.");
  },
};
const tbilisiDay = () => new Date().toLocaleString("en-US", { timeZone: "Asia/Tbilisi" });
export function overlay() {
  const lines = looks.lines && network, metro = (looks.lines || looks.trains) && network, shown = roads.length ? roads : looks.speeds ? speeds : [], fill = css("--p"), edge = css("--case");
  put("buses", lines ? ["minibus", "tbilisi", "rustavi"].map(hue => feature(network.buses[hue], { colour: css(busColour(hue)) }, "MultiLineString")) : []);
  put("bus-stops", lines ? network.stops.filter(([lng, lat, , hue]) => !cityStop([lng, lat], hue === "rustavi")).map(([lng, lat, name, hue]) => feature([lng, lat], { name, colour: css(busColour(hue)), fill }, "Point")) : []);
  const hue = one => css(/saburtalo/i.test(one.name) ? "--green" : "--red");
  put("metro", metro ? network.metro.map(one => feature(one.line, { colour: hue(one), case: edge })) : []);
  put("stations", metro ? network.metro.flatMap(one => one.stations.map(({ name, lng, lat }) => feature([lng, lat], { name, colour: hue(one), fill }, "Point"))) : []);
  put("roads", [...shown].sort((a, b) => a.slower - b.slower).map(road => feature(road.line, { colour: css(`--jam-${level(road.slower)}`), about: roadWords(road) })));
}
addEventListener("paint", () => { overlay(); if (token()) layersButton(); });
export async function startLayers() {
  layersButton();
  if (!app.setup.buses) looks.fleet = false;
  if (!app.setup.trains) looks.trains = false;
  for (const name of ["lines", "speeds", "fleet", "trains"]) if (looks[name]) try { await bring[name](); } catch { looks[name] = false; }
  dispatchEvent(new Event("looks"));
  overlay();
}

/* Measuring: a click adds a point, dragging moves one, a right click (or holding it) takes it away. */
let ends = null, forgetTap = null;
const fine = matchMedia("(pointer: fine)");
export function measure(from = null) {
  stopMeasuring();
  ends = from ? [from] : [];
  forgetTap = onTap(({ lng, lat }) => { ends.push([lng, lat]); ruler(); return true; }, true);
  dispatchEvent(new CustomEvent("panel", { detail: { size: "peek" } }));  // on a phone the map needs the screen
  ruler();
}
export const measuring = () => ends !== null;
export function stopMeasuring() {
  if (!ends) return;
  ends = null;
  forgetTap();
  ruler();
}
const measured = () => ends.slice(1).reduce((all, at, i) => all + metresBetween(at, ends[i]), 0);
const string = () => put("ruler", ends?.length > 1 ? [feature(ends, { colour: css("--acc") })] : []);
function ruler() {
  document.body.classList.toggle("measuring", !!ends);
  $("measure").setAttribute("aria-pressed", String(!!ends));
  $("ruler").hidden = !ends;
  clear("ruler");
  string();
  if (!ends) return;
  ends.forEach((at, i) => knot(at, i));
  said();
}
function said() {
  const act = (words, does) => h("button", { type: "button", class: "text", onclick: does }, words);
  into($("ruler"), icon("ruler"), h("span", { class: "two", role: "status" }, h("b", {}, ends.length > 1 ? distance(measured()) : fine.matches ? "Click the map to measure" : "Tap the map to measure"),
    h("small", {}, ends.length ? fine.matches ? "Drag a point to move it, right-click to remove it" : "Drag a point to move it, hold it to remove it" : "In a straight line, from point to point")),
    ends.length > 0 && act("Clear", () => { ends = []; ruler(); }), act("Done", stopMeasuring));
}
function knot(at, i) {
  let held;
  const drop = e => { e?.preventDefault(); e?.stopPropagation(); clearTimeout(held); if (!one.isConnected || !ends) return; ends.splice(i, 1); ruler(); };
  const one = h("button", { type: "button", class: "knot", "aria-label": `Point ${i + 1}. Drag to move it, Delete to remove it`, oncontextmenu: drop, onclick: e => e.stopPropagation(),
    onkeydown: e => { if (e.key === "Delete" || e.key === "Backspace") drop(e); },
    ontouchstart: () => { held = setTimeout(() => { navigator.vibrate?.(12); drop(); }, 600); }, ontouchmove: () => clearTimeout(held), ontouchend: () => clearTimeout(held) });
  const to = ({ lng, lat }) => { if (!ends) return; ends[i] = [lng, lat]; string(); said(); };
  stick("ruler", one, at, { moving: to, moves: to });
}
addEventListener("paint", () => ends && ruler());

/* Warnings: a trip that's checked before it's time to leave. data: { trip, from, when, at } */
const DAYS = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
const WORKING = Object.keys(DAYS).slice(0, 5);
panel("warn", {
  size: "full",
  draw({ trip, from, when, at }) {
    const days = h("fieldset", { class: "week" }, h("legend", {}, "On"), Object.entries(DAYS).map(([value, name]) => h("label", { title: name }, h("input", { type: "checkbox", value, checked: WORKING.includes(value), "aria-label": name }), h("span", { "aria-hidden": "true" }, name.slice(0, 2)))));
    const is = h("select", { "aria-label": "What the time is" }, h("option", { value: "arrive", selected: when !== "depart_at" }, "Be there by"), h("option", { value: "leave", selected: when === "depart_at" }, "Leave at"));
    const time = h("input", { type: "time", required: true, value: at.slice(11, 16), "aria-label": "Time of day" });
    const worse = h("select", {}, [5, 10, 15, 20, 30].map(one => h("option", { value: String(one), selected: one === 10 }, `${one} min`))), name = h("input", { type: "text", maxlength: 60, placeholder: trip.destination.name, autocomplete: "off" });
    return [head("Warn me when it's slow", `${(trip.origin || from).name} to ${trip.destination.name}${trip.stops.length ? `, ${trip.stops.map(stopWords).join(", ")}` : ""}`),
      h("form", { class: "form", onsubmit: async e => {
        e.preventDefault();
        const chosen = [...days.querySelectorAll(":checked")].map(one => one.value), send = e.target.querySelector(".main");
        if (!chosen.length) return tell("Choose at least one day.", { bad: true });
        send.disabled = true;
        try {
          await call("/api/commutes", { name: name.value.trim(), origin: trip.origin || from, destination: trip.destination, stops: trip.stops, order: trip.order, at: time.value, at_is: is.value,
            days: String(chosen) === String(WORKING) ? "working" : chosen, worse_by_minutes: Number(worse.value) });
          app.commutes = (await call("/api/commutes")).commutes;
          tell("You'll be warned before you leave, when it's slow.");
          close();
        } catch (problem) { tell(problem.message, { bad: true }); send.disabled = false; }
      } }, h("div", { class: "pair" }, is, time), days, h("p", { class: "tip" }, "Monday to Friday leaves out public holidays."),
      h("label", {}, "When it's worse than usual by", worse), h("label", {}, "Name", name), h("button", { type: "submit", class: "main" }, "Warn me")),
      h("p", { class: "tip" }, "The traffic is checked before it's time to leave. You hear of it from Natro, or here while this page is open.")];
  },
});
export function warnings() {
  if (!app.commutes.length) return null;
  const again = async () => { app.commutes = (await call("/api/commutes")).commutes; redraw("saved"); };
  return [h("div", { class: "title" }, h("h2", {}, "Warnings")), app.commutes.map(one => {
    const days = one.days === "working" ? "Monday to Friday" : one.days.map(day => DAYS[day].slice(0, 3)).join(", "), now = h("p", { class: "soft", role: "status" });
    return h("div", { class: `watch${one.on ? "" : " off"}` }, h("b", {}, one.name), h("p", { class: "soft" }, `${one.at_is === "arrive" ? "Be there by" : "Leave at"} ${one.at}, ${days}. ${one.on ? `Warns when it's ${one.worse_by_minutes} min worse than usual.` : "Paused."}`), now,
      h("div", { class: "texts" }, h("button", { type: "button", class: "text", onclick: doing(async () => {
        const got = await call(`/api/commutes/${one.id}/now`), late = got.late_minutes;
        now.replaceChildren(h("span", { class: got.worse ? "bad" : "" }, `Leaving now: ${long(got.minutes)}, ${late ? `${long(Math.abs(late))} ${late > 0 ? "slower" : "quicker"} than usual` : "as usual"}.${got.quicker ? ` ${got.quicker.by}: ${long(got.quicker.minutes)}.` : ""}`));
      }) }, "How is it now?"), h("button", { type: "button", class: "text", onclick: () => reopen(one.trip) }, "Open"),
      h("button", { type: "button", class: "text", onclick: doing(async () => { await call(`/api/commutes/${one.id}`, { on: !one.on }); await again(); }) }, one.on ? "Pause" : "Resume"),
      h("button", { type: "button", class: "text", onclick: doing(async () => { await call(`/api/commutes/${one.id}`, null, { method: "DELETE" }); await again(); }) }, "Remove")));
  })];
}
/* Heads-ups: asked for each minute while the page is open. */
export function listen() {
  let cursor = 0;
  const ask = async () => {
    try {
      const got = await call(`/api/events?since=${cursor}`);
      cursor = got.cursor;
      for (const event of got.events) {
        const note = h("div", { class: "heads-up" }, icon("bell"), h("span", { class: "two" }, h("b", {}, event.line), h("small", {}, event.detail)),
          h("button", { type: "button", class: "plain-icon", "aria-label": "Dismiss", onclick: () => note.remove() }, icon("close", 18)));
        $("news").append(note);
      }
    } catch { /* the next minute */ }
  };
  ask();
  setInterval(ask, 60000);
}

/* My drives: recording them, and how the roads go by the hour */
const LEVELS = [["As on an empty road", 0], ["Slower", 1.25], ["Slow", 1.75], ["Jammed", 2.5]];
const level = slower => LEVELS.findLastIndex(([, from]) => slower >= from);
const roadWords = road => `${road.name || "Road"}: ${road.km_h} km/h, ${road.slower >= 1.05 ? `${road.slower.toFixed(1)} times as long as empty` : "as on an empty road"}, ${road.drives} drive${road.drives === 1 ? "" : "s"}`;
let drives = null, day = "working", hour = null, roads = [], recorder = null, recording = "", drivesFailed = "";
const KINDS = [["working", "Working days"], ["saturday", "Saturdays"], ["sunday", "Sundays"], ["holiday", "Holidays"]];
async function change(does) {
  drives = await does();
  await jams();
  redraw("drives");
}
async function jams() {
  const hours = drives.hours;
  if (!hours[day]) day = Object.keys(hours)[0] || "working";
  const found = hours[day];
  if (!found) { roads = []; return overlay(); }
  if (!(hour in found)) hour = Number(Object.keys(found).reduce((a, b) => found[b] > found[a] ? b : a));
  const mine = `${day} ${hour}`, got = await call(`/api/jams?day=${day}&hour=${hour}`);
  if (mine !== `${day} ${hour}` || top().name !== "drives") return;
  roads = got.roads;
  overlay();
}
panel("drives", {
  size: "full",
  async enter() {
    try { await change(() => call("/api/drives")); drivesFailed = ""; if (roads.length) fit(roads.flatMap(one => one.line)); } catch (e) { drivesFailed = e.message; redraw("drives"); }
  },
  gone() { roads = []; overlay(); },
  draw() {
    if (drivesFailed) return [head("My drives"), h("p", { class: "wrong" }, drivesFailed)];
    if (!drives) return [head("My drives"), h("div", { class: "bones" }, h("span", { class: "bone tall" }), h("span", { class: "bone tall" }))];
    if (!drives.on && !drives.drives.length) return [head("My drives", "Record your drives and this map learns how fast your roads go, hour by hour. It stays off until you turn it on."),
      h("ul", { class: "bullets" }, ["Only your own GPS is used. The points are deleted as soon as a drive is matched to its roads.", "What's kept, on this server only: each drive's time, the areas it began and ended in, and how fast each road went.",
        "Nobody else sees your drives. How fast the roads went also helps predict other people's trips.", "You can delete one drive, or everything, at any time."].map(one => h("li", {}, one))),
      h("div", { class: "acts" }, h("button", { type: "button", class: "main", onclick: doing(() => change(() => call("/api/drives", { on: true }))) }, "Turn on recording"))];
    const found = drives.hours[day];
    return [head("My drives"),
      drives.on && h("div", { class: "words" }, h("button", { type: "button", class: `main${recorder ? " live" : ""}`, "data-key": "record", onclick: doing(async () => {
        if (!recorder) return startRecording();
        try { await stopRecording(); } catch (e) { recording = "Not sent yet: it's kept in this browser until the next recording."; redraw("drives"); throw e; }
        await change(() => call("/api/drives"));
      }) }, icon("record"), recorder ? "Stop recording" : "Record a drive"),
      h("p", { class: "soft", id: "recording", role: "status" }, recording || "Start before you drive and keep the screen on. OwnTracks can record in the background instead.")),
      found && h("section", {}, h("div", { class: "title" }, h("h2", {}, "How the roads go"), h("label", { class: "pill" }, h("span", { class: "unseen" }, "Days"), h("select", { "data-key": "day", onchange: doing(async e => { day = e.target.value; await jams(); redraw("drives"); }) },
          KINDS.map(([one, words]) => h("option", { value: one, selected: one === day, disabled: !drives.hours[one] }, words))), icon("down", 16))),
        h("div", { class: "hours", role: "group", "aria-label": "Hour of the day" }, Array.from({ length: 24 }, (_, n) => {
          const slower = found[n], words = slower ? `${n}:00, ${slower.toFixed(1)} times as long as on empty roads` : `${n}:00, no drives`;
          return h("button", { type: "button", "data-key": `hour-${n}`, title: words, "aria-label": words, "aria-pressed": String(n === hour), disabled: !slower, onclick: doing(async () => { hour = n; redraw("drives"); await jams(); }) },
            h("i", { style: { height: slower ? `${Math.max(6, 100 * slower / Math.max(2, ...Object.values(found)))}%` : "0" } }), n % 6 === 0 && h("span", {}, String(n)));
        })), h("p", { class: "soft" }, `${hour}:00 to ${hour + 1}:00: your drives took ${found[hour].toFixed(1)} times as long as on empty roads.`),
        h("ul", { class: "key" }, LEVELS.map(([name], i) => h("li", {}, h("i", { class: `jam-${i}` }), name)))),
      h("div", { class: "title" }, h("h2", {}, "Recorded")), !drives.drives.length && h("p", { class: "words soft" }, "No drives yet."),
      drives.drives.map(one => {
        const date = new Date(`${one.at.slice(0, 10)}T12:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
        return h("div", { class: "with-act" }, h("div", { class: "row" }, h("span", { class: "round" }, icon("car", 19)), h("span", { class: "two" }, h("b", {}, `${one.from} to ${one.to}`), h("small", {}, `${date}, ${clock(one.at)}. ${long(one.minutes)}${one.predicted_minutes === null ? "" : `, ${one.predicted_minutes} predicted`}, ${one.km} km`))),
          h("button", { type: "button", class: "plain-icon", "aria-label": `Delete the drive of ${date}, ${clock(one.at)}`, onclick: doing(() => change(() => call(`/api/drives/${one.id}`, null, { method: "DELETE" }))) }, icon("trash", 18)));
      }),
      app.setup.owntracks !== "" && h("details", { class: "words" }, h("summary", {}, "Record in the background with OwnTracks"), h("p", { class: "soft" }, "Install OwnTracks on a phone that's on your Tailscale network. In its settings choose HTTP mode, put this address in, and set monitoring to Move while you drive:"),
        h("code", {}, `${app.setup.owntracks || location.origin}/api/owntracks`)),
      h("div", { class: "texts" }, drives.on && h("button", { type: "button", class: "text", onclick: doing(async () => { await stopRecording(); await change(() => call("/api/drives", { on: false })); }) }, "Turn off recording"),
        h("button", { type: "button", class: "text bad", onclick: doing(async () => {
          if (!confirm("Delete all your drives, for good? What the roads learned from them goes too, tonight.")) return;
          await stopRecording();
          await change(() => call("/api/drives", null, { method: "DELETE" }));
        }) }, "Delete all my drives"))];
  },
});
onTap((at, what) => {
  if (what?.layer !== "roads") return false;
  tell(what.about);
  return true;
}, true);

/* The recorder: points are kept in this browser until they're sent, so a tunnel loses nothing. */
const unsent = () => store.get("place:points", []);
async function send(done = false) {
  const points = unsent();
  if (!points.length && !done) return null;
  const got = await call("/api/drives/points", { points: points.slice(0, 5000), done: done && points.length <= 5000 });
  store.set("place:points", unsent().slice(Math.min(points.length, 5000)));
  return points.length > 5000 ? send(done) : got;
}
function saying(text) {
  recording = text;
  if (top().name === "drives" && $("recording")) $("recording").textContent = text;
}
async function startRecording() {
  if (!navigator.geolocation || !isSecureContext) throw new Error("This browser gives a page your location only over https.");
  recorder = { count: 0, since: Date.now(), lock: null };
  const awake = async () => { try { recorder.lock = await navigator.wakeLock?.request("screen"); } catch { /* not on battery saver */ } };
  await awake();
  recorder.awake = () => { if (document.visibilityState === "visible") awake(); else send().catch(() => {}); };
  document.addEventListener("visibilitychange", recorder.awake);
  const state = () => saying(`Recording: ${long((Date.now() - recorder.since) / 60000)}, ${recorder.count} points. Keep this page open and the screen on.`);
  recorder.watch = navigator.geolocation.watchPosition(({ coords, timestamp }) => {
    recorder.count++;
    store.set("place:points", [...unsent(), { at: timestamp / 1000, lat: coords.latitude, lng: coords.longitude, accuracy: coords.accuracy }]);
    state();
  }, () => saying("No GPS right now. Allow location for this page, and keep it open."), { enableHighAccuracy: true, maximumAge: 0 });
  recorder.timer = setInterval(() => send().catch(() => {}), 20000);
  state();
  redraw("drives");
}
async function stopRecording() {
  if (!recorder) return;
  navigator.geolocation.clearWatch(recorder.watch);
  clearInterval(recorder.timer);
  document.removeEventListener("visibilitychange", recorder.awake);
  recorder.lock?.release();
  recorder = null;
  saying("Matching the drive to its roads");
  const got = await send(true);
  saying(got.drives ? "Saved." : "That was too short to be a drive, so nothing was kept.");
}

/* Who's been here, for the owner: what they used, and a way to block them */
let people = null, peopleFailed = "";
panel("people", {
  size: "full",
  async enter() {
    try { people = await call("/api/people"); peopleFailed = ""; } catch (e) { peopleFailed = e.message; }
    redraw("people");
  },
  draw() {
    if (peopleFailed) return [head("Who's using it"), h("p", { class: "wrong" }, peopleFailed)];
    if (!people) return [head("Who's using it"), h("div", { class: "bones" }, h("span", { class: "bone tall" }), h("span", { class: "bone tall" }))];
    const count = n => (n || 0).toLocaleString("en-US"), used = one => `${count(one.traffic)} traffic checks, ${count(one.sentences)} sentences`;
    return [head("Who's using it", `Today, everyone together: ${count(people.today.traffic)} of ${count(people.most.traffic)} traffic checks, ${count(people.today.sentences)} sentences. Each person may use ${count(people.each.traffic)} and ${count(people.each.sentences)} a day.`),
      people.people.map(one => {
        const [date, time] = one.seen.split("T"), day = new Date(`${date}T12:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
        return h("div", { class: "with-act" }, h("div", { class: "row" }, h("span", { class: "round" }, icon("user", 19)), h("span", { class: "two" }, h("b", {}, one.you ? "You" : one.person),
          h("small", {}, `${one.blocked ? "Blocked. " : ""}Last here ${day}, ${time.slice(0, 5)}`), h("small", {}, `Today: ${used(one.today)}`), h("small", {}, `30 days: ${used(one.month)}`))),
          !one.you && h("button", { type: "button", class: `text${one.blocked ? "" : " bad"}`, "aria-label": `${one.blocked ? "Unblock" : "Block"} ${one.person}`, onclick: doing(async () => {
            people = await call("/api/people", { person: one.person, blocked: !one.blocked });
            redraw("people");
          }) }, one.blocked ? "Unblock" : "Block"));
      })];
  },
});

/* Yours, and putting this on the home screen */
let install = null;
addEventListener("beforeinstallprompt", e => { e.preventDefault(); install = e; });
addEventListener("appinstalled", () => { install = null; });
export function you(at) {
  const apple = /iPhone|iPad/.test(navigator.userAgent) && !matchMedia("(display-mode: standalone)").matches;
  menu(at, "", [app.setup.saves && ["star", "Saved places and trips", () => open("saved")], app.setup.drives && ["car", "My drives", () => open("drives")], app.setup.people && ["user", "Who's using it", () => open("people")],
    (install || apple) && ["plus", "Put it on the home screen", () => install ? install.prompt() : tell("In Safari, tap Share, then Add to Home Screen.", { stay: true })],
    [theme.dark ? "sun" : "moon", theme.dark ? "Light colours" : "Dark colours", () => theme.set(theme.dark ? "light" : "dark")]], at);
}

