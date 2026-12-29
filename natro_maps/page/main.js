/* Puts the page together: the buttons around the map, the phone's sheet, the keys, and what's needed to begin. */
import { $, app, call, close, closeMenu, h, icon, kindIcon, menu, open, start, store, tell, top, wide } from "./core.js";
import { finding, many, NAMED, pointOf, stopFinding } from "./find.js";
import { faceNorth, findMe, look, looks, map, sheetTop, startMap } from "./map.js";
import { openPlace } from "./places.js";
import { reopen } from "./trip.js";
import "./buses.js";
import { startMoving } from "./moving.js";
import "./trains.js";
import { listen, measure, measuring, startLayers, stopMeasuring, toggleLayers, unpacked, you } from "./extras.js";

/* Around the map */
const CHIPS = { metro: "Metro", pharmacy: "Pharmacy", fuel: "Fuel", grocery: "Grocery", cafe: "Cafe", atm: "ATM", parking: "Parking" };
function chips() {
  const kinds = app.setup.kinds.filter(kind => !NAMED.includes(kind)), first = Object.keys(CHIPS).filter(kind => kinds.includes(kind)), rest = kinds.filter(kind => !first.includes(kind));
  $("chips").replaceChildren(...(app.setup.buses ? [h("button", { type: "button", class: "of-bus", onclick: () => open("buses", {}) }, icon("bus", 18), "Buses")] : []), ...first.map(kind => h("button", { type: "button", class: `of-${kind}`, onclick: () => open("kind", { kind }) }, icon(kindIcon(kind), 18), CHIPS[kind])),
    ...(rest.length ? [h("button", { type: "button", "aria-haspopup": "menu", "aria-label": "More kinds of place", title: "More", onclick: e => menu(e.currentTarget, "", rest.map(kind => [kindIcon(kind), many(kind), () => open("kind", { kind })])) }, icon("more", 18))] : []));
}
$("light").addEventListener("click", () => theme.flip());
$("you").addEventListener("click", e => you(e.currentTarget));
$("locate").addEventListener("click", findMe);
$("measure").addEventListener("click", () => measuring() ? stopMeasuring() : measure());
$("in").addEventListener("click", () => map?.zoomIn());
$("out").addEventListener("click", () => map?.zoomOut());
$("three").addEventListener("click", () => {
  if (!map) return;
  look("hills", !looks.hills);
  $("three").setAttribute("aria-pressed", String(looks.hills));
  if (!looks.hills || store.get("turned")) return;
  store.set("turned", true);
  tell(matchMedia("(pointer: fine)").matches ? "Drag with the right mouse button to look around." : "Turn the map with two fingers. Slide both up or down to tilt it.");
});
$("north").addEventListener("click", () => faceNorth());
function needle() {
  const turn = map.getBearing();
  $("north").hidden = Math.abs(turn) < 1;
  $("north").firstChild.style.transform = `rotate(${-turn}deg)`;
}
$("layers").addEventListener("click", () => toggleLayers());
for (const [id, name] of [["you", "user"], ["measure", "ruler"], ["locate", "locate"], ["in", "plus"], ["out", "minus"]]) $(id).append(icon(name));
$("north").append(icon("north", 30));
const shade = () => $("light").replaceChildren(icon(theme.dark ? "sun" : "moon"));
addEventListener("theme", shade);
shade();

document.addEventListener("keydown", e => {
  const typing = /INPUT|SELECT|TEXTAREA/.test(document.activeElement?.tagName);
  if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    $("bar").querySelector("input")?.focus();
  }
  if (e.key !== "Escape" || e.defaultPrevented) return;
  if (finding()) stopFinding();
  else if (measuring()) stopMeasuring();
  else close();
});

/* The phone's sheet: three heights, moved by its handle or its content. */
let size = "mid", height = 0;
const sheet = $("sheet"), still = matchMedia("(prefers-reduced-motion: reduce)");
function heights() {
  const whole = innerHeight - $("bar").getBoundingClientRect().bottom - 8, inside = finding() ? $("found") : $("panel");
  const content = $("handle").offsetHeight + [...inside.children].reduce((most, one) => Math.max(most, one.offsetTop + one.offsetHeight), 0) + parseFloat(getComputedStyle(inside).paddingBottom);
  const full = Math.min(whole, content);
  return { full, mid: Math.min(full, Math.round(innerHeight * 0.47)), peek: Math.min(full, 118) };
}
function rest(to, from = height) {
  if (wide.matches || top().name === "home" && !finding()) {  // only the search box
    height = 0;
    sheet.style.removeProperty("height");
    document.body.classList.remove("covered");
    return document.documentElement.style.removeProperty("--clear");
  }
  size = to;
  height = finding() ? innerHeight - $("bar").getBoundingClientRect().bottom - 8 : heights()[to];
  const most = Math.max(from, height);
  sheet.style.height = `${most}px`;
  document.documentElement.style.setProperty("--clear", `${Math.min(height, innerHeight * 0.62)}px`);
  document.body.classList.toggle("covered", height > innerHeight * 0.62);
  sheet.getAnimations().forEach(one => one.cancel());
  const settle = () => { sheet.style.height = `${height}px`; };
  if (still.matches || Math.abs(from - height) < 2) return settle();
  const goal = height;
  sheet.animate([{ transform: `translateY(${most - from}px)` }, { transform: `translateY(${most - height}px)` }], { duration: 230, easing: "cubic-bezier(.2,.8,.2,1)" })
    .finished.then(() => { if (goal === height) settle(); }, () => {});
}
addEventListener("panel", e => requestAnimationFrame(() => rest(e.detail.size)));
addEventListener("drawn", () => requestAnimationFrame(() => { if (!drag?.on) rest(size); }));
addEventListener("resize", () => rest(size));
wide.addEventListener("change", () => rest("mid"));

