import { computeConnectedNeighborhood, computeGraphLayout } from "./layout.js";

const SVG_NS = "http://www.w3.org/2000/svg";

function createSvgEl(tag, attrs = {}, textContent = null) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, val] of Object.entries(attrs)) {
    if (val !== undefined && val !== null) {
      el.setAttribute(key, String(val));
    }
  }
  if (textContent !== null) {
    el.textContent = textContent;
  }
  return el;
}

function truncateText(text, maxChars) {
  if (!text) return "";
  return text.length > maxChars ? `${text.slice(0, maxChars - 1)}…` : text;
}

export class GraphRenderer {
  constructor(
    container,
    { onSelectNode, onSelectEdge, onZoomChange, onClearSelection } = {}
  ) {
    this.container = container;
    this.onSelectNode = onSelectNode || (() => {});
    this.onSelectEdge = onSelectEdge || (() => {});
    this.onZoomChange = onZoomChange || (() => {});
    this.onClearSelection = onClearSelection || (() => {});

    this.graph = null;
    this.layout = null;
    this.orientation = "horizontal";
    this.selectedNodeId = null;
    this.selectedEdgeId = null;
    this.searchActive = false;
    this.searchMatchIds = new Set();

    this.scale = 1;
    this.tx = 0;
    this.ty = 0;
    this._dragging = false;
    this._dragMoved = 0;
    this._dragStart = { x: 0, y: 0 };
    this._panStart = { tx: 0, ty: 0 };

    this._initSvg();
  }

  _initSvg() {
    this.container.innerHTML = "";
    this.svg = createSvgEl("svg", {
      class: "atlas-svg",
      role: "img",
      "aria-label": "FastAPI route call graph",
    });

    const defs = createSvgEl("defs");
    defs.appendChild(this._makeArrow("arrow-resolved", "#625b52"));
    defs.appendChild(this._makeArrow("arrow-depends", "#0f766e"));
    defs.appendChild(this._makeArrow("arrow-unresolved", "#b45309"));
    defs.appendChild(this._makeArrow("arrow-active", "#c2410c"));
    this.svg.appendChild(defs);

    this.viewport = createSvgEl("g", { class: "svg-viewport" });
    this.edgesLayer = createSvgEl("g", { class: "edges-layer" });
    this.nodesLayer = createSvgEl("g", { class: "nodes-layer" });
    this.viewport.appendChild(this.edgesLayer);
    this.viewport.appendChild(this.nodesLayer);
    this.svg.appendChild(this.viewport);
    this.container.appendChild(this.svg);

    this.svg.addEventListener("pointerdown", (e) => {
      if (e.target.closest("[data-interactive]")) return;
      this._dragging = true;
      this._dragMoved = 0;
      this._dragStart = { x: e.clientX, y: e.clientY };
      this._panStart = { tx: this.tx, ty: this.ty };
      this.svg.setPointerCapture?.(e.pointerId);
      this.svg.classList.add("is-panning");
    });

    this.svg.addEventListener("pointermove", (e) => {
      if (!this._dragging) return;
      const dx = e.clientX - this._dragStart.x;
      const dy = e.clientY - this._dragStart.y;
      this._dragMoved = Math.max(this._dragMoved, Math.hypot(dx, dy));
      this.tx = this._panStart.tx + dx;
      this.ty = this._panStart.ty + dy;
      this._applyTransform();
    });

    const stopDrag = (e) => {
      const wasClick =
        e?.type === "pointerup" && this._dragging && this._dragMoved < 4;
      this._dragging = false;
      this.svg.classList.remove("is-panning");
      if (wasClick && !e.target.closest?.("[data-interactive]")) {
        if (this.selectedNodeId || this.selectedEdgeId) {
          this.setSelection({ nodeId: null, edgeId: null });
          this.onClearSelection();
        }
      }
    };
    this.svg.addEventListener("pointerup", stopDrag);
    this.svg.addEventListener("pointercancel", stopDrag);

    this.svg.addEventListener("dblclick", (e) => {
      if (!this.layout || e.target.closest("[data-interactive]")) return;
      this.fitToContainer();
    });

    this.svg.addEventListener(
      "wheel",
      (e) => {
        if (!this.layout) return;
        e.preventDefault();
        const factor = e.deltaY < 0 ? 1.1 : 0.9;
        this.zoomBy(factor);
      },
      { passive: false }
    );
  }

  _makeArrow(id, color) {
    const marker = createSvgEl("marker", {
      id,
      viewBox: "0 0 10 10",
      refX: "8",
      refY: "5",
      markerWidth: "6",
      markerHeight: "6",
      orient: "auto-start-reverse",
    });
    marker.appendChild(
      createSvgEl("path", {
        d: "M 0 1.5 L 8.5 5 L 0 8.5 z",
        fill: color,
      })
    );
    return marker;
  }

