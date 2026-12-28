/* The map: its looks (map or satellite, light or dark), what's drawn on it, and what a click on it means. */
import { $, app, h, icon, store, tell, wide } from "./core.js";

export let map = null;
let drawn = false;  // the style is in, so layers can be added
export const looks = { sat: store.get("satellite", false), traffic: store.get("traffic", false), lines: store.get("lines", false), speeds: store.get("speeds", false) };
const still = matchMedia("(prefers-reduced-motion: reduce)");
const EMPTY = { type: "FeatureCollection", features: [] };
const data = {};  // what each source holds, kept because changing the style throws the sources away
const CASE = ["match", ["get", "kind"], "walk", "rgba(0,0,0,0)", ["get", "case"]];
const width = (thin, thick) => ["interpolate", ["linear"], ["zoom"], 9, thin, 16, thick];
const ROUND = { "line-cap": "round", "line-join": "round" };

/* From the bottom up. filter splits one source over several layers. */
const LAYERS = [
  ["reach", "reach", "fill", { "fill-color": ["get", "colour"], "fill-opacity": ["get", "opacity"] }],
  ["reach-edge", "reach", "line", { "line-color": ["get", "colour"], "line-width": 1.5, "line-opacity": 0.7 }],
  ["buses", "buses", "line", { "line-color": ["get", "colour"], "line-width": width(0.8, 4), "line-opacity": 0.55 }, ROUND],
  ["metro-case", "metro", "line", { "line-color": ["get", "case"], "line-width": width(5, 11) }, ROUND],
  ["metro", "metro", "line", { "line-color": ["get", "colour"], "line-width": width(3, 7) }, ROUND],
  ["roads", "roads", "line", { "line-color": ["get", "colour"], "line-width": width(3, 7) }, ROUND],
  ["others-case", "others", "line", { "line-color": CASE, "line-width": width(5.5, 9) }, ROUND],
  ["others", "others", "line", { "line-color": ["get", "colour"], "line-width": width(3.5, 6) }, ROUND, ["!=", ["get", "kind"], "walk"]],
  ["chosen-case", "chosen", "line", { "line-color": CASE, "line-width": width(8.5, 14) }, ROUND],
  ["chosen", "chosen", "line", { "line-color": ["get", "colour"], "line-width": width(5, 9) }, ROUND, ["!=", ["get", "kind"], "walk"]],
  ["walks", "chosen", "line", { "line-color": ["get", "colour"], "line-width": 4.5, "line-dasharray": [0.1, 1.8] }, ROUND, ["==", ["get", "kind"], "walk"]],
  ["bus-stops", "bus-stops", "circle", { "circle-radius": width(2, 6), "circle-color": ["get", "fill"], "circle-stroke-width": 2, "circle-stroke-color": ["get", "colour"] }, {}, null, 13.2],
  ["stations", "stations", "circle", { "circle-radius": width(3, 7), "circle-color": ["get", "fill"], "circle-stroke-width": width(2, 3.5), "circle-stroke-color": ["get", "colour"] }],
  ["ruler", "ruler", "line", { "line-color": ["get", "colour"], "line-width": 3.5, "line-dasharray": [1.5, 1.5] }],
  ["ruler-ends", "ruler-ends", "circle", { "circle-radius": 5.5, "circle-color": ["get", "fill"], "circle-stroke-width": 3, "circle-stroke-color": ["get", "colour"] }],
  ["spots", "spots", "circle", { "circle-radius": width(6, 10), "circle-color": ["get", "colour"], "circle-stroke-width": 2, "circle-stroke-color": ["get", "fill"], "circle-opacity": ["get", "opacity"] }],
  ["spot-names", "spots", "symbol", { "text-color": ["get", "ink"], "text-halo-color": ["get", "fill"], "text-halo-width": 1.6 },
    { "text-field": ["get", "name"], "text-size": 13, "text-font": ["DIN Pro Medium", "Arial Unicode MS Regular"], "text-offset": [0, 1.1], "text-anchor": "top", "text-optional": true }, null, 14],
];
const CLICKED = ["others", "spots", "stations", "bus-stops", "roads"];
export const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const feature = (coordinates, properties = {}, type = "LineString") => ({ type: "Feature", properties, geometry: { type, coordinates } });

/* Puts features in a source, now or as soon as the map can take them. */
export function put(source, features = []) {
  data[source] = { type: "FeatureCollection", features };
  if (drawn) map.getSource(source)?.setData(data[source]);
}

async function style() {
  if (!looks.sat) return "mapbox://styles/mapbox/standard";
  // This account has no raster tiles, so the imagery comes from Mapbox's static tiles (PRODUCT.md, Limits).
  const token = mapboxgl.accessToken;
  const reply = await fetch(`https://api.mapbox.com/styles/v1/mapbox/satellite-streets-v12?access_token=${token}`);
  if (!reply.ok) throw new Error("The satellite pictures aren't answering. Showing the map.");
  const said = await reply.json();
  for (const [id, one] of Object.entries(said.sources)) {
    if (one.type === "raster") said.sources[id] = { type: "raster", tileSize: 512, maxzoom: 19, attribution: "© Mapbox © OpenStreetMap © Maxar",
      tiles: [`https://api.mapbox.com/styles/v1/mapbox/satellite-v9/tiles/512/{z}/{x}/{y}?access_token=${token}`] };
  }
  return said;
}
const config = () => looks.sat ? {} : { config: { basemap: { lightPreset: theme.dark ? "night" : "day", show3dObjects: false } } };

