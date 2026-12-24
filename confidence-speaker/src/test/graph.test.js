import { expect, test } from "vitest";
import { layout, relations } from "../utils/graph";

const nodes = ["a", "b", "c"].map((id) => ({ id, label: id.toUpperCase(), type: "claim" }));

test("support is drawn to the left of what it supports", () => {
  const got = layout(nodes, [{ source: "a", target: "b", type: "supports" }, { source: "b", target: "c", type: "leads_to" }]);
  const x = Object.fromEntries(got.nodes.map((n) => [n.id, n.x]));
  expect(x.a < x.b && x.b < x.c).toBe(true);
});

test("a circular argument does not hang, and boxes never overlap or leave the map", () => {
  const many = Array.from({ length: 14 }, (_, i) => ({ id: `n${i}`, label: "x", type: "reason" }));
  const ring = many.map((n, i) => ({ source: n.id, target: many[(i + 1) % 14].id, type: "supports" }));
  for (const edges of [ring, [], ring.slice(0, 5)]) {
    const got = layout(many, edges);
    expect(got.nodes).toHaveLength(14);
    for (const p of got.nodes) {
      expect(p.x + p.width).toBeLessThanOrEqual(100.01);
      expect(p.y + p.height).toBeLessThanOrEqual(got.height + 0.01);
      for (const q of got.nodes) if (p !== q && p.x === q.x) expect(Math.abs(p.y - q.y)).toBeGreaterThanOrEqual(p.height);
    }
  }
});

test("links are described from both ends", () => {
  const edges = [{ source: "a", target: "b", type: "supports" }];
  expect(relations("a", nodes, edges)).toEqual(["supports \u201cB\u201d"]);
  expect(relations("b", nodes, edges)).toEqual(["supported by \u201cA\u201d"]);
});
