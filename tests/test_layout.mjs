import test from "node:test";
import assert from "node:assert/strict";

import { computeGraphLayout } from "../atlas/static/layout.js";

function boxesOverlap(a, b) {
  return (
    a.x < b.x + b.width &&
    a.x + a.width > b.x &&
    a.y < b.y + b.height &&
    a.y + a.height > b.y
  );
}

test("computeGraphLayout handles empty graph", () => {
  const layout = computeGraphLayout({ nodes: [], edges: [] });
  assert.equal(layout.nodes.length, 0);
  assert.equal(layout.edges.length, 0);
  assert.ok(layout.width > 0 && layout.height > 0);
});

test("computeGraphLayout places layered DAG without overlaps in both orientations", () => {
  const graph = {
    nodes: [
      { id: "n0", depth: 0, label: "GET /books" },
      { id: "n1", depth: 1, label: "get_db" },
      { id: "n2", depth: 1, label: "search_books" },
      { id: "n3", depth: 2, label: "db.execute" },
    ],
    edges: [
      { id: "e1", source: "n0", target: "n1", label: "Depends · L14" },
      { id: "e2", source: "n0", target: "n2", label: "L16" },
      { id: "e3", source: "n2", target: "n3", label: "L12" },
    ],
  };

  for (const orientation of ["horizontal", "vertical"]) {
    const layout = computeGraphLayout(graph, { orientation });
    assert.equal(layout.nodes.length, 4);
    assert.equal(layout.edges.length, 3);

    for (let i = 0; i < layout.nodes.length; i += 1) {
      for (let j = i + 1; j < layout.nodes.length; j += 1) {
        assert.equal(
          boxesOverlap(layout.nodes[i], layout.nodes[j]),
          false,
          `Overlap in ${orientation} layout`
        );
      }
    }

    for (const edge of layout.edges) {
      assert.ok(edge.pathD.startsWith("M "));
      assert.ok(Number.isFinite(edge.labelX));
      assert.ok(Number.isFinite(edge.labelY));
    }
  }
});

test("computeGraphLayout handles cycles and self-loops cleanly", () => {
  const graph = {
    nodes: [
      { id: "a", depth: 0, label: "run" },
      { id: "b", depth: 1, label: "ping" },
    ],
    edges: [
      { id: "e1", source: "a", target: "b", label: "L5" },
      { id: "e2", source: "b", target: "a", label: "L10" },
      { id: "e3", source: "b", target: "b", label: "L11" },
    ],
  };
  const layout = computeGraphLayout(graph, { orientation: "horizontal" });
  assert.equal(layout.edges.length, 3);
  assert.ok(layout.edges.every((e) => e.pathD.includes("C ")));
});
