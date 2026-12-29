/* The panels about places: the first one, a place, a kind of place on the map, how far one gets, and what's saved. */
import { $, app, call, capital, close, doing, h, hasIcon, icon, kindIcon, kindWords, long, menu, metresBetween, open, openWords, panel, placeName, placeNote, redraw, redrawBar, store, tell, top, under, wide, numbered } from "./core.js";
import { asOwn, called, field, LABELS, many, own, pointOf, rowOf, same, searchBar, slim } from "./find.js";
import { centre, clear, css, dot, feature, fit, flyTo, map, onAsk, onTap, pin, put, sheetTop, sign } from "./map.js";
import { canPull, goTo, pullTo, reopen, startFrom, stopAt } from "./trip.js";
import { guide } from "./moving.js";
import { measure, measuring, share, warnings } from "./extras.js";

const button = (row, key) => h("button", { type: "button", class: "row", "data-key": key || row.label, onclick: doing(row.does) }, rowOf(row));
export const head = (words, note, ...more) => h("header", {}, h("h2", {}, words), note && h("p", { class: "soft" }, note), ...more);

/* The first panel */
panel("home", { bar: searchBar, draw: () => [] });

/* A place. data: { place, title: what the map calls it, about: all that's known, failed } */
export function openPlace(place, { fly = false, title = "", stop = false } = {}) {
  open("place", { place, title, fly, stop, about: null });
}
async function learn(data) {
  try {
    const { place } = data;
    if (place.id && place.kind !== "address") data.about = await call(`/api/place?id=${encodeURIComponent(place.id)}`);
    else {
      const got = await call(`/api/spot?lat=${place.lat}&lng=${place.lng}&name=${encodeURIComponent(data.title)}&stop=${data.stop}`);
      if (got.place) Object.assign(data, { place: slim(got.place), about: got.place, title: "" });
      else {
        data.about = { ...place, address: got.label === place.name ? "" : got.label, area: got.area, buses: got.buses };
        if (!place.name) place.name = data.stop ? `Bus stop, ${got.label.replace(/^Near/, "near")}` : got.label;  // ours, so it can be kept
      }
    }
  } catch (e) { data.failed = e.message; }
  if (top().data !== data) return;
  redrawBar("place");
  redraw("place");
  if (!data.about?.buses?.length || !app.setup.buses) return;
  try { data.lines = new Map((await guide()).lines.filter(one => one.patterns.length).map(one => [one.number, one.id])); } catch { return; }  // the numbers stay, they just don't open
  if (top().data === data) redraw("place");
}
/* The buses' numbers. Each opens its line, where the city has one by that number: some are only on the map. */
const FEW = 21;
function numbersOf(data) {
  const { buses } = data.about, shown = data.every ? buses : buses.slice(0, FEW);
  return h("span", { class: "numbers open" }, shown.map(one => data.lines?.has(one)
    ? h("button", { type: "button", "data-key": `bus-${one}`, "aria-label": `Bus ${one}`, title: `Bus ${one}`, onclick: () => open("bus-line", { id: data.lines.get(one) }) }, numbered(one)) : numbered(one)),
    buses.length > shown.length && h("button", { type: "button", class: "text", "data-key": "every-bus", onclick: () => { data.every = true; redraw("place"); } }, `${buses.length - FEW} more`));
}
panel("place", {
  enter(data) {
    clear("place");
    const at = [data.place.lng, data.place.lat];
    pin("place", at, placeName(data.place));
    if (data.fly || !inView(at)) flyTo(at, data.place.kind === "area" ? 13.5 : 15.5);
    data.fly = false;
    if (!data.about) learn(data);
  },
  gone: () => clear("place"),
  draw(data) {
    const { place, about, failed } = data, name = data.title || placeName(place), kept = app.saved.places.find(one => same(one, place));
    const facts = [];
    if (about) {
      if (about.hours || about.open) facts.push(["clock", openWords(about.open), about.open ? about.open.open ? "good" : "bad" : "", about.open ? "" : about.hours]);
      if (about.every) facts.push(["metro", `A train about every ${about.every} min now`]);
      for (const { towards, times } of about.trains || []) facts.push(["clock", `To ${towards}: ${times.join(", ")}`, "", "By the timetable, not live"]);
      if (about.address) facts.push(["pin", about.address]);
      if (about.buses?.length) facts.push(["bus", numbersOf(data), "", data.stop ? "" : "Buses that stop nearby"]);
    }
    return [h("header", { class: "place-head" }, h("h2", {}, name || h("span", { class: "bone wide" })), place.ka && h("p", { class: "ka", lang: "ka" }, place.ka),
        h("p", { class: "soft" }, (about ? placeNote(data.stop ? { ...about, kind: "bus stop" } : about) : placeNote(place)) || (failed ? "" : "Looking it up"))),
      h("div", { class: "acts" },
        h("button", { type: "button", class: "main", "data-key": "go", onclick: () => goTo(place) }, icon("route"), under("trip") ? "Go here instead" : "Directions"),
        under("trip") && h("button", { type: "button", class: "side", onclick: () => stopAt({ place: pointOf(place) }) }, icon("plus"), "Stop here"),
        app.setup.saves && h("button", { type: "button", class: "quiet", "data-key": "save", "aria-pressed": String(!!kept), "aria-label": kept ? "Saved. Remove it" : "Save this place", title: kept ? "Saved" : "Save",
          onclick: kept ? doing(() => unsave(kept)) : e => saveMenu(e.currentTarget, place) }, icon("star")),
        h("button", { type: "button", class: "quiet", "aria-label": "Share this place", title: "Share", onclick: doing(() => share({ place: pointOf(place) }, name)) }, icon("share"))),
      failed && h("p", { class: "wrong" }, failed),
      about ? facts.length > 0 && h("ul", { class: "facts" }, facts.map(([sign, words, tone, note]) => h("li", {}, icon(sign), h("span", { class: "two" }, h("span", { class: tone }, words), note && h("small", {}, note)))))
        : !failed && h("div", { class: "bones" }, h("span", { class: "bone" }), h("span", { class: "bone" })),
      h("div", { class: "rows" },
        button({ icon: "reach", label: "How far can I get from here?", does: () => open("reach", { place }) }),
        button({ icon: "route", label: "Start from here", does: () => startFrom(place) }))];
  },
});
export function inView([lng, lat]) {
  if (!map) return true;
  const { x, y } = map.project([lng, lat]), left = wide.matches ? $("side").getBoundingClientRect().right : 0;
  return x > left + 30 && x < innerWidth - 30 && y > 90 && y < sheetTop() - 30;
}

