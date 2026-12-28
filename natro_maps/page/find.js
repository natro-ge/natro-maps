/* Finding a place: the search box, the fields of a trip, and what's offered under them while typing. */
import { $, app, call, capital, h, hold, home, icon, into, kindIcon, kindWords, line as metroLine, metresBetween, open, placeName, placeNote, store, tell, top, wide } from "./core.js";
import { centre, whereAmI } from "./map.js";
import { openPlace } from "./places.js";
import { goTo, openTrip, reopen, say, tripWords } from "./trip.js";
import { you } from "./extras.js";
import { busRows } from "./buses.js";

/* A place anywhere in the page: { name, lat, lng } with, when they're known, id, ka, kind, area, open. */
export const pointOf = place => ({ name: place.name, lat: place.lat, lng: place.lng });
export const same = (a, b) => a && b && metresBetween([a.lng, a.lat], [b.lng, b.lat]) < 30;

const PLURALS = { pharmacy: "pharmacies", bakery: "bakeries", "currency exchange": "currency exchanges" };
export const many = kind => capital(PLURALS[kind] || `${kindWords(kind)}s`);
export const NAMED = ["area", "street", "address", "landmark"];  // looked up by name, not as "any of them"
export const own = label => app.saved.places.find(one => one.label === label);
export const LABELS = { home: "Home", work: "Work" };
export const called = place => LABELS[place.label] || place.name;
/* Home in a trip is called that; real is what to tell others. */
export const asOwn = place => ({ ...pointOf(place), name: called(place), real: place.name, kind: place.label === "place" ? place.kind : place.label });

/* What was looked for lately: kept in this browser, and only our own names of places. */
export const recent = {
  all: () => store.get("recent", []),
  add(one) {
    const id = one.trip ? tripWords(one.trip) : one.place.name;
    store.set("recent", [one, ...recent.all().filter(old => (old.trip ? tripWords(old.trip) : old.place.name) !== id)].slice(0, 12));
  },
  clear() { store.drop("recent"); },
};

/* Rows: { icon or before, hue, label, ka, note, tail, does, off } */
export function rowOf(row, props = {}) {
  return [row.before || h("span", { class: `round${row.hue ? ` hue ${row.hue}` : ""}` }, icon(row.icon, 19)),
    h("span", { class: "two" }, h("b", {}, row.label), (row.ka || row.note) && h("small", {}, row.ka && h("span", { lang: "ka" }, row.ka), row.ka && row.note && ", ", row.note)),
    row.tail && icon(row.tail, 18)];
}
const placeRow = (place, does) => ({ icon: kindIcon(place.kind), hue: place.kind === "metro" && place.line && metroLine(place.line), label: placeName(place), ka: place.ka, note: placeNote(place), does: () => does(place) });

/* Yours, before anything is typed. does(place) is given a place, trips go where they always do. */
export function mine(does, { trips = false, unset = false } = {}) {
  const homes = Object.keys(LABELS).flatMap(label => {
    const place = own(label);
    if (place) return [{ icon: label, label: LABELS[label], note: place.name, does: () => does(asOwn(place)), tail: warned(place) && "bell" }];
    return unset ? [{ icon: label, label: `Set ${label}`, note: "For quick trips there", does: () => open("pick", { label }) }] : [];
  });
  const kept = trips ? app.saved.trips.slice(-3).reverse().map(one => ({ icon: "route", label: one.name, note: "Saved trip", does: () => reopen(one) })) : [];
  const places = app.saved.places.filter(one => one.label === "place").slice(trips ? -3 : -20).reverse()
    .map(one => ({ icon: "star", label: one.name, note: "Saved place", does: () => does(asOwn(one)) }));
  const lately = recent.all().filter(one => trips || one.place).filter(one => !one.trip || !app.saved.trips.some(kept => kept.name === tripWords(one.trip)))
    .slice(0, trips ? 6 : 8).map(one => one.trip
      ? { icon: "route", label: tripWords(one.trip), note: "Recent trip", does: () => reopen(one.trip) }
      : { ...placeRow(one.place, does), icon: "clock" });
  return { homes, kept, places, lately };
}
const warned = place => app.commutes.some(one => one.on && same(one.trip.destination, place));

