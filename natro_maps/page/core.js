/* What every part of the page uses: making elements, asking the server, words for things, and which panel is open. */
export const $ = id => document.getElementById(id);
export const wide = matchMedia("(min-width: 800px)");
export const app = { setup: { kinds: [], metro_lines: [] }, saved: { places: [], trips: [] }, commutes: [] };

/* h("button", { class: "main", onclick: go, "aria-label": "Go" }, "Go"): text is only ever text, never HTML. */
export function h(tag, props = {}, ...inside) {
  const one = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) one.addEventListener(name.slice(2), value);
    else if (name === "class") one.className = value;
    else if (name === "style") for (const [key, to] of Object.entries(value)) one.style.setProperty(key, to);
    else if (["value", "checked", "selected", "disabled", "hidden", "htmlFor"].includes(name)) one[name] = value;
    else one.setAttribute(name, value === true ? "" : value);
  }
  one.append(...present(inside));
  return one;
}
const present = parts => parts.flat().filter(part => part !== null && part !== undefined && part !== false);
/* What an element holds now, instead of what it held. Parts that aren't there are left out */
export const into = (box, ...inside) => box.replaceChildren(...present(inside));

const ICONS = {
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
  route: '<circle cx="6" cy="18.5" r="2.5"/><circle cx="18" cy="5.5" r="2.5"/><path d="M8.5 18.5H16a3.5 3.5 0 0 0 0-7H8a3.5 3.5 0 0 1 0-7h7.5"/>',
  pin: '<path d="M12 21.5s7-6.2 7-11.5a7 7 0 0 0-14 0c0 5.3 7 11.5 7 11.500z"/><circle cx="12" cy="10" r="2.5"/>',
  home: '<path d="M4 11l8-7 8 7v9h-5.500v-5.500h-5V20H4z"/>',
  work: '<rect x="3.5" y="7.5" width="17" height="12.5" rx="2"/><path d="M9 7.500V4.500h6v3M3.5 13h17"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5.200l3.3 2"/>',
  star: '<path d="M12 3.800l2.5 5.200 5.700.8-4.100 4 1 5.700-5.100-2.700-5.100 2.700 1-5.700-4.100-4 5.700-.8z"/>',
  pharmacy: '<path d="M9 4h6v5h5v6h-5v5H9v-5H4V9h5z"/>',
  fuel: '<path d="M5 20.500V5a1.5 1.5 0 0 1 1.5-1.500h6A1.5 1.5 0 0 1 14 5v15.500M3.5 20.500h12M5 11h9M14 13h1.500a1.5 1.5 0 0 1 1.5 1.500V17a1.5 1.5 0 0 0 3 0V9l-3-3"/>',
  charging: '<path d="M13 3L5.5 13.500H12L11 21l7.5-10.500H12z"/>',
  cart: '<path d="M3 4.500h2.500l2.3 11h10l2.200-8H6.200"/><circle cx="9" cy="19.5" r="1.2"/><circle cx="16.5" cy="19.5" r="1.2"/>',
  cafe: '<path d="M5 9h11.500v6a4.5 4.5 0 0 1-4.5 4.500H9.500A4.5 4.5 0 0 1 5 15zM16.5 10.500h1.500a2.5 2.5 0 0 1 0 5h-1.500M8.5 6V4M12.5 6V4"/>',
  food: '<path d="M7 3.500v17M4.5 3.500V8a2.5 2.5 0 0 0 5 0V3.500M17 20.500V3.500c-2.5 1-3.5 4-3.5 7 0 1.5 1 2.5 3.5 2.5"/>',
  atm: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10.500h18M7 14.500h3"/>',
  health: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M12 8v8M8 12h8"/>',
  parking: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9.800 16.500v-9h3a2.700 2.700 0 0 1 0 5.400h-3"/>',
  metro: '<circle cx="12" cy="12" r="9"/><path d="M8 15.800V8.600l4 5 4-5v7.200"/>',
  bus: '<rect x="4.5" y="4" width="15" height="13.5" rx="2.5"/><path d="M4.5 11.500h15M7.5 17.500V20M16.5 17.500V20M8 14.500h.01M16 14.500h.01"/>',
  car: '<path d="M4 16.500v-4l2-5.500a2 2 0 0 1 1.900-1.300h8.200A2 2 0 0 1 18 7l2 5.500v4zM4 12.500h16M6 16.500V19M18 16.500V19M7.5 14.500h.01M16.5 14.500h.01"/>',
  walk: '<circle cx="13" cy="4.5" r="1.7"/><path d="M12.5 8.500l-1 6 3 2.5 1 4M11.5 14.500L10 18l-2.5 3M12.5 8.500L9 10.5 8 13.500M12.5 8.500l2 3 3 1"/>',
  layers: '<path d="M12 4l8.5 4.500L12 13 3.5 8.500zM3.5 12.500L12 17l8.5-4.500M3.5 16.500L12 21l8.5-4.5"/>',
  locate: '<circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="1.5"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M5 12h14"/>', close: '<path d="M6 6l12 12M18 6L6 18"/>',
  swap: '<path d="M8 4v15M4.5 15.500L8 19l3.5-3.500M16 20V5M12.5 8.500L16 5l3.5 3.5"/>',
  share: '<path d="M12 15V4M8 7.500l4-4 4 4M5 12.500V19a1.5 1.5 0 0 0 1.5 1.500h11A1.5 1.5 0 0 0 19 19v-6.5"/>',
  bell: '<path d="M6 16.500V11a6 6 0 0 1 12 0v5.500l1.5 1.500h-15zM10 20.500h4"/>',
  moon: '<path d="M19.5 14.500A8 8 0 0 1 9.5 4.500a8 8 0 1 0 10 10z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600L7 7M17 17l1.400 1.400M5.600 18.400L7 17M17 7l1.400-1.400"/>',
  down: '<path d="M6.5 9.500L12 15l5.5-5.5"/>', right: '<path d="M9.5 6.500L15 12l-5.5 5.5"/>', back: '<path d="M14.5 6.500L9 12l5.5 5.5"/>',
  left: '<path d="M18 20v-7a3 3 0 0 0-3-3H6M10 5.500L5.5 10l4.5 4.500"/>', rightward: '<path d="M6 20v-7a3 3 0 0 1 3-3h9M14 5.500l4.5 4.500-4.5 4.500"/>',
  ahead: '<path d="M12 20V5M6.5 10.500L12 5l5.5 5.500"/>', round: '<path d="M12 21v-4"/><circle cx="12" cy="11.5" r="5.5"/><path d="M15.900 7.600L20 3.500M16.500 3.500H20V7"/>',
  north: '<path d="M12 3l4 9H8z" fill="var(--red)" stroke="none"/><path d="M8 12h8l-4 9z" fill="var(--alt)" stroke="none"/>',
  tick: '<path d="M5 12.500l4.500 4.500L19 7.500" stroke-width="2.600"/>',
  flag: '<path d="M6 21V4M6 5h11.500l-2.500 4 2.500 4H6"/>',
  user: '<circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20.500c1-4 4-6 7.5-6s6.5 2 7.5 6"/>',
  reach: '<circle cx="12" cy="12" r="2"/><circle cx="12" cy="12" r="5.5"/><circle cx="12" cy="12" r="9" stroke-dasharray="3 3"/>',
  ruler: '<path d="M3.5 15.500l12-12 5 5-12 12zM7 12l2 2M10 9l2.5 2.500M13 6l2 2"/>',
  talk: '<path d="M4 5.500h16v11h-9l-4.5 4v-4H4z"/><path d="M8 9.500h8M8 12.500h5"/>',
  more: '<path d="M6 12h.01M12 12h.01M18 12h.01" stroke-width="3"/>', out: '<path d="M10 5H5v14h14v-5M14 4h6v6M20 4l-9 9"/>',
  trash: '<path d="M5 7h14M10 7V4.500h4V7M7 7l1 13h8l1-13M10.5 11v5.500M13.5 11v5.5"/>', record: '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/>',
};
const reader = new DOMParser();
export function icon(name, size = 20) {
  const drawn = reader.parseFromString(`<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.pin}</svg>`, "image/svg+xml").documentElement;
  return document.importNode(drawn, true);
}

