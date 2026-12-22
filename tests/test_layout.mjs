import test from "node:test";
import assert from "node:assert/strict";

import {
  computeConnectedNeighborhood,
  computeGraphLayout,
  filterGraphByDepth,
  filterGraphByMode,
  findMatchingNodeIds,
} from "../atlas/static/layout.js";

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

test("computeGraphLayout wraps wide vertical layers to keep mobile width bounded", () => {
  const nodes = [
    { id: "r", depth: 0, label: "PUT /notes/{id}" },
    { id: "c1", depth: 1, label: "crud.get" },
    { id: "c2", depth: 1, label: "HTTPException" },
    { id: "c3", depth: 1, label: "crud.put" },
  ];
  const edges = [
    { id: "e1", source: "r", target: "c1", label: "L38" },
    { id: "e2", source: "r", target: "c2", label: "L40" },
    { id: "e3", source: "r", target: "c3", label: "L42" },
  ];
  for (let i = 0; i < 7; i += 1) {
    const id = `leaf-${i}`;
    nodes.push({ id, depth: 2, label: `leaf_${i}` });
    edges.push({
      id: `el-${i}`,
      source: i < 3 ? "c1" : "c3",
      target: id,
      label: `L${10 + i}`,
    });
  }

  const layout = computeGraphLayout({ nodes, edges }, { orientation: "vertical" });
  assert.equal(layout.nodes.length, 11);
  assert.equal(layout.edges.length, 10);
  // Bounded to at most 2 columns wide: 2*40 + 2*224 + 36 = 564.
  assert.ok(layout.width <= 564, `Expected wrapped width <= 564, got ${layout.width}`);

  for (let i = 0; i < layout.nodes.length; i += 1) {
    for (let j = i + 1; j < layout.nodes.length; j += 1) {
      assert.equal(boxesOverlap(layout.nodes[i], layout.nodes[j]), false);
    }
  }
  for (const edge of layout.edges) {
    assert.ok(edge.pathD.startsWith("M "));
    assert.ok(Number.isFinite(edge.labelX) && Number.isFinite(edge.labelY));
  }
});

test("computeConnectedNeighborhood identifies 1-hop nodes and edges", () => {
  const edges = [
    { id: "e1", source: "n0", target: "n1" },
    { id: "e2", source: "n0", target: "n2" },
    { id: "e3", source: "n2", target: "n3" },
  ];

  const byNode = computeConnectedNeighborhood(edges, { nodeId: "n2" });
  assert.equal(byNode.active, true);
  assert.deepEqual([...byNode.nodeIds].sort(), ["n0", "n2", "n3"]);
  assert.deepEqual([...byNode.edgeIds].sort(), ["e2", "e3"]);

  const byEdge = computeConnectedNeighborhood(edges, { edgeId: "e2", nodeId: "n2" });
  assert.equal(byEdge.active, true);
  assert.deepEqual([...byEdge.nodeIds].sort(), ["n0", "n2"]);
  assert.deepEqual([...byEdge.edgeIds], ["e2"]);

  const empty = computeConnectedNeighborhood(edges, {});
  assert.equal(empty.active, false);
});

test("filterGraphByMode focuses all, resolved, and unresolved nodes", () => {
  const graph = {
    nodes: [
      { id: "r", kind: "route", depth: 0, resolved: true },
      { id: "f1", kind: "function", depth: 1, resolved: true },
      { id: "f2", kind: "function", depth: 1, resolved: true },
      { id: "u1", kind: "unresolved", depth: 2, resolved: false },
    ],
    edges: [
      { id: "e1", source: "r", target: "f1", resolved: true },
      { id: "e2", source: "r", target: "f2", resolved: true },
      { id: "e3", source: "f2", target: "u1", resolved: false },
    ],
  };

  const all = filterGraphByMode(graph, "all");
  assert.equal(all.nodes.length, 4);
  assert.equal(all.edges.length, 3);

  const resolvedOnly = filterGraphByMode(graph, "resolved");
  assert.deepEqual(resolvedOnly.nodes.map((n) => n.id), ["r", "f1", "f2"]);
  assert.deepEqual(resolvedOnly.edges.map((e) => e.id), ["e1", "e2"]);

  const unresolvedOnly = filterGraphByMode(graph, "unresolved");
  assert.deepEqual(unresolvedOnly.nodes.map((n) => n.id), ["r", "f2", "u1"]);
  assert.deepEqual(unresolvedOnly.edges.map((e) => e.id), ["e3"]);
});

test("findMatchingNodeIds matches label, qualname, file, and kind case-insensitively", () => {
  const graph = {
    nodes: [
      { id: "r", label: "GET /books", qualname: "app.books.list", file: "app/books.py", kind: "route" },
      { id: "d1", label: "get_db", qualname: "app.deps.get_db", file: "app/deps.py", kind: "dependency" },
      { id: "f1", label: "fetch_rows", qualname: "app.repo.fetch_rows", file: "app/repo.py", kind: "function" },
      { id: "u1", label: "HTTPException", qualname: "fastapi.HTTPException", file: null, kind: "unresolved" },
    ],
  };

  assert.deepEqual(findMatchingNodeIds(graph, ""), []);
  assert.deepEqual(findMatchingNodeIds(graph, "GET_DB"), ["d1"]);
  assert.deepEqual(findMatchingNodeIds(graph, "app/repo.py"), ["f1"]);
  assert.deepEqual(findMatchingNodeIds(graph, "unresolved"), ["u1"]);
  assert.deepEqual(findMatchingNodeIds(graph, "app."), ["r", "d1", "f1"]);
  assert.deepEqual(findMatchingNodeIds(null, "abc"), []);
});

test("filterGraphByDepth trims nodes and edges beyond maxDepth", () => {
  const graph = {
    nodes: [
      { id: "n0", depth: 0 },
      { id: "n1", depth: 1 },
      { id: "n2", depth: 2 },
      { id: "n3", depth: 3 },
    ],
    edges: [
      { id: "e01", source: "n0", target: "n1" },
      { id: "e12", source: "n1", target: "n2" },
      { id: "e23", source: "n2", target: "n3" },
    ],
  };

  assert.equal(filterGraphByDepth(graph, null).nodes.length, 4);
  assert.equal(filterGraphByDepth(graph, Infinity).edges.length, 3);

  const d1 = filterGraphByDepth(graph, 1);
  assert.deepEqual(d1.nodes.map((n) => n.id), ["n0", "n1"]);
  assert.deepEqual(d1.edges.map((e) => e.id), ["e01"]);

  const d2 = filterGraphByDepth(graph, 2);
  assert.deepEqual(d2.nodes.map((n) => n.id), ["n0", "n1", "n2"]);
  assert.deepEqual(d2.edges.map((e) => e.id), ["e01", "e12"]);
});
