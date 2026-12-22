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

function escapeXmlText(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const STANDALONE_SVG_STYLE = [
  "text { font-family: system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }",
  ".node-badge-text, .node-sub, .edge-pill text { font-family: ui-monospace, 'Cascadia Code', 'JetBrains Mono', Menlo, Consolas, monospace; }",
  ".graph-node .node-box { fill: #fffdf9; stroke: #9c9283; stroke-width: 1.4; }",
  ".graph-node .node-accent { fill: #334155; }",
  ".graph-node.kind-route .node-box { fill: #fff3ed; stroke: #c2410c; stroke-width: 1.8; }",
  ".graph-node.kind-route .node-accent, .graph-node.kind-route .node-badge-text { fill: #c2410c; }",
  ".graph-node.kind-dependency .node-box { fill: #eefaf7; stroke: #0f766e; }",
  ".graph-node.kind-dependency .node-accent, .graph-node.kind-dependency .node-badge-text { fill: #0f766e; }",
  ".graph-node.kind-unresolved .node-box { fill: #fef9ec; stroke: #b45309; stroke-dasharray: 5 4; }",
  ".graph-node.kind-unresolved .node-accent { fill: #b45309; }",
  ".graph-node.kind-unresolved .node-badge-text { fill: #92400e; }",
  ".graph-node.is-selected .node-box { stroke: #c2410c; stroke-width: 2.6; }",
  ".graph-node.is-dimmed { opacity: 0.28; }",
  ".node-badge-text { font-size: 9.2px; font-weight: 700; letter-spacing: 0.06em; fill: #625b52; }",
  ".node-title { font-size: 13px; font-weight: 700; fill: #181615; }",
  ".node-sub { font-size: 10.2px; fill: #625b52; }",
  ".graph-edge.is-dimmed { opacity: 0.22; }",
  ".edge-hit { fill: none; stroke: transparent; }",
  ".edge-line { fill: none; stroke: #625b52; stroke-width: 1.7; }",
  ".edge-line.is-depends { stroke: #0f766e; }",
  ".edge-line.is-unresolved { stroke: #b45309; stroke-dasharray: 5 4; }",
  ".graph-edge.is-selected .edge-line { stroke: #c2410c; stroke-width: 2.6; }",
  ".edge-pill rect { fill: #fffdf9; stroke: #bfb5a2; stroke-width: 1.1; }",
  ".graph-edge.is-selected .edge-pill rect { fill: #fff3ed; stroke: #c2410c; stroke-width: 1.4; }",
  ".edge-pill text { font-size: 10px; font-weight: 700; fill: #181615; }",
].join(" ");

/**
 * Wrap raw SVG markup with embedded Atlas styling and a solid backdrop for standalone viewing.
 * @param {string} svgMarkup
 * @param {{ width?: number, height?: number, title?: string }} [options]
 * @returns {string}
 */
export function serializeStandaloneSvg(
  svgMarkup,
  { width = 960, height = 540, title = "" } = {}
) {
  const raw = String(svgMarkup || "").trim();
  const match = raw.match(/<svg\b([^>]*)>([\s\S]*)<\/svg>/i);
  const w = Math.max(1, Math.round(Number(width) || 960));
  const h = Math.max(1, Math.round(Number(height) || 540));

  let attrs = match ? match[1] : ` viewBox="0 0 ${w} ${h}"`;
  const inner = match ? match[2] : "";
  if (!/\bxmlns\s*=/.test(attrs)) {
    attrs += ' xmlns="http://www.w3.org/2000/svg"';
  }
  if (!/\bwidth\s*=/.test(attrs)) {
    attrs += ` width="${w}"`;
  }
  if (!/\bheight\s*=/.test(attrs)) {
    attrs += ` height="${h}"`;
  }
  if (!/\bviewBox\s*=/.test(attrs)) {
    attrs += ` viewBox="0 0 ${w} ${h}"`;
  }

  const titleEl = title ? `<title>${escapeXmlText(title)}</title>` : "";
  const styleEl = `<style>${STANDALONE_SVG_STYLE}</style>`;
  const bgEl = '<rect width="100%" height="100%" fill="#f8f5ef" />';
  return `<?xml version="1.0" encoding="UTF-8"?>\n<svg${attrs}>${titleEl}${styleEl}${bgEl}${inner}</svg>`;
}

/**
 * Format a RouteDetail payload as a shareable Markdown report with a Mermaid diagram.
 * @param {object} detail
 * @returns {string}
 */
export function routeDetailToMarkdown(detail) {
  const route = detail?.route || {};
  const graph = detail?.graph || { nodes: [], edges: [] };
  const params = Array.isArray(detail?.params) ? detail.params : [];
  const errors = Array.isArray(detail?.errors) ? detail.errors : [];
  const schemas = Array.isArray(detail?.schemas) ? detail.schemas : [];
  const lesson = Array.isArray(detail?.lesson) ? detail.lesson : [];

  const title = route.method && route.path ? `${route.method} ${route.path}` : "Route Report";
  const lines = [`## ${title}`, ""];

  if (route.file) {
    lines.push(`- **Handler:** \`${route.handler_name || "unknown"}\` (\`${route.file}:${route.decorator_line || route.line || 1}\`)`);
  }
  if (Array.isArray(route.tags) && route.tags.length > 0) {
    lines.push(`- **Tags:** ${route.tags.join(", ")}`);
  }
  if (route.status_code) {
    lines.push(`- **Status:** \`${route.status_code}\``);
  }
  if (route.response_model) {
    lines.push(`- **Response model:** \`${route.response_model}\``);
  }
  if (route.response_class) {
    lines.push(`- **Response class:** \`${route.response_class}\``);
  }
  if (route.is_async) {
    lines.push("- **Async:** yes");
  }
  if (route.deprecated) {
    lines.push("- **Deprecated:** yes");
  }
  if (route.summary) {
    lines.push(`- **Summary:** ${route.summary}`);
  }

  if (params.length > 0) {
    lines.push("", "### Parameters", "");
    for (const p of params) {
      const ann = p.annotation ? `: \`${p.annotation}\`` : "";
      const def = p.default ? ` = \`${p.default}\`` : "";
      lines.push(`- \`${p.name}\`${ann}${def} (${p.source})`);
    }
  }

  if (errors.length > 0) {
    lines.push("", "### Raised HTTP Errors", "");
    for (const err of errors) {
      const detailText = err.detail ? ` — ${err.detail}` : "";
      const loc = err.file ? ` (\`${err.file}:${err.line || 1}\`)` : "";
      lines.push(`- \`${err.status_code}\`${detailText}${loc} in \`${err.in_symbol || "unknown"}\``);
    }
  }

  if (schemas.length > 0) {
    lines.push("", "### Schemas", "");
    for (const schema of schemas) {
      const loc = schema.file ? ` (\`${schema.file}:${schema.line || 1}\`)` : "";
      lines.push(`- **${schema.name}** (\`${schema.kind || "model"}\`)${loc}`);
      const fields = Array.isArray(schema.fields) ? schema.fields : [];
      for (const field of fields) {
        const ann = field.annotation ? `: \`${field.annotation}\`` : "";
        const reqLabel = field.required
          ? "required"
          : field.default
            ? `default \`${field.default}\``
            : "optional";
        lines.push(`  - \`${field.name}\`${ann} (${reqLabel})`);
      }
    }
  }

  lines.push("", "### Call Graph", "", "```mermaid", graphToMermaid(route, graph), "```");

  if (lesson.length > 0) {
    lines.push("", "### Walkthrough", "");
    for (const step of lesson) {
      const loc = step.file ? ` (\`${step.file}:${step.line || 1}\`)` : "";
      lines.push(`${step.index}. **${step.title}**${loc} — ${step.summary}`);
    }
  }

  return lines.join("\n");
}

/**
 * Compute bounded pixel dimensions for rasterizing a graph SVG to high-DPI PNG.
 * @param {number} width
 * @param {number} height
 * @param {number} [scale=2]
 * @param {number} [maxDim=4096]
 * @returns {{ width: number, height: number, scale: number }}
 */
export function computePngExportSize(width, height, scale = 2, maxDim = 4096) {
  const baseW = Math.max(1, Math.ceil(Number(width) || 960));
  const baseH = Math.max(1, Math.ceil(Number(height) || 540));
  const reqScale = Math.max(1, Number(scale) || 2);
  const limit = Math.max(64, Number(maxDim) || 4096);
  const effectiveScale = Math.min(reqScale, limit / baseW, limit / baseH);
  return {
    width: Math.max(1, Math.round(baseW * effectiveScale)),
    height: Math.max(1, Math.round(baseH * effectiveScale)),
    scale: effectiveScale,
  };
}

function sampleFieldValue(annotation) {
  const raw = String(annotation || "").toLowerCase();
  if (raw.includes("int") || raw.includes("integer")) return 1;
  if (raw.includes("float") || raw.includes("number") || raw.includes("decimal")) return 1.0;
  if (raw.includes("bool")) return true;
  if (raw.startsWith("list[") || raw.startsWith("sequence[")) return [];
  if (raw.startsWith("dict[")) return {};
  return "string";
}

/**
 * Generate a copy-ready cURL (or websocat for WS) command for a RouteDetail payload.
 * @param {object} detail
 * @param {string} [baseUrl="http://localhost:8000"]
 * @returns {string}
 */
export function routeDetailToCurl(detail, baseUrl = "http://localhost:8000") {
  const route = detail?.route;
  if (!route) return "";
  const origin = String(baseUrl || "http://localhost:8000").replace(/\/+$/, "");
  const method = String(route.method || "GET").toUpperCase();
  const samplePath = String(route.path || "/")
    .replace(/\(\?P<([A-Za-z_][A-Za-z0-9_]*)>[^)]*\)/g, "<$1>")
    .replace(/<(?:([A-Za-z_][A-Za-z0-9_]*):)?([A-Za-z_][A-Za-z0-9_]*)>/g, (_m, conv, name) =>
      conv === "int" ? "1" : `<${name}>`
    )
    .replace(/\{([A-Za-z_][A-Za-z0-9_]*)(?::([^}]+))?\}/g, (_m, name, conv) =>
      conv === "int" ? "1" : `<${name}>`
    );

  if (method === "WS") {
    const wsOrigin = origin.replace(/^http/i, "ws");
    return `websocat "${wsOrigin}${samplePath}"`;
  }

  const params = Array.isArray(detail?.params) ? detail.params : [];
  const queryParts = params
    .filter((p) => p.source === "query")
    .map((p) => `${encodeURIComponent(p.name)}=${encodeURIComponent(String(sampleFieldValue(p.annotation)))}`);
  const url = `${origin}${samplePath}${queryParts.length > 0 ? `?${queryParts.join("&")}` : ""}`;

  const effectiveMethod = method === "ANY" ? "GET" : method;
  const lines = [`curl -X ${effectiveMethod} "${url}"`];

  for (const p of params) {
    if (p.source === "header") {
      lines.push(`  -H "${p.name}: <value>"`);
    } else if (p.source === "cookie") {
      lines.push(`  -b "${p.name}=<value>"`);
    }
  }

  if (["POST", "PUT", "PATCH"].includes(effectiveMethod)) {
    const schemas = Array.isArray(detail?.schemas) ? detail.schemas : [];
    const bodyObj = {};
    if (schemas.length > 0 && Array.isArray(schemas[0].fields)) {
      for (const f of schemas[0].fields) {
        bodyObj[f.name] = sampleFieldValue(f.annotation);
      }
    } else {
      for (const p of params) {
        if (p.source === "body" || p.source === "form") {
          bodyObj[p.name] = sampleFieldValue(p.annotation);
        }
      }
    }
    lines.push('  -H "Content-Type: application/json"');
    lines.push(`  -d '${JSON.stringify(bodyObj, null, 2)}'`);
  }

  return lines.join(" \\\n");
}