/* Whose a bus is, by its number: Rustavi's have one or two digits, Tbilisi's three, and its minibuses' begin with 4 or 5.
   Each has a colour, wherever it's shown. A stop has the colour of the first of them that stops there. */
const HUES = ["rustavi", "tbilisi", "minibus"];
export const busHue = number => /^[45]\d\d/.test(number) ? "minibus" : /^\d{3}/.test(number) ? "tbilisi" : "rustavi";
export const stopHue = numbers => HUES.find(one => numbers.some(number => busHue(number) === one)) || "rustavi";
export const busColour = hue => hue === "rustavi" ? "--bus" : `--bus-${hue}`;
export const numbered = (text, big) => h("span", { class: `number ${busHue(text)}${big ? " big" : ""}` }, text);

/* The server */
export async function call(path, body, { method = body ? "POST" : "GET", signal } = {}) {
  let reply;
  try {
    // The first header has Cloudflare Access answer 401 when the sign-in has run out, not with its own page.
    reply = await fetch(path, { method, signal, headers: { "X-Requested-With": "XMLHttpRequest",
      ...(body && { "Content-Type": "application/json" }) }, ...(body && { body: JSON.stringify(body) }) });
  } catch (e) {
    if (e.name === "AbortError") throw e;
    throw new Error("Can't reach Natro Maps. Check your connection and try again.");
  }
  if (reply.status === 401) {
    location.reload();
    throw new Error("Signing in again.");
  }
  const said = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(said.message || "Something broke. Try again.");
  return said;
}

