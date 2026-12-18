/**
 * Export helpers for turning a RouteDetail into Mermaid flowchart or JSON.
 */

function sanitizeId(raw, idx) {
  const cleaned = String(raw || `node_${idx}`).replace(/[^A-Za-z0-9_]/g, "_");
  return /^[A-Za-z]/.test(cleaned) ? cleaned : `n_${cleaned}`;
}

function escapeMermaidText(text) {
  return String(text || "").replace(/"/g, "'").replace(/\r?\n/g, " ");
}

/**
 * Render a RouteGraph as a Mermaid `flowchart LR` diagram.
 * @param {object} route
 * @param {object} graph
 * @returns {string}
 */
export function graphToMermaid(route, graph) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const header = route ? `%% ${route.method} ${route.path}` : "%% Atlas Route Graph";
  const lines = [header, "flowchart LR"];

  const idMap = new Map();
  nodes.forEach((node, idx) => {
    let mid = sanitizeId(node.id, idx);
    while (Array.from(idMap.values()).includes(mid)) {
      mid = `${mid}_${idx}`;
    }
    idMap.set(node.id, mid);
    const label = escapeMermaidText(node.label || node.id);
    const loc = node.file ? ` (${escapeMermaidText(node.file)}:${node.line || 1})` : "";
    const cls =
      node.kind === "route"
        ? "routeNode"
        : node.kind === "dependency"
          ? "depNode"
          : node.resolved
            ? "callNode"
            : "unresNode";
    lines.push(`  ${mid}["${label}${loc}"]:::${cls}`);
  });

  for (const edge of edges) {
    const src = idMap.get(edge.source);
    const dst = idMap.get(edge.target);
    if (!src || !dst) continue;
    const edgeLabel = escapeMermaidText(edge.label || `L${edge.line || ""}`);
    const arrow = edge.resolved ? `-->|"${edgeLabel}"|` : `-.->|"${edgeLabel}"|`;
    lines.push(`  ${src} ${arrow} ${dst}`);
  }

  lines.push("  classDef routeNode fill:#fff3ed,stroke:#c2410c,color:#181615");
  lines.push("  classDef depNode fill:#eefaf7,stroke:#0f766e,color:#181615");
  lines.push("  classDef callNode fill:#fffdf9,stroke:#334155,color:#181615");
  lines.push("  classDef unresNode fill:#fef9ec,stroke:#b45309,stroke-dasharray: 5 4,color:#92400e");

  return lines.join("\n");
}

/**
 * Serialize a RouteDetail payload to formatted JSON.
 * @param {object} detail
 * @returns {string}
 */
export function routeDetailToJson(detail) {
  return JSON.stringify(detail || {}, null, 2);
}
