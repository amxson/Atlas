import test from "node:test";
import assert from "node:assert/strict";

import { findStepIndexForSelection } from "../atlas/static/navigation.js";

const SAMPLE_STEPS = [
  { index: 1, kind: "entry", node_id: "node:r1", edge_id: null },
  { index: 2, kind: "dependency", node_id: "fn:deps.get_db", edge_id: "edge:e1" },
  { index: 3, kind: "call", node_id: "fn:crud.get", edge_id: "edge:e2" },
  { index: 4, kind: "unresolved", node_id: "unres:http", edge_id: "edge:e3" },
  { index: 5, kind: "call", node_id: "fn:crud.get", edge_id: "edge:e4" },
];

test("findStepIndexForSelection matches exact edgeId first", () => {
  assert.equal(
    findStepIndexForSelection(SAMPLE_STEPS, {
      edgeId: "edge:e4",
      nodeId: "fn:crud.get",
    }),
    4
  );
  assert.equal(
    findStepIndexForSelection(SAMPLE_STEPS, {
      edgeId: "edge:e2",
      nodeId: "fn:crud.get",
    }),
    2
  );
});

test("findStepIndexForSelection matches nodeId and prefers entry step", () => {
  const stepsWithDuplicateNode = [
    { index: 1, kind: "call", node_id: "node:r1", edge_id: "edge:cycle" },
    { index: 0, kind: "entry", node_id: "node:r1", edge_id: null },
  ];
  assert.equal(
    findStepIndexForSelection(stepsWithDuplicateNode, { nodeId: "node:r1" }),
    1
  );
  assert.equal(
    findStepIndexForSelection(SAMPLE_STEPS, { nodeId: "unres:http" }),
    3
  );
});

test("findStepIndexForSelection falls back to nodeId or returns -1", () => {
  assert.equal(
    findStepIndexForSelection(SAMPLE_STEPS, {
      edgeId: "edge:missing",
      nodeId: "fn:deps.get_db",
    }),
    1
  );
  assert.equal(findStepIndexForSelection(SAMPLE_STEPS, { nodeId: "unknown" }), -1);
  assert.equal(findStepIndexForSelection([], { nodeId: "node:r1" }), -1);
});