let drag = null;
sheet.addEventListener("touchstart", e => {
  drag = wide.matches || finding() || e.touches.length > 1 ? null : { y: e.touches[0].clientY, from: height, last: e.touches[0].clientY, at: e.timeStamp, speed: 0, on: null };
}, { passive: true });
sheet.addEventListener("touchmove", e => {
  if (!drag) return;
  const y = e.touches[0].clientY, down = y - drag.y;
  drag.on ??= size !== "full" || down > 0 && $("panel").scrollTop <= 0 || !!e.target.closest("#handle");
  if (!drag.on) return;
  if (e.cancelable) e.preventDefault();
  drag.speed = (y - drag.last) / Math.max(1, e.timeStamp - drag.at);
  Object.assign(drag, { last: y, at: e.timeStamp });
  height = Math.max(60, Math.min(heights().full, drag.from - down));
  sheet.getAnimations().forEach(one => one.cancel());
  sheet.style.height = `${height}px`;
  document.documentElement.style.setProperty("--clear", `${Math.min(height, innerHeight * 0.62)}px`);
}, { passive: false });
function drop() {
  const was = drag;
  drag = null;
  if (!was?.on) return;
  const all = heights(), order = ["peek", "mid", "full"], near = order.reduce((a, b) => Math.abs(all[b] - height) < Math.abs(all[a] - height) ? b : a);
  const next = was.speed < -0.35 ? order.find(one => all[one] > height + 4) : was.speed > 0.35 ? order.findLast(one => all[one] < height - 4) : near;
  rest(next || near);
}
sheet.addEventListener("touchend", drop);
sheet.addEventListener("touchcancel", drop);
$("handle").addEventListener("click", () => rest(size === "full" ? "mid" : size === "mid" ? "full" : "mid"));

/* To begin */
async function begin() {
  const query = new URLSearchParams(location.search);
  app.setup = await call("/api/setup");
  startMap();
  startMoving();
  chips();
  $("layers").hidden = $("three").hidden = !map;
  $("three").setAttribute("aria-pressed", String(looks.hills));
  map?.on("rotate", needle);
  if (map) needle();
  const [saved, commutes] = await Promise.all([app.setup.saves ? call("/api/saved").catch(() => null) : null, app.setup.commutes ? call("/api/commutes").catch(() => null) : null]);
  if (saved) app.saved = saved;
  if (commutes) app.commutes = commutes.commutes;
  start();
  document.body.classList.remove("starting");
  startLayers();
  if (app.setup.commutes) listen();
  if (saved) await bringHome();
  try {
    if (query.has("trip")) reopen(unpacked(query.get("trip")));
    if (query.has("stop") && app.setup.buses) open("bus-stop", { id: String(unpacked(query.get("stop")).id) });
    if (query.has("line") && app.setup.buses) { const { id, pattern } = unpacked(query.get("line")); open("bus-line", { id: String(id), pattern }); }
    if (query.has("place")) openPlace(unpacked(query.get("place")), { fly: true });
  } catch { tell("That link isn't whole. Ask for it again.", { bad: true }); }
}
/* Home and work were kept in this browser once. They're brought along the first time. */
async function bringHome() {
  for (const label of ["home", "work"]) {
    const old = store.get(`place:${label}`);
    if (!old) continue;
    try {
      if (!app.saved.places.some(one => one.label === label)) app.saved = await call("/api/saved/places", { ...pointOf(old), name: old.name || label, label });
      store.drop(`place:${label}`);
    } catch { /* the next time */ }
  }
}
begin().catch(e => {
  document.body.classList.remove("starting");
  document.body.classList.add("failed");
  $("panel").replaceChildren(h("div", { class: "words" }, h("p", { class: "wrong" }, e.message), h("button", { type: "button", class: "side", onclick: () => location.reload() }, "Try again")));
});
