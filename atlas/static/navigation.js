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
