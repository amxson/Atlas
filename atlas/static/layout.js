/**
 * Pure ES module computing deterministic, non-overlapping SVG coordinates
 * for a RouteGraph in either horizontal or vertical orientation.
 */

const NODE_WIDTH = 224;
const NODE_HEIGHT = 64;
const HORIZ_GAP_X = 112;
const HORIZ_GAP_Y = 34;
const VERT_GAP_X = 36;
const VERT_GAP_Y = 72;
const VERT_SUBROW_GAP_Y = 28;
const PADDING = 40;

/**
 * Compute positioned nodes, smooth edge paths, and SVG canvas bounds.
 * @param {object} graph - RouteGraph payload { nodes, edges }
 * @param {object} [options]
 * @param {"horizontal"|"vertical"} [options.orientation="horizontal"]
 * @param {number} [options.maxPerRow=2] - Max nodes per sub-row in vertical mode
 */
export function computeGraphLayout(graph, options = {}) {
  const orientation = options.orientation === "vertical" ? "vertical" : "horizontal";
  const maxPerRow =
    Number.isInteger(options.maxPerRow) && options.maxPerRow >= 1
      ? options.maxPerRow
      : 2;
  const rawNodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const rawEdges = Array.isArray(graph?.edges) ? graph.edges : [];

  if (rawNodes.length === 0) {
    return {
      width: 320,
      height: 180,
      orientation,
      nodes: [],
      edges: [],
    };
  }

  // Group nodes by layer (using analyzer depth, falling back to 0).
  const layerMap = new Map();
  for (const n of rawNodes) {
    const depth = Number.isInteger(n.depth) && n.depth >= 0 ? n.depth : 0;
    if (!layerMap.has(depth)) {
      layerMap.set(depth, []);
    }
    layerMap.get(depth).push(n);
  }

  const depths = Array.from(layerMap.keys()).sort((a, b) => a - b);

  // Build parent lookup for simple barycenter ordering to reduce edge crossings.
  const parentsOf = new Map();
  for (const edge of rawEdges) {
    if (!parentsOf.has(edge.target)) {
      parentsOf.set(edge.target, []);
    }
    parentsOf.get(edge.target).push(edge.source);
  }

  const orderIndex = new Map();
  for (const d of depths) {
    const bucket = layerMap.get(d);
    if (d > depths[0]) {
      bucket.sort((a, b) => {
        const avgA = averageParentRank(parentsOf.get(a.id), orderIndex);
        const avgB = averageParentRank(parentsOf.get(b.id), orderIndex);
        if (avgA !== avgB) return avgA - avgB;
        return 0;
      });
    }
    bucket.forEach((n, idx) => orderIndex.set(n.id, idx));
  }

  const positionedNodes = [];
  const posById = new Map();

  if (orientation === "horizontal") {
    const maxPerLayer = Math.max(...depths.map((d) => layerMap.get(d).length));
    const totalContentHeight =
      maxPerLayer * NODE_HEIGHT + Math.max(0, maxPerLayer - 1) * HORIZ_GAP_Y;
    for (let colIdx = 0; colIdx < depths.length; colIdx += 1) {
      const bucket = layerMap.get(depths[colIdx]);
      const colHeight =
        bucket.length * NODE_HEIGHT + Math.max(0, bucket.length - 1) * HORIZ_GAP_Y;
      const startY = PADDING + (totalContentHeight - colHeight) / 2;
      const x = PADDING + colIdx * (NODE_WIDTH + HORIZ_GAP_X);

      bucket.forEach((node, rowIdx) => {
        const y = startY + rowIdx * (NODE_HEIGHT + HORIZ_GAP_Y);
        const placed = {
          ...node,
          x,
          y,
          width: NODE_WIDTH,
          height: NODE_HEIGHT,
        };
        positionedNodes.push(placed);
        posById.set(node.id, placed);
      });
    }

    const width =
      PADDING * 2 +
      depths.length * NODE_WIDTH +
      Math.max(0, depths.length - 1) * HORIZ_GAP_X;
    const height = PADDING * 2 + totalContentHeight;
    const positionedEdges = routeEdges(rawEdges, posById, positionedNodes, orientation, width);
    return { width, height, orientation, nodes: positionedNodes, edges: positionedEdges };
  }

  // Vertical orientation (top-to-bottom, wrapped into compact sub-rows for mobile).
  const layerSubRows = depths.map((d) => chunkArray(layerMap.get(d), maxPerRow));
  const maxCols = Math.max(
    1,
    ...layerSubRows.flatMap((rows) => rows.map((r) => r.length))
  );
  const totalContentWidth =
    maxCols * NODE_WIDTH + Math.max(0, maxCols - 1) * VERT_GAP_X;

  let curY = PADDING;
  for (let layerIdx = 0; layerIdx < layerSubRows.length; layerIdx += 1) {
    const subRows = layerSubRows[layerIdx];
    for (let subIdx = 0; subIdx < subRows.length; subIdx += 1) {
      const row = subRows[subIdx];
      const rowWidth =
        row.length * NODE_WIDTH + Math.max(0, row.length - 1) * VERT_GAP_X;
      const startX = PADDING + (totalContentWidth - rowWidth) / 2;

      row.forEach((node, colIdx) => {
        const x = startX + colIdx * (NODE_WIDTH + VERT_GAP_X);
        const placed = {
          ...node,
          x,
          y: curY,
          width: NODE_WIDTH,
          height: NODE_HEIGHT,
          subRow: subIdx,
          colInSubRow: colIdx,
        };
        positionedNodes.push(placed);
        posById.set(node.id, placed);
      });

      curY += NODE_HEIGHT;
      if (subIdx < subRows.length - 1) {
        curY += VERT_SUBROW_GAP_Y;
      }
    }
    if (layerIdx < layerSubRows.length - 1) {
      curY += VERT_GAP_Y;
    }
  }

  const width = PADDING * 2 + totalContentWidth;
  const height = curY + PADDING;
  const positionedEdges = routeEdges(rawEdges, posById, positionedNodes, orientation, width);
  return { width, height, orientation, nodes: positionedNodes, edges: positionedEdges };
}

