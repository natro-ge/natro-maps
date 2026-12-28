"use strict";
/* Recording drives on this phone, and how the roads go by the hour. */
let drivesState = null, hour = null, recorder = null;
const roadWords = road => `${road.name || "Road"}: ${road.km_h} km/h, ${road.slower >= 1.05 ? `${road.slower.toFixed(1)} times as long as empty` : "as on an empty road"}, ${road.drives} drive${road.drives === 1 ? "" : "s"}`;
$("legend").append(...LEVELS.map(([name], i) => make("li", {}, make("i", { className: `jam-${i}` }), name)));

opened.drives = async () => {
  try { drawDrives(await call("/api/drives")); } catch (e) { say(e.message, true); }
};

function drawDrives(state) {
  drivesState = state;
  $("owntracks").textContent = `${setup.owntracks || location.origin}/api/owntracks`;
  $("d-off").hidden = state.on;
  $("d-state").hidden = !state.on && !state.drives.length;
  $("record").hidden = !state.on;
  $("d-off-button").hidden = !state.on;
  $("patterns").hidden = !Object.keys(state.hours).length;
  $("drives").replaceChildren(...(state.drives.length ? state.drives.map(one => {
    const remove = make("button", { type: "button", className: "plain", textContent: "Delete" });
    const day = new Date(`${one.at.slice(0, 10)}T12:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
    remove.setAttribute("aria-label", `Delete the drive of ${day}, ${clock(one.at)}`);
    remove.addEventListener("click", async () => {
      try { drawDrives(await call(`/api/drives/${one.id}`, null, "DELETE")); } catch (e) { say(e.message, true); }
    });
    const guess = one.predicted_minutes === null ? "" : `, ${one.predicted_minutes} predicted`;
    return make("li", {}, make("strong", { textContent: `${one.from} to ${one.to}` }),
      make("p", { className: "why", textContent: `${day}, ${clock(one.at)}: ${one.minutes} min${guess}, ${one.km} km` }), remove);
  }) : [make("li", { className: "why", textContent: "No drives yet." })]));
  if ($("patterns").hidden) { roads = []; return drawMap(); }
  if (!state.hours[$("day").value]) $("day").value = Object.keys(state.hours)[0];
  for (const option of $("day").options) option.disabled = !state.hours[option.value];
  drawHours();
}

/* The chart is the control: each column is an hour, as tall as its drives were slow. */
function drawHours() {
  const found = drivesState.hours[$("day").value], most = Math.max(2, ...Object.values(found));
  const has = Object.keys(found).map(Number);
  if (!has.includes(hour)) hour = has.reduce((a, b) => found[b] > found[a] ? b : a);
  $("hours").replaceChildren(...Array.from({ length: 24 }, (_, n) => {
    const slower = found[n], bar = make("i"), column = make("button", { type: "button" }, bar);
    const says = slower ? `${n}:00, ${slower.toFixed(1)} times as long as on empty roads` : `${n}:00, no drives`;
    bar.style.height = slower ? `${Math.max(6, 100 * slower / most)}%` : "0";
    column.title = says;
    column.setAttribute("aria-label", says);
    column.setAttribute("aria-pressed", String(n === hour));
    column.disabled = !slower;
    if (n % 6 === 0) column.append(make("span", { textContent: n }));
    column.addEventListener("click", () => { hour = n; drawHours(); });
    return column;
  }));
  $("hour-says").textContent = `${hour}:00 to ${hour + 1}:00: your drives took ${found[hour].toFixed(1)} times as long as on empty roads.`;
  const day = $("day").value, mine = hour;
  call(`/api/jams?day=${day}&hour=${hour}`).then(got => {
    if (mine !== hour || day !== $("day").value) return;
    roads = got.roads;
    drawMap();
  }).catch(e => say(e.message, true));
}
$("day").addEventListener("change", drawHours);

/* What a road did, by pointing at it. */
let popup;
function pointAt(e) {
  const about = e.features?.[0]?.properties.about;
  if (!about) return;
  popup ??= new mapboxgl.Popup({ closeButton: false, className: "road" });
  popup.setLngLat(e.lngLat).setText(about).addTo(map);
}
const waiting = setInterval(() => {  // the map is made once the page's setup has come
  if (!map) return;
  clearInterval(waiting);
  map.on("mousemove", "jams", pointAt);
  map.on("click", "jams", pointAt);
  map.on("mouseleave", "jams", () => popup?.remove());
}, 500);

for (const [button, does] of [
  ["d-on", () => call("/api/drives", { on: true })],
  ["d-off-button", async () => { await stopRecording(); return call("/api/drives", { on: false }); }],
  ["d-forget", async () => {
    if (!confirm("Delete all your drives, for good? What the roads learned from them goes too, tonight.")) return drivesState;
    await stopRecording();
    return call("/api/drives", null, "DELETE");
  }],
]) $(button).addEventListener("click", async () => {
  try { drawDrives(await does()); } catch (e) { say(e.message, true); }
});

/* The recorder: points are kept in this browser until they're sent, so a tunnel loses nothing. */
const unsent = () => saved("points") || [];
async function send(done = false) {
  const points = unsent();
  if (!points.length && !done) return null;
  const got = await call("/api/drives/points", { points: points.slice(0, 5000), done: done && points.length <= 5000 });
  save("points", unsent().slice(Math.min(points.length, 5000)));
  return points.length > 5000 ? send(done) : got;
}

async function startRecording() {
  if (!navigator.geolocation || !isSecureContext) throw new Error("This browser gives a page your location only over https. Open it by its Tailscale address.");
  recorder = { count: 0, since: Date.now(), lock: null };
  const awake = async () => { try { recorder.lock = await navigator.wakeLock?.request("screen"); } catch { /* not on battery saver */ } };
  await awake();
  recorder.awake = () => { if (document.visibilityState === "visible") awake(); else send().catch(() => {}); };
  document.addEventListener("visibilitychange", recorder.awake);
  recorder.watch = navigator.geolocation.watchPosition(({ coords, timestamp }) => {
    recorder.count++;
    save("points", [...unsent(), { at: timestamp / 1000, lat: coords.latitude, lng: coords.longitude, accuracy: coords.accuracy }]);
    recordingState();
  }, () => { $("record-state").textContent = "No GPS right now. Allow location for this page, and keep it open."; },
  { enableHighAccuracy: true, maximumAge: 0 });
  recorder.timer = setInterval(() => send().catch(() => {}), 20000);
  $("record").textContent = "Stop recording";
  recordingState();
}
function recordingState() {
  const minutes = Math.floor((Date.now() - recorder.since) / 60000);
  $("record-state").textContent = `Recording: ${minutes} min, ${recorder.count} points. Keep this page open and the screen on.`;
}
async function stopRecording() {
  if (!recorder) return;
  navigator.geolocation.clearWatch(recorder.watch);
  clearInterval(recorder.timer);
  document.removeEventListener("visibilitychange", recorder.awake);
  recorder.lock?.release();
  recorder = null;
  $("record").textContent = "Start recording";
  $("record-state").textContent = "Matching the drive to its roads…";
  const got = await send(true);
  $("record-state").textContent = got.drives ? "Saved." : "That was too short to be a drive, so nothing was kept.";
}
$("record").addEventListener("click", async () => {
  $("record").disabled = true;
  try {
    if (recorder) { await stopRecording(); drawDrives(await call("/api/drives")); } else await startRecording();
  } catch (e) {
    if (!recorder) $("record-state").textContent = "Not sent yet: it's kept in this browser until the next recording.";
    say(e.message, true);
  }
  $("record").disabled = false;
});
