/** Lay out a reasoning graph: support on the left, what it leads to on the right. */

export const KINDS = {
  evidence: ["Evidence", "support"],
  reason: ["Reason", "support"],
  assumption: ["Assumption", "weigh"],
  tradeoff: ["Trade-off", "weigh"],
  claim: ["Claim", "claim"],
  decision: ["Decision", "claim"],
  action: ["Action", "result"],
  outcome: ["Outcome", "result"],
};

export const LINKS = {
  supports: ["supports", "supported by"],
  causes: ["causes", "caused by"],
  leads_to: ["leads to", "follows from"],
  contrasts: ["is weighed against", "is weighed against"],
  assumes: ["is assumed by", "assumes"],
};

const HEIGHT = 74;
const GAP_Y = 16;
const GAP_X = 7; // percent of the width
const MAX_COLUMNS = 4;

/** Nodes with a position: x and width in percent, y and height in pixels. */
export function layout(nodes, edges) {
  const known = new Set(nodes.map((n) => n.id));
  const incoming = new Map(nodes.map((n) => [n.id, []]));
  for (const e of edges) if (known.has(e.source) && known.has(e.target)) incoming.get(e.target).push(e.source);

  const depth = new Map();
  // `path` stops a circular argument from recursing for ever.
  const depthOf = (id, path) => {
    if (depth.has(id)) return depth.get(id);
    const before = incoming.get(id).filter((s) => !path.has(s));
    const next = new Set(path).add(id);
    const d = before.length ? 1 + Math.max(...before.map((s) => depthOf(s, next))) : 0;
    depth.set(id, Math.min(d, MAX_COLUMNS - 1));
    return depth.get(id);
  };
  nodes.forEach((n) => depthOf(n.id, new Set([n.id])));

  const columns = [];
  nodes.forEach((n) => (columns[depth.get(n.id)] ||= []).push(n));
  // Nothing linked: a plain two-column grid instead of one tall stack.
  const filled = columns.filter(Boolean);
  const shown = filled.length === 1 && nodes.length > 3
    ? [nodes.filter((_, i) => i % 2 === 0), nodes.filter((_, i) => i % 2 === 1)]
    : filled;

  const width = (100 - GAP_X * (shown.length - 1)) / shown.length;
  const tallest = Math.max(...shown.map((c) => c.length));
  const height = tallest * HEIGHT + (tallest - 1) * GAP_Y;
  const placed = shown.flatMap((column, x) => {
    const top = (height - (column.length * HEIGHT + (column.length - 1) * GAP_Y)) / 2;
    return column.map((node, y) => ({
      ...node, x: x * (width + GAP_X), y: top + y * (HEIGHT + GAP_Y), width, height: HEIGHT,
    }));
  });
  return { nodes: placed, height };
}

/** What a node is connected to, in words. */
export function relations(id, nodes, edges) {
  const label = Object.fromEntries(nodes.map((n) => [n.id, n.label]));
  return edges
    .filter((e) => (e.source === id || e.target === id) && LINKS[e.type])
    .map((e) => (e.source === id ? `${LINKS[e.type][0]} \u201c${label[e.target]}\u201d` : `${LINKS[e.type][1]} \u201c${label[e.source]}\u201d`));
}