  setGraph(graph, orientation = this.orientation) {
    this.graph = graph;
    this.orientation = orientation;
    this.layout = computeGraphLayout(graph, { orientation });
    this._render();
    this.fitToContainer();
  }

  setOrientation(orientation) {
    this.orientation = orientation;
    if (this.graph) {
      this.layout = computeGraphLayout(this.graph, { orientation });
      this._render();
      this.fitToContainer();
    }
  }

  setSelection({ nodeId = null, edgeId = null }) {
    this.selectedNodeId = nodeId;
    this.selectedEdgeId = edgeId;
    this._updateHighlights();
  }

  setSearchMatches(matchIds = [], active = false) {
    this.searchActive = Boolean(active);
    this.searchMatchIds = new Set(Array.isArray(matchIds) ? matchIds : []);
    this._updateHighlights();
  }

  zoomBy(factor) {
    const next = Math.min(2.2, Math.max(0.15, this.scale * factor));
    this.scale = next;
    this._applyTransform();
    this.onZoomChange(this.scale);
  }

  resetZoom() {
    if (!this.layout) return;
    const rect = this.container.getBoundingClientRect();
    const availW = Math.max(280, Math.round(rect.width) || 640);
    const availH = Math.max(240, Math.round(rect.height) || 360);
    this.svg.setAttribute("viewBox", `0 0 ${availW} ${availH}`);
    this.scale = 1;
    this.tx = Math.max(12, (availW - this.layout.width) / 2);
    this.ty = Math.max(12, (availH - this.layout.height) / 2);
    this._applyTransform();
    this.onZoomChange(this.scale);
  }

  fitToContainer() {
    if (!this.layout) return;
    const rect = this.container.getBoundingClientRect();
    const availW = Math.max(280, Math.round(rect.width) || 640);
    const availH = Math.max(240, Math.round(rect.height) || 360);
    this.svg.setAttribute("viewBox", `0 0 ${availW} ${availH}`);
    const scaleX = (availW - 24) / Math.max(1, this.layout.width);
    const scaleY = (availH - 24) / Math.max(1, this.layout.height);
    const fitScale = Math.min(1.05, Math.max(0.15, Math.min(scaleX, scaleY)));
    this.scale = fitScale;
    this.tx = Math.max(8, (availW - this.layout.width * fitScale) / 2);
    this.ty = Math.max(8, (availH - this.layout.height * fitScale) / 2);
    this._applyTransform();
    this.onZoomChange(this.scale);
  }

  _applyTransform() {
    this.viewport.setAttribute(
      "transform",
      `translate(${this.tx.toFixed(1)}, ${this.ty.toFixed(1)}) scale(${this.scale.toFixed(3)})`
    );
  }

