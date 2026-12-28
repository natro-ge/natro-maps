"use strict";
/* Saved commutes, and the heads-ups about them. */
const DAYS = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
let commuteStops = { stops: [], order: "any" };  // from the trip it was made of
$("c-week").append(...Object.entries(DAYS).map(([value, name]) =>
  make("label", {}, make("input", { type: "checkbox", value }), name.slice(0, 3))));
$("c-days").addEventListener("change", () => { $("c-week").hidden = $("c-days").value !== "chosen"; });

opened.commutes = () => call("/api/commutes").then(drawCommutes).catch(e => say(e.message, true));

function drawCommutes({ commutes }) {
  const none = make("li", { className: "why", textContent: "None yet. Add one below, or find a trip and choose Warn me about this trip." });
  $("commutes").replaceChildren(...(commutes.length ? commutes.map(one => {
    const when = one.days === "working" ? "Working days" : one.days.map(day => DAYS[day].slice(0, 3)).join(", ");
    const via = one.stops.length ? `, with ${one.stops.join(", ")} on the way` : "";
    const now = make("p", { className: "why" });
    const act = (text, label, does) => {
      const button = make("button", { type: "button", className: "plain", textContent: text });
      button.setAttribute("aria-label", `${label}: ${one.name}`);
      button.addEventListener("click", async () => {
        button.disabled = true;
        try { await does(); } catch (e) { say(e.message, true); }
        button.disabled = false;
      });
      return button;
    };
    const again = () => call("/api/commutes").then(drawCommutes);
    return make("li", { className: one.on ? "" : "off" }, make("strong", { textContent: one.name }),
      make("p", { className: "why", textContent: `${one.origin} to ${one.destination}${via}` }),
      make("p", { className: "why", textContent: `${when}, ${one.at_is === "arrive" ? "be there by" : "leave at"} ${one.at}. ${
        one.on ? `Warns when it's ${one.worse_by_minutes} min worse than usual.` : "Paused."}` }), now,
      make("div", { className: "acts" },
        act("How is it now?", "How is it now", async () => {
          const got = await call(`/api/commutes/${one.id}/now`);
          const late = got.late_minutes;
          now.replaceChildren(make("span", { className: got.worse ? "slow" : "", textContent: `Leaving now: ${got.minutes} min, ${
            late ? `${Math.abs(late)} min ${late > 0 ? "slower" : "quicker"} than usual` : "as usual"}.${
            got.quicker ? ` ${got.quicker.by}: ${got.quicker.minutes} min.` : ""}` }));
        }),
        act(one.on ? "Pause" : "Resume", one.on ? "Pause" : "Resume", async () => { await call(`/api/commutes/${one.id}`, { on: !one.on }); await again(); }),
        act("Remove", "Remove", async () => { await call(`/api/commutes/${one.id}`, null, "DELETE"); await again(); })));
  }) : [none]));
}

$("often").addEventListener("click", () => {
  for (const which of ["origin", "destination"]) setEnd(`c-${which}`, ends[which], $(which).value);
  commuteStops = { stops: stops.map(resolveStop), order: $("fixed").checked && stops.length > 1 ? "fixed" : "any" };
  const words = stops.map(stopWords).join(", ");
  $("c-stops").hidden = !words;
  $("c-stops").textContent = `On the way: ${words}`;
  const when = $("when").value;
  if (when !== "now" && $("at").value) {
    $("c-at-is").value = when === "arrive_by" ? "arrive" : "leave";
    $("c-at").value = $("at").value.slice(11, 16);
  }
  show("commutes");
  $("commute").scrollIntoView({ block: "nearest" });
  $("c-at").focus();
});

$("commute").addEventListener("submit", async e => {
  e.preventDefault();
  const button = $("commute").querySelector(".main");
  button.disabled = true;
  try {
    const week = [...$("c-week").querySelectorAll(":checked")].map(box => box.value), all = $("c-days").value === "working";
    if (!all && !week.length) throw new Error("Choose at least one day.");
    await call("/api/commutes", { name: $("c-name").value, origin: await resolve("c-origin"),
      destination: await resolve("c-destination"), ...commuteStops, at: $("c-at").value, at_is: $("c-at-is").value,
      days: all ? "working" : week, worse_by_minutes: Number($("c-worse").value) });
    commuteStops = { stops: [], order: "any" };
    $("c-stops").hidden = true;
    for (const which of ["c-origin", "c-destination"]) setEnd(which, null);
    $("c-name").value = "";
    drawCommutes(await call("/api/commutes"));
    say("Saved.");
  } catch (e) { say(e.message, true); }
  button.disabled = false;
});

/* Heads-ups: asked for each minute while the page is open. */
function listen() {
  let cursor = 0;
  const ask = async () => {
    try {
      const got = await call(`/api/events?since=${cursor}`);
      cursor = got.cursor;
      for (const event of got.events) {
        const close = make("button", { type: "button", className: "plain", textContent: "Dismiss" });
        const note = make("div", { className: "heads-up" }, make("strong", { textContent: event.line }),
          make("p", { textContent: event.detail }), close);
        close.addEventListener("click", () => note.remove());
        $("news").append(note);
      }
    } catch { /* the next minute */ }
  };
  ask();
  setInterval(ask, 60000);
}