function chunkArray(items, size) {
  const chunks = [];
  for (let i = 0; i < items.length; i += size) {
    chunks.push(items.slice(i, i + size));
  }
  return chunks;
}

function averageParentRank(parentIds, orderIndex) {
  if (!parentIds || parentIds.length === 0) return Number.MAX_SAFE_INTEGER;
  let sum = 0;
  let count = 0;
  for (const pid of parentIds) {
    if (orderIndex.has(pid)) {
      sum += orderIndex.get(pid);
      count += 1;
    }
  }
  return count > 0 ? sum / count : Number.MAX_SAFE_INTEGER;
}

function hasVerticalBlocker(src, dst, allNodes, xMin, xMax) {
  const topY = src.y + src.height - 2;
  const bottomY = dst.y + 2;
  if (bottomY <= topY) return false;
  for (const n of allNodes) {
    if (n.id === src.id || n.id === dst.id) continue;
    const overlapsY = n.y + n.height > topY && n.y < bottomY;
    const overlapsX = n.x + n.width >= xMin && n.x <= xMax;
    if (overlapsY && overlapsX) return true;
  }
  return false;
}

function routeEdges(rawEdges, posById, allNodes, orientation, canvasWidth) {
  const out = [];
  const labelSlots = new Map();

  for (const edge of rawEdges) {
    const src = posById.get(edge.source);
    const dst = posById.get(edge.target);
    if (!src || !dst) continue;

    let pathD = "";
    let labelX = 0;
    let labelY = 0;

    if (src.id === dst.id) {
      // Self-loop above node.
      const sx = src.x + src.width * 0.35;
      const ex = src.x + src.width * 0.65;
      const y = src.y;
      pathD = `M ${sx} ${y} C ${sx} ${y - 42}, ${ex} ${y - 42}, ${ex} ${y}`;
      labelX = src.x + src.width * 0.5;
      labelY = y - 34;
    } else if (orientation === "horizontal") {
      const forward = dst.x >= src.x + src.width * 0.5;
      if (forward) {
        const x1 = src.x + src.width;
        const y1 = src.y + src.height / 2;
        const x2 = dst.x;
        const y2 = dst.y + dst.height / 2;
        const dx = Math.max(44, (x2 - x1) * 0.5);
        pathD = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
        labelX = (x1 + x2) / 2;
        labelY = (y1 + y2) / 2;
      } else {
        // Back-edge (cycle): arc cleanly over the top.
        const x1 = src.x + src.width / 2;
        const y1 = src.y;
        const x2 = dst.x + dst.width / 2;
        const y2 = dst.y;
        const arch = Math.min(y1, y2) - 46;
        pathD = `M ${x1} ${y1} C ${x1} ${arch}, ${x2} ${arch}, ${x2} ${y2}`;
        labelX = (x1 + x2) / 2;
        labelY = arch + 14;
      }
    } else {
      const downward = dst.y >= src.y + src.height * 0.5;
      if (downward) {
        const x1 = src.x + src.width / 2;
        const y1 = src.y + src.height;
        const x2 = dst.x + dst.width / 2;
        const y2 = dst.y;
        const blocked = hasVerticalBlocker(
          src,
          dst,
          allNodes,
          Math.min(x1, x2) - 10,
          Math.max(x1, x2) + 10
        );
        if (!blocked) {
          const dy = Math.max(32, (y2 - y1) * 0.5);
          pathD = `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`;
          labelX = (x1 + x2) / 2;
          labelY = (y1 + y2) / 2;
        } else {
          // Route wrapped sub-row edge smoothly along the nearer outer side.
          const goLeft = x2 <= canvasWidth / 2;
          const sx = goLeft ? src.x : src.x + src.width;
          const sy = src.y + src.height * 0.72;
          const ex = goLeft ? dst.x : dst.x + dst.width;
          const ey = dst.y + dst.height * 0.45;
          const gutterX = goLeft
            ? Math.max(14, PADDING - 22)
            : Math.min(canvasWidth - 14, canvasWidth - PADDING + 22);
          pathD = `M ${sx} ${sy} C ${gutterX} ${sy}, ${gutterX} ${ey}, ${ex} ${ey}`;
          labelX = goLeft ? Math.min(sx, ex) - 6 : Math.max(sx, ex) + 6;
          labelY = ey - 10;
        }
      } else {
        // Back-edge in vertical mode: arc out to the right.
        const x1 = src.x + src.width;
        const y1 = src.y + src.height / 2;
        const x2 = dst.x + dst.width;
        const y2 = dst.y + dst.height / 2;
        const archX = Math.min(canvasWidth - 10, Math.max(x1, x2) + 34);
        pathD = `M ${x1} ${y1} C ${archX} ${y1}, ${archX} ${y2}, ${x2} ${y2}`;
        labelX = archX - 10;
        labelY = (y1 + y2) / 2;
      }
    }

    // Nudge duplicate/nearby edge labels so two edges between adjacent layers stay readable.
    const slotKey = `${Math.round(labelX / 24)}:${Math.round(labelY / 20)}`;
    const seen = labelSlots.get(slotKey) || 0;
    labelSlots.set(slotKey, seen + 1);
    if (seen > 0) {
      labelY += (seen % 2 === 1 ? -1 : 1) * Math.ceil(seen / 2) * 18;
    }

    out.push({
      ...edge,
      pathD,
      labelX,
      labelY,
    });
  }

  return out;
}