/* Remembered in this browser only */
export const store = {
  get(name, other = null) { try { return JSON.parse(localStorage.getItem(name)) ?? other; } catch { return other; } },
  set(name, value) { try { localStorage.setItem(name, JSON.stringify(value)); } catch { /* private window, or full */ } },
  drop(name) { try { localStorage.removeItem(name); } catch { /* private window */ } },
};

/* Words */
const KINDS = { atm: "ATM", fuel: "fuel station", flowers: "flower shop", charging: "charging station", metro: "metro station",
  parking: "car park", "fast food": "fast food place", grocery: "grocery shop", landmark: "place", area: "area" };
const KIND_ICONS = { pharmacy: "pharmacy", fuel: "fuel", charging: "charging", grocery: "cart", supermarket: "cart", mall: "cart", bakery: "cart",
  cafe: "cafe", restaurant: "food", "fast food": "food", atm: "atm", bank: "atm", "currency exchange": "atm", metro: "metro", parking: "parking",
  hospital: "health", clinic: "health", home: "home", work: "work", bus: "bus", here: "locate" };
export const kindWords = kind => KINDS[kind] || kind;
export const kindIcon = kind => KIND_ICONS[kind] || "pin";
export const hasIcon = kind => kind in KIND_ICONS;
export const capital = text => text ? text[0].toUpperCase() + text.slice(1) : "";
/* A shop nobody named is mapped by its kind: say so, and don't call it "pharmacy". */
export const placeName = place => place.name === place.kind ? `Unnamed ${kindWords(place.kind)}` : place.name;
export const line = name => /saburtalo/i.test(name) ? "green" : "red";
export const placeNote = place => [place.kind === "metro" && place.line ? `Metro station, ${line(place.line)} line`
  : ["street", "landmark", "address"].includes(place.kind) ? "" : capital(kindWords(place.kind || "")),
  place.area].filter(Boolean).join(", ");
