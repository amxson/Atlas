import test from "node:test";
import assert from "node:assert/strict";

import {
  computePngExportSize,
  graphToMermaid,
  routeDetailToCurl,
  routeDetailToJson,
  routeDetailToMarkdown,
  serializeStandaloneSvg,
} from "../atlas/static/export.js";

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

test("serializeStandaloneSvg embeds styles, backdrop, title, and XML header", () => {
  const doc = serializeStandaloneSvg(
    '<svg class="atlas-svg" viewBox="0 0 800 420"><g class="nodes-layer"></g></svg>',
    { width: 800, height: 420, title: "GET /books & <all>" }
  );
  assert.ok(doc.startsWith('<?xml version="1.0" encoding="UTF-8"?>\n<svg'));
  assert.ok(doc.includes('xmlns="http://www.w3.org/2000/svg"'));
  assert.ok(doc.includes('width="800"'));
  assert.ok(doc.includes('height="420"'));
  assert.ok(doc.includes("<title>GET /books &amp; &lt;all&gt;</title>"));
  assert.ok(doc.includes("<style>"));
  assert.ok(doc.includes('fill="#f8f5ef"'));
  assert.ok(doc.includes('<g class="nodes-layer"></g></svg>'));
});

test("routeDetailToMarkdown formats metadata, params, mermaid, and steps", () => {
  const md = routeDetailToMarkdown({
    route: {
      method: "GET",
      path: "/books/{id}",
      handler_name: "get_book",
      file: "app/books.py",
      decorator_line: 10,
      tags: ["books"],
      status_code: "200",
      is_async: true,
      deprecated: true,
      summary: "Load one book",
    },
    params: [
      { name: "id", annotation: "int", source: "path" },
      { name: "db", annotation: "Session", source: "depends" },
    ],
    graph: {
      nodes: [{ id: "node:1", label: "GET /books/{id}", kind: "route", resolved: true }],
      edges: [],
    },
    lesson: [
      { index: 1, title: "Enter GET /books/{id}", file: "app/books.py", line: 10, summary: "Starts here." },
    ],
  });

  assert.ok(md.includes("## GET /books/{id}"));
  assert.ok(md.includes("**Deprecated:** yes"));
  assert.ok(md.includes("`id`: `int` (path)"));
  assert.ok(md.includes("```mermaid"));
  assert.ok(md.includes("1. **Enter GET /books/{id}**"));
});

test("routeDetailToMarkdown includes response_class, raised errors, and schemas", () => {
  const md = routeDetailToMarkdown({
    route: {
      method: "POST",
      path: "/books",
      handler_name: "create_book",
      file: "app/books.py",
      decorator_line: 20,
      response_class: "JSONResponse",
    },
    errors: [
      {
        status_code: "409",
        detail: "Book exists",
        file: "app/books.py",
        line: 25,
        in_symbol: "POST /books",
      },
    ],
    schemas: [
      {
        name: "BookIn",
        kind: "pydantic",
        file: "app/schemas.py",
        line: 5,
        fields: [
          { name: "title", annotation: "str", required: true },
          { name: "pages", annotation: "int", default: "0", required: false },
        ],
      },
    ],
    graph: { nodes: [], edges: [] },
    lesson: [],
  });

  assert.ok(md.includes("**Response class:** `JSONResponse`"));
  assert.ok(md.includes("### Raised HTTP Errors"));
  assert.ok(md.includes("`409` — Book exists (`app/books.py:25`)"));
  assert.ok(md.includes("### Schemas"));
  assert.ok(md.includes("**BookIn** (`pydantic`) (`app/schemas.py:5`)"));
  assert.ok(md.includes("`title`: `str` (required)"));
  assert.ok(md.includes("`pages`: `int` (default `0`)"));
});

test("computePngExportSize scales 2x and clamps oversized canvases", () => {
  const normal = computePngExportSize(800, 420, 2, 4096);
  assert.equal(normal.width, 1600);
  assert.equal(normal.height, 840);
  assert.equal(normal.scale, 2);

  const huge = computePngExportSize(3000, 1500, 2, 4096);
  assert.ok(huge.width <= 4096);
  assert.ok(huge.height <= 4096);
  assert.equal(huge.width, 4096);
  assert.equal(huge.height, 2048);
});

test("routeDetailToCurl generates GET, POST JSON body, and WS commands", () => {
  const postCmd = routeDetailToCurl({
    route: { method: "POST", path: "/api/v1/books/{book_id:int}" },
    params: [
      { name: "dry_run", annotation: "bool", source: "query" },
      { name: "x-token", annotation: "str", source: "header" },
      { name: "session", annotation: "str", source: "cookie" },
    ],
    schemas: [
      {
        name: "BookIn",
        fields: [
          { name: "title", annotation: "str" },
          { name: "pages", annotation: "int" },
        ],
      },
    ],
  });
  assert.ok(postCmd.includes('curl -X POST "http://localhost:8000/api/v1/books/1?dry_run=true"'));
  assert.ok(postCmd.includes('-H "x-token: <value>"'));
  assert.ok(postCmd.includes('-b "session=<value>"'));
  assert.ok(postCmd.includes('"title": "string"'));
  assert.ok(postCmd.includes('"pages": 1'));

  const wsCmd = routeDetailToCurl({
    route: { method: "WS", path: "/api/v1/ws/events" },
    params: [],
  });
  assert.equal(wsCmd, 'websocat "ws://localhost:8000/api/v1/ws/events"');

  const anyCmd = routeDetailToCurl({
    route: { method: "ANY", path: "/health/" },
    params: [],
  });
  assert.ok(anyCmd.startsWith('curl -X GET "http://localhost:8000/health/"'));
});