/**
 * Compute the 1-hop connected node/edge IDs around a selected node or edge.
 * @param {Array<object>} edges
 * @param {{ nodeId?: string|null, edgeId?: string|null }} [selection]
 */
export function computeConnectedNeighborhood(
  edges,
  { nodeId = null, edgeId = null } = {}
) {
  const nodeIds = new Set();
  const edgeIds = new Set();
  const list = Array.isArray(edges) ? edges : [];

  if (edgeId) {
    const match = list.find((e) => e.id === edgeId);
    if (match) {
      edgeIds.add(match.id);
      nodeIds.add(match.source);
      nodeIds.add(match.target);
      return { active: true, nodeIds, edgeIds };
    }
  }

  if (nodeId) {
    nodeIds.add(nodeId);
    for (const e of list) {
      if (e.source === nodeId || e.target === nodeId) {
        edgeIds.add(e.id);
        nodeIds.add(e.source);
        nodeIds.add(e.target);
      }
    }
    return { active: true, nodeIds, edgeIds };
  }

  return { active: false, nodeIds, edgeIds };
}

/**
 * Filter a RouteGraph to focus on all, resolved, or unresolved nodes and edges.
 * @param {object} graph
 * @param {"all"|"resolved"|"unresolved"} [mode="all"]
 */
