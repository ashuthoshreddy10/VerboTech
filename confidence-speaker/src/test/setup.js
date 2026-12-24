import { afterEach, expect, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import axe from "axe-core";

// Firebase needs real keys and a network; nothing here is about signing in.
vi.mock("../utils/firebase", () => ({ auth: { currentUser: { uid: "u1", getIdToken: async () => "token" } } }));
window.scrollTo = () => {};

afterEach(cleanup);

/** Fails with the rule names. Contrast needs real layout: see theme.test.js. */
export async function expectAccessible(container) {
  const { violations } = await axe.run(container, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" ")}`)).toEqual([]);
}

/** Answer requests from a table: `{ "GET /api/x": body | Error | (body) => reply }`. */
export function serve(routes) {
  const calls = [];
  vi.stubGlobal("fetch", async (url, { method = "GET", body } = {}) => {
    const key = `${method} ${new URL(url, "http://x").pathname}`;
    const sent = body ? JSON.parse(body) : undefined;
    calls.push([key, sent]);
    let reply = routes[key];
    if (typeof reply === "function") reply = reply(sent);
    if (reply === undefined || reply instanceof Error) {
      return { ok: false, status: 503, json: async () => ({ detail: reply?.message || `no route ${key}` }) };
    }
    return { ok: true, status: 200, json: async () => reply };
  });
  return calls;
}
