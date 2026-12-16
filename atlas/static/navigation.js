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
