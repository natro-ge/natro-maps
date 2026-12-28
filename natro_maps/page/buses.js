/* The buses of Rustavi and Tbilisi: the list of them, a stop with its next ones, a line with its stops and timetable, and one bus to
   follow. Times come as minutes from the midnight their day began at, and run past 24:00. */
import { app, call, distance, doing, h, icon, metresBetween, open, panel, redraw, store, top, under, busColour, busHue, numbered, stopHue } from "./core.js";
import { clear, css, feature, fit, flyTo, looks, map, onTap, pin, put, whereAmI } from "./map.js";
import { head, inView, openPlace } from "./places.js";
import { goTo } from "./trip.js";
import { share } from "./extras.js";
import { busBy, busesOf, choose, cityStops, follow, following, guide, learnt, lineNews, lineOf, patternOf, unpack, whenTapped } from "./moving.js";

const time = minutes => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const ka = text => text && h("span", { lang: "ka" }, text);
const heading = one => one.town ? `${one.town}, ${one.to}` : one.to;
const bones = () => h("div", { class: "bones" }, [1, 2, 3, 4].map(() => h("span", { class: "bone tall" })));
const wrong = text => h("p", { class: "wrong", role: "status" }, text);
const day = iso => new Date(`${iso}T12:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
const oldWords = old => old && h("p", { class: "tip" }, `The timetable is from ${day(old)}. The city's system hasn't given a newer one.`);
const row = ({ key, before, label, note, georgian, after, does }) => h(does ? "button" : "div", { ...(does && { type: "button", onclick: doing(does) }), class: "row", "data-key": key },
  before, h("span", { class: "two" }, h("b", {}, label), georgian && h("small", {}, ka(georgian)), note && h("small", {}, note)), after);
const often = ([least, most]) => least === most ? `Every ${most} min` : `Every ${least} to ${most} min`;
const openLine = (id, pattern, stop) => open("bus-line", { id, pattern, stop });
const openStop = id => open("bus-stop", { id });

/* What's searched for by number or by name */
export async function busRows(text, signal) {
  const low = text.toLowerCase(), rows = low.length > 2 && "buses".startsWith(low) ? [{ icon: "bus", label: "Buses", note: "Lines and stops", does: () => open("buses", {}) }] : [];
  const found = await call(`/api/buses/find?q=${encodeURIComponent(text)}`, null, { signal }).catch(e => { if (e.name === "AbortError") throw e; return { lines: [], stops: [] }; });
  return [...rows, ...found.lines.map(one => ({ before: numbered(one.number), label: `Bus ${one.number}`, note: `${one.city}: ${one.name}`, does: () => openLine(one.id) })),
    ...found.stops.map(one => ({ icon: "bus", hue: stopHue(one.lines), label: one.name, ka: one.ka, note: ["Bus stop", h("span", { class: "numbers" }, one.lines.slice(0, 14).map(line => numbered(line)), one.lines.length > 14 && `and ${one.lines.length - 14} more`)], does: () => openStop(one.id) }))];
}

/* The city's stops on the map, while buses are what's looked at */
function stops() {
  const shown = app.setup.buses && (looks.lines || looks.fleet || ["buses", "bus-stop"].some(under)) && !under("bus-line");
  put("city-stops", shown ? cityStops().map(one => feature([one.lng, one.lat], { id: one.id, colour: css(busColour(stopHue(one.lines))), fill: css("--p") }, "Point")) : []);
}
for (const name of ["looks", "paint"]) addEventListener(name, stops);

/* Every line, and the stops nearby. data: { failed, close: the nearest stops, here } */
panel("buses", {
  async enter(data) {
    stops();
    if (data.told) return;
    try { data.told = await guide(); data.failed = ""; } catch (e) { data.failed = e.message; }
    stops();
    redraw("buses");
    const may = await navigator.permissions?.query({ name: "geolocation" }).catch(() => null);
    if (data.told && may?.state === "granted") await nearby(data).catch(() => {});
  },
  gone: stops,
  draw(data) {
    const { told, failed, close } = data, kinds = Object.keys(KINDS).filter(kind => told?.lines.some(one => busHue(one.number) === kind)), kind = [data.kind, store.get("bus-kind", "")].find(one => kinds.includes(one)) || kinds[0];
    const list = h("div", { "data-key": "lines" }), fill = () => list.replaceChildren(...listed(told.lines, kind, data.typed || ""));
    if (told) fill();
    return [head("Buses", "Live, with the city's timetable."), failed && wrong(failed), !told && !failed && bones(),
      told && (close ? [h("div", { class: "title" }, h("h2", {}, "Stops near you")), close.map(one => row({ key: one.id, before: h("span", { class: `round hue ${stopHue(one.lines)}` }, icon("bus", 19)), label: one.name, georgian: one.ka,
        note: [`${distance(one.away)} away`, h("span", { class: "numbers" }, one.lines.map(line => numbered(line)))], does: () => openStop(one.id) }))]
        : row({ key: "near", before: h("span", { class: "round" }, icon("locate", 19)), label: "Stops near me", does: () => nearby(data) })),
      told && [h("div", { class: "title" }, h("h2", {}, "Lines")),
        h("div", { class: "lines-find" }, h("label", {}, icon("search", 18), h("input", { type: "text", inputmode: "numeric", enterkeyhint: "go", autocomplete: "off", "data-key": "line-find", "aria-label": "Find a line by its number", placeholder: "Bus number, like 23 or 337", value: data.typed || "",
          oninput: e => { data.typed = e.currentTarget.value; fill(); }, onkeydown: e => { if (e.key === "Enter") list.querySelector("button")?.click(); } }))),
        kinds.length > 1 && h("div", { class: "words" }, h("div", { class: "segments wide", role: "group", "aria-label": "Whose lines" }, kinds.map(one => h("button", { type: "button", class: `kind ${one}`, "data-key": one, "aria-pressed": String(one === kind), onclick: () => { data.kind = one; data.typed = ""; store.set("bus-kind", one); redraw("buses"); } }, KINDS[one])))),
        list], told && oldWords(told.old)];
  },
});
const KINDS = { rustavi: "Rustavi", tbilisi: "Tbilisi", minibus: "Minibuses" }, FEW = 24;
/* What's typed is looked for among all of them. With nothing typed: the chosen kind's, and a button for each when they're few. */
function listed(lines, kind, typed) {
  const wanted = typed.trim().toLowerCase();
  if (!wanted) {
    const own = lines.filter(one => busHue(one.number) === kind), jump = own.length <= FEW && own.filter(one => one.patterns.length);
    return [...(jump ? [h("div", { class: "jump" }, jump.map(one => h("button", { type: "button", "aria-label": `Bus ${one.number}`, onclick: () => openLine(one.id) }, numbered(one.number))))] : []), ...own.map(line)];
  }
  const found = lines.filter(one => one.number.startsWith(wanted));
  if (!found.length && !/^\d/.test(wanted)) found.push(...lines.filter(one => `${one.name} ${one.ka}`.toLowerCase().includes(wanted)));
  return found.length ? found.sort((a, b) => a.number.length - b.number.length).map(line) : [h("p", { class: "none" }, `No bus "${typed.trim()}".`)];
}
async function nearby(data) {
  const { lng, lat } = await whereAmI();
  data.close = cityStops().map(one => ({ ...one, away: metresBetween([one.lng, one.lat], [lng, lat]) })).sort((a, b) => a.away - b.away).slice(0, 4);
  redraw("buses");
}
const nothingOf = one => one.waiting ? "Its timetable is still being downloaded" : "The city's system gives no data for this line";
function line(one) {
  const [first] = one.patterns;
  if (!first) return row({ key: one.id, before: numbered(one.number), label: one.name, georgian: one.ka, note: nothingOf(one) });
  return row({ key: one.id, before: numbered(one.number), label: one.name, georgian: one.ka, does: () => openLine(one.id),
    after: h("span", { class: "tail due" }, first.first === null ? "Not today" : [h("b", {}, first.every ? often(first.every) : "Once today"), h("small", {}, first.every ? `${time(first.first)} to ${time(first.last)}` : `at ${time(first.first)}`)]) });
}

/* A stop: what comes next, asked again while it's looked at. data: { id, told, failed } */
let again = null;
async function ask(data) {
  clearTimeout(again);
  let wait = 15;
  try {
    data.told = await call(`/api/buses/stop?id=${encodeURIComponent(data.id)}`);
    data.failed = "";
    wait = data.told.again;
  } catch (e) { data.failed = e.message; }
  if (top().data !== data) return;
  if (data.told && !data.pinned) {
    data.pinned = true;
    mark(data);
  }
  redraw("bus-stop");
  if (!document.hidden) again = setTimeout(ask, wait * 1000, data);
}
function mark({ told }) {
  const at = [told.lng, told.lat];
  clear("bus-stop");
  pin("bus-stop", at, told.name);
  if (!inView(at)) flyTo(at);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && top().name === "bus-stop") ask(top().data); });
panel("bus-stop", {
  enter(data) {
    guide().then(stops, () => {});
    stops();
    if (data.told) mark(data);
    ask(data);
  },
  gone() { clearTimeout(again); clear("bus-stop"); stops(); },
  draw(data) {
    const { told, failed } = data;
    if (!told) return failed ? [head("Bus stop"), wrong(failed)] : bones();
    const place = { name: told.name, lat: told.lat, lng: told.lng };
    return [h("header", { class: "place-head" }, h("h2", {}, told.name), told.ka && h("p", { class: "ka", lang: "ka" }, told.ka), h("p", { class: "soft" }, "Bus stop")),
      h("div", { class: "acts" }, h("button", { type: "button", class: "main", "data-key": "go", onclick: () => goTo(place) }, icon("route"), "Directions"),
        h("button", { type: "button", class: "quiet", "aria-label": "Share this stop", title: "Share", "data-key": "share", onclick: doing(() => share({ stop: { id: told.id } }, told.name)) }, icon("share"))),
      failed ? wrong(failed) : !told.live && h("p", { class: "tip", role: "status" }, "Live times aren't answering. These are from the timetable."),
      told.next.map((one, i) => row({ key: `${one.line} ${one.pattern} ${i}`, before: numbered(one.number), label: heading(one), georgian: one.to_ka, note: one.last && "Last one today",
        does: one.line && (() => openLine(one.line, one.pattern, told.id)),
        after: h("span", { class: `tail due${one.live ? " live" : ""}` }, h("b", {}, one.minutes < 1 ? "Now" : one.minutes < 60 ? `${one.minutes} min` : time(one.at)), h("small", {}, one.live ? "live" : "scheduled")) })),
      !told.next.length && h("p", { class: "words" }, `No more buses today.${told.tomorrow === null ? "" : ` The first one tomorrow is at ${time(told.tomorrow)}.`}`),
      told.others.length > 0 && h("p", { class: "tip" }, `More buses stop here: ${told.others.join(", ")}. Their times aren't known.`), oldWords(told.old)];
  },
});

