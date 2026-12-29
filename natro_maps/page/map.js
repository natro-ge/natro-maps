/* The map: its looks (map or satellite, light or dark), what's drawn on it, and what a click on it means. */
import { $, app, h, icon, store, tell, wide } from "./core.js";

export let map = null;
let drawn = false;  // the style is in, so layers can be added
export const looks = { sat: store.get("satellite", false), traffic: store.get("traffic", false), speeds: store.get("speeds", false), trains: store.get("trains", false), hills: store.get("hills", false) };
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
  ["metro-case", "metro", "line", { "line-color": ["get", "case"], "line-width": width(5, 11) }, ROUND],
  ["metro", "metro", "line", { "line-color": ["get", "colour"], "line-width": width(3, 7) }, ROUND],
  ["roads", "roads", "line", { "line-color": ["get", "colour"], "line-width": width(3, 7) }, ROUND],
  ["bus-line-case", "bus-line", "line", { "line-color": ["get", "case"], "line-width": width(5.5, 11) }, ROUND],
  ["bus-line", "bus-line", "line", { "line-color": ["get", "colour"], "line-width": width(3.2, 7) }, ROUND],
  ["others-case", "others", "line", { "line-color": CASE, "line-width": width(6, 10) }, ROUND],
  ["others", "others", "line", { "line-color": ["get", "colour"], "line-width": width(3.8, 6.5) }, ROUND],
  ["lit", "lit", "line", { "line-color": ["get", "colour"], "line-width": width(16, 26), "line-opacity": 0.32 }, ROUND],
  ["chosen-case", "chosen", "line", { "line-color": CASE, "line-width": width(7.5, 13) }, ROUND],
  ["chosen", "chosen", "line", { "line-color": ["get", "colour"], "line-width": width(5, 9.5) }, ROUND, ["!=", ["get", "kind"], "walk"]],
  ["walks", "chosen", "line", { "line-color": ["get", "colour"], "line-width": 4.5, "line-dasharray": [0.1, 1.8] }, ROUND, ["==", ["get", "kind"], "walk"]],
  ["city-stops", "city-stops", "circle", { "circle-radius": width(2, 7), "circle-color": ["get", "colour"], "circle-stroke-width": 2, "circle-stroke-color": ["get", "fill"] }, {}, null, 12.5],
  ["line-stops", "line-stops", "circle", { "circle-radius": width(1.5, 7), "circle-color": ["get", "fill"], "circle-stroke-width": width(1.2, 3), "circle-stroke-color": ["get", "colour"] }],
  ["stations", "stations", "circle", { "circle-radius": width(3, 7), "circle-color": ["get", "fill"], "circle-stroke-width": width(2, 3.5), "circle-stroke-color": ["get", "colour"] }],
  ["grip", "chosen", "line", { "line-color": "#000", "line-width": 24, "line-opacity": 0.01 }, ROUND, ["==", ["get", "kind"], "drive"]],
  ["ruler", "ruler", "line", { "line-color": ["get", "colour"], "line-width": 3 }, ROUND],
  ["spots", "spots", "circle", { "circle-radius": width(6, 10), "circle-color": ["get", "colour"], "circle-stroke-width": 2, "circle-stroke-color": ["get", "fill"], "circle-opacity": ["get", "opacity"] }, {}, ["!", ["has", "sign"]]],
  ["spot-signs", "spots", "symbol", { "icon-opacity": ["get", "opacity"] }, { "icon-image": ["get", "sign"], "icon-size": width(0.55, 1), "icon-allow-overlap": true, "icon-ignore-placement": true }, ["has", "sign"]],
  ["spot-names", "spots", "symbol", { "text-color": ["get", "ink"], "text-halo-color": ["get", "fill"], "text-halo-width": 1.6 },
    { "text-field": ["get", "name"], "text-size": 13, "text-font": ["DIN Pro Medium", "Arial Unicode MS Regular"], "text-offset": ["case", ["has", "sign"], ["literal", [0, 1.4]], ["literal", [0, 1.1]]], "text-anchor": "top", "text-optional": true }, null, 14],
];
const CLICKED = ["others", "spots", "spot-signs", "stations", "line-stops", "city-stops", "roads"];
/* Live traffic: thin, and only on the roads people drive far on. The smaller ones come as one zooms in. */
const BIG = ["motorway", "motorway_link", "trunk", "trunk_link", "primary"], MIDDLE = [...BIG, "secondary"], SMALL = [...MIDDLE, "tertiary", "link"];
const only = names => ["match", ["get", "class"], names, true, false];
const TRAFFIC = {
  traffic: { filter: ["step", ["zoom"], only(BIG), 13, only(MIDDLE), 15, only(SMALL)], width: width(0.9, 3) },
};
export const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const feature = (coordinates, properties = {}, type = "LineString") => ({ type: "Feature", properties, geometry: { type, coordinates } });