export function openWords(open) {
  if (!open) return "Hours unknown";
  if (open.open) return open.until ? `Open until ${open.until === "00:00" ? "midnight" : open.until}` : "Open 24 hours";
  return open.opens ? `Closed, opens ${open.opens}` : "Closed then";
}
export const clock = iso => iso.slice(11, 16);
export function long(minutes) {
  const whole = Math.max(1, Math.round(minutes));
  return whole < 60 ? `${whole} min` : `${Math.floor(whole / 60)} h${whole % 60 ? ` ${whole % 60} min` : ""}`;
}
export function short(minutes) {
  const whole = Math.max(1, Math.round(minutes));
  return whole < 60 ? `${whole} min` : `${Math.floor(whole / 60)} h ${String(whole % 60).padStart(2, "0")}`;
}
export const distance = metres => metres < 995 ? `${Math.round(metres / 10) * 10} m` : `${(metres / 1000).toFixed(metres < 9950 ? 1 : 0)} km`;
const R = Math.PI / 180;
export function metresBetween(a, b) {
  return Math.hypot((a[0] - b[0]) * Math.cos((a[1] + b[1]) / 2 * R), a[1] - b[1]) * 111320;
}
/* Tbilisi's clock, whatever this device's is set to. */
export const tbilisi = (at = new Date()) => at.toLocaleString("sv-SE", { timeZone: "Asia/Tbilisi" }).replace(" ", "T").slice(0, 16);

/* A few seconds of telling. act: [words, what it does]. */
let telling;
export function tell(text, { bad = false, act = null, stay = false } = {}) {
  clearTimeout(telling);
  $("told").replaceChildren(h("p", {}, text), ...(act ? [h("button", { type: "button", onclick: () => { $("told").replaceChildren(); act[1](); } }, act[0])] : []));
  if (!stay) telling = setTimeout(() => $("told").replaceChildren(), bad || act ? 8000 : 4000);
}
/* A button's work: it can't be pressed twice, and what goes wrong is said. */
export const doing = does => async e => {
  const button = e.currentTarget;
  button.disabled = true;
  try { await does(e); } catch (problem) { tell(problem.message, { bad: true }); }
  button.disabled = false;
};

/* A list of things to do, by the pointer or under a button. */
let shutMenu = null;
export const closeMenu = () => shutMenu?.();
export function menu(at, title, items, from = document.activeElement) {
  closeMenu();
  const box = h("div", { class: "menu", role: "menu", "aria-label": title || "Choices" }, title && h("p", {}, title),
    items.filter(Boolean).map(([name, words, does, note]) => h("button", { type: "button", role: "menuitem", tabindex: -1,
      onclick: () => { shut(); does(); } }, icon(name, 19), h("span", {}, words), note && h("small", {}, note))));
  const buttons = () => [...box.querySelectorAll("button")];
  const shut = (back = false) => {
    if (shutMenu !== shut) return;
    shutMenu = null;
    box.remove();
    if (at instanceof Element) at.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside, true);
    if (back) from?.focus?.();
  };
  const outside = e => {
    if (box.contains(e.target)) return;
    // Its own button again puts it away: the click that follows mustn't open it anew.
    if (at instanceof Element && at.contains(e.target)) {
      const eat = click => { if (at.contains(click.target)) click.stopPropagation(); };
      addEventListener("click", eat, true);
      addEventListener("pointerup", () => setTimeout(() => removeEventListener("click", eat, true), 50), { once: true });
    }
    shut();
  };
  box.addEventListener("keydown", e => {
    const all = buttons(), i = all.indexOf(document.activeElement), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); all[(i + step + all.length) % all.length].focus(); }
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); shut(true); }
  });
  document.body.append(box);
  if (at instanceof Element) at.setAttribute("aria-expanded", "true");
  const { width, height } = box.getBoundingClientRect(), edge = 8;
  const [x, y] = at instanceof Element ? (r => [r.right - width, r.bottom + 6])(at.getBoundingClientRect()) : at;
  box.style.left = `${Math.max(edge, Math.min(x, innerWidth - width - edge))}px`;
  box.style.top = `${Math.max(edge, y + height > innerHeight - edge ? (at instanceof Element ? at.getBoundingClientRect().top - height - 6 : y - height) : y)}px`;
  shutMenu = shut;
  document.addEventListener("pointerdown", outside, true);
  buttons()[0]?.focus({ preventScroll: true });
  return box;
}