/* What's offered for some words. A row with a title or a tip can't be chosen. want: "look" (the search box), "start", "end" or "stop". */
async function offered(want, text, choose, signal) {
  const low = text.toLowerCase(), found = [];
  if (!text) {
    if (want === "stop") return [...kindRows("", choose), ...Object.values(mine(place => choose({ place }))).flat()];
    const { homes, kept, places, lately } = mine(choose, { trips: want === "look", unset: want === "look" && app.setup.saves });
    if (want === "start") found.push({ icon: "locate", label: "My location", does: async () => choose({ ...await whereAmI(), name: "My location", here: true, kind: "here" }) });
    if (want === "look") {
      if (lately.length) lately.unshift({ title: "Recent", act: "Clear", does: recent.clear });
      if (!store.get("asked", false)) lately.push({ tip: wide.matches ? "Right-click the map to go there, stop there or measure from there." : "Press and hold the map to go there, stop there or measure from there." });
    }
    return [...found, ...homes, ...kept, ...places, ...lately];
  }
  for (const [label, words] of Object.entries(LABELS)) if (words.toLowerCase().startsWith(low)) {
    const place = own(label);
    if (place) found.push({ icon: label, label: words, note: place.name, does: () => choose(want === "stop" ? { place: asOwn(place) } : asOwn(place)) });
    else if (low === label) found.push({ icon: label, label: `Set ${label}`, note: "Say once where it is", does: () => open("pick", { label }) });
  }
  if (want === "start" && "my location".startsWith(low)) found.push(...(await offered("start", "", choose)).slice(0, 1));
  if (want === "stop") found.push(...kindRows(low, choose, text));
  if (want === "look") found.push(...app.setup.kinds.filter(kind => !NAMED.includes(kind) && [kind, kindWords(kind).toLowerCase(), many(kind).toLowerCase()].some(one => one.startsWith(low)))
    .slice(0, 3).map(kind => ({ icon: kindIcon(kind), label: many(kind), note: "On this part of the map", does: () => open("kind", { kind }) })));
  const { lng, lat } = centre();
  if (want === "look" && app.setup.buses) found.push(...await busRows(text, signal));
  const places = text.length < 2 ? [] : (await call(`/api/places?q=${encodeURIComponent(text)}&lat=${lat.toFixed(4)}&lng=${lng.toFixed(4)}`, null, { signal })).places;
  found.push(...places.map(place => placeRow(place, one => choose(want === "stop" ? { place: { ...one, name: placeName(one) } } : { ...one, name: placeName(one) }))));
  if (want === "look" && app.setup.reads && text.length > 7 && /\s/.test(text)) {
    const plan = { icon: "talk", label: "Plan this as a trip", note: text, does: () => say(text) };
    const trip = text.split(/\s+/).length > 4 || /\b(to|from|by|via|with|home|work)\b.*\s|\b(to|home|work)\b/i.test(text) || !places.length;
    trip ? found.unshift(plan) : found.push(plan);
  }
  return found;
}
function kindRows(low, choose, text = "") {
  const rows = [], add = (kind, words, choice = {}) => rows.push({ icon: kindIcon(kind), label: words, does: () => choose({ category: kind, ...choice }) });
  for (const kind of app.setup.kinds.filter(one => !NAMED.includes(one))) {
    const words = kindWords(kind);
    if (!low || kind.startsWith(low) || words.toLowerCase().startsWith(low) || many(kind).toLowerCase().startsWith(low) || `any ${words}`.toLowerCase().startsWith(low)) {
      add(kind, `Any ${words}`);
      if (kind === "metro" && low) for (const line of app.setup.metro_lines) add(kind, `Any metro station, ${/saburtalo/i.test(line) ? "green" : "red"} line`, { line });
    } else if (low.startsWith(`${kind} `)) add(kind, `Any ${words} called ${text.slice(kind.length + 1).trim()}`, { name: text.slice(kind.length + 1).trim() });
  }
  return low ? rows.slice(0, 6) : rows;
}