/* Saving */
export async function keep(place, label = "place") {
  app.saved = await call("/api/saved/places", { ...pointOf(place), label, kind: place.kind || "" });
  tell(label === "place" ? "Saved." : `${LABELS[label]} is saved.`);
  redraw();
}
export async function unsave(one) {
  app.saved = await call(`/api/saved/${one.id}`, null, { method: "DELETE" });
  tell(`${called(one)} isn't saved any more.`, { act: ["Undo", async () => {
    const { id, ...back } = one;
    try { app.saved = await call(one.destination ? "/api/saved/trips" : "/api/saved/places", back); redraw(); } catch (e) { tell(e.message, { bad: true }); }
  }] });
  redraw();
}
const saveMenu = (at, place) => menu(at, "", [["star", "Save this place", () => save(place)], ["home", own("home") ? "Make it home instead" : "Set as home", () => save(place, "home")],
  ["work", own("work") ? "Make it work instead" : "Set as work", () => save(place, "work")]]);
const save = (place, label) => keep(place, label).catch(e => tell(e.message, { bad: true }));

/* Where home or work is: typed, or shown on the map. data: { label } */
panel("pick", {
  size: "peek",
  bar: ({ label }) => h("div", { class: "search" }, h("button", { type: "button", class: "plain-icon", "aria-label": "Back", onclick: close }, icon("back")),
    field("end", place => settle(label, place), () => "", { "data-key": "pick", "aria-label": `Where is ${label}?`, placeholder: `Type where ${label} is, or click the map` })),
  enter: () => setTimeout(() => $("bar").querySelector("input")?.focus(), 60),
  draw: ({ label }) => h("div", { class: "words" }, h("h2", {}, `Where is ${label}?`), h("p", { class: "soft" }, "Type its address, or click it on the map. Only you see it.")),
});
async function settle(label, place) {
  await keep({ ...place, name: place.real || place.name }, label);
  close();
}