/* A line. data: { id, pattern: which way, stop: where one gets on, trip: which departure was chosen, all: every one of
   them is shown, told, got: when that came, failed } */
const way = data => data.told?.directions.find(one => one.id === data.pattern) || data.told?.directions[0];
let lineNow = null;
function paintLine() {
  const one = lineNow && way(lineNow);
  put("bus-line", one ? [feature(unpack(one.line), { colour: css(busColour(busHue(lineNow.told.number))), case: css("--case") })] : []);
  put("line-stops", one ? one.stops.map(stop => feature([stop.lng, stop.lat], { id: stop.id, colour: css(busColour(busHue(lineNow.told.number))), fill: css("--p") }, "Point")) : []);
}
addEventListener("paint", paintLine);
function showLine(data, whole = false) {
  const one = way(data);
  lineNow = data;
  paintLine();
  stops();
  if (!one) return;
  data.pattern = one.id;
  choose(data.id, one.id);
  if (whole) fit(unpack(one.line), 14);
}
async function learnLine(data) {
  if (data.told) return showLine(data);
  try {
    [data.told] = await Promise.all([call(`/api/buses/line?id=${encodeURIComponent(data.id)}`), guide()]);
    learnt(data.told);
    data.got = Date.now();
    if (under(top().name) && top().data === data) showLine(data, top().name === "bus-line");
  } catch (e) { data.failed = e.message; }
  if (top().data === data) redraw();
}
const forgetLine = () => { if (under("bus-line") || under("bus")) return; lineNow = null; paintLine(); choose(); stops(); };
panel("bus-line", {
  enter: learnLine,
  gone: forgetLine,
  draw(data) {
    const { told, failed } = data, one = way(data);
    if (!told) return failed ? [head("Bus"), wrong(failed)] : bones();
    if (!one) return [top1(told, told), h("p", { class: "words" }, `${nothingOf(told)}.`)];
    const from = Math.max(one.stops.findIndex((stop, i) => stop.id === data.stop && i < one.stops.length - 1), 0), trip = tripOf(data, one.times[from]), next = new Set(busesOf(data.id, one.id).map(bus => bus.told?.next));
    return [top1(told, one),
      told.directions.length > 1 && h("div", { class: "words" }, h("div", { class: "segments wide", role: "group", "aria-label": "Which way" }, told.directions.map(way => h("button", { type: "button", "data-key": way.id, "aria-pressed": String(way === one),
        onclick: () => { data.pattern = way.id; data.stop = data.trip = null; showLine(data, true); redraw("bus-line"); } }, `To ${way.town || way.to}`)))),
      h("ul", { class: "facts" }, h("li", {}, icon("bus"), h("span", { role: "status" }, nowWords(data.id, one.id))),
        h("li", {}, icon("clock"), h("span", {}, one.every ? `${often(one.every)}, ${time(one.first)} to ${time(one.last)}` : one.first !== null ? `Once today, at ${time(one.first)}` : one.table ? "No buses today" : "The city gives no timetable for this line"))),
      one.times[from].length > 0 && departures(data, one, from, trip),
      h("div", { class: "acts" }, h("button", { type: "button", class: "side", "data-key": "share", onclick: doing(() => share({ line: { id: data.id, pattern: one.id } }, `Bus ${told.number}`)) }, icon("share"), "Share this line")),
      h("div", { class: "title" }, h("h2", {}, `${one.stops.length} stops`), trip >= 0 && h("span", { class: "soft" }, `Arrivals of the ${time(one.times[from][trip])} bus`)),
      h("ol", { class: `calls ${busHue(told.number)}` }, one.stops.map((stop, i) => { const at = one.times[i][trip]; return h("li", {}, row({ key: `stop-${i}`, before: h("i", { class: stop.id === data.stop ? "here" : "" }), label: stop.name, georgian: stop.ka, does: () => openStop(stop.id),
        after: (at !== undefined || next.has(i)) && h("span", { class: `tail due${at < nowOf(data) ? " past" : ""}` }, at !== undefined && h("b", {}, time(at)), next.has(i) && h("small", { class: "coming" }, icon("bus", 14), "Bus near now")) })); })), oldWords(told.old)];
  },
});
const top1 = (told, one) => h("header", { class: "place-head bus-head" }, numbered(told.number, true), h("div", {}, h("h2", {}, one.to ? heading(one) : told.name), (one.to_ka || !one.to && told.ka) && h("p", { class: "ka", lang: "ka" }, one.to_ka || told.ka)));
function nowWords(line, pattern) {
  const news = lineNews(line), count = busesOf(line, pattern).length;
  if (!map) return "Live buses need the map";
  if (news?.failing) return count ? "Live places aren't answering. These are the last ones known." : "Live places aren't answering. The timetable still works.";
  if (!news || news.age === null) return "Looking for its buses";
  return count ? `${count} ${count === 1 ? "bus" : "buses"} on the way now` : "No bus is on the way right now";
}
/* The minute it is, on the day the timetable is for */
const nowOf = data => data.told.minute + Math.floor((Date.now() - data.got) / 60000);
/* Which departure the stops show their times for: the chosen one or the next, or -1 when none is left */
const tripOf = (data, times) => data.trip ?? times.findIndex(one => one >= nowOf(data));
const wait = minutes => minutes < 1 ? "now" : minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60}` : ""}`;
function departures(data, one, from, trip) {
  const times = one.times[from], now = nowOf(data), next = times.findIndex(at => at >= now), first = one.tomorrow[from];
  const button = (i, note) => h("button", { type: "button", "data-key": `${note ? "next" : "at"}-${i}`, "aria-pressed": String(i === trip), class: times[i] < now ? "past" : "", onclick: () => { data.trip = i; redraw("bus-line"); } },
    h("b", {}, time(times[i])), note && h("small", {}, note));
  const parts = [["Morning", 0, 12], ["Afternoon", 12, 18], ["Evening", 18, 99]].map(([name, start, end]) => [name, times.flatMap((at, i) => at >= start * 60 && at < end * 60 ? [i] : [])]);
  return h("section", { class: "departures" }, h("h2", {}, "Next departures"), h("p", { class: "soft" }, `From ${one.stops[from].name}, by the timetable`),
    next < 0 ? h("p", {}, `No more today.${first === null ? "" : ` The first one tomorrow is at ${time(first)}.`}`)
      : h("div", { class: "clocks" }, times.slice(next, next + 4).map((at, i) => button(next + i, wait(at - now)))),
    h("button", { type: "button", class: "text", "data-key": "all", "aria-expanded": String(!!data.all), onclick: () => { data.all = !data.all; redraw("bus-line"); } }, data.all ? "Hide the whole day" : `The whole day: ${times.length} departures`),
    data.all && parts.flatMap(([name, all]) => all.length > 0 && [h("h3", {}, name), h("div", { class: "clocks" }, all.map(i => button(i)))]));
}

