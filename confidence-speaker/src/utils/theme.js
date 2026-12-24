/** Dark, light, or whatever the device uses. */
const KEY = "verbotech_theme";
const CHANGED = "verbotech-theme";

const deviceTheme = () =>
  window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";

export function getTheme() {
  try {
    const saved = localStorage.getItem(KEY);
    return saved === "light" || saved === "dark" ? saved : "device";
  } catch {
    return "device";
  }
}

export function setTheme(choice) {
  try {
    if (choice === "device") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, choice);
  } catch {
    // Private mode: the choice lasts for this page.
  }
  document.documentElement.dataset.theme = choice === "device" ? deviceTheme() : choice;
  window.dispatchEvent(new Event(CHANGED));
}

/** Follow the device while no explicit choice has been made. */
export function watchTheme() {
  window.matchMedia?.("(prefers-color-scheme: light)").addEventListener?.("change", () => {
    if (getTheme() === "device") setTheme("device");
  });
}

/** For useSyncExternalStore: charts need real colours, not CSS variables. */
export function subscribeTheme(callback) {
  window.addEventListener(CHANGED, callback);
  return () => window.removeEventListener(CHANGED, callback);
}
export const shownTheme = () => document.documentElement.dataset.theme || "dark";

export function cssColor(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