/* A kind of place in view. data: { kind, places, open, moved } */
async function look(data) {
  if (!map) return Object.assign(data, { places: [], failed: "This needs the map." });
  const bounds = map.getBounds();
  data.places = data.failed = null;
  data.moved = false;
  redraw("kind");
  try {
    const got = await call(`/api/around?kind=${encodeURIComponent(data.kind)}&south=${bounds.getSouth()}&west=${bounds.getWest()}&north=${bounds.getNorth()}&east=${bounds.getEast()}`);
    const { lng, lat } = centre(), away = one => metresBetween([one.lng, one.lat], [lng, lat]);
    data.places = got.places.sort((a, b) => away(a) - away(b));
  } catch (e) { data.failed = e.message; }
  if (!under("kind")) return;
  spots(data);
  redraw("kind");
}
const listed = data => (data.places || []).filter(one => !data.open || one.open?.open);
let kindNow = null;
function spots(data) {
  kindNow = data;
  const colours = { yes: css("--acc"), no: css("--alt") }, known = hasIcon(data.kind), hue = one => one.open && !one.open.open ? colours.no : colours.yes;
  put("spots", listed(data).map(one => feature([one.lng, one.lat], { id: one.id, name: one.name === one.kind ? "" : one.name, opacity: one.open && !one.open.open ? 0.55 : 1,
    colour: hue(one), fill: css("--p"), ink: css("--ink"),
    ...(known && { sign: sign(kindIcon(data.kind), hue(one), css("--p")) }) }, "Point")));
}
addEventListener("paint", () => kindNow && spots(kindNow));
addEventListener("moved", () => {
  if (top().name !== "kind" || !top().data.places || top().data.moved) return;
  top().data.moved = true;
  redraw("kind");
});
panel("kind", {
  enter(data) { if (data.places) spots(data); else look(data); },
  gone() { kindNow = null; put("spots"); },
  draw(data) {
    const { places, failed, kind } = data, shown = listed(data), knows = places?.some(one => one.open);
    return [h("div", { class: "title" }, h("h2", { role: "status" }, places ? `${shown.length}${places.length === 100 && !data.open ? " or more" : ""} on this part of the map` : failed ? many(kind) : "Looking"),
        knows && h("button", { type: "button", class: "pill", "data-key": "open", "aria-pressed": String(!!data.open), onclick: () => { data.open = !data.open; spots(data); redraw("kind"); } }, "Open now"),
        data.moved && h("button", { type: "button", class: "pill on", "data-key": "again", onclick: () => look(data) }, icon("search", 16), "Search here")),
      failed && h("p", { class: "wrong" }, failed),
      !places && !failed && h("div", { class: "bones" }, [1, 2, 3, 4].map(() => h("span", { class: "bone tall" }))),
      places && !shown.length && h("div", { class: "words" }, h("p", {}, data.open && places.length ? `No ${many(kind).toLowerCase()} here are known to be open now.` : `No ${many(kind).toLowerCase()} on this part of the map.`),
        h("button", { type: "button", class: "side", onclick: () => { map.zoomOut({ duration: 300 }); map.once("moveend", () => look(data)); } }, "Look around it")),
      shown.map(one => button({ icon: kindIcon(kind), label: placeName(one), ka: one.ka, note: [one.area, openWords(one.open)].filter(Boolean).join(". "), does: () => openPlace(one, { fly: true }) }, one.id)),
      places?.length === 100 && h("p", { class: "tip" }, "These are the first 100. Zoom in to see the rest.")];
  },
});