export function filterGraphByMode(graph, mode = "all") {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  if (mode !== "resolved" && mode !== "unresolved") {
    return { ...graph, nodes, edges };
  }

  const isRoot = (n) => n.kind === "route" || n.depth === 0;
  if (mode === "resolved") {
    const keptIds = new Set(
      nodes.filter((n) => isRoot(n) || n.resolved).map((n) => n.id)
    );
    return {
      ...graph,
      nodes: nodes.filter((n) => keptIds.has(n.id)),
      edges: edges.filter(
        (e) => e.resolved && keptIds.has(e.source) && keptIds.has(e.target)
      ),
    };
  }

  const unresolvedNodeIds = new Set(
    nodes.filter((n) => !n.resolved).map((n) => n.id)
  );
  const keptEdges = edges.filter(
    (e) => !e.resolved || unresolvedNodeIds.has(e.target)
  );
  const keptIds = new Set(nodes.filter((n) => isRoot(n)).map((n) => n.id));
  for (const id of unresolvedNodeIds) {
    keptIds.add(id);
  }
  for (const edge of keptEdges) {
    keptIds.add(edge.source);
    keptIds.add(edge.target);
  }
  return {
    ...graph,
    nodes: nodes.filter((n) => keptIds.has(n.id)),
    edges: keptEdges.filter((e) => keptIds.has(e.source) && keptIds.has(e.target)),
  };
}

/**
 * Find IDs of nodes matching a case-insensitive query across label, qualname, file, or kind.
 * @param {object} graph
 * @param {string} query
 * @returns {Array<string>}
 */
export function findMatchingNodeIds(graph, query) {
  const q = String(query || "").trim().toLowerCase();
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  if (!q || nodes.length === 0) {
    return [];
  }
  const matches = [];
  for (const node of nodes) {
    const haystack = [node.label, node.qualname, node.file, node.kind]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    if (haystack.includes(q)) {
      matches.push(node.id);
    }
  }
  return matches;
}

/**
 * Restrict a RouteGraph to nodes within `maxDepth` hops from the route root.
 * Passing null, undefined, or a non-finite number returns the graph unchanged.
 * @param {object} graph
 * @param {number|null|undefined} maxDepth
 * @returns {object}
 */
export function filterGraphByDepth(graph, maxDepth) {
  if (!graph) return graph;
  if (maxDepth === null || maxDepth === undefined || !Number.isFinite(maxDepth)) {
    return graph;
  }
  const nodes = Array.isArray(graph.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph.edges) ? graph.edges : [];
  const keptNodes = nodes.filter((n) => (Number.isInteger(n.depth) ? n.depth : 0) <= maxDepth);
  const keptIds = new Set(keptNodes.map((n) => n.id));
  return {
    ...graph,
    nodes: keptNodes,
    edges: edges.filter((e) => keptIds.has(e.source) && keptIds.has(e.target)),
  };
}