/* The panels. One is on top of another, as pages are, so the browser's (or the phone's) back button closes the top one.
   A panel: { draw(data): its elements, bar(data): what's above them when it isn't the search box, enter(data): it's on
   top now, gone(): it was closed, size: how high the phone's sheet starts }. */
const panels = {};
let stack = [{ name: "home", data: null }];
export const panel = (name, parts) => { panels[name] = parts; };
export const top = () => stack.at(-1);
export const under = name => stack.some(one => one.name === name);
function refill(box, elements) {
  const key = box.contains(document.activeElement) ? document.activeElement.dataset.key : null, at = box.scrollTop;
  box.replaceChildren(...[elements].flat(3).filter(Boolean));
  box.scrollTop = at;
  if (key) box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus({ preventScroll: true });
}
/* An answer that comes between a press and its click mustn't take the button away from under the finger. */
let pressed = false, waited = new Set();
const released = () => {
  pressed = false;
  const again = waited;
  waited = new Set();
  again.forEach(draws => draws());  // whatever's on top by now
};
addEventListener("pointerdown", () => { pressed = true; }, true);
addEventListener("click", () => { pressed = false; }, true);
for (const over of ["pointerup", "pointercancel"]) addEventListener(over, () => setTimeout(released, 0), true);

export function redraw(name = top().name) {
  if (top().name !== name) return;
  if (pressed) return waited.add(redraw);
  refill($("panel"), panels[name].draw(top().data));
  dispatchEvent(new Event("drawn"));
}
/* The bar isn't redrawn under someone's typing, but as soon as they're done. */
let held = false, late = false;
export function hold(to) {
  held = to;
  if (!to && late) redrawBar();
}
export function redrawBar(name = top().name) {
  if (top().name !== name) return;
  if (pressed) return waited.add(redrawBar);
  late = held;
  if (!held) refill($("bar"), (panels[name].bar || panels.home.bar)(top().data));
}
function show(was = []) {
  const { name, data } = top();
  closeMenu();
  document.body.dataset.panel = name;
  held = false;
  $("panel").scrollTop = 0;
  for (const closed of new Set(was.map(one => one.name))) if (!under(closed)) panels[closed].gone?.();
  redrawBar();
  panels[name].enter?.(data);
  redraw();
  dispatchEvent(new CustomEvent("panel", { detail: { size: panels[name].size || "mid" } }));
}
export function open(name, data = null) {
  const was = [...stack], at = stack.findIndex(one => one.name === name);
  if (at >= 0 && at < stack.length - 1) {  // it's further down: back to it
    stack[at].data = data;
    return history.go(at - stack.length + 1);
  }
  if (at >= 0) stack.pop();
  else history.pushState({ depth: stack.length }, "");
  stack.push({ name, data });
  show(was);
}
export function close() { if (stack.length > 1) history.back(); }
export function home() { if (stack.length > 1) history.go(1 - stack.length); }
addEventListener("popstate", e => {
  const depth = (e.state?.depth ?? 0) + 1, was = stack;
  if (depth >= stack.length) return;
  stack = stack.slice(0, depth);
  show(was);
});
export function start() {
  history.replaceState({ depth: 0 }, "", location.pathname);
  show();
}