/* How far one gets by car. data: { place, areas, failed } */
const SHADES = { 10: 0.42, 20: 0.26, 30: 0.15 };
let reachNow = null;
function shade(data) {
  reachNow = data;
  put("reach", data.areas.map(({ minutes, area }) => feature(area.coordinates, { colour: css("--route"), opacity: SHADES[minutes] }, area.type)));
}
addEventListener("paint", () => reachNow && shade(reachNow));
panel("reach", {
  async enter(data) {
    clear("reach");
    kindNow = null;
    put("spots");
    dot("reach", [data.place.lng, data.place.lat], data.place.name);
    if (data.areas) return;
    try {
      const got = await call(`/api/reach?lat=${data.place.lat}&lng=${data.place.lng}`);
      data.areas = got.reach;
      if (!under("reach")) return;
      shade(data);
      fit(got.reach[0].area.coordinates.flat(got.reach[0].area.type === "Polygon" ? 1 : 2), 14);
    } catch (e) { data.failed = e.message; }
    redraw("reach");
  },
  gone() { reachNow = null; clear("reach"); put("reach"); },
  draw: data => [head("How far you get by car", `From ${data.place.name || "this spot"}`),
    data.failed ? h("p", { class: "wrong" }, data.failed) : !data.areas ? h("div", { class: "bones" }, h("span", { class: "bone" }))
      : [h("ul", { class: "key" }, [10, 20, 30].map(one => h("li", {}, h("i", { style: { "--shade": SHADES[one] } }), `${one} min`))),
        h("p", { class: "tip" }, "On empty roads. When it's busy you get less far.")]],
});

/* Everything saved */
panel("saved", {
  size: "full",
  draw() {
    const { places, trips } = app.saved;
    const row = (one, sign, note, does) => h("div", { class: "with-act" }, button({ icon: sign, label: called(one), note, does }, one.id),
      h("button", { type: "button", class: "plain-icon", "aria-label": `Remove ${called(one)}`, onclick: doing(() => unsave(one)) }, icon("trash", 18)));
    return [head("Saved"), !places.length && !trips.length && !app.commutes.length && h("p", { class: "words soft" }, "Nothing yet. Open a place or a trip and press the star to keep it here."),
      Object.keys(LABELS).filter(label => !own(label)).map(label => button({ icon: label, label: `Set ${label}`, does: () => open("pick", { label }) })),
      [...places].sort((a, b) => (a.label === "place") - (b.label === "place") || a.label.localeCompare(b.label)).map(one => row(one, one.label === "place" ? "star" : one.label, one.label === "place" ? capital(kindWords(one.kind)) : one.name, () => openPlace(asOwn(one), { fly: true }))),
      trips.length > 0 && h("div", { class: "title" }, h("h2", {}, "Trips")), trips.map(one => row(one, "route", one.origin ? "" : "From where you are", () => reopen(one))),
      app.setup.commutes && warnings()];
  },
});

/* What a click on the map does, and the menu by the pointer */
onTap((at, what) => {
  const { name, data } = top();
  if (name === "pick") {
    call(`/api/spot?lat=${at.lat}&lng=${at.lng}`).then(got => settle(data.label, { name: got.label, lat: at.lat, lng: at.lng })).catch(e => tell(e.message, { bad: true }));
    return true;
  }
  if (["spots", "spot-signs"].includes(what?.layer)) {
    const one = kindNow?.places.find(one => one.id === what.id);
    if (one) openPlace(one);
    return true;
  }
  if (what?.layer === "stations" || what?.layer === "named" && what.name) {
    const [lng, lat] = what.at || [at.lng, at.lat];
    openPlace({ name: "", lat, lng }, { title: what.name });
    return true;
  }
  if (name === "place") close();  // a click beside it puts it away
  return false;
});
onAsk(({ lat, lng }, { clientX, clientY }) => {
  if (measuring()) return;  // there it takes points away
  store.set("asked", true);
  const place = { name: "", lat, lng };
  let learnt;
  const known = async () => { await learnt; return place; };
  const box = menu([clientX, clientY], "Finding what's here", [
    canPull() && ["route", "Drive through here", () => pullTo([lng, lat])],
    ["route", "Go here", async () => goTo(await known())], ["pin", "Start from here", async () => startFrom(await known())],
    ["plus", "Stop here on the way", async () => stopAt({ place: pointOf(await known()) })], ["reach", "How far can I get?", async () => open("reach", { place: await known() })],
    app.setup.saves && ["star", "Save this place", async () => save(await known())], ["ruler", "Measure a distance", () => measure([lng, lat])]]);
  learnt = call(`/api/spot?lat=${lat}&lng=${lng}`).then(got => got.label, () => `${lat.toFixed(5)}, ${lng.toFixed(5)}`).then(label => {
    place.name = label;
    box.querySelector("p").textContent = label;
  });
});
