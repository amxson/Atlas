/**
 * Pure helper mapping SVG graph node/edge selections back to Walkthrough step indices.
 */

/**
 * Find the walkthrough step index matching an edge or node selection.
 * @param {Array<object>} steps
 * @param {{ nodeId?: string|null, edgeId?: string|null }} [selection]
 * @returns {number}
 */
export function findStepIndexForSelection(steps, { nodeId = null, edgeId = null } = {}) {
  if (!Array.isArray(steps) || steps.length === 0) {
    return -1;
  }

  if (edgeId) {
    const exactEdgeIdx = steps.findIndex((step) => step.edge_id === edgeId);
    if (exactEdgeIdx >= 0) {
      return exactEdgeIdx;
    }
  }

  if (nodeId) {
    const entryIdx = steps.findIndex(
      (step) => step.node_id === nodeId && step.kind === "entry"
    );
    if (entryIdx >= 0) {
      return entryIdx;
    }
    const nodeIdx = steps.findIndex((step) => step.node_id === nodeId);
    if (nodeIdx >= 0) {
      return nodeIdx;
    }
  }

  return -1;
}

/**
 * Group routes by primary tag, router prefix, or leading path segment.
 * @param {Array<object>} routes
 * @returns {Array<{ key: string, routes: Array<object> }>}
 */
export function groupRoutesByTagOrPrefix(routes) {
  if (!Array.isArray(routes) || routes.length === 0) {
    return [];
  }

  const buckets = new Map();
  for (const route of routes) {
    let key = "root";
    if (Array.isArray(route.tags) && route.tags.length > 0 && route.tags[0]) {
      key = route.tags[0];
    } else if (
      Array.isArray(route.prefix_chain) &&
      route.prefix_chain.length > 0 &&
      route.prefix_chain[0]
    ) {
      key = route.prefix_chain[0];
    } else if (typeof route.path === "string") {
      const seg = route.path.split("/").filter(Boolean)[0];
      if (seg && !seg.startsWith("{")) {
        key = `/${seg}`;
      }
    }
    if (!buckets.has(key)) {
      buckets.set(key, []);
    }
    buckets.get(key).push(route);
  }

  const keys = Array.from(buckets.keys()).sort((a, b) => {
    if (a === "root") return 1;
    if (b === "root") return -1;
    return a.localeCompare(b);
  });

  return keys.map((key) => ({ key, routes: buckets.get(key) }));
}

/**
 * Parse `#repo=...&route=...&step=...` from a URL hash string.
 * @param {string} rawHash
 * @returns {{ repo: string|null, route: string|null, step: number|null }}
 */