export function startMap() {
  const note = text => $("map").replaceChildren(h("p", { class: "map-note" }, text));
  if (!app.setup.map_token) return note("The map needs a public Mapbox token (pk.) in .env. Searches and times still work.");
  if (!window.mapboxgl) return note("The map didn't load. Check the connection and reload. Searches and times still work.");
  mapboxgl.accessToken = app.setup.map_token;
  const seen = store.get("view", { center: [44.80, 41.712], zoom: 12 });
  try {
    map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/standard", ...(looks.sat ? {} : config()), ...seen, minZoom: 7,
      attributionControl: false, logoPosition: "bottom-right", dragRotate: false, pitchWithRotate: false, touchPitch: false });
  } catch {
    map = null;
    return note("This browser can't draw the map. Searches and times still work.");
  }
  map.touchZoomRotate.disableRotation();
  map.keyboard.disableRotation();
  map.addControl(new mapboxgl.AttributionControl({ compact: true }), "bottom-right");
  me = new mapboxgl.GeolocateControl({ positionOptions: { enableHighAccuracy: true }, trackUserLocation: true, showUserHeading: true, fitBoundsOptions: { maxZoom: 15 } });
  map.addControl(me);
  me.on("error", () => tell("Your location isn't available. Allow it for this page and try again.", { bad: true }));
  me.on("geolocate", e => { here = { lng: e.coords.longitude, lat: e.coords.latitude }; });
  map.on("style.load", dress);
  map.on("moveend", () => {
    const { lng, lat } = map.getCenter();
    store.set("view", { center: [lng, lat], zoom: map.getZoom() });
    declutter();
    dispatchEvent(new Event("moved"));
  });
  map.on("click", clicked);
  map.on("contextmenu", e => { e.preventDefault(); asked(e.lngLat, e.originalEvent); });
  longPress();
  for (const id of CLICKED) {
    map.on("mouseenter", id, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", id, () => { map.getCanvas().style.cursor = ""; });
  }
  addEventListener("theme", () => {
    if (drawn && !looks.sat) map.setConfigProperty("basemap", "lightPreset", theme.dark ? "night" : "day");
    dispatchEvent(new Event("paint"));
  });
  if (looks.sat) wear();
}

/* Everything of ours, on a style that has just come in. */
function dress() {
  const below = looks.sat ? map.getStyle().layers.find(one => one.type === "symbol")?.id : undefined;
  const add = layer => {
    const over = layer.type === "symbol" || layer.type === "circle";
    map.addLayer(looks.sat ? layer : { ...layer, slot: over ? "top" : "middle" }, over ? undefined : below);
  };
  map.addSource("traffic", { type: "vector", url: "mapbox://mapbox.mapbox-traffic-v1" });
  add({ id: "traffic", type: "line", source: "traffic", "source-layer": "traffic", minzoom: 8,
    layout: { ...ROUND, visibility: looks.traffic ? "visible" : "none" },
    paint: { "line-width": width(1.3, 5), "line-offset": width(0.5, 4), "line-emissive-strength": 1,
      "line-color": ["match", ["get", "congestion"], "low", "#2fa866", "moderate", "#e08a00", "heavy", "#d0342c", "severe", "#7d1414", "rgba(0,0,0,0)"] } });
  for (const [id, source, type, paint, layout = {}, filter = null, minzoom = 0] of LAYERS) {
    if (!map.getSource(source)) map.addSource(source, { type: "geojson", data: data[source] || EMPTY, tolerance: 0 });
    // Our colours stay as they are at night: Standard would dim them with its lights.
    const lit = type === "symbol" ? { "text-emissive-strength": 1 } : { [`${type}-emissive-strength`]: 1 };
    add({ id, type, source, paint: { ...paint, ...lit }, layout, minzoom, ...(filter && { filter }) });
  }
  drawn = true;
  if (!looks.sat) map.setConfigProperty("basemap", "lightPreset", theme.dark ? "night" : "day");
}

export async function wear() {
  try {
    const next = await style();
    drawn = false;
    map.setStyle(next, { diff: false, ...config() });
  } catch (problem) {
    looks.sat = false;
    tell(problem.message, { bad: true });
  }
}
export function look(name, to) {
  looks[name] = to;
  store.set({ sat: "satellite" }[name] || name, to);
  if (!map) return;
  if (name === "sat") wear();
  if (name === "traffic" && drawn) map.setLayoutProperty("traffic", "visibility", to ? "visible" : "none");
  dispatchEvent(new Event("looks"));
}