  _render() {
    this.edgesLayer.innerHTML = "";
    this.nodesLayer.innerHTML = "";
    if (!this.layout) return;

    this.svg.setAttribute(
      "viewBox",
      `0 0 ${Math.max(320, this.container.clientWidth || 640)} ${Math.max(
        280,
        this.container.clientHeight || 380
      )}`
    );

    for (const edge of this.layout.edges) {
      const group = createSvgEl("g", {
        class: `graph-edge kind-${edge.kind}`,
        "data-edge-id": edge.id,
        "data-source": edge.source,
        "data-target": edge.target,
        "data-interactive": "true",
        tabindex: "0",
        role: "button",
        "aria-label": `Edge ${edge.label} at ${edge.file}:${edge.line}`,
      });

      const markerId = !edge.resolved
        ? "url(#arrow-unresolved)"
        : edge.kind === "depends"
          ? "url(#arrow-depends)"
          : "url(#arrow-resolved)";

      const hitPath = createSvgEl("path", {
        d: edge.pathD,
        class: "edge-hit",
      });
      const visiblePath = createSvgEl("path", {
        d: edge.pathD,
        class: `edge-line ${edge.resolved ? "" : "is-unresolved"} ${
          edge.kind === "depends" ? "is-depends" : ""
        }`,
        "marker-end": markerId,
      });
      group.appendChild(hitPath);
      group.appendChild(visiblePath);

      const labelText = truncateText(edge.label || `L${edge.line}`, 18);
      const pillWidth = Math.max(42, labelText.length * 7.2 + 16);
      const pill = createSvgEl("g", {
        class: "edge-pill",
        transform: `translate(${edge.labelX.toFixed(1)}, ${edge.labelY.toFixed(1)})`,
      });
      pill.appendChild(
        createSvgEl("rect", {
          x: -pillWidth / 2,
          y: -11,
          width: pillWidth,
          height: 22,
          rx: 11,
        })
      );
      pill.appendChild(
        createSvgEl(
          "text",
          {
            x: 0,
            y: 4,
            "text-anchor": "middle",
          },
          labelText
        )
      );
      group.appendChild(pill);

      const activate = (ev) => {
        ev.stopPropagation();
        this.onSelectEdge(edge);
      };
      group.addEventListener("click", activate);
      group.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activate(ev);
        }
      });

      this.edgesLayer.appendChild(group);
    }

    for (const node of this.layout.nodes) {
      const group = createSvgEl("g", {
        class: `graph-node kind-${node.kind} ${
          node.resolved ? "is-resolved" : "is-unresolved"
        }`,
        transform: `translate(${node.x.toFixed(1)}, ${node.y.toFixed(1)})`,
        "data-node-id": node.id,
        "data-interactive": "true",
        tabindex: "0",
        role: "button",
        "aria-label": `${node.kind} ${node.label}`,
      });

      group.appendChild(
        createSvgEl("rect", {
          width: node.width,
          height: node.height,
          rx: 6,
          class: "node-box",
        })
      );

      group.appendChild(
        createSvgEl("rect", {
          x: 1,
          y: 1,
          width: node.width - 2,
          height: 3.5,
          rx: 2,
          class: "node-accent",
        })
      );

      const baseBadgeLabel =
        node.kind === "route"
          ? "ROUTE"
          : node.kind === "dependency"
            ? "DEPENDS"
            : node.kind === "unresolved"
              ? "UNRESOLVED"
              : node.kind === "class"
                ? "CLASS"
                : "CALL";
      const badgeLabel = node.is_generator
        ? `${baseBadgeLabel} · YIELD`
        : node.is_async
          ? `${baseBadgeLabel} · ASYNC`
          : baseBadgeLabel;

      group.appendChild(
        createSvgEl(
          "text",
          {
            x: 12,
            y: 19,
            class: "node-badge-text",
          },
          badgeLabel
        )
      );

      group.appendChild(
        createSvgEl(
          "text",
          {
            x: 12,
            y: 38,
            class: "node-title",
          },
          truncateText(node.label, 25)
        )
      );

      const subText = node.resolved
        ? `${truncateText(node.file || "", 22)}:${node.line || ""}`
        : truncateText(node.reason || "External / unresolved", 27);

      group.appendChild(
        createSvgEl(
          "text",
          {
            x: 12,
            y: 54,
            class: "node-sub",
          },
          subText
        )
      );

      const activate = (ev) => {
        ev.stopPropagation();
        this.onSelectNode(node);
      };
      group.addEventListener("click", activate);
      group.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          activate(ev);
        }
      });

      this.nodesLayer.appendChild(group);
    }

    this._updateHighlights();
  }

  _updateHighlights() {
    if (!this.nodesLayer || !this.edgesLayer) return;
    const hood = computeConnectedNeighborhood(this.layout?.edges || [], {
      nodeId: this.selectedNodeId,
      edgeId: this.selectedEdgeId,
    });
    const searchActive = this.searchActive;
    for (const el of this.nodesLayer.querySelectorAll(".graph-node")) {
      const nid = el.getAttribute("data-node-id");
      const isSelected = nid === this.selectedNodeId;
      const inHood = hood.nodeIds.has(nid);
      const isSearchMatch = searchActive && this.searchMatchIds.has(nid);
      el.classList.toggle("is-selected", isSelected);
      el.classList.toggle("is-search-match", isSearchMatch);
      el.classList.toggle(
        "is-connected",
        !searchActive && hood.active && !isSelected && inHood
      );
      el.classList.toggle(
        "is-dimmed",
        searchActive ? !isSearchMatch : hood.active && !inHood
      );
    }
    for (const el of this.edgesLayer.querySelectorAll(".graph-edge")) {
      const eid = el.getAttribute("data-edge-id");
      const src = el.getAttribute("data-source");
      const dst = el.getAttribute("data-target");
      const isSelected = eid === this.selectedEdgeId;
      const inHood = hood.edgeIds.has(eid);
      const touchesMatch =
        searchActive &&
        (this.searchMatchIds.has(src) || this.searchMatchIds.has(dst));
      el.classList.toggle("is-selected", isSelected);
      el.classList.toggle(
        "is-connected",
        !searchActive && hood.active && !isSelected && inHood
      );
      el.classList.toggle(
        "is-dimmed",
        searchActive ? !touchesMatch : hood.active && !inHood
      );
      const line = el.querySelector(".edge-line");
      if (line) {
        if (isSelected) {
          line.setAttribute("marker-end", "url(#arrow-active)");
        } else if (line.classList.contains("is-unresolved")) {
          line.setAttribute("marker-end", "url(#arrow-unresolved)");
        } else if (line.classList.contains("is-depends")) {
          line.setAttribute("marker-end", "url(#arrow-depends)");
        } else {
          line.setAttribute("marker-end", "url(#arrow-resolved)");
        }
      }
    }
  }
}
