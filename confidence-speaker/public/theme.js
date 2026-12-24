// Runs before the first paint, so a light-theme visitor never sees a dark
// flash. src/utils/theme.js changes it afterwards.
(function () {
  var choice = null;
  try { choice = localStorage.getItem("verbotech_theme"); } catch { /* storage is blocked */ }
  if (choice !== "light" && choice !== "dark") {
    choice = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.dataset.theme = choice;
})();
