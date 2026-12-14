/**
 * Pure ES module computing deterministic, non-overlapping SVG coordinates
 * for a RouteGraph in either horizontal or vertical orientation.
 */

const NODE_WIDTH = 224;
const NODE_HEIGHT = 64;
const HORIZ_GAP_X = 112;
const HORIZ_GAP_Y = 34;
const VERT_GAP_X = 36;
const VERT_GAP_Y = 76;
const PADDING = 40;

/**
 * Compute positioned nodes, smooth edge paths, and SVG canvas bounds.
 * @param {object} graph - RouteGraph payload { nodes, edges }
 * @param {object} [options]
 * @param {"horizontal"|"vertical"} [options.orientation="horizontal"]
 */
export function computeGraphLayout(graph, options = {}) {
  const orientation = options.orientation === "vertical" ? "vertical" : "horizontal";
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
  const nodeById = new Map();
  for (const n of rawNodes) {
    const depth = Number.isInteger(n.depth) && n.depth >= 0 ? n.depth : 0;
    if (!layerMap.has(depth)) {
      layerMap.set(depth, []);
    }
    layerMap.get(depth).push(n);
    nodeById.set(n.id, n);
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

  const maxPerLayer = Math.max(...depths.map((d) => layerMap.get(d).length));
  const positionedNodes = [];
  const posById = new Map();

  if (orientation === "horizontal") {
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
    const positionedEdges = routeEdges(rawEdges, posById, orientation);
    return { width, height, orientation, nodes: positionedNodes, edges: positionedEdges };
  }

  // Vertical orientation (top-to-bottom, mobile-friendly).
  const totalContentWidth =
    maxPerLayer * NODE_WIDTH + Math.max(0, maxPerLayer - 1) * VERT_GAP_X;
  for (let rowIdx = 0; rowIdx < depths.length; rowIdx += 1) {
    const bucket = layerMap.get(depths[rowIdx]);
    const rowWidth =
      bucket.length * NODE_WIDTH + Math.max(0, bucket.length - 1) * VERT_GAP_X;
    const startX = PADDING + (totalContentWidth - rowWidth) / 2;
    const y = PADDING + rowIdx * (NODE_HEIGHT + VERT_GAP_Y);

    bucket.forEach((node, colIdx) => {
      const x = startX + colIdx * (NODE_WIDTH + VERT_GAP_X);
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

  const width = PADDING * 2 + totalContentWidth;
  const height =
    PADDING * 2 +
    depths.length * NODE_HEIGHT +
    Math.max(0, depths.length - 1) * VERT_GAP_Y;
  const positionedEdges = routeEdges(rawEdges, posById, orientation);
  return { width, height, orientation, nodes: positionedNodes, edges: positionedEdges };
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

function routeEdges(rawEdges, posById, orientation) {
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
        const dy = Math.max(32, (y2 - y1) * 0.5);
        pathD = `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`;
        labelX = (x1 + x2) / 2;
        labelY = (y1 + y2) / 2;
      } else {
        // Back-edge in vertical mode: arc out to the right.
        const x1 = src.x + src.width;
        const y1 = src.y + src.height / 2;
        const x2 = dst.x + dst.width;
        const y2 = dst.y + dst.height / 2;
        const archX = Math.max(x1, x2) + 46;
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
