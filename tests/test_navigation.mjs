import test from "node:test";
import assert from "node:assert/strict";

import {
  buildHashState,
  filterRoutes,
  findStepIndexForSelection,
  formatMatchBadge,
  groupRoutesByTagOrPrefix,
  nextRouteId,
  parseHashState,
  recordRecentRepo,
  searchCommandPaletteItems,
} from "../atlas/static/navigation.js";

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

test("groupRoutesByTagOrPrefix groups by tag, prefix_chain, path segment, and root", () => {
  const routes = [
    { id: "1", path: "/health", tags: [], prefix_chain: [] },
    { id: "2", path: "/api/books", tags: ["books"], prefix_chain: ["/api"] },
    { id: "3", path: "/v1/items", tags: [], prefix_chain: ["/v1"] },
    { id: "4", path: "/users/me", tags: [], prefix_chain: [] },
  ];
  const groups = groupRoutesByTagOrPrefix(routes);
  assert.deepEqual(
    groups.map((g) => g.key),
    ["/health", "/users", "/v1", "books"]
  );
  assert.equal(groups.find((g) => g.key === "books").routes[0].id, "2");

  const rootOnly = groupRoutesByTagOrPrefix([{ id: "r", path: "/", tags: [], prefix_chain: [] }]);
  assert.deepEqual(rootOnly.map((g) => g.key), ["root"]);
});

test("buildHashState and parseHashState roundtrip repo, route, and step", () => {
  const hash = buildHashState({
    repo: "https://github.com/testdrivenio/fastapi-crud-async",
    route: "abc123",
    step: 4,
  });
  assert.ok(hash.startsWith("#"));
  assert.deepEqual(parseHashState(hash), {
    repo: "https://github.com/testdrivenio/fastapi-crud-async",
    route: "abc123",
    step: 4,
  });

  assert.equal(buildHashState({}), "");
  assert.deepEqual(parseHashState(""), { repo: null, route: null, step: null });
  assert.deepEqual(parseHashState("#repo=https%3A%2F%2Fgithub.com%2Fa%2Fb&step=0"), {
    repo: "https://github.com/a/b",
    route: null,
    step: null,
  });
});

test("filterRoutes filters by method pill and text query", () => {
  const routes = [
    { id: "1", method: "GET", path: "/articles", handler_name: "list_articles", file: "articles.py", tags: ["articles"] },
    { id: "2", method: "POST", path: "/articles", handler_name: "create_article", file: "articles.py", tags: ["articles"] },
    { id: "3", method: "DELETE", path: "/users/{id}", handler_name: "remove_user", file: "users.py", tags: ["users"] },
  ];

  assert.equal(filterRoutes(routes).length, 3);
  assert.deepEqual(
    filterRoutes(routes, { method: "DELETE" }).map((r) => r.id),
    ["3"]
  );
  assert.deepEqual(
    filterRoutes(routes, { method: "post", query: "articles" }).map((r) => r.id),
    ["2"]
  );
  assert.deepEqual(
    filterRoutes(routes, { method: "GET", query: "users" }),
    []
  );
  assert.deepEqual(filterRoutes([], { method: "GET", query: "a" }), []);
});

test("formatMatchBadge summarizes matched symbols cleanly", () => {
  assert.equal(formatMatchBadge([]), "");
  assert.equal(formatMatchBadge(["get_db"]), "uses get_db");
  assert.equal(
    formatMatchBadge(["get_db", "a", "b", "c"]),
    "uses get_db, a, b (+1)"
  );
});

test("recordRecentRepo deduplicates, trims, moves latest first, and caps length", () => {
  const step1 = recordRecentRepo([], "https://github.com/a/one/");
  assert.deepEqual(step1, ["https://github.com/a/one"]);

  const step2 = recordRecentRepo(
    [
      "https://github.com/a/one",
      "https://github.com/a/two",
      "https://github.com/a/three",
      "https://github.com/a/four",
      "https://github.com/a/five",
    ],
    "https://github.com/A/Two/"
  );
  assert.equal(step2.length, 5);
  assert.equal(step2[0], "https://github.com/A/Two");
  assert.equal(
    step2.filter((u) => u.toLowerCase().endsWith("/two")).length,
    1
  );

  const step3 = recordRecentRepo(step2, "https://github.com/a/six", 5);
  assert.equal(step3.length, 5);
  assert.equal(step3[0], "https://github.com/a/six");
  assert.ok(!step3.includes("https://github.com/a/five"));
});

test("nextRouteId steps forward, backward, clamps bounds, and handles empty list", () => {
  const routes = [{ id: "r1" }, { id: "r2" }, { id: "r3" }];
  assert.equal(nextRouteId([], "r1", 1), null);
  assert.equal(nextRouteId(routes, "r1", 1), "r2");
  assert.equal(nextRouteId(routes, "r3", 1), "r3");
  assert.equal(nextRouteId(routes, "r2", -1), "r1");
  assert.equal(nextRouteId(routes, "r1", -1), "r1");
  assert.equal(nextRouteId(routes, null, 1), "r1");
  assert.equal(nextRouteId(routes, null, -1), "r3");
});

test("searchCommandPaletteItems ranks matches across kinds and caps at 20", () => {
  const routes = Array.from({ length: 12 }, (_, i) => ({
    id: `r${i}`,
    method: i % 2 === 0 ? "GET" : "POST",
    path: i === 0 ? "/api/v1/books" : `/api/v1/item-${i}`,
    handler_name: i === 0 ? "list_books" : `handle_${i}`,
    file: "app/routes.py",
  }));
  const files = Array.from({ length: 12 }, (_, i) => ({
    path: i === 0 ? "app/books.py" : `app/mod_${i}.py`,
    line_count: 20 + i,
    route_count: i === 0 ? 2 : 0,
  }));
  const schemas = [
    { name: "BookCreate", qualname: "schemas.BookCreate", file: "app/schemas.py", line: 10 },
    { name: "OrderOut", qualname: "schemas.OrderOut", file: "app/schemas.py", line: 30 },
  ];
  const actions = [
    { id: "overview", label: "Open Repository Overview", description: "Methods and coverage", shortcut: "o" },
    { id: "theme", label: "Toggle Dark Theme", description: "Switch appearance", shortcut: "t" },
  ];

  const allDefault = searchCommandPaletteItems({ routes, files, schemas, actions }, "");
  assert.equal(allDefault.length, 20);
  assert.equal(allDefault[0].kind, "action");

  const bookHits = searchCommandPaletteItems({ routes, files, schemas, actions }, "book");
  assert.ok(bookHits.length >= 3);
  assert.equal(bookHits[0].kind, "route");
  assert.equal(bookHits[0].payload.id, "r0");
  assert.ok(bookHits.some((item) => item.kind === "file" && item.label === "app/books.py"));
  assert.ok(bookHits.some((item) => item.kind === "schema" && item.label === "BookCreate"));

  const none = searchCommandPaletteItems({ routes, files, schemas, actions }, "zzz_missing");
  assert.equal(none.length, 0);
});