/* Puts features in a source, now or as soon as the map can take them. */
export function put(source, features = []) {
  data[source] = { type: "FeatureCollection", features };
  if (drawn) map.getSource(source)?.setData(data[source]);
}

/* An icon on a disc, as one picture for the map, so that places close together cover each other whole. Its name is known at once, the picture comes a moment later. */
const signs = new Map();  // name -> the picture, or null until it's drawn
export function sign(name, colour, edge) {
  const id = `${name} ${colour} ${edge}`;
  if (signs.has(id)) return id;
  signs.set(id, null);
  const drawing = icon(name, 20), side = 96, inner = 51, image = new Image(inner, inner);  // three times its size on the map, sharp on a phone
  for (const [key, to] of Object.entries({ width: inner, height: inner, stroke: edge, color: edge, "stroke-width": 2.2 })) drawing.setAttribute(key, to);
  image.onload = () => {
    const pen = Object.assign(document.createElement("canvas"), { width: side, height: side }).getContext("2d");
    for (const [radius, fill] of [[side / 2, edge], [side / 2 - 6, colour]]) {
      pen.beginPath();
      pen.arc(side / 2, side / 2, radius, 0, 2 * Math.PI);
      pen.fillStyle = fill;
      pen.fill();
    }
    pen.drawImage(image, (side - inner) / 2, (side - inner) / 2, inner, inner);
    signs.set(id, pen.getImageData(0, 0, side, side));
    if (drawn) hang(id);
  };
  image.src = `data:image/svg+xml,${encodeURIComponent(new XMLSerializer().serializeToString(drawing))}`;
  return id;
}
const hang = id => { if (signs.get(id) && !map.hasImage(id)) map.addImage(id, signs.get(id), { pixelRatio: 3 }); };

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
const config = () => looks.sat ? {} : { config: { basemap: { lightPreset: theme.dark ? "night" : "day", show3dObjects: looks.hills } } };