/* One bus, with the map staying on it. data: { key, line, pattern, told: its line } */
whenTapped((key, line, pattern) => open("bus", { key, line, pattern, told: lineNow?.id === line ? lineNow.told : null, id: line }));
panel("bus", {
  enter(data) {
    learnLine(data);
    choose(data.line, data.pattern);
    follow(data.key);
  },
  gone() { follow(null); forgetLine(); },
  draw(data) {
    const bus = busBy(data.key), one = way(data), known = lineOf(data.line), told = data.told || known, to = one || patternOf(data.line, data.pattern);
    const next = bus?.told?.next ?? null, left = one && next !== null ? one.stops.slice(next) : [], waits = Math.floor((bus?.told?.still || 0) / 60), on = following() === data.key;
    const ends = one && (next === null || next === 0 || next === 1 && bus.told.at < 1);
    return [told && to && top1(told, to), !bus ? h("p", { class: "words", role: "status" }, "The city's system doesn't see this bus any more.")
      : h("ul", { class: "facts" }, one && h("li", {}, icon("pin"), h("span", {}, left.length ? `Next stop: ${left[0].name}` : "At the end of its line")),
        waits >= 3 && h("li", {}, icon("clock"), h("span", { class: "two" }, h("span", {}, `Hasn't moved for ${waits} min`), ends && h("small", {}, "Buses wait where their line begins and ends"))),
        lineNews(data.line)?.failing && h("li", {}, icon("clock"), h("span", {}, "Live places aren't answering. This is the last one known."))),
      h("div", { class: "acts" }, bus && h("button", { type: "button", class: on ? "side" : "main", "data-key": "follow", "aria-pressed": String(on), onclick: () => { follow(on ? null : data.key); dispatchEvent(new Event("buses")); } }, icon("locate"), on ? "Stop following" : "Follow it"),
        h("button", { type: "button", class: "side", "data-key": "line", onclick: () => openLine(data.line, data.pattern) }, "The whole line")),
      left.length > 0 && [h("div", { class: "title" }, h("h2", {}, `${left.length} ${left.length === 1 ? "stop" : "stops"} to go`)),
        h("ol", { class: `calls ${busHue(told.number)}` }, left.map((stop, i) => h("li", {}, row({ key: `left-${next + i}`, before: h("i"), label: stop.name, georgian: stop.ka, does: () => openStop(stop.id) }))))]];
  },
});
addEventListener("buses", () => { if (["bus", "bus-line"].includes(top().name)) redraw(); });

/* A click on a stop: the city's own, or a bus stop the map itself names */
onTap((at, what) => {
  if (!app.setup.buses || top().name === "pick") return false;
  if (what?.layer === "city-stops" || what?.layer === "line-stops") { openStop(what.id); return true; }
  if (what?.layer !== "named" || !what.bus) return false;
  const spot = what.at || [at.lng, at.lat];
  guide().catch(() => null).then(() => {
    const [one] = cityStops().map(stop => ({ id: stop.id, away: metresBetween([stop.lng, stop.lat], spot) })).sort((a, b) => a.away - b.away);
    if (one?.away < 40) openStop(one.id); else openPlace({ name: "", lng: spot[0], lat: spot[1] }, { title: what.name, stop: true });
  });
  return true;
}, true);
