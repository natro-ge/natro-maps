"use strict";
/* Light, dark, or as the device is. Runs before the page is drawn, so it never flashes in the wrong one. */
(() => {
  const device = matchMedia("(prefers-color-scheme: dark)");
  let kept = "auto";
  try { kept = localStorage.getItem("theme") || "auto"; } catch { /* private window */ }
  const show = () => {
    const dark = kept === "dark" || kept === "auto" && device.matches;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelector("meta[name=theme-color]").content = dark ? "#1a232e" : "#ffffff";
    dispatchEvent(new Event("theme"));
  };
  window.theme = {
    get kept() { return kept; },
    get dark() { return document.documentElement.dataset.theme === "dark"; },
    set(to) {
      kept = to;
      try { localStorage.setItem("theme", to); } catch { /* only until the page is closed */ }
      show();
    },
    /* The other one. When that's what the device has too, it goes on following the device. */
    flip() { const dark = !this.dark; this.set(dark === device.matches ? "auto" : dark ? "dark" : "light"); },
  };
  device.addEventListener("change", show);
  show();
})();