export function startMap() {
  const note = text => $("map").replaceChildren(h("p", { class: "map-note" }, text));
  if (!app.setup.map_token) return note("The map needs a public Mapbox token (pk.) in .env. Searches and times still work.");
  if (!window.mapboxgl) return note("The map didn't load. Check the connection and reload. Searches and times still work.");
  mapboxgl.accessToken = app.setup.map_token;
  const { center, zoom, pitch = 0, bearing = 0 } = store.get("view", { center: [44.80, 41.712], zoom: 12 });
  try {
    map = new mapboxgl.Map({ container: "map", style: "mapbox://styles/mapbox/standard", ...(looks.sat ? {} : config()), center, zoom, ...(looks.hills && { pitch, bearing }), minZoom: 7, maxPitch: 80,
      attributionControl: false, logoPosition: "bottom-right", dragRotate: false, touchPitch: false });
  } catch {
    map = null;
    return note("This browser can't draw the map. Searches and times still work.");
  }
  turnable(looks.hills);
  last = { center: map.getCenter(), zoom };
  map.addControl(new mapboxgl.AttributionControl({ compact: true }), "bottom-right");
  me = new mapboxgl.GeolocateControl({ positionOptions: { enableHighAccuracy: true }, trackUserLocation: true, showUserHeading: true, fitBoundsOptions: { maxZoom: 15, get pitch() { return tilted().pitch; } } });
  map.addControl(me);
  me.on("error", () => tell("Your location isn't available. Allow it for this page and try again.", { bad: true }));
  me.on("geolocate", e => { here = { lng: e.coords.longitude, lat: e.coords.latitude }; });
  map.on("style.load", dress);
  map.on("moveend", () => {
    const { lng, lat } = map.getCenter();
    store.set("view", { center: [lng, lat], zoom: map.getZoom(), pitch: map.getPitch(), bearing: map.getBearing() });
    settled();
    declutter();
    // Turned or tilted, it's still the same part of the map.
    const from = map.project(last.center), to = map.project([lng, lat]);
    if (Math.hypot(from.x - to.x, from.y - to.y) < 24 && Math.abs(last.zoom - map.getZoom()) < 0.1) return;
    last = { center: { lng, lat }, zoom: map.getZoom() };
    dispatchEvent(new Event("moved"));
  });
  map.on("click", clicked);
  pulls();
  let swung = false;  // the right button turned the map: it wasn't a click
  map.on("mousedown", () => { swung = false; });
  for (const how of ["rotatestart", "pitchstart"]) map.on(how, () => { swung = true; });
  map.on("contextmenu", e => { e.preventDefault(); if (!swung) asked(e.lngLat, e.originalEvent); });
  longPress();
  for (const id of CLICKED) {
    map.on("mouseenter", id, () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", id, () => { map.getCanvas().style.cursor = ""; });
  }
  addEventListener("theme", () => {
    if (drawn && !looks.sat) map.setConfigProperty("basemap", "lightPreset", theme.dark ? "night" : "day");
    if (map.getLayer("hill-shade")) for (const [name, to] of Object.entries(shades())) map.setPaintProperty("hill-shade", name, to);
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
  for (const [id, { filter, width: wide }] of Object.entries(TRAFFIC)) add({ id, type: "line", source: "traffic", "source-layer": "traffic", minzoom: 8, filter,
    layout: { ...ROUND, visibility: looks[id] ? "visible" : "none" },
    paint: { "line-width": wide, "line-offset": width(0.6, 3), "line-emissive-strength": 1, "line-opacity": ["match", ["get", "congestion"], "low", 0.65, 0.95],
      "line-color": ["match", ["get", "congestion"], "low", "#4dbb7c", "moderate", "#f29d1f", "heavy", "#e0453a", "severe", "#94201c", "rgba(0,0,0,0)"] } });
  for (const [id, source, type, paint, layout = {}, filter = null, minzoom = 0] of LAYERS) {
    if (!map.getSource(source)) map.addSource(source, { type: "geojson", data: data[source] || EMPTY, tolerance: 0, lineMetrics: type === "line" });
    // Our colours stay as they are at night: Standard would dim them with its lights.
    const lit = type === "symbol" ? { "text-emissive-strength": 1, "icon-emissive-strength": 1 } : { [`${type}-emissive-strength`]: 1 };
    add({ id, type, source, paint: { ...paint, ...lit }, layout, minzoom, ...(filter && { filter }) });
  }
  drawn = true;
  if (looks.hills) raise();
  for (const id of signs.keys()) hang(id);  // the last style took them with it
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
  if (name === "hills") tilt();
  if (name in TRAFFIC && drawn) map.setLayoutProperty(name, "visibility", to ? "visible" : "none");
  dispatchEvent(new Event("looks"));
}

/* 3D: the map tilted, on its hills and with its buildings. Flat, it can't be turned. */
const TILT = 60, THROUGH = ["metro", "bus-line", "others", "chosen", "walks"];
let goal = null, last = null;  // the tilt it's on its way to. Where it was when that was last told
const tilted = () => looks.hills ? { pitch: goal ?? map.getPitch(), bearing: map.getBearing() } : { pitch: 0, bearing: 0 };
function turnable(to) {
  for (const one of [map.dragRotate, map.touchPitch]) to ? one.enable() : one.disable();
  for (const one of [map.touchZoomRotate, map.keyboard]) to ? one.enableRotation() : one.disableRotation();
}
function tilt() {
  turnable(looks.hills);
  if (looks.hills && drawn) raise();
  map.stop();
  goal = looks.hills ? TILT : 0;
  map.easeTo({ pitch: goal, ...(!looks.hills && { bearing: 0 }), duration: still.matches ? 0 : 900 });
}
function settled() {
  goal = null;
  if (looks.hills || !drawn || !map.getSource("hills")) return;
  if (map.getPitch() > 0.5) return void map.easeTo({ pitch: 0, bearing: 0, duration: still.matches ? 0 : 300 });  // something stopped it halfway
  lower();
}
export const faceNorth = () => map.easeTo({ bearing: 0, duration: still.matches ? 0 : 500 });
const shades = () => theme.dark ? { "hillshade-shadow-color": "#04070c", "hillshade-highlight-color": "rgba(150, 185, 225, .75)", "hillshade-accent-color": "#0b121b", "hillshade-emissive-strength": 1 }
  : { "hillshade-shadow-color": "#2f5a3a", "hillshade-highlight-color": "rgba(255, 255, 255, .35)", "hillshade-accent-color": "#3f6b45", "hillshade-emissive-strength": 0 };
/* Standard has hills of its own, but they go flat as one comes near. These are as high as they are. */
function raise() {
  if (map.getSource("hills")) return;
  map.addSource("hills", { type: "raster-dem", url: "mapbox://mapbox.mapbox-terrain-dem-v1", tileSize: 512, maxzoom: 14 });
  map.setTerrain({ source: "hills", exaggeration: 1 });
  if (looks.sat) return;  // the pictures have their own shadows, and their buildings lie flat
  map.addLayer({ id: "hill-shade", type: "hillshade", source: "hills", slot: "bottom", paint: { "hillshade-exaggeration": 0.5, "hillshade-illumination-anchor": "map", ...shades() } });
  // Lines lie on the ground, behind the buildings. One more just over each of them shows faintly through what's in front.
  for (const id of THROUGH) {
    const [, source, type, paint, layout, filter] = LAYERS.find(one => one[0] === id);
    map.addLayer({ id: `${id}-through`, type, source, slot: "middle", layout: { ...layout, "line-z-offset": 1.5, "line-elevation-reference": "ground" },
      paint: { ...paint, "line-occlusion-opacity": 0.4, "line-emissive-strength": 1 }, ...(filter && { filter }) });
  }
  map.setConfigProperty("basemap", "show3dObjects", true);
}
function lower() {
  for (const id of ["hill-shade", ...THROUGH.map(id => `${id}-through`)]) if (map.getLayer(id)) map.removeLayer(id);
  map.setTerrain();
  map.removeSource("hills");
  if (!looks.sat) map.setConfigProperty("basemap", "show3dObjects", false);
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
    : named ? { layer: "named", bus: [named.properties.transit_mode, named.properties.mode].includes("bus"), name: named.properties.name || named.properties.name_en || "", at: named.geometry?.type === "Point" ? named.geometry.coordinates : null } : null;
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

/* Pulling the chosen road onto another street, with a mouse. may(): whether it can be now. does(from, to): [lng, lat] */
let pull = { may: () => false, does: () => {} };
export const onPull = (may, does) => { pull = { may, does }; };
function pulls() {
  const knob = h("div", { class: "knob" }, h("span", {}, "Go through here")), mark = new mapboxgl.Marker({ element: knob });
  let from = null, to = null, start = null;
  const over = e => { to = e.lngLat; mark.setLngLat(to); };
  const done = keep => {
    const far = keep && Math.hypot(map.project(to).x - start.x, map.project(to).y - start.y) > 8, ends = [from.toArray(), to.toArray()];
    map.off("mousemove", over);
    document.removeEventListener("mouseup", drop);
    document.removeEventListener("keydown", stop, true);
    from = null;
    knob.classList.remove("on");
    mark.remove();
    map.getCanvas().style.cursor = "";
    if (far) pull.does(...ends);
  };
  const drop = () => done(true), stop = e => { if (e.key === "Escape") { e.stopPropagation(); done(false); } };
  map.on("mousemove", "grip", e => {
    if (from || e.originalEvent.target !== map.getCanvas() || !pull.may()) return;  // not on a pin or a tag
    mark.setLngLat(e.lngLat).addTo(map);
    map.getCanvas().style.cursor = "grab";
  });
  map.on("mouseleave", "grip", () => { if (!from) { mark.remove(); map.getCanvas().style.cursor = ""; } });
  map.on("mousedown", "grip", e => {
    if (e.originalEvent.button || e.originalEvent.target !== map.getCanvas() || !pull.may()) return;
    e.preventDefault();  // the map itself stays
    from = to = e.lngLat;
    start = e.point;
    mark.setLngLat(from).addTo(map);
    knob.classList.add("on");
    map.on("mousemove", over);
    document.addEventListener("mouseup", drop);
    document.addEventListener("keydown", stop, true);
  });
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
export const sheetTop = () => wide.matches || !$("sheet").getClientRects().length ? innerHeight : $("sheet").getBoundingClientRect().top;
export function room() {
  if (wide.matches) return { left: $("side").getBoundingClientRect().right + 50, right: 90, top: 80, bottom: 60 };
  return { left: 44, right: 44, top: $("bar").getBoundingClientRect().bottom + 50, bottom: Math.min(innerHeight - sheetTop(), innerHeight * 0.55) + 40 };
}
export function fit(spots, maxZoom = 15.5) {
  if (!map || !spots.length) return;
  const bounds = new mapboxgl.LngLatBounds();
  spots.forEach(at => bounds.extend(at));
  map.fitBounds(bounds, { padding: room(), maxZoom, ...tilted(), duration: still.matches ? 0 : 700 });
}
export const flyTo = (at, zoom = 15.5) => fit([at], Math.max(zoom, Math.min(map?.getZoom() ?? 0, 17)));
/* The part of the map one looks at. Tilted, it shows as far as the horizon: then it's what a flat one would show there. */
export function seen() {
  if (!looks.hills) { const box = map.getBounds(); return { south: box.getSouth(), west: box.getWest(), north: box.getNorth(), east: box.getEast() }; }
  const { lng, lat } = map.getCenter(), { clientWidth, clientHeight } = map.getContainer(), pixel = 360 / (512 * 2 ** map.getZoom());
  const across = clientWidth / 2 * pixel, up = clientHeight / 2 * pixel * Math.cos(lat * Math.PI / 180);
  return { south: lat - up, west: lng - across, north: lat + up, east: lng + across };
}
export const centre = () => map ? map.getCenter() : { lat: 41.697, lng: 44.799 };

/* Pins and tags: real buttons over the map. group: all of one kind go together. */
const groups = {};
export function clear(group) {
  (groups[group] || []).forEach(one => one.remove());
  groups[group] = [];
}
/* moves(at): it can be dragged, and was let go there. moving(at): it's on its way, however little. */
export function stick(group, element, at, { anchor = "center", offset = [0, 0], moves = null, moving = null } = {}) {
  if (!map) return;
  const one = new mapboxgl.Marker({ element, anchor, offset, draggable: !!moves }).setLngLat(at).addTo(map);
  if (moves) {
    element.classList.add("movable");
    const from = one.getLngLat(), far = () => { const a = map.project(from), b = map.project(one.getLngLat()); return Math.hypot(a.x - b.x, a.y - b.y) > 8; };
    one.on("dragend", () => moving || far() ? moves(one.getLngLat()) : one.setLngLat(from));  // a click isn't a move
    if (moving) one.on("drag", () => moving(one.getLngLat()));
  }
  (groups[group] ??= []).push(one);
}
/* Tags that would cover each other or a pin wait until there's room for them. The chosen way's always shows. */
const BESIDE = [[0, 0], [0, -32], [0, 32], [46, 0], [-46, 0]];  // where a jam's tag goes when something's on its spot
export const declutter = () => requestAnimationFrame(() => {
  const kept = [], box = one => one.getBoundingClientRect(), all = names => [...$("map").querySelectorAll(names)];
  const free = (a, over) => over.every(b => a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom);
  const pins = all(".pin, .badge, .dot").map(box);
  for (const one of [...all(".tag.on"), ...all(".tag:not(.on, .small)"), ...all(".tag.jam"), ...all(".tag.small:not(.jam)")]) {
    let at, shown;
    for (const [x, y] of one.classList.contains("jam") ? BESIDE : [[0, 0]]) {
      if (one.style.translate || x || y) one.style.translate = `${x}px ${y}px`;
      at = box(one);
      if (shown = one.classList.contains("on") || free(at, [...kept, ...pins])) break;
    }
    one.style.visibility = shown ? "" : "hidden";
    if (shown) kept.push(at);
  }
});
export function pin(group, at, name = "", moves = null) {
  stick(group, h("div", { class: "pin", role: "img", "aria-label": name, title: moves && `${name}. Drag to move it` }, h("i")), at, { anchor: "bottom", offset: [0, 4], moves });
}
export const dot = (group, at, name = "", moves = null) => stick(group, h("div", { class: "dot", role: "img", "aria-label": name, title: moves && `${name}. Drag to move it` }), at, { moves });
export const badge = (group, at, kind, name, moves = null) => stick(group, h("div", { class: "badge", role: "img", "aria-label": name, title: moves && `${name}. Drag to move it` }, icon(kind, 16)), at, { moves });
