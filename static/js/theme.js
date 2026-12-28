// Runs in <head> before the page paints, so a saved theme or motion choice never flashes the wrong look.
(function () {
  try {
    var root = document.documentElement, get = function (k) { return localStorage.getItem(k); };
    if (get("theme") === "light" || get("theme") === "dark") root.dataset.theme = get("theme");
    if (get("motion") === "reduce") root.dataset.motion = "reduce";
    if (get("feelings") === "off") root.dataset.feelings = "off";
  } catch (e) { /* storage blocked: fall back to the system settings */ }
})();