/* A click: on something of ours, on something the map names, or on nothing. */
const taps = [];  // whoever takes clicks first: the ruler, while it measures
export const onTap = (does, first = false) => { first ? taps.unshift(does) : taps.push(does); return () => taps.splice(taps.indexOf(does), 1); };
function clicked(e) {
  const box = [[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]];
  let hit = drawn ? map.queryRenderedFeatures(box, { layers: CLICKED })[0] : null, named = null;
  if (!hit && drawn) {
    try {
      named = looks.sat
        ? map.queryRenderedFeatures(box).find(one => /poi|transit|airport/.test(one.sourceLayer || ""))
        : map.queryRenderedFeatures(e.point, { target: { featuresetId: "poi", importId: "basemap" } })[0];
    } catch { /* a style without them */ }
  }
  const what = hit ? { layer: hit.layer.id, ...hit.properties, at: hit.geometry.type === "Point" ? hit.geometry.coordinates : null }
    : named ? { layer: "named", name: named.properties.name || named.properties.name_en || "", at: named.geometry?.type === "Point" ? named.geometry.coordinates : null } : null;
  for (const take of [...taps]) if (take(e.lngLat, what)) return;
}
let asked = () => {};
export const onAsk = does => { asked = does; };
function longPress() {
  // Phones have no right button, and iPhones don't tell of a long press.
  let timer, from;
  const forget = () => clearTimeout(timer);
  map.on("touchstart", e => {
    forget();
    if (e.points.length !== 1) return;
    from = e.point;
    const at = e.lngLat, touch = e.originalEvent.touches[0], where = { clientX: touch.clientX, clientY: touch.clientY };
    timer = setTimeout(() => { navigator.vibrate?.(12); asked(at, where); }, 550);
  });
  map.on("touchmove", e => { if (from && Math.hypot(e.point.x - from.x, e.point.y - from.y) > 9) forget(); });
  for (const over of ["touchend", "touchcancel", "movestart", "contextmenu"]) map.on(over, forget);
}

/* Where the person is */
let me = null, here = null;
export const findMe = () => me ? me.trigger() : tell("There's no map to show it on.", { bad: true });
export function whereAmI() {
  return new Promise((done, fail) => {
    if (!navigator.geolocation || !isSecureContext) return fail(new Error("This browser can't give your location here. Type where you are."));
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => { here = { lat: coords.latitude, lng: coords.longitude }; done(here); },
      () => fail(new Error("Your location isn't available. Allow it for this page, or type where you are.")),
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 });
  });
}

/* Moving there, clear of the panels */
export const sheetTop = () => wide.matches ? innerHeight : $("sheet").getBoundingClientRect().top;
export function room() {
  if (wide.matches) return { left: $("side").getBoundingClientRect().right + 50, right: 90, top: 80, bottom: 60 };
  return { left: 44, right: 44, top: $("bar").getBoundingClientRect().bottom + 50, bottom: Math.min(innerHeight - sheetTop(), innerHeight * 0.55) + 40 };
}
export function fit(spots, maxZoom = 15.5) {
  if (!map || !spots.length) return;
  const bounds = new mapboxgl.LngLatBounds();
  spots.forEach(at => bounds.extend(at));
  map.fitBounds(bounds, { padding: room(), maxZoom, duration: still.matches ? 0 : 700 });
}
export const flyTo = (at, zoom = 15.5) => fit([at], Math.max(zoom, Math.min(map?.getZoom() ?? 0, 17)));
export const centre = () => map ? map.getCenter() : { lat: 41.697, lng: 44.799 };

/* Pins and tags: real buttons over the map. group: all of one kind go together. */
const groups = {};
export function clear(group) {
  (groups[group] || []).forEach(one => one.remove());
  groups[group] = [];
}
export function stick(group, element, at, { anchor = "center", offset = [0, 0] } = {}) {
  if (!map) return;
  (groups[group] ??= []).push(new mapboxgl.Marker({ element, anchor, offset }).setLngLat(at).addTo(map));
}
/* Tags that would cover each other or a pin wait until there's room for them. The chosen way's always shows. */
export const declutter = () => requestAnimationFrame(() => {
  const kept = [], box = one => one.getBoundingClientRect(), all = names => [...$("map").querySelectorAll(names)];
  const free = (a, over) => over.every(b => a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom);
  const pins = all(".pin, .badge, .dot").map(box);
  for (const one of [...all(".tag.on"), ...all(".tag:not(.on, .small)"), ...all(".tag.small")]) {
    const at = box(one), shown = one.classList.contains("on") || free(at, [...kept, ...pins]);
    one.style.visibility = shown ? "" : "hidden";
    if (shown) kept.push(at);
  }
});
export function pin(group, at, name = "") {
  stick(group, h("div", { class: "pin", role: "img", "aria-label": name }, h("i")), at, { anchor: "bottom", offset: [0, 4] });
}
export const dot = (group, at, name = "") => stick(group, h("div", { class: "dot", role: "img", "aria-label": name }), at);
export const badge = (group, at, kind, name) => stick(group, h("div", { class: "badge", role: "img", "aria-label": name }, icon(kind, 16)), at);
