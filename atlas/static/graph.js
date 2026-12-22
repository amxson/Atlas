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

    this.minimapWrap = document.createElement("div");
    this.minimapWrap.className = "graph-minimap";
    this.minimapWrap.hidden = true;
    this.minimapWrap.setAttribute("aria-hidden", "true");
    this.minimapSvg = createSvgEl("svg", {
      class: "minimap-svg",
      width: 136,
      height: 86,
    });
    this.minimapNodesLayer = createSvgEl("g", { class: "minimap-nodes" });
    this.minimapViewport = createSvgEl("rect", { class: "minimap-viewport" });
    this.minimapSvg.appendChild(this.minimapNodesLayer);
    this.minimapSvg.appendChild(this.minimapViewport);
    this.minimapWrap.appendChild(this.minimapSvg);
    this.container.appendChild(this.minimapWrap);

    this._minimapDragging = false;
    const panFromMinimap = (ev) => {
      if (!this.layout || !this._minimapMetrics) return;
      const box = this.minimapSvg.getBoundingClientRect();
      const { padX, padY, mScale, availW, availH } = this._minimapMetrics;
      const gx = (ev.clientX - box.left - padX) / Math.max(0.0001, mScale);
      const gy = (ev.clientY - box.top - padY) / Math.max(0.0001, mScale);
      this.tx = availW / 2 - gx * this.scale;
      this.ty = availH / 2 - gy * this.scale;
      this._applyTransform();
    };
    this.minimapSvg.addEventListener("pointerdown", (ev) => {
      ev.stopPropagation();
      this._minimapDragging = true;
      this.minimapSvg.setPointerCapture?.(ev.pointerId);
      panFromMinimap(ev);
    });
    this.minimapSvg.addEventListener("pointermove", (ev) => {
      if (!this._minimapDragging) return;
      ev.stopPropagation();
      panFromMinimap(ev);
    });
    const stopMini = (ev) => {
      if (this._minimapDragging) {
        ev?.stopPropagation?.();
        this._minimapDragging = false;
      }
    };
    this.minimapSvg.addEventListener("pointerup", stopMini);
    this.minimapSvg.addEventListener("pointercancel", stopMini);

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
    this._updateMinimap();
  }

  _renderMinimap() {
    if (!this.minimapNodesLayer || !this.layout) return;
    this.minimapNodesLayer.innerHTML = "";
    const w = 136;
    const h = 86;
    const pad = 6;
    const lw = Math.max(1, this.layout.width);
    const lh = Math.max(1, this.layout.height);
    const mScale = Math.min((w - pad * 2) / lw, (h - pad * 2) / lh);
    const padX = (w - lw * mScale) / 2;
    const padY = (h - lh * mScale) / 2;
    this._minimapBase = { w, h, padX, padY, mScale };
    this.minimapSvg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    for (const node of this.layout.nodes) {
      const fill =
        node.kind === "route"
          ? "#c2410c"
          : node.kind === "dependency"
            ? "#0f766e"
            : !node.resolved
              ? "#b45309"
              : "#475569";
      this.minimapNodesLayer.appendChild(
        createSvgEl("rect", {
          x: (padX + node.x * mScale).toFixed(1),
          y: (padY + node.y * mScale).toFixed(1),
          width: Math.max(3, node.width * mScale).toFixed(1),
          height: Math.max(2, node.height * mScale).toFixed(1),
          rx: 1,
          fill,
          opacity: "0.78",
        })
      );
    }
  }

  _updateMinimap() {
    if (!this.minimapWrap || !this.layout || !this._minimapBase) return;
    const rect = this.container.getBoundingClientRect();
    const availW = Math.max(280, Math.round(rect.width) || 640);
    const availH = Math.max(240, Math.round(rect.height) || 360);
    const overflows =
      this.layout.width * this.scale > availW + 12 ||
      this.layout.height * this.scale > availH + 12;
    const show = this.layout.nodes.length >= 2 && overflows;
    this.minimapWrap.hidden = !show;
    if (!show) return;

    const { w, h, padX, padY, mScale } = this._minimapBase;
    this._minimapMetrics = { padX, padY, mScale, availW, availH };
    const vx = (-this.tx) / Math.max(0.001, this.scale);
    const vy = (-this.ty) / Math.max(0.001, this.scale);
    const vw = availW / Math.max(0.001, this.scale);
    const vh = availH / Math.max(0.001, this.scale);

    const rx = Math.max(0, Math.min(w - 6, padX + vx * mScale));
    const ry = Math.max(0, Math.min(h - 6, padY + vy * mScale));
    const rw = Math.max(8, Math.min(w - rx, vw * mScale));
    const rh = Math.max(8, Math.min(h - ry, vh * mScale));

    this.minimapViewport.setAttribute("x", rx.toFixed(1));
    this.minimapViewport.setAttribute("y", ry.toFixed(1));
    this.minimapViewport.setAttribute("width", rw.toFixed(1));
    this.minimapViewport.setAttribute("height", rh.toFixed(1));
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
    this._renderMinimap();
    this._updateMinimap();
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