export function parseHashState(rawHash) {
  const cleaned = String(rawHash || "").replace(/^#/, "");
  if (!cleaned) {
    return { repo: null, route: null, step: null };
  }
  const params = new URLSearchParams(cleaned);
  const repo = params.get("repo")?.trim() || null;
  const route = params.get("route")?.trim() || null;
  const rawStep = params.get("step");
  let step = null;
  if (rawStep !== null && rawStep.trim() !== "") {
    const parsed = Number.parseInt(rawStep, 10);
    if (Number.isFinite(parsed) && parsed >= 1) {
      step = parsed;
    }
  }
  return { repo, route, step };
}

/**
 * Build a normalized `#repo=...&route=...&step=...` URL hash string.
 * @param {{ repo?: string|null, route?: string|null, step?: number|null }} [state]
 * @returns {string}
 */
export function buildHashState({ repo = null, route = null, step = null } = {}) {
  const params = new URLSearchParams();
  if (repo && String(repo).trim()) {
    params.set("repo", String(repo).trim());
  }
  if (route && String(route).trim()) {
    params.set("route", String(route).trim());
  }
  if (Number.isInteger(step) && step >= 1) {
    params.set("step", String(step));
  }
  const qs = params.toString();
  return qs ? `#${qs}` : "";
}

/**
 * Filter routes by HTTP method pill and text query.
 * @param {Array<object>} routes
 * @param {{ query?: string, method?: string }} [options]
 * @returns {Array<object>}
 */
export function filterRoutes(routes, { query = "", method = "ALL" } = {}) {
  if (!Array.isArray(routes) || routes.length === 0) {
    return [];
  }
  const targetMethod = String(method || "ALL").trim().toUpperCase();
  const q = String(query || "").trim().toLowerCase();

  return routes.filter((route) => {
    if (
      targetMethod &&
      targetMethod !== "ALL" &&
      String(route.method || "").toUpperCase() !== targetMethod
    ) {
      return false;
    }
    if (!q) {
      return true;
    }
    return (
      String(route.path || "").toLowerCase().includes(q) ||
      String(route.method || "").toLowerCase().includes(q) ||
      String(route.handler_name || "").toLowerCase().includes(q) ||
      String(route.file || "").toLowerCase().includes(q) ||
      (Array.isArray(route.tags) &&
        route.tags.some((t) => String(t).toLowerCase().includes(q)))
    );
  });
}

/**
 * Format a compact hint listing matching dependencies or called symbols.
 * @param {Array<string>} symbols
 * @returns {string}
 */
export function formatMatchBadge(symbols) {
  if (!Array.isArray(symbols) || symbols.length === 0) {
    return "";
  }
  const shown = symbols.filter(Boolean).slice(0, 3);
  if (shown.length === 0) {
    return "";
  }
  const suffix = symbols.length > 3 ? ` (+${symbols.length - 3})` : "";
  return `uses ${shown.join(", ")}${suffix}`;
}

/**
 * Record a repository URL in an LRU list, deduplicated case-insensitively.
 * @param {Array<string>} existing
 * @param {string} url
 * @param {number} [maxItems=5]
 * @returns {Array<string>}
 */
export function recordRecentRepo(existing, url, maxItems = 5) {
  const cleaned = String(url || "").trim().replace(/\/+$/, "");
  if (!cleaned) {
    return Array.isArray(existing) ? existing.slice(0, maxItems) : [];
  }
  const needle = cleaned.toLowerCase();
  const prev = Array.isArray(existing) ? existing : [];
  const next = [cleaned];
  for (const item of prev) {
    const norm = String(item || "").trim().replace(/\/+$/, "");
    if (!norm || norm.toLowerCase() === needle) continue;
    next.push(norm);
    if (next.length >= maxItems) break;
  }
  return next.slice(0, maxItems);
}

/**
 * Step forward or backward across a visible route list, clamped to bounds.
 * @param {Array<{ id: string }>} routes
 * @param {string|null} currentId
 * @param {number} delta
 * @returns {string|null}
 */
export function nextRouteId(routes, currentId, delta) {
  if (!Array.isArray(routes) || routes.length === 0) {
    return null;
  }
  const idx = routes.findIndex((r) => r.id === currentId);
  if (idx < 0) {
    return delta >= 0 ? routes[0].id : routes[routes.length - 1].id;
  }
  const targetIdx = Math.max(0, Math.min(routes.length - 1, idx + delta));
  return routes[targetIdx].id;
}

function scorePaletteText(primary, secondary, q) {
  if (!q) {
    return 1;
  }
  const p = String(primary || "").toLowerCase();
  const s = String(secondary || "").toLowerCase();
  if (p === q) return 100;
  if (p.startsWith(q)) return 80;
  const parts = p.split(/[\/._\-\s]+/).filter(Boolean);
  if (parts.some((part) => part.startsWith(q))) return 65;
  if (p.includes(q)) return 50;
  if (s.includes(q)) return 25;
  return 0;
}

/**
 * Search and rank routes, files, schemas, and actions for the command palette.
 * @param {{ routes?: Array<object>, files?: Array<object>, schemas?: Array<object>, actions?: Array<object> }} sources
 * @param {string} query
 * @param {number} [limit=20]
 * @returns {Array<{ kind: string, id: string, label: string, sublabel: string, badge: string, payload: object, score: number }>}
 */
export function searchCommandPaletteItems(sources, query = "", limit = 20) {
  const { routes = [], files = [], schemas = [], actions = [] } = sources || {};
  const q = String(query || "").trim().toLowerCase();
  const maxItems = Math.max(1, Number(limit) || 20);
  const results = [];

  for (const a of Array.isArray(actions) ? actions : []) {
    const label = String(a?.label || "");
    const sublabel = String(a?.description || "");
    const base = scorePaletteText(label, sublabel, q);
    if (base <= 0) continue;
    results.push({
      kind: "action",
      id: `action:${a.id || label}`,
      label,
      sublabel,
      badge: a.shortcut || "CMD",
      payload: a,
      score: base + (q ? 12 : 3),
    });
  }

  for (const r of Array.isArray(routes) ? routes : []) {
    const method = String(r?.method || "GET").toUpperCase();
    const path = String(r?.path || "");
    const label = `${method} ${path}`.trim();
    const sublabel = String(r?.handler_name || r?.file || "");
    const extra = [r?.file, r?.summary, method].filter(Boolean).join(" ");
    const base = Math.max(
      scorePaletteText(path, `${sublabel} ${extra}`, q),
      scorePaletteText(label, `${sublabel} ${extra}`, q),
      scorePaletteText(r?.handler_name || "", extra, q)
    );
    if (base <= 0) continue;
    results.push({
      kind: "route",
      id: `route:${r.id || label}`,
      label,
      sublabel,
      badge: method,
      payload: r,
      score: base + (q ? 18 : 2),
    });
  }

  for (const f of Array.isArray(files) ? files : []) {
    const path = String(f?.path || "");
    if (!path) continue;
    const rc = Number(f?.route_count || 0);
    const lc = Number(f?.line_count || 0);
    const sublabel = `${lc} ln${rc > 0 ? ` · ${rc} route${rc === 1 ? "" : "s"}` : ""}`;
    const base = scorePaletteText(path, "", q);
    if (base <= 0) continue;
    results.push({
      kind: "file",
      id: `file:${path}`,
      label: path,
      sublabel,
      badge: "FILE",
      payload: f,
      score: base + (q ? 1 : 1),
    });
  }

  for (const s of Array.isArray(schemas) ? schemas : []) {
    const name = String(s?.name || "");
    if (!name) continue;
    const sublabel = s?.file ? `${s.file}:${s.line || 1}` : String(s?.kind || "");
    const base = scorePaletteText(name, `${sublabel} ${s?.qualname || ""}`, q);
    if (base <= 0) continue;
    results.push({
      kind: "schema",
      id: `schema:${s.qualname || name}`,
      label: name,
      sublabel,
      badge: "SCHEMA",
      payload: s,
      score: base,
    });
  }

  results.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return a.label.localeCompare(b.label);
  });

  return results.slice(0, maxItems);
}
