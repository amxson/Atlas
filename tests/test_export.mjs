import test from "node:test";
import assert from "node:assert/strict";

import { graphToMermaid, routeDetailToJson } from "../atlas/static/export.js";

test("graphToMermaid renders flowchart with resolved and dashed unresolved edges", () => {
  const route = { method: "DELETE", path: "/notes/{id}" };
  const graph = {
    nodes: [
      {
        id: "node:1",
        label: "DELETE /notes/{id}",
        kind: "route",
        resolved: true,
        file: "app/notes.py",
        line: 52,
      },
      {
        id: "fn:get_db",
        label: "get_db",
        kind: "dependency",
        resolved: true,
        file: "app/deps.py",
        line: 4,
      },
      {
        id: "unres:http",
        label: 'HTTPException("x")',
        kind: "unresolved",
        resolved: false,
      },
    ],
    edges: [
      { source: "node:1", target: "fn:get_db", resolved: true, label: "Depends · L52" },
      { source: "node:1", target: "unres:http", resolved: false, label: "L56" },
    ],
  };

  const out = graphToMermaid(route, graph);
  assert.ok(out.startsWith("%% DELETE /notes/{id}\nflowchart LR"));
  assert.ok(out.includes('node_1["DELETE /notes/{id} (app/notes.py:52)"]:::routeNode'));
  assert.ok(out.includes('fn_get_db["get_db (app/deps.py:4)"]:::depNode'));
  assert.ok(out.includes("unres_http[\"HTTPException('x')\"]:::unresNode"));
  assert.ok(out.includes('node_1 -->|"Depends · L52"| fn_get_db'));
  assert.ok(out.includes('node_1 -.->|"L56"| unres_http'));
});

test("graphToMermaid and routeDetailToJson handle empty payloads cleanly", () => {
  const mermaid = graphToMermaid(null, { nodes: [], edges: [] });
  assert.ok(mermaid.includes("flowchart LR"));

  const json = routeDetailToJson({ route: { path: "/ping" }, graph: { nodes: [] } });
  const parsed = JSON.parse(json);
  assert.equal(parsed.route.path, "/ping");
});
