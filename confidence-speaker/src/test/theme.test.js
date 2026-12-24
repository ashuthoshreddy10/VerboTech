import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { getTheme, setTheme } from "../utils/theme";

const css = readFileSync("src/styles/main.css", "utf8");
const block = (selector) => {
  const body = css.split(`${selector} {`)[1].split("\n}")[0];
  return Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
};
const light = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a, b) => {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

for (const [name, selector] of [["dark", ":root"], ["light", ':root[data-theme="light"]']]) {
  test(`${name} theme text is readable on every background (WCAG AA)`, () => {
    const v = block(selector);
    const text = ["--text-primary", "--text-secondary", "--text-tertiary", "--accent", "--success", "--warning", "--danger", "--node-support", "--node-claim", "--node-weigh", "--node-result"];
    const low = [];
    for (const t of text) for (const b of ["--bg-dark", "--bg-surface", "--bg-elevated", "--bg-raised"]) {
      const c = contrast(v[t], v[b]);
      if (c < 4.5) low.push(`${t} on ${b}: ${c.toFixed(2)}`);
    }
    if (contrast(v["--on-accent"], v["--accent"]) < 4.5) low.push("button text");
    expect(low).toEqual([]);
  });
}

test("a choice is remembered and applied, and can be handed back to the device", () => {
  setTheme("light");
  expect([getTheme(), document.documentElement.dataset.theme]).toEqual(["light", "light"]);
  setTheme("device");
  expect([getTheme(), document.documentElement.dataset.theme]).toEqual(["device", "dark"]);
});