/* A field with a list under it. The list is in the panel's place, so on a phone it has the whole sheet. */
let typing = null;
export const finding = () => typing !== null;
export function stopFinding(back = true) {
  if (!typing) return;
  const { input, words } = typing;
  typing.wait && clearTimeout(typing.wait);
  typing.stop?.abort();
  typing = null;
  document.body.classList.remove("finding");
  $("found").replaceChildren();
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
  if (back) input.value = words();
  hold(false);
  dispatchEvent(new Event("drawn"));
}
export function field(want, choose, words, props = {}) {
  const input = h("input", { type: "text", autocomplete: "off", spellcheck: "false", autocapitalize: "off", enterkeyhint: "search", maxlength: 300,
    role: "combobox", "aria-expanded": "false", "aria-controls": "found", "aria-autocomplete": "list", value: words(), ...props });
  const mark = to => {
    typing.at = to;
    const items = [...$("found").querySelectorAll("[role=option]")];
    items.forEach((item, i) => item.setAttribute("aria-selected", String(i === to)));
    if (to < 0 || !items[to]) return input.removeAttribute("aria-activedescendant");
    input.setAttribute("aria-activedescendant", items[to].id);
    items[to].scrollIntoView({ block: "nearest" });
  };
  const pick = async i => {
    const row = typing?.rows[i];
    if (!row) return;
    stopFinding();
    input.blur();
    try { await row.does(); } catch (e) { tell(e.message, { bad: true }); }
  };
  const look = async () => {
    const now = typing;
    if (!now) return;
    now.stop?.abort();
    now.stop = new AbortController();
    const text = now.fresh ? "" : input.value.trim();
    let rows, note = "";
    try {
      rows = await offered(want, text, choose, now.stop.signal);
      if (!rows.length) note = text ? `Nothing here is called "${text}". Try an area, a street or a house number.` : "Type an area, a street or a place.";
    } catch (e) {
      if (e.name === "AbortError") return;
      rows = [];
      note = e.message;
    }
    if (typing !== now || now.stop.signal.aborted) return;
    now.rows = rows.filter(row => !row.title && !row.tip);
    now.old = false;
    document.body.classList.add("finding");
    const option = (row, i) => h("li", { id: `found-${i}`, role: "option", class: "row", "aria-selected": "false", onclick: () => pick(i) }, rowOf(row));
    into($("found"), rows.map(row => row.tip ? h("li", { class: "tip", role: "presentation" }, row.tip)
      : row.title ? h("li", { class: "title", role: "presentation" }, h("h2", {}, row.title), h("button", { type: "button", class: "text", tabindex: -1, onclick: () => { row.does(); look(); } }, row.act))
        : option(row, now.rows.indexOf(row))),
      note && h("li", { class: "none", role: "presentation" }, note));
    $("found").scrollTop = 0;
    input.setAttribute("aria-expanded", "true");
    mark(-1);
    dispatchEvent(new Event("drawn"));
    if (now.enter) pick(0);
  };
  input.addEventListener("focus", () => {
    if (typing?.input === input) return;
    stopFinding();
    typing = { input, words, rows: [], at: -1, old: true, fresh: true };
    hold(true);
    input.select();
    look();
  });
  input.addEventListener("input", () => {
    if (!typing) typing = { input, words, rows: [], at: -1 };
    hold(true);
    typing.fresh = false;
    typing.old = true;
    typing.enter = false;
    clearTimeout(typing.wait);
    typing.wait = setTimeout(look, 140);
  });
  input.addEventListener("blur", () => setTimeout(() => { if (typing?.input === input && document.activeElement !== input) stopFinding(); }, 0));
  input.addEventListener("keydown", e => {
    if (e.isComposing) return;
    if (e.key === "Escape") {
      e.stopPropagation();
      if (typing) { stopFinding(); input.blur(); } else input.blur();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!typing || typing.fresh && typing.at < 0) return;
      if (typing.old) typing.enter = true; else pick(Math.max(typing.at, 0));
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && typing && !typing.old && typing.rows.length) {
      e.preventDefault();
      const n = typing.rows.length, step = e.key === "ArrowDown" ? 1 : -1;
      mark(typing.at < 0 && step < 0 ? n - 1 : (typing.at + step + n) % n);
    }
  });
  return input;
}

/* The search box */
let words = "";
export function searchBar() {
  const { name, data } = top(), at = name === "home";
  words = name === "place" ? data.title || placeName(data.place) : name === "kind" ? many(data.kind) : "";
  return h("div", { class: "search" },
    at ? h("span", { class: "lens" }, icon("search")) : h("button", { type: "button", class: "plain-icon", "aria-label": "Back", onclick: () => history.back() }, icon("back")),
    field("look", place => { recent.add({ place: slim(place) }); openPlace(place, { fly: true }); }, () => words, { id: "q", "data-key": "q", "aria-label": "Search",
      placeholder: app.setup.reads ? "Search, or say a whole trip" : "Search places and addresses" }),
    !at && h("button", { type: "button", class: "plain-icon", "aria-label": "Close and show the map", onclick: home }, icon("close")),
    at && !wide.matches && h("button", { type: "button", class: "plain-icon", "aria-label": "Yours: saved places, my drives", onclick: e => you(e.currentTarget) }, icon("user")),
    at && h("button", { type: "button", class: "directions", "aria-label": "Directions", title: "Directions", onclick: () => openTrip() }, icon("route")));
}
export const slim = ({ id, name, ka, kind, area, line, lat, lng }) => ({ id, name, ka, kind, area, line, lat, lng });
$("found").addEventListener("mousedown", e => e.preventDefault());  // the field keeps the keyboard
