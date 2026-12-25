import { GraphRenderer } from "./graph.js";
import { highlightPythonLine } from "./highlight.js";
import {
  filterGraphByDepth,
  filterGraphByMode,
  findMatchingNodeIds,
} from "./layout.js";
import {
  computePngExportSize,
  graphToMermaid,
  routeDetailToCurl,
  routeDetailToJson,
  routeDetailToMarkdown,
  serializeStandaloneSvg,
} from "./export.js";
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
} from "./navigation.js";

const SAMPLE_REPO_URL = "https://github.com/testdrivenio/fastapi-crud-async";
const RECENT_REPOS_KEY = "atlas:recent-repos";
const THEME_KEY = "atlas:theme";

const els = {
  form: document.getElementById("analyze-form"),
  urlInput: document.getElementById("repo-url-input"),
  recentReposList: document.getElementById("recent-repos-list"),
  recentReposWrap: document.getElementById("recent-repos-wrap"),
  recentReposChips: document.getElementById("recent-repos-chips"),
  analyzeBtn: document.getElementById("analyze-btn"),
  sampleBtn: document.getElementById("sample-btn"),
  shortcutsBtn: document.getElementById("shortcuts-btn"),
  themeToggleBtn: document.getElementById("theme-toggle-btn"),
  shortcutsModal: document.getElementById("shortcuts-modal"),
  shortcutsClose: document.getElementById("shortcuts-close"),
  paletteBtn: document.getElementById("palette-btn"),
  paletteModal: document.getElementById("palette-modal"),
  paletteInput: document.getElementById("palette-input"),
  paletteCount: document.getElementById("palette-count"),
  paletteList: document.getElementById("palette-list"),
  paletteClose: document.getElementById("palette-close"),
  errorBanner: document.getElementById("error-banner"),
  errorText: document.getElementById("error-text"),
  errorDismiss: document.getElementById("error-dismiss"),
  repoBar: document.getElementById("repo-bar"),
  repoLink: document.getElementById("repo-link"),
  repoRef: document.getElementById("repo-ref"),
  repoFrameworks: document.getElementById("repo-frameworks"),
  repoStats: document.getElementById("repo-stats"),
  overviewBtn: document.getElementById("overview-btn"),
  overviewModal: document.getElementById("overview-modal"),
  overviewClose: document.getElementById("overview-close"),
  overviewDocsBtn: document.getElementById("overview-docs-btn"),
  overviewOpenapiBtn: document.getElementById("overview-openapi-btn"),
  overviewMethods: document.getElementById("overview-methods"),
  overviewCoverage: document.getElementById("overview-coverage"),
  overviewDeps: document.getElementById("overview-deps"),
  overviewSchemas: document.getElementById("overview-schemas"),
  overviewDiagnostics: document.getElementById("overview-diagnostics"),
  overviewDiagSummary: document.getElementById("overview-diag-summary"),
  overviewFilesFilter: document.getElementById("overview-files-filter"),
  overviewFilesSummary: document.getElementById("overview-files-summary"),
  overviewFiles: document.getElementById("overview-files"),
  overviewArchMeta: document.getElementById("overview-arch-meta"),
  overviewArchWrap: document.getElementById("overview-arch-wrap"),
  hooksBox: document.getElementById("hooks-box"),
  hooksSummary: document.getElementById("hooks-summary"),
  hooksList: document.getElementById("hooks-list"),
  warningsBox: document.getElementById("warnings-box"),
  warningsSummary: document.getElementById("warnings-summary"),
  warningsList: document.getElementById("warnings-list"),
  mobileTabs: document.getElementById("mobile-tabs"),
  tabRoutesCount: document.getElementById("tab-routes-count"),
  tabLessonCount: document.getElementById("tab-lesson-count"),
  emptyState: document.getElementById("empty-state"),
  workspace: document.getElementById("workspace"),
  routesPanel: document.getElementById("routes-panel"),
  graphPanel: document.getElementById("graph-panel"),
  lessonPanel: document.getElementById("lesson-panel"),
  routesCount: document.getElementById("routes-count"),
  routeDeepBtn: document.getElementById("route-deep-btn"),
  routeGroupBtn: document.getElementById("route-group-btn"),
  routeFilter: document.getElementById("route-filter"),
  routeFilterClear: document.getElementById("route-filter-clear"),
  methodFilterBar: document.getElementById("method-filter-bar"),
  routeList: document.getElementById("route-list"),
  activeMethod: document.getElementById("active-method"),
  activePath: document.getElementById("active-path"),
  routeMetaStrip: document.getElementById("route-meta-strip"),
  routeParamsStrip: document.getElementById("route-params-strip"),
  routeErrorsStrip: document.getElementById("route-errors-strip"),
  routeSchemasBox: document.getElementById("route-schemas-box"),
  routeSchemasSummary: document.getElementById("route-schemas-summary"),
  routeSchemasList: document.getElementById("route-schemas-list"),
  zoomOutBtn: document.getElementById("zoom-out-btn"),
  zoomInBtn: document.getElementById("zoom-in-btn"),
  zoomFitBtn: document.getElementById("zoom-fit-btn"),
  zoomLabel: document.getElementById("zoom-label"),
  orientBtn: document.getElementById("orient-btn"),
  exportMermaidBtn: document.getElementById("export-mermaid-btn"),
  exportSvgBtn: document.getElementById("export-svg-btn"),
  exportPngBtn: document.getElementById("export-png-btn"),
  exportJsonBtn: document.getElementById("export-json-btn"),
  exportMdBtn: document.getElementById("export-md-btn"),
  exportHtmlBtn: document.getElementById("export-html-btn"),
  exportCurlBtn: document.getElementById("export-curl-btn"),
  compareBtn: document.getElementById("compare-btn"),
  compareModal: document.getElementById("compare-modal"),
  compareClose: document.getElementById("compare-close"),
  compareLeftLabel: document.getElementById("compare-left-label"),
  compareSelect: document.getElementById("compare-select"),
  compareResults: document.getElementById("compare-results"),
  graphFocusBtn: document.getElementById("graph-focus-btn"),
  graphFilterBar: document.getElementById("graph-filter-bar"),
  graphDepthBar: document.getElementById("graph-depth-bar"),
  graphSearchInput: document.getElementById("graph-search-input"),
  graphSearchCount: document.getElementById("graph-search-count"),
  graphTruncatedNote: document.getElementById("graph-truncated-note"),
  graphWrap: document.getElementById("graph-svg-wrap"),
  evidenceKind: document.getElementById("evidence-kind"),
  evidenceTitle: document.getElementById("evidence-title"),
  viewFileBtn: document.getElementById("view-file-btn"),
  copyLocationBtn: document.getElementById("copy-location-btn"),
  fileViewerModal: document.getElementById("file-viewer-modal"),
  fileViewerTitle: document.getElementById("file-viewer-title"),
  fileViewerGithubLink: document.getElementById("file-viewer-github-link"),
  fileViewerRoutes: document.getElementById("file-viewer-routes"),
  fileViewerCode: document.getElementById("file-viewer-code"),
  fileViewerClose: document.getElementById("file-viewer-close"),
  copyGithubBtn: document.getElementById("copy-github-btn"),
  evidenceGithubLink: document.getElementById("evidence-github-link"),
  evidenceMeta: document.getElementById("evidence-meta"),
  evidenceReason: document.getElementById("evidence-reason"),
  evidenceCode: document.getElementById("evidence-code"),
  evidenceUsages: document.getElementById("evidence-usages"),
  lessonPrev: document.getElementById("lesson-prev"),
  lessonNext: document.getElementById("lesson-next"),
  lessonCounter: document.getElementById("lesson-counter"),
  lessonKindPill: document.getElementById("lesson-kind-pill"),
  lessonStepTitle: document.getElementById("lesson-step-title"),
  lessonStepSummary: document.getElementById("lesson-step-summary"),
  lessonUnresolvedBox: document.getElementById("lesson-unresolved-box"),
  lessonSnippetWrap: document.getElementById("lesson-snippet-wrap"),
  lessonSnippetTabs: document.getElementById("lesson-snippet-tabs"),
  snippetTabCall: document.getElementById("snippet-tab-call"),
  snippetTabTarget: document.getElementById("snippet-tab-target"),
  lessonSnippetLoc: document.getElementById("lesson-snippet-loc"),
  lessonGithubLink: document.getElementById("lesson-github-link"),
  lessonSnippetCode: document.getElementById("lesson-snippet-code"),
  lessonSteps: document.getElementById("lesson-steps"),
};

const state = {
  analysis: null,
  repoUrl: "",
  selectedRouteId: null,
  routeDetail: null,
  stepIndex: 0,
  orientation: window.innerWidth <= 860 ? "vertical" : "horizontal",
  userPinnedOrientation: false,
  groupRoutes: false,
  deepSearch: false,
  deepSearchResults: null,
  deepSearchQuery: "",
  deepSearchSeq: 0,
  deepSearchTimer: null,
  methodFilter: "ALL",
  graphFilter: "all",
  graphMaxDepth: null,
  graphSearchMatches: [],
  graphSearchIndex: 0,
  snippetTab: "call",
  currentLocation: "",
  currentGithubUrl: "",
  currentFilePath: "",
  currentFileLine: 1,
  overviewCache: new Map(),
  archCache: new Map(),
  diagCache: new Map(),
  filesCache: new Map(),
  schemasCache: new Map(),
  paletteItems: [],
  paletteIndex: 0,
  diagFilter: "all",
  overviewTab: "summary",
  graphFocused: false,
  usagesCache: new Map(),
  usagesSeq: 0,
  visibleRoutes: [],
  mobileTab: "routes",
};

const renderer = new GraphRenderer(els.graphWrap, {
  onSelectNode: (node) => {
    showNodeEvidence(node);
    const steps = state.routeDetail?.lesson || [];
    const idx = findStepIndexForSelection(steps, { nodeId: node.id });
    if (idx >= 0) {
      renderLessonStep(idx, { syncGraph: false, scrollIntoView: true });
    }
  },
  onSelectEdge: (edge) => {
    showEdgeEvidence(edge);
    const steps = state.routeDetail?.lesson || [];
    const idx = findStepIndexForSelection(steps, {
      edgeId: edge.id,
      nodeId: edge.target,
    });
    if (idx >= 0) {
      renderLessonStep(idx, { syncGraph: false, scrollIntoView: true });
    }
  },
  onZoomChange: (scale) => {
    els.zoomLabel.textContent = `${Math.round(scale * 100)}%`;
  },
});

function showError(message) {
  els.errorText.textContent = message;
  els.errorBanner.hidden = false;
}

function clearError() {
  els.errorBanner.hidden = true;
  els.errorText.textContent = "";
}

function setLoading(loading) {
  els.analyzeBtn.disabled = loading;
  els.analyzeBtn.textContent = loading ? "Analyzing…" : "Analyze";
}

function setMobileTab(tab) {
  state.mobileTab = tab;
  for (const btn of els.mobileTabs.querySelectorAll(".tab-btn")) {
    btn.classList.toggle("is-active", btn.dataset.tab === tab);
  }
  els.routesPanel.classList.toggle("is-mobile-active", tab === "routes");
  els.graphPanel.classList.toggle("is-mobile-active", tab === "graph");
  els.lessonPanel.classList.toggle("is-mobile-active", tab === "lesson");
  if (tab === "graph" && state.routeDetail) {
    requestAnimationFrame(() => renderer.fitToContainer());
  }
}

function updateOrientButton() {
  els.orientBtn.textContent =
    state.orientation === "horizontal" ? "Vertical" : "Horizontal";
}

function toggleOrientation() {
  state.userPinnedOrientation = true;
  state.orientation =
    state.orientation === "horizontal" ? "vertical" : "horizontal";
  updateOrientButton();
  if (state.routeDetail) {
    renderer.setOrientation(state.orientation);
  }
}

function loadRecentRepos() {
  try {
    const raw = window.localStorage?.getItem(RECENT_REPOS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveRecentRepo(url) {
  const updated = recordRecentRepo(loadRecentRepos(), url, 5);
  try {
    window.localStorage?.setItem(RECENT_REPOS_KEY, JSON.stringify(updated));
  } catch {
    // Ignore storage quota / privacy mode errors.
  }
  renderRecentRepos(updated);
}

function renderRecentRepos(items = loadRecentRepos()) {
  if (els.recentReposList) {
    els.recentReposList.innerHTML = "";
    for (const url of items) {
      const opt = document.createElement("option");
      opt.value = url;
      els.recentReposList.appendChild(opt);
    }
  }
  if (els.recentReposWrap && els.recentReposChips) {
    els.recentReposChips.innerHTML = "";
    for (const url of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "recent-repo-chip";
      btn.textContent = url.replace(/^https:\/\/github\.com\//i, "");
      btn.title = url;
      btn.addEventListener("click", () => {
        els.urlInput.value = url;
        handleAnalyze(url);
      });
      els.recentReposChips.appendChild(btn);
    }
    els.recentReposWrap.hidden = items.length === 0;
  }
}

function getDisplayedGraph() {
  if (!state.routeDetail?.graph) return null;
  return filterGraphByDepth(
    filterGraphByMode(state.routeDetail.graph, state.graphFilter),
    state.graphMaxDepth
  );
}

function applyGraphSearch({ resetIndex = true } = {}) {
  const input = els.graphSearchInput;
  const countEl = els.graphSearchCount;
  if (!input || !countEl) return;

  const query = input.value.trim();
  if (!query || !state.routeDetail?.graph) {
    state.graphSearchMatches = [];
    state.graphSearchIndex = 0;
    countEl.hidden = true;
    countEl.textContent = "";
    renderer.setSearchMatches([], false);
    return;
  }

  const displayedGraph = getDisplayedGraph();
  const matches = findMatchingNodeIds(displayedGraph, query);
  state.graphSearchMatches = matches;
  if (resetIndex || state.graphSearchIndex >= matches.length) {
    state.graphSearchIndex = 0;
  }

  countEl.hidden = false;
  countEl.textContent =
    matches.length === 0
      ? "0"
      : `${state.graphSearchIndex + 1}/${matches.length}`;
  renderer.setSearchMatches(matches, true);
}

function updateGraphFilterButtons() {
  if (els.graphFilterBar) {
    for (const btn of els.graphFilterBar.querySelectorAll("[data-graph-filter]")) {
      const active = btn.dataset.graphFilter === state.graphFilter;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    }
  }
  if (els.graphDepthBar) {
    const cur = state.graphMaxDepth === null ? "all" : String(state.graphMaxDepth);
    for (const btn of els.graphDepthBar.querySelectorAll("[data-graph-depth]")) {
      const active = btn.dataset.graphDepth === cur;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    }
  }
}

function syncFilterClearButton() {
  els.routeFilterClear.hidden = els.routeFilter.value.trim().length === 0;
}

function renderCodeSnippet(preEl, snippet) {
  preEl.innerHTML = "";
  if (!snippet || !Array.isArray(snippet.lines) || snippet.lines.length === 0) {
    const empty = document.createElement("div");
    empty.className = "code-line";
    empty.textContent = "Source snippet unavailable.";
    preEl.appendChild(empty);
    return;
  }
  for (const line of snippet.lines) {
    const row = document.createElement("div");
    row.className = "code-line";
    if (line.num === snippet.highlight_line) {
      row.classList.add("is-highlight");
    }
    const numSpan = document.createElement("span");
    numSpan.className = "code-num";
    numSpan.textContent = String(line.num);
    const textSpan = document.createElement("span");
    textSpan.innerHTML = highlightPythonLine(line.text);
    row.appendChild(numSpan);
    row.appendChild(textSpan);
    preEl.appendChild(row);
  }
}

async function copyTextWithFeedback(btn, text, defaultLabel) {
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    btn.textContent = "Copied";
    btn.classList.add("is-copied");
    setTimeout(() => {
      btn.textContent = defaultLabel;
      btn.classList.remove("is-copied");
    }, 1500);
  } catch {
    showError("Clipboard copy failed in this browser context.");
  }
}

function setEvidenceActions(file, line, githubUrl) {
  const loc = file ? `${file}:${line || 1}` : "";
  state.currentLocation = loc;
  state.currentGithubUrl = githubUrl || "";
  state.currentFilePath = file || "";
  state.currentFileLine = Number(line) || 1;

  if (els.viewFileBtn) {
    els.viewFileBtn.hidden = !file;
  }
  els.copyLocationBtn.hidden = !loc;
  els.copyLocationBtn.textContent = "Copy file:line";
  els.copyLocationBtn.classList.remove("is-copied");

  els.copyGithubBtn.hidden = !githubUrl;
  els.copyGithubBtn.textContent = "Copy link";
  els.copyGithubBtn.classList.remove("is-copied");

  if (githubUrl) {
    els.evidenceGithubLink.href = githubUrl;
    els.evidenceGithubLink.hidden = false;
  } else {
    els.evidenceGithubLink.hidden = true;
  }
}

function showNodeEvidence(node) {
  renderer.setSelection({ nodeId: node.id, edgeId: null });
  const baseKind = node.resolved ? node.kind.toUpperCase() : "UNRESOLVED";
  const kindSuffix = node.is_generator
    ? " · YIELD"
    : node.is_async
      ? " · ASYNC"
      : "";
  els.evidenceKind.textContent = `${baseKind}${kindSuffix}`;
  els.evidenceTitle.textContent = node.label;
  els.evidenceMeta.textContent = node.file
    ? `${node.file}:${node.line || 1} (${node.qualname})`
    : node.qualname;

  if (!node.resolved && node.reason) {
    els.evidenceReason.textContent = node.reason;
    els.evidenceReason.hidden = false;
  } else {
    els.evidenceReason.hidden = true;
  }

  setEvidenceActions(node.file, node.line, node.github_url);
  renderCodeSnippet(els.evidenceCode, node.snippet);
  loadEvidenceUsages(node);
}

function clearEvidenceUsages() {
  state.usagesSeq += 1;
  if (els.evidenceUsages) {
    els.evidenceUsages.innerHTML = "";
    els.evidenceUsages.hidden = true;
  }
}

async function loadEvidenceUsages(node) {
  const container = els.evidenceUsages;
  if (!container) return;
  const aid = state.analysis?.analysis_id;
  if (!aid || !node?.resolved || node.kind === "route" || !node.qualname) {
    clearEvidenceUsages();
    return;
  }
  const cacheKey = `${aid}:${node.qualname}`;
  const reqId = (state.usagesSeq += 1);

  const renderUsages = (usages) => {
    if (reqId !== state.usagesSeq) return;
    container.innerHTML = "";
    if (!Array.isArray(usages) || usages.length === 0) {
      container.hidden = true;
      return;
    }
    const label = document.createElement("span");
    label.className = "params-strip-label";
    label.textContent = `used by ${usages.length} route${usages.length === 1 ? "" : "s"}`;
    container.appendChild(label);

    for (const usage of usages) {
      const btn = document.createElement("button");
      btn.type = "button";
      const isCurrent = usage.route_id === state.selectedRouteId;
      btn.className = isCurrent ? "usage-pill is-current" : "usage-pill";
      btn.textContent = `${usage.method} ${usage.path}`;
      btn.disabled = isCurrent;
      btn.title = isCurrent
        ? "Current route"
        : `Jump to ${usage.method} ${usage.path} (${usage.handler_name})`;
      if (!isCurrent) {
        btn.addEventListener("click", () => selectRoute(usage.route_id));
      }
      container.appendChild(btn);
    }
    container.hidden = false;
  };

  if (state.usagesCache.has(cacheKey)) {
    renderUsages(state.usagesCache.get(cacheKey));
    return;
  }

  try {
    const res = await fetch(
      `/api/analyses/${encodeURIComponent(aid)}/usages?symbol=${encodeURIComponent(node.qualname)}`
    );
    if (!res.ok) {
      if (reqId === state.usagesSeq) container.hidden = true;
      return;
    }
    const data = await res.json();
    const usages = Array.isArray(data.usages) ? data.usages : [];
    state.usagesCache.set(cacheKey, usages);
    renderUsages(usages);
  } catch {
    if (reqId === state.usagesSeq) container.hidden = true;
  }
}

function showEdgeEvidence(edge) {
  renderer.setSelection({ nodeId: edge.target, edgeId: edge.id });
  clearEvidenceUsages();
  els.evidenceKind.textContent = edge.resolved
    ? edge.kind === "depends"
      ? "DEPENDS"
      : "CALL EDGE"
    : "UNRESOLVED EDGE";
  els.evidenceTitle.textContent = `${edge.label} · ${edge.code || "call"}`;
  const linesStr = edge.lines && edge.lines.length > 1 ? ` (lines ${edge.lines.join(", ")})` : "";
  els.evidenceMeta.textContent = `${edge.file}:${edge.line}${linesStr}`;

  const targetNode = state.routeDetail?.graph?.nodes?.find((n) => n.id === edge.target);
  if (!edge.resolved && targetNode?.reason) {
    els.evidenceReason.textContent = targetNode.reason;
    els.evidenceReason.hidden = false;
  } else {
    els.evidenceReason.hidden = true;
  }

  setEvidenceActions(edge.file, edge.line, edge.github_url);
  renderCodeSnippet(els.evidenceCode, edge.snippet);
}

const METHOD_ORDER = ["GET", "POST", "PUT", "PATCH", "DELETE", "WS"];

function renderMethodFilterBar(routes = state.analysis?.routes || []) {
  const bar = els.methodFilterBar;
  if (!bar) return;
  bar.innerHTML = "";
  if (!Array.isArray(routes) || routes.length === 0) {
    bar.hidden = true;
    return;
  }

  const seen = new Set(routes.map((r) => String(r.method || "").toUpperCase()).filter(Boolean));
  const ordered = [
    ...METHOD_ORDER.filter((m) => seen.has(m)),
    ...Array.from(seen)
      .filter((m) => !METHOD_ORDER.includes(m))
      .sort((a, b) => a.localeCompare(b)),
  ];
  const options = ["ALL", ...ordered];

  for (const method of options) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "method-pill-btn";
    btn.dataset.method = method;
    btn.textContent = method;
    const isActive = state.methodFilter === method;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", String(isActive));
    btn.addEventListener("click", () => {
      state.methodFilter = method;
      renderMethodFilterBar();
      renderRoutesList();
    });
    bar.appendChild(btn);
  }
  bar.hidden = false;
}

async function runDeepSearch(query) {
  const aid = state.analysis?.analysis_id;
  const q = String(query || "").trim();
  if (!aid || !state.deepSearch || q.length < 2) {
    state.deepSearchResults = null;
    state.deepSearchQuery = "";
    renderRoutesList();
    return;
  }

  const seq = ++state.deepSearchSeq;
  try {
    const res = await fetch(
      `/api/analyses/${encodeURIComponent(aid)}/search?q=${encodeURIComponent(q)}`
    );
    if (!res.ok || seq !== state.deepSearchSeq) return;
    const data = await res.json();
    if (seq !== state.deepSearchSeq) return;

    const map = new Map();
    for (const match of data.matches || []) {
      map.set(match.route_id, match.matched_symbols || []);
    }
    state.deepSearchResults = map;
    state.deepSearchQuery = q.toLowerCase();
    renderRoutesList();
  } catch {
    // Ignore transient search fetch errors while typing.
  }
}

function handleRouteFilterChanged({ immediate = false } = {}) {
  const q = (els.routeFilter.value || "").trim();
  if (state.deepSearchTimer) {
    clearTimeout(state.deepSearchTimer);
    state.deepSearchTimer = null;
  }
  if (!state.deepSearch || q.length < 2) {
    state.deepSearchSeq += 1;
    state.deepSearchResults = null;
    state.deepSearchQuery = "";
    renderRoutesList();
    return;
  }

  renderRoutesList();
  if (immediate) {
    runDeepSearch(q);
  } else {
    state.deepSearchTimer = setTimeout(() => runDeepSearch(q), 220);
  }
}

function getRouteDiagnostics(routeId) {
  const aid = state.analysis?.analysis_id;
  if (!aid || !routeId) return [];
  const data = state.diagCache.get(aid);
  if (!data || !Array.isArray(data.items)) return [];
  return data.items.filter((item) => item.route_id === routeId);
}

function summarizeRouteDiagBadge(items) {
  if (!items.length) return null;
  const errCount = items.filter((i) => i.severity === "error").length;
  const warnCount = items.filter((i) => i.severity === "warning").length;
  if (errCount > 0) {
    return { sev: "error", label: `${errCount} err` };
  }
  if (warnCount > 0) {
    return { sev: "warning", label: `${warnCount} warn` };
  }
  return { sev: "info", label: `${items.length} info` };
}

async function prefetchDiagnostics(analysisId) {
  if (!analysisId || state.diagCache.has(analysisId)) return;
  try {
    const res = await fetch(`/api/analyses/${encodeURIComponent(analysisId)}/diagnostics`);
    if (!res.ok) return;
    const data = await res.json();
    state.diagCache.set(analysisId, data);
    if (state.analysis?.analysis_id !== analysisId) return;
    renderRoutesList();
    if (state.routeDetail?.route && state.routeDetail?.graph) {
      renderRouteMetaStrip(state.routeDetail.route, state.routeDetail.graph);
    }
  } catch {
    // Ignore background diagnostics prefetch errors.
  }
}

function renderRoutesList() {
  const routes = state.analysis?.routes || [];
  const rawQuery = els.routeFilter.value || "";
  const q = rawQuery.trim().toLowerCase();
  syncFilterClearButton();

  const useDeepMatches =
    state.deepSearch &&
    q.length >= 2 &&
    state.deepSearchResults instanceof Map &&
    state.deepSearchQuery === q;

  const filtered = useDeepMatches
    ? filterRoutes(
        routes.filter((r) => state.deepSearchResults.has(r.id)),
        { query: "", method: state.methodFilter }
      )
    : filterRoutes(routes, {
        query: rawQuery,
        method: state.methodFilter,
      });

  state.visibleRoutes = filtered;
  els.routesCount.textContent = String(filtered.length);
  els.tabRoutesCount.textContent = String(filtered.length);
  els.routeList.innerHTML = "";

  if (routes.length > 0 && filtered.length === 0) {
    const emptyLi = document.createElement("li");
    emptyLi.className = "route-empty-state";
    const msg = document.createElement("p");
    const desc = [
      state.methodFilter !== "ALL" ? state.methodFilter : "",
      q ? `"${rawQuery.trim()}"` : "",
    ]
      .filter(Boolean)
      .join(" + ");
    msg.textContent = desc ? `No routes match ${desc}.` : "No routes match.";
    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn-secondary";
    clearBtn.textContent = "Clear filter";
    clearBtn.addEventListener("click", () => {
      els.routeFilter.value = "";
      state.methodFilter = "ALL";
      state.deepSearchResults = null;
      state.deepSearchQuery = "";
      renderMethodFilterBar();
      handleRouteFilterChanged();
      els.routeFilter.focus();
    });
    emptyLi.appendChild(msg);
    emptyLi.appendChild(clearBtn);
    els.routeList.appendChild(emptyLi);
    return;
  }

  const appendRouteItem = (route) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "route-item-btn";
    if (route.id === state.selectedRouteId) {
      btn.classList.add("is-active");
    }
    if (route.deprecated) {
      btn.classList.add("is-deprecated");
    }

    const top = document.createElement("div");
    top.className = "route-row-top";
    const badge = document.createElement("span");
    badge.className = `method-badge method-${route.method}`;
    badge.textContent = route.method;
    const pathSpan = document.createElement("span");
    pathSpan.className = "route-path-text";
    pathSpan.textContent = route.path;
    pathSpan.title = route.path;
    top.appendChild(badge);
    top.appendChild(pathSpan);
    if (route.deprecated) {
      const depBadge = document.createElement("span");
      depBadge.className = "deprecated-badge";
      depBadge.textContent = "DEPRECATED";
      top.appendChild(depBadge);
    }
    const diagBadgeMeta = summarizeRouteDiagBadge(getRouteDiagnostics(route.id));
    if (diagBadgeMeta) {
      const dBadge = document.createElement("span");
      dBadge.className = `route-diag-badge is-${diagBadgeMeta.sev}`;
      dBadge.textContent = diagBadgeMeta.label;
      dBadge.title = "View static diagnostics in Overview";
      top.appendChild(dBadge);
    }

    const sub = document.createElement("div");
    sub.className = "route-sub";
    sub.textContent = `${route.handler_name} · ${route.file}:${route.decorator_line}`;

    btn.appendChild(top);
    btn.appendChild(sub);
    if (useDeepMatches) {
      const hintText = formatMatchBadge(state.deepSearchResults.get(route.id));
      if (hintText) {
        const hint = document.createElement("div");
        hint.className = "route-match-hint";
        hint.textContent = hintText;
        btn.appendChild(hint);
      }
    }
    btn.addEventListener("click", () => selectRoute(route.id, { switchMobileTab: true }));
    li.appendChild(btn);
    els.routeList.appendChild(li);
  };

  if (state.groupRoutes) {
    for (const group of groupRoutesByTagOrPrefix(filtered)) {
      const headerLi = document.createElement("li");
      headerLi.className = "route-group-header";
      const label = document.createElement("span");
      label.textContent = group.key;
      const count = document.createElement("span");
      count.textContent = String(group.routes.length);
      headerLi.appendChild(label);
      headerLi.appendChild(count);
      els.routeList.appendChild(headerLi);
      for (const route of group.routes) {
        appendRouteItem(route);
      }
    }
  } else {
    for (const route of filtered) {
      appendRouteItem(route);
    }
  }
}

function renderActiveLessonSnippet(step) {
  if (!step) {
    els.lessonSnippetWrap.hidden = true;
    return;
  }
  const hasBoth = Boolean(step.call_snippet && step.target_snippet);
  if (els.lessonSnippetTabs) {
    els.lessonSnippetTabs.hidden = !hasBoth;
  }
  if (els.snippetTabCall && els.snippetTabTarget) {
    const callActive = state.snippetTab !== "target" || !step.target_snippet;
    els.snippetTabCall.classList.toggle("is-active", callActive);
    els.snippetTabCall.setAttribute("aria-selected", String(callActive));
    els.snippetTabTarget.classList.toggle("is-active", !callActive);
    els.snippetTabTarget.setAttribute("aria-selected", String(!callActive));
  }

  const snippet =
    state.snippetTab === "target" && step.target_snippet
      ? step.target_snippet
      : step.call_snippet || step.target_snippet;
  if (!snippet) {
    els.lessonSnippetWrap.hidden = true;
    return;
  }

  els.lessonSnippetWrap.hidden = false;
  els.lessonSnippetLoc.textContent = `${snippet.file}:${snippet.highlight_line}`;
  renderCodeSnippet(els.lessonSnippetCode, snippet);
  const linkUrl = snippet.github_url || step.github_url;
  if (linkUrl) {
    els.lessonGithubLink.href = linkUrl;
    els.lessonGithubLink.hidden = false;
  } else {
    els.lessonGithubLink.hidden = true;
  }
}

function renderLessonStep(
  index,
  { syncGraph = true, scrollIntoView = false } = {}
) {
  const steps = state.routeDetail?.lesson || [];
  els.tabLessonCount.textContent = String(steps.length);
  if (steps.length === 0) {
    els.lessonCounter.textContent = "0 / 0";
    els.lessonPrev.disabled = true;
    els.lessonNext.disabled = true;
    return;
  }

  const clamped = Math.max(0, Math.min(index, steps.length - 1));
  state.stepIndex = clamped;
  const step = steps[clamped];

  els.lessonCounter.textContent = `${clamped + 1} / ${steps.length}`;
  els.lessonPrev.disabled = clamped === 0;
  els.lessonNext.disabled = clamped === steps.length - 1;

  els.lessonKindPill.textContent = step.kind.toUpperCase();
  els.lessonStepTitle.textContent = step.title;
  els.lessonStepSummary.textContent = step.summary;

  if (step.unresolved_reason) {
    els.lessonUnresolvedBox.textContent = step.unresolved_reason;
    els.lessonUnresolvedBox.hidden = false;
  } else {
    els.lessonUnresolvedBox.hidden = true;
  }

  state.snippetTab = "call";
  renderActiveLessonSnippet(step);

  let activeBtn = null;
  for (const btn of els.lessonSteps.querySelectorAll(".lesson-step-btn")) {
    const isActive = Number(btn.dataset.stepIndex) === clamped;
    btn.classList.toggle("is-active", isActive);
    if (isActive) {
      activeBtn = btn;
    }
  }
  if (scrollIntoView && activeBtn) {
    activeBtn.scrollIntoView({ block: "nearest" });
  }

  syncUrlHash();

  if (!syncGraph) {
    return;
  }

  // Sync graph selection & evidence panel with active lesson step.
  const edge = step.edge_id
    ? state.routeDetail.graph.edges.find((e) => e.id === step.edge_id)
    : null;
  const node = state.routeDetail.graph.nodes.find((n) => n.id === step.node_id);

  if (edge) {
    showEdgeEvidence(edge);
  } else if (node) {
    showNodeEvidence(node);
  }
}

function renderLessonList() {
  const steps = state.routeDetail?.lesson || [];
  els.lessonSteps.innerHTML = "";
  steps.forEach((step, idx) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.stepIndex = String(idx);
    btn.className = `lesson-step-btn ${step.kind === "unresolved" ? "is-unresolved" : ""}`;

    const idxSpan = document.createElement("span");
    idxSpan.className = "step-idx";
    idxSpan.textContent = String(step.index);

    const body = document.createElement("span");
    body.className = "step-body";
    const title = document.createElement("span");
    title.className = "step-title";
    title.textContent = step.title;
    const meta = document.createElement("span");
    meta.className = "step-meta";
    meta.textContent = step.file ? `${step.file}:${step.line || ""}` : step.kind;
    body.appendChild(title);
    body.appendChild(meta);

    btn.appendChild(idxSpan);
    btn.appendChild(body);
    btn.addEventListener("click", () => renderLessonStep(idx));
    li.appendChild(btn);
    els.lessonSteps.appendChild(li);
  });
}

function renderRouteMetaStrip(route, graph) {
  const strip = els.routeMetaStrip;
  if (!strip || !route || !graph) return;
  strip.innerHTML = "";

  const addChip = (label, value, extraClass = "", title = "") => {
    const chip = document.createElement("span");
    chip.className = extraClass ? `meta-chip ${extraClass}` : "meta-chip";
    if (title) {
      chip.title = title;
    }
    if (label) {
      const k = document.createElement("span");
      k.className = "meta-chip-label";
      k.textContent = label;
      chip.appendChild(k);
    }
    const v = document.createElement("span");
    if (extraClass === "is-summary") {
      v.className = "meta-chip-summary-text";
    }
    v.textContent = value;
    chip.appendChild(v);
    strip.appendChild(chip);
  };

  if (route.deprecated) {
    addChip("", "deprecated", "is-deprecated");
  }
  if (route.summary) {
    addChip("summary", route.summary, "is-summary", route.summary);
  }
  if (Array.isArray(route.prefix_chain) && route.prefix_chain.length > 0) {
    addChip("prefix", route.prefix_chain.join(" -> "));
  }
  if (Array.isArray(route.tags) && route.tags.length > 0) {
    addChip("tags", route.tags.join(", "));
  }
  if (route.status_code) {
    addChip("status", route.status_code);
  }
  if (route.response_model) {
    addChip("model", route.response_model);
  }
  if (route.response_class) {
    addChip("response", route.response_class);
  }
  if (route.is_async) {
    addChip("", "async", "is-async");
  }

  const nodes = Array.isArray(graph.nodes) ? graph.nodes : [];
  const resolvedCount = nodes.filter((n) => n.resolved).length;
  const unresolvedCount = nodes.length - resolvedCount;
  addChip("", `${resolvedCount} resolved`, "is-resolved");
  if (unresolvedCount > 0) {
    addChip("", `${unresolvedCount} unresolved`, "is-unresolved");
  }
  const routeDiags = getRouteDiagnostics(route.id);
  const diagBadgeMeta = summarizeRouteDiagBadge(routeDiags);
  if (diagBadgeMeta) {
    const diagBtn = document.createElement("button");
    diagBtn.type = "button";
    diagBtn.className = `meta-chip meta-chip-diag is-${diagBadgeMeta.sev}`;
    diagBtn.textContent = `${routeDiags.length} diag (${diagBadgeMeta.label})`;
    diagBtn.title = "Open Diagnostics tab in Overview";
    diagBtn.addEventListener("click", () => {
      state.overviewTab = "diagnostics";
      state.diagFilter = "all";
      for (const b of document.querySelectorAll("[data-diag-severity]")) {
        const active = b.dataset.diagSeverity === "all";
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", String(active));
      }
      setOverviewOpen(true);
    });
    strip.appendChild(diagBtn);
  }

  strip.hidden = strip.childElementCount === 0;
}

function renderRouteParamsStrip(params) {
  const strip = els.routeParamsStrip;
  if (!strip) return;
  strip.innerHTML = "";
  if (!Array.isArray(params) || params.length === 0) {
    strip.hidden = true;
    return;
  }

  const label = document.createElement("span");
  label.className = "params-strip-label";
  label.textContent = "params";
  strip.appendChild(label);

  const sourceLabels = {
    path: "PATH",
    query: "QUERY",
    header: "HEADER",
    cookie: "COOKIE",
    body: "BODY",
    form: "FORM",
    file: "FILE",
    depends: "DEPENDS",
    body_or_query: "INPUT",
  };

  for (const param of params) {
    const chip = document.createElement("span");
    const source = param.source || "body_or_query";
    chip.className = `param-chip param-${source}`;

    const tag = document.createElement("span");
    tag.className = "param-source-tag";
    tag.textContent = sourceLabels[source] || source.toUpperCase();
    chip.appendChild(tag);

    const textEl = document.createElement("span");
    textEl.textContent = param.annotation
      ? `${param.name}: ${param.annotation}`
      : param.name;
    chip.appendChild(textEl);

    const parts = [`${param.name} (${source})`];
    if (param.annotation) parts.push(`type: ${param.annotation}`);
    if (param.default) parts.push(`default: ${param.default}`);
    chip.title = parts.join(" · ");
    strip.appendChild(chip);
  }
  strip.hidden = false;
}

function showRaisedErrorEvidence(err) {
  renderer.setSelection({ nodeId: null, edgeId: null });
  clearEvidenceUsages();
  els.evidenceKind.textContent = "ERROR";
  els.evidenceKind.className = "pill mono-pill is-unresolved";
  els.evidenceTitle.textContent = `${err.status_code} · ${err.in_symbol}`;
  els.evidenceMeta.textContent = `${err.file}:${err.line}`;
  setEvidenceActions(err.file, err.line, err.github_url);
  if (err.detail) {
    els.evidenceReason.textContent = `Raises ${err.status_code}: ${err.detail}`;
    els.evidenceReason.hidden = false;
  } else {
    els.evidenceReason.hidden = true;
  }
  renderCodeSnippet(els.evidenceCode, err.snippet);
}

function renderRouteErrorsStrip(errors) {
  const strip = els.routeErrorsStrip;
  if (!strip) return;
  strip.innerHTML = "";
  if (!Array.isArray(errors) || errors.length === 0) {
    strip.hidden = true;
    return;
  }

  const label = document.createElement("span");
  label.className = "params-strip-label";
  label.textContent = "errors";
  strip.appendChild(label);

  for (const err of errors) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "error-chip";

    const codeEl = document.createElement("span");
    codeEl.className = "error-chip-code";
    const shortCode = String(err.status_code || "ERR").replace(/^status\.HTTP_/, "");
    codeEl.textContent = shortCode;
    btn.appendChild(codeEl);

    if (err.detail) {
      const detailEl = document.createElement("span");
      detailEl.className = "error-chip-detail";
      detailEl.textContent =
        err.detail.length > 36 ? `${err.detail.slice(0, 35)}…` : err.detail;
      btn.appendChild(detailEl);
    }

    btn.title = `${err.status_code} in ${err.in_symbol} (${err.file}:${err.line})${err.detail ? ` — ${err.detail}` : ""}`;
    btn.addEventListener("click", () => showRaisedErrorEvidence(err));
    strip.appendChild(btn);
  }
  strip.hidden = false;
}

function renderRouteSchemasBox(schemas) {
  const box = els.routeSchemasBox;
  const summaryEl = els.routeSchemasSummary;
  const listEl = els.routeSchemasList;
  if (!box || !summaryEl || !listEl) return;
  listEl.innerHTML = "";
  box.open = false;

  if (!Array.isArray(schemas) || schemas.length === 0) {
    box.hidden = true;
    return;
  }

  summaryEl.textContent = `${schemas.length} schema${schemas.length === 1 ? "" : "s"}`;
  for (const schema of schemas) {
    const card = document.createElement("div");
    card.className = "schema-card";

    const head = document.createElement("div");
    head.className = "schema-card-head";

    const titleWrap = document.createElement("span");
    titleWrap.className = "schema-card-title";
    titleWrap.textContent = schema.name;

    const kindPill = document.createElement("span");
    kindPill.className = "schema-kind-pill";
    kindPill.textContent = schema.kind || "model";
    titleWrap.appendChild(kindPill);
    head.appendChild(titleWrap);

    if (schema.github_url) {
      const link = document.createElement("a");
      link.className = "github-link";
      link.href = schema.github_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = `${schema.file}:${schema.line} ↗`;
      head.appendChild(link);
    } else if (schema.file) {
      const loc = document.createElement("span");
      loc.className = "muted mono-meta";
      loc.textContent = `${schema.file}:${schema.line}`;
      head.appendChild(loc);
    }
    card.appendChild(head);

    if (Array.isArray(schema.bases) && schema.bases.length > 0) {
      const bases = document.createElement("div");
      bases.className = "schema-bases";
      bases.textContent = `extends ${schema.bases.join(", ")}`;
      card.appendChild(bases);
    }

    if (Array.isArray(schema.fields) && schema.fields.length > 0) {
      const table = document.createElement("table");
      table.className = "schema-fields";
      const tbody = document.createElement("tbody");
      for (const field of schema.fields) {
        const tr = document.createElement("tr");
        const tdName = document.createElement("td");
        tdName.className = "schema-field-name";
        tdName.textContent = field.name;

        const tdType = document.createElement("td");
        tdType.className = "schema-field-type";
        tdType.textContent = field.annotation || "Any";

        const tdReq = document.createElement("td");
        tdReq.className = field.required
          ? "schema-field-req"
          : "schema-field-req is-optional";
        tdReq.textContent = field.required
          ? "req"
          : field.default
            ? `= ${field.default}`
            : "opt";

        tr.append(tdName, tdType, tdReq);
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
      card.appendChild(table);
    }

    listEl.appendChild(card);
  }
  box.hidden = false;
}

function syncUrlHash() {
  if (!state.analysis || state.analysis.repo?.source_type !== "github" || !state.repoUrl) {
    return;
  }
  const hash = buildHashState({
    repo: state.repoUrl,
    route: state.selectedRouteId,
    step: state.routeDetail ? state.stepIndex + 1 : null,
  });
  if (hash && window.location.hash !== hash) {
    window.history.replaceState(null, "", hash);
  }
}

async function selectRoute(
  routeId,
  { switchMobileTab = false, initialStep = null } = {}
) {
  if (!state.analysis) return;
  state.selectedRouteId = routeId;
  renderRoutesList();
  clearError();

  try {
    const res = await fetch(
      `/api/analyses/${encodeURIComponent(state.analysis.analysis_id)}/routes/${encodeURIComponent(routeId)}`
    );
    const data = await res.json();
    if (!res.ok) {
      showError(data.detail || "Could not load route graph.");
      return;
    }

    state.routeDetail = data;
    els.activeMethod.className = `method-badge method-${data.route.method}`;
    els.activeMethod.textContent = data.route.method;
    els.activePath.textContent = data.route.path;
    renderRouteMetaStrip(data.route, data.graph);
    renderRouteParamsStrip(data.params);
    renderRouteErrorsStrip(data.errors);
    renderRouteSchemasBox(data.schemas);

    if (data.graph.truncated && data.graph.truncation_note) {
      els.graphTruncatedNote.textContent = data.graph.truncation_note;
      els.graphTruncatedNote.hidden = false;
    } else {
      els.graphTruncatedNote.hidden = true;
    }

    if (switchMobileTab && window.innerWidth <= 860) {
      setMobileTab("graph");
    }

    state.graphFilter = "all";
    state.graphMaxDepth = null;
    updateGraphFilterButtons();
    if (els.graphSearchInput) {
      els.graphSearchInput.value = "";
    }
    renderer.setGraph(getDisplayedGraph(), state.orientation);
    applyGraphSearch();
    renderLessonList();
    const startIdx =
      Number.isInteger(initialStep) && initialStep >= 1 ? initialStep - 1 : 0;
    renderLessonStep(startIdx);
  } catch (err) {
    showError(`Failed loading route details: ${err.message}`);
  }
}

async function applyAnalysisSummary(
  data,
  { repoUrl = "", initialRouteId = null, initialStep = null } = {}
) {
  state.analysis = data;
  state.repoUrl = repoUrl;
  state.usagesCache.clear();
  clearEvidenceUsages();
  state.selectedRouteId = null;
  state.routeDetail = null;
  state.methodFilter = "ALL";
  state.deepSearchResults = null;
  state.deepSearchQuery = "";
  state.deepSearchSeq += 1;
  els.routeFilter.value = "";
  renderMethodFilterBar(data.routes);

  els.emptyState.hidden = true;
  els.repoBar.hidden = false;
  els.mobileTabs.hidden = false;
  els.workspace.hidden = false;

  if (data.repo.html_url) {
    els.repoLink.href = data.repo.html_url;
  } else {
    els.repoLink.removeAttribute("href");
  }
  els.repoLink.textContent = `${data.repo.owner}/${data.repo.repo}`;
  els.repoRef.textContent = `@ ${data.repo.ref}`;
  if (els.repoFrameworks) {
    els.repoFrameworks.innerHTML = "";
    const fws = Array.isArray(data.frameworks) ? data.frameworks : [];
    for (const fw of fws) {
      const pill = document.createElement("span");
      const key = String(fw || "").toLowerCase();
      pill.className = `fw-pill fw-${key}`;
      pill.textContent =
        key === "fastapi"
          ? "FastAPI"
          : key === "flask"
            ? "Flask"
            : key === "django"
              ? "Django"
              : key === "starlette"
                ? "Starlette"
                : fw;
      els.repoFrameworks.appendChild(pill);
    }
    els.repoFrameworks.hidden = fws.length === 0;
  }
  els.repoStats.textContent = `${data.stats.files_parsed} Python files parsed · ${data.stats.routes_found} routes found`;

  if (els.hooksBox && els.hooksSummary && els.hooksList) {
    const hooks = Array.isArray(data.hooks) ? data.hooks : [];
    if (hooks.length > 0) {
      els.hooksBox.hidden = false;
      els.hooksBox.open = false;
      els.hooksSummary.textContent = `${hooks.length} app hook(s)`;
      els.hooksList.innerHTML = "";
      for (const hook of hooks) {
        const li = document.createElement("li");
        const pill = document.createElement("span");
        pill.className = "hook-kind-pill";
        pill.textContent = String(hook.kind || "hook").toUpperCase();
        const label = document.createElement("span");
        label.textContent = hook.target ? `${hook.name} (${hook.target})` : hook.name;
        li.appendChild(pill);
        li.appendChild(label);

        const locText = `${hook.file}:${hook.line}`;
        if (hook.github_url) {
          const link = document.createElement("a");
          link.className = "github-link";
          link.href = hook.github_url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = locText;
          li.appendChild(link);
        } else {
          const loc = document.createElement("span");
          loc.className = "mono-meta muted";
          loc.textContent = locText;
          li.appendChild(loc);
        }
        els.hooksList.appendChild(li);
      }
    } else {
      els.hooksBox.hidden = true;
    }
  }

  if (data.warnings && data.warnings.length > 0) {
    els.warningsBox.hidden = false;
    els.warningsSummary.textContent = `${data.warnings.length} notice(s)`;
    els.warningsList.innerHTML = "";
    for (const w of data.warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      els.warningsList.appendChild(li);
    }
  } else {
    els.warningsBox.hidden = true;
  }

  renderRoutesList();
  prefetchDiagnostics(data.analysis_id);
  if (data.routes.length > 0) {
    const targetRoute =
      initialRouteId && data.routes.some((r) => r.id === initialRouteId)
        ? initialRouteId
        : data.routes[0].id;
    await selectRoute(targetRoute, {
      initialStep: targetRoute === initialRouteId ? initialStep : null,
    });
  } else {
    syncUrlHash();
  }
  if (window.innerWidth <= 860) {
    setMobileTab("routes");
  }
}

async function loadLocalAnalysis() {
  try {
    const res = await fetch("/api/local");
    if (!res.ok) return;
    const data = await res.json();
    await applyAnalysisSummary(data);
  } catch {
    // Ignore when local mode is not active.
  }
}

async function handleAnalyze(
  url,
  { initialRouteId = null, initialStep = null } = {}
) {
  clearError();
  setLoading(true);
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showError(
        data.detail || "This repository took too long to analyze. Try a smaller one."
      );
      return;
    }
    if (data?.repo?.source_type === "github" && url) {
      saveRecentRepo(url);
    }
    await applyAnalysisSummary(data, {
      repoUrl: url,
      initialRouteId,
      initialStep,
    });
  } catch (err) {
    showError(`Network error contacting Atlas server: ${err.message}`);
  } finally {
    setLoading(false);
  }
}

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const url = els.urlInput.value.trim();
  if (!url) {
    showError("Enter a public GitHub repository URL.");
    return;
  }
  handleAnalyze(url);
});

els.sampleBtn.addEventListener("click", () => {
  els.urlInput.value = SAMPLE_REPO_URL;
  handleAnalyze(SAMPLE_REPO_URL);
});

els.errorDismiss.addEventListener("click", clearError);
function setFileViewerOpen(open) {
  if (!els.fileViewerModal) return;
  els.fileViewerModal.hidden = !open;
}

async function openFileViewer(filePath, highlightLine = 1) {
  const aid = state.analysis?.analysis_id;
  if (!aid || !filePath || !els.fileViewerModal || !els.fileViewerCode) return;
  els.fileViewerTitle.textContent = `${filePath}:${highlightLine}`;
  els.fileViewerCode.textContent = "Loading source file…";
  if (els.fileViewerRoutes) {
    els.fileViewerRoutes.innerHTML = "";
    els.fileViewerRoutes.hidden = true;
  }
  if (els.fileViewerGithubLink) {
    els.fileViewerGithubLink.hidden = true;
  }
  setFileViewerOpen(true);

  try {
    const res = await fetch(
      `/api/analyses/${encodeURIComponent(aid)}/file?path=${encodeURIComponent(filePath)}`
    );
    const data = await res.json();
    if (!res.ok) {
      els.fileViewerCode.textContent = data.detail || "Could not load file.";
      return;
    }
    if (data.github_url && els.fileViewerGithubLink) {
      els.fileViewerGithubLink.href = `${data.github_url}#L${highlightLine}`;
      els.fileViewerGithubLink.hidden = false;
    }
    if (els.fileViewerRoutes && Array.isArray(data.routes) && data.routes.length > 0) {
      els.fileViewerRoutes.hidden = false;
      for (const r of data.routes) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "file-route-chip";
        chip.textContent = `${r.method} ${r.path}`;
        chip.title = `Jump to route (line ${r.decorator_line})`;
        chip.addEventListener("click", () => {
          setFileViewerOpen(false);
          selectRoute(r.id);
        });
        els.fileViewerRoutes.appendChild(chip);
      }
    }
    els.fileViewerCode.innerHTML = "";
    let hlRow = null;
    for (const ln of data.lines || []) {
      const row = document.createElement("div");
      const isHl = ln.num === highlightLine;
      row.className = `code-line file-line${isHl ? " is-highlighted" : ""}`;
      row.dataset.line = String(ln.num);
      const numBtn = document.createElement("button");
      numBtn.type = "button";
      numBtn.className = "code-num file-line-num";
      numBtn.textContent = String(ln.num);
      numBtn.title = `Copy ${filePath}:${ln.num}`;
      numBtn.addEventListener("click", async () => {
        const ref = `${filePath}:${ln.num}`;
        try {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(ref);
          }
          numBtn.classList.add("is-copied");
          numBtn.textContent = "✓";
          window.setTimeout(() => {
            numBtn.classList.remove("is-copied");
            numBtn.textContent = String(ln.num);
          }, 900);
        } catch {
          // Ignore clipboard denial in restricted contexts.
        }
      });
      const textSpan = document.createElement("span");
      textSpan.className = "line-text";
      textSpan.innerHTML = highlightPythonLine(ln.text);
      row.appendChild(numBtn);
      row.appendChild(textSpan);
      els.fileViewerCode.appendChild(row);
      if (isHl) hlRow = row;
    }
    if (hlRow) {
      hlRow.scrollIntoView({ block: "center" });
    }
  } catch (err) {
    els.fileViewerCode.textContent = `Failed loading file: ${err.message}`;
  }
}

if (els.viewFileBtn) {
  els.viewFileBtn.addEventListener("click", () => {
    if (state.currentFilePath) {
      openFileViewer(state.currentFilePath, state.currentFileLine);
    }
  });
}
if (els.fileViewerClose) {
  els.fileViewerClose.addEventListener("click", () => setFileViewerOpen(false));
}
if (els.fileViewerModal) {
  els.fileViewerModal.addEventListener("click", (e) => {
    if (e.target === els.fileViewerModal) {
      setFileViewerOpen(false);
    }
  });
}

els.copyLocationBtn.addEventListener("click", () =>
  copyTextWithFeedback(els.copyLocationBtn, state.currentLocation, "Copy file:line")
);
els.copyGithubBtn.addEventListener("click", () =>
  copyTextWithFeedback(els.copyGithubBtn, state.currentGithubUrl, "Copy link")
);
els.routeFilter.addEventListener("input", () => handleRouteFilterChanged());
els.routeFilterClear.addEventListener("click", () => {
  els.routeFilter.value = "";
  handleRouteFilterChanged();
  els.routeFilter.focus();
});
if (els.routeDeepBtn) {
  els.routeDeepBtn.addEventListener("click", () => {
    state.deepSearch = !state.deepSearch;
    els.routeDeepBtn.classList.toggle("is-active", state.deepSearch);
    els.routeDeepBtn.setAttribute("aria-pressed", String(state.deepSearch));
    handleRouteFilterChanged({ immediate: true });
  });
}
els.routeGroupBtn.addEventListener("click", () => {
  state.groupRoutes = !state.groupRoutes;
  els.routeGroupBtn.classList.toggle("is-active", state.groupRoutes);
  els.routeGroupBtn.setAttribute("aria-pressed", String(state.groupRoutes));
  renderRoutesList();
});
if (els.graphFilterBar) {
  els.graphFilterBar.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-graph-filter]");
    if (!btn) return;
    const mode = btn.dataset.graphFilter || "all";
    if (mode === state.graphFilter) return;
    state.graphFilter = mode;
    updateGraphFilterButtons();
    if (state.routeDetail?.graph) {
      renderer.setGraph(getDisplayedGraph(), state.orientation);
      applyGraphSearch();
      renderLessonStep(state.stepIndex);
    }
  });
}
if (els.graphDepthBar) {
  els.graphDepthBar.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-graph-depth]");
    if (!btn) return;
    const raw = btn.dataset.graphDepth || "all";
    const next = raw === "all" ? null : Number(raw);
    if (next === state.graphMaxDepth) return;
    state.graphMaxDepth = Number.isFinite(next) ? next : null;
    updateGraphFilterButtons();
    if (state.routeDetail?.graph) {
      renderer.setGraph(getDisplayedGraph(), state.orientation);
      applyGraphSearch();
      renderLessonStep(state.stepIndex);
    }
  });
}
if (els.graphSearchInput) {
  els.graphSearchInput.addEventListener("input", () => {
    applyGraphSearch({ resetIndex: true });
  });
  els.graphSearchInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && state.graphSearchMatches.length > 0) {
      e.preventDefault();
      const total = state.graphSearchMatches.length;
      const nextIdx = (state.graphSearchIndex + 1) % total;
      state.graphSearchIndex = nextIdx;
      const nodeId = state.graphSearchMatches[nextIdx];
      if (els.graphSearchCount) {
        els.graphSearchCount.textContent = `${nextIdx + 1}/${total}`;
      }
      const node = state.routeDetail?.graph?.nodes?.find((n) => n.id === nodeId);
      if (node) {
        renderer.setSearchMatches(state.graphSearchMatches, true);
        renderer.setSelection({ nodeId, edgeId: null });
        showNodeEvidence(node);
      }
    } else if (e.key === "Escape" && els.graphSearchInput.value) {
      e.stopPropagation();
      els.graphSearchInput.value = "";
      applyGraphSearch({ resetIndex: true });
    }
  });
}

els.zoomInBtn.addEventListener("click", () => renderer.zoomBy(1.18));
els.zoomOutBtn.addEventListener("click", () => renderer.zoomBy(0.84));
els.zoomLabel.addEventListener("click", () => renderer.resetZoom());
els.zoomFitBtn.addEventListener("click", () => renderer.fitToContainer());
els.orientBtn.addEventListener("click", toggleOrientation);
function routeExportSlug(route) {
  return `${route.method}_${route.path}`
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function downloadTextFile(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

els.exportMermaidBtn.addEventListener("click", () => {
  if (!state.routeDetail) return;
  const mermaid = graphToMermaid(state.routeDetail.route, state.routeDetail.graph);
  copyTextWithFeedback(els.exportMermaidBtn, mermaid, "Mermaid");
});
function buildStandaloneSvgPayload() {
  if (!state.routeDetail || !renderer.svg || !renderer.layout) return null;
  const clone = renderer.svg.cloneNode(true);
  const w = Math.max(320, Math.ceil(renderer.layout.width));
  const h = Math.max(180, Math.ceil(renderer.layout.height));
  clone.setAttribute("viewBox", `0 0 ${w} ${h}`);
  clone.setAttribute("width", String(w));
  clone.setAttribute("height", String(h));
  const vp = clone.querySelector(".svg-viewport");
  if (vp) {
    vp.setAttribute("transform", "translate(0, 0) scale(1)");
  }
  const rawSvg = new XMLSerializer().serializeToString(clone);
  const svgDoc = serializeStandaloneSvg(rawSvg, {
    width: w,
    height: h,
    title: `${state.routeDetail.route.method} ${state.routeDetail.route.path}`,
  });
  return { svgDoc, width: w, height: h };
}

els.exportSvgBtn.addEventListener("click", () => {
  const payload = buildStandaloneSvgPayload();
  if (!payload) return;
  const slug = routeExportSlug(state.routeDetail.route);
  downloadTextFile(`atlas_${slug || "route"}.svg`, payload.svgDoc, "image/svg+xml;charset=utf-8");
});
if (els.exportPngBtn) {
  els.exportPngBtn.addEventListener("click", () => {
    const payload = buildStandaloneSvgPayload();
    if (!payload) return;
    const slug = routeExportSlug(state.routeDetail.route);
    const size = computePngExportSize(payload.width, payload.height, 2, 4096);
    const svgBlob = new Blob([payload.svgDoc], {
      type: "image/svg+xml;charset=utf-8",
    });
    const svgUrl = URL.createObjectURL(svgBlob);
    const img = new Image();
    img.onload = () => {
      try {
        const canvas = document.createElement("canvas");
        canvas.width = size.width;
        canvas.height = size.height;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          showError("Canvas 2D context is unavailable for PNG export.");
          return;
        }
        ctx.fillStyle = "#f8f5ef";
        ctx.fillRect(0, 0, size.width, size.height);
        ctx.drawImage(img, 0, 0, size.width, size.height);
        canvas.toBlob((blob) => {
          if (!blob) {
            showError("Could not encode PNG diagram.");
            return;
          }
          const pngUrl = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = pngUrl;
          a.download = `atlas_${slug || "route"}.png`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          window.setTimeout(() => URL.revokeObjectURL(pngUrl), 1000);
        }, "image/png");
      } finally {
        URL.revokeObjectURL(svgUrl);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(svgUrl);
      showError("Could not render SVG for PNG export.");
    };
    img.src = svgUrl;
  });
}
els.exportJsonBtn.addEventListener("click", () => {
  if (!state.routeDetail) return;
  const jsonText = routeDetailToJson(state.routeDetail);
  const slug = routeExportSlug(state.routeDetail.route);
  downloadTextFile(`atlas_${slug || "route"}.json`, jsonText, "application/json");
});
if (els.exportMdBtn) {
  els.exportMdBtn.addEventListener("click", () => {
    if (!state.routeDetail) return;
    const md = routeDetailToMarkdown(state.routeDetail);
    copyTextWithFeedback(els.exportMdBtn, md, "MD");
  });
}
if (els.exportCurlBtn) {
  els.exportCurlBtn.addEventListener("click", () => {
    if (!state.routeDetail) return;
    const cmd = routeDetailToCurl(state.routeDetail);
    copyTextWithFeedback(els.exportCurlBtn, cmd, "cURL");
  });
}
if (els.exportHtmlBtn) {
  els.exportHtmlBtn.addEventListener("click", () => {
    if (!state.analysis || !state.routeDetail?.route) return;
    const aid = encodeURIComponent(state.analysis.analysis_id);
    const rid = encodeURIComponent(state.routeDetail.route.id);
    const a = document.createElement("a");
    a.href = `/api/analyses/${aid}/routes/${rid}/report.html`;
    a.download = `atlas_${routeExportSlug(state.routeDetail.route) || "route"}.html`;
    document.body.appendChild(a);
    a.click();
    a.remove();
  });
}

window.addEventListener("resize", () => {
  if (!state.userPinnedOrientation) {
    const nextOrient = window.innerWidth <= 860 ? "vertical" : "horizontal";
    if (nextOrient !== state.orientation) {
      state.orientation = nextOrient;
      updateOrientButton();
      if (state.routeDetail) {
        renderer.setOrientation(state.orientation);
      }
    }
  } else if (state.routeDetail) {
    renderer.fitToContainer();
  }
});

els.lessonPrev.addEventListener("click", () => renderLessonStep(state.stepIndex - 1));
els.lessonNext.addEventListener("click", () => renderLessonStep(state.stepIndex + 1));
if (els.snippetTabCall) {
  els.snippetTabCall.addEventListener("click", () => {
    state.snippetTab = "call";
    const step = state.routeDetail?.lesson?.[state.stepIndex];
    renderActiveLessonSnippet(step);
  });
}
if (els.snippetTabTarget) {
  els.snippetTabTarget.addEventListener("click", () => {
    state.snippetTab = "target";
    const step = state.routeDetail?.lesson?.[state.stepIndex];
    renderActiveLessonSnippet(step);
  });
}

function setOverviewTab(tab) {
  state.overviewTab = tab || "summary";
  for (const btn of document.querySelectorAll("[data-overview-tab]")) {
    const active = btn.dataset.overviewTab === state.overviewTab;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  }
  for (const panel of document.querySelectorAll("[data-overview-panel]")) {
    panel.hidden = panel.dataset.overviewPanel !== state.overviewTab;
  }
  if (state.overviewTab === "architecture") {
    loadAndRenderArchitecture();
  } else if (state.overviewTab === "diagnostics") {
    loadAndRenderDiagnostics();
  } else if (state.overviewTab === "files") {
    loadAndRenderFiles();
  }
}

function renderFilesList(files) {
  const listEl = els.overviewFiles;
  const summaryEl = els.overviewFilesSummary;
  if (!listEl) return;
  listEl.innerHTML = "";
  const allFiles = Array.isArray(files) ? files : [];
  const query = (els.overviewFilesFilter?.value || "").trim().toLowerCase();
  const filtered = query
    ? allFiles.filter((f) => String(f.path || "").toLowerCase().includes(query))
    : allFiles;
  if (summaryEl) {
    summaryEl.textContent = query
      ? `${filtered.length} / ${allFiles.length} file(s)`
      : `${allFiles.length} file(s)`;
  }
  if (filtered.length === 0) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent =
      allFiles.length === 0
        ? "No parsed Python files available."
        : `No files matching "${query}".`;
    listEl.appendChild(li);
    return;
  }
  for (const file of filtered) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "file-row";
    const pathSpan = document.createElement("span");
    pathSpan.className = "file-row-path mono-meta";
    pathSpan.textContent = file.path;
    const metaSpan = document.createElement("span");
    metaSpan.className = "file-row-meta";
    if (file.route_count > 0) {
      const badge = document.createElement("span");
      badge.className = "file-route-badge";
      badge.textContent = `${file.route_count} route${file.route_count === 1 ? "" : "s"}`;
      metaSpan.appendChild(badge);
    }
    const linesSpan = document.createElement("span");
    linesSpan.className = "muted mono-meta";
    linesSpan.textContent = `${file.line_count} ln`;
    metaSpan.appendChild(linesSpan);
    btn.appendChild(pathSpan);
    btn.appendChild(metaSpan);
    btn.addEventListener("click", () => {
      setOverviewOpen(false);
      openFileViewer(file.path, 1);
    });
    li.appendChild(btn);
    listEl.appendChild(li);
  }
}

async function loadAndRenderFiles() {
  const aid = state.analysis?.analysis_id;
  if (!aid) return;
  if (state.filesCache.has(aid)) {
    renderFilesList(state.filesCache.get(aid));
    return;
  }
  if (els.overviewFiles) {
    els.overviewFiles.innerHTML = '<li class="muted">Loading files…</li>';
  }
  try {
    const res = await fetch(`/api/analyses/${encodeURIComponent(aid)}/files`);
    const data = await res.json();
    if (!res.ok) {
      if (els.overviewFiles) {
        els.overviewFiles.innerHTML = '<li class="muted">Could not load files.</li>';
      }
      return;
    }
    const files = Array.isArray(data?.files) ? data.files : [];
    state.filesCache.set(aid, files);
    renderFilesList(files);
  } catch (_err) {
    if (els.overviewFiles) {
      els.overviewFiles.innerHTML = '<li class="muted">Failed to load files.</li>';
    }
  }
}

function renderDiagnosticsList(data) {
  const listEl = els.overviewDiagnostics;
  const summaryEl = els.overviewDiagSummary;
  if (!listEl) return;
  listEl.innerHTML = "";
  const counts = data?.counts || {};
  if (summaryEl) {
    summaryEl.textContent = `${counts.error || 0} err · ${counts.warning || 0} warn · ${counts.info || 0} info`;
  }
  const allItems = Array.isArray(data?.items) ? data.items : [];
  const filtered =
    state.diagFilter === "all"
      ? allItems
      : allItems.filter((item) => item.severity === state.diagFilter);
  if (filtered.length === 0) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent =
      allItems.length === 0
        ? "No static diagnostics reported."
        : `No ${state.diagFilter} findings.`;
    listEl.appendChild(li);
    return;
  }
  for (const item of filtered) {
    const li = document.createElement("li");
    const row = document.createElement(item.route_id ? "button" : "div");
    if (item.route_id) {
      row.type = "button";
    }
    row.className = `diag-row${item.route_id ? " diag-row-clickable" : ""}`;
    const head = document.createElement("div");
    head.className = "diag-row-head";
    const sev = document.createElement("span");
    sev.className = `diag-sev diag-sev-${item.severity}`;
    sev.textContent = item.severity.toUpperCase();
    const code = document.createElement("code");
    code.className = "diag-code";
    code.textContent = item.code;
    const loc = document.createElement("span");
    loc.className = "diag-loc";
    loc.textContent = `${item.file}:${item.line}`;
    head.appendChild(sev);
    head.appendChild(code);
    head.appendChild(loc);
    const msg = document.createElement("div");
    msg.className = "diag-msg";
    msg.textContent = item.message;
    row.appendChild(head);
    row.appendChild(msg);
    if (item.route_id) {
      row.addEventListener("click", () => {
        setOverviewOpen(false);
        selectRoute(item.route_id);
      });
    }
    li.appendChild(row);
    listEl.appendChild(li);
  }
}

async function loadAndRenderDiagnostics() {
  const aid = state.analysis?.analysis_id;
  if (!aid) return;
  if (state.diagCache.has(aid)) {
    renderDiagnosticsList(state.diagCache.get(aid));
    return;
  }
  if (els.overviewDiagnostics) {
    els.overviewDiagnostics.innerHTML = '<li class="muted">Running diagnostics…</li>';
  }
  try {
    const res = await fetch(`/api/analyses/${encodeURIComponent(aid)}/diagnostics`);
    const data = await res.json();
    if (!res.ok) {
      if (els.overviewDiagnostics) {
        els.overviewDiagnostics.innerHTML = '<li class="muted">Could not load diagnostics.</li>';
      }
      return;
    }
    state.diagCache.set(aid, data);
    renderDiagnosticsList(data);
  } catch (_err) {
    if (els.overviewDiagnostics) {
      els.overviewDiagnostics.innerHTML = '<li class="muted">Failed to load diagnostics.</li>';
    }
  }
}

function renderArchitectureMap(data) {
  const wrap = els.overviewArchWrap;
  const meta = els.overviewArchMeta;
  if (!wrap || !meta) return;
  wrap.innerHTML = "";

  const nodes = Array.isArray(data?.nodes) ? data.nodes : [];
  const edges = Array.isArray(data?.edges) ? data.edges : [];
  const modules = nodes.filter((n) => n.kind === "module");
  const targets = nodes.filter((n) => n.kind !== "module");
  meta.textContent = `${data?.modules_count || modules.length} module(s) · ${data?.shared_deps_count || 0} shared dependenc${data?.shared_deps_count === 1 ? "y" : "ies"} · click a target to filter routes`;

  if (modules.length === 0 || targets.length === 0) {
    const p = document.createElement("p");
    p.className = "muted";
    p.style.padding = "16px";
    p.textContent = "Not enough cross-route links to render a topology map.";
    wrap.appendChild(p);
    return;
  }

  const NS = "http://www.w3.org/2000/svg";
  const svgEl = (tag, attrs = {}, text = null) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      el.setAttribute(k, String(v));
    }
    if (text !== null) el.textContent = text;
    return el;
  };

  const width = 660;
  const boxH = 34;
  const gapY = 10;
  const padY = 18;
  const maxRows = Math.max(modules.length, targets.length);
  const height = Math.max(180, padY * 2 + maxRows * boxH + (maxRows - 1) * gapY);
  const leftX = 16;
  const rightX = 404;
  const boxW = 240;

  const pos = new Map();
  const colTop = (count) => {
    const used = count * boxH + Math.max(0, count - 1) * gapY;
    return Math.max(padY, (height - used) / 2);
  };
  modules.forEach((m, idx) => {
    pos.set(m.id, { x: leftX, y: colTop(modules.length) + idx * (boxH + gapY) });
  });
  targets.forEach((t, idx) => {
    pos.set(t.id, { x: rightX, y: colTop(targets.length) + idx * (boxH + gapY) });
  });

  const svg = svgEl("svg", {
    class: "arch-svg",
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "Module to shared dependency topology",
  });

  const maxWeight = Math.max(1, ...edges.map((e) => Number(e.weight) || 1));
  for (const edge of edges) {
    const s = pos.get(edge.source);
    const t = pos.get(edge.target);
    if (!s || !t) continue;
    const x1 = s.x + boxW;
    const y1 = s.y + boxH / 2;
    const x2 = t.x;
    const y2 = t.y + boxH / 2;
    const dx = (x2 - x1) * 0.45;
    const sw = 1.1 + ((Number(edge.weight) || 1) / maxWeight) * 2.4;
    svg.appendChild(
      svgEl("path", {
        d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
        fill: "none",
        stroke: "#0f766e",
        "stroke-opacity": "0.52",
        "stroke-width": sw.toFixed(1),
      })
    );
  }

  const shortLabel = (str, max) =>
    str && str.length > max ? `…${str.slice(-(max - 1))}` : str || "";

  for (const m of modules) {
    const p = pos.get(m.id);
    const g = svgEl("g", { transform: `translate(${p.x}, ${p.y})` });
    g.appendChild(
      svgEl("rect", {
        width: boxW,
        height: boxH,
        rx: 5,
        fill: "#fff3ed",
        stroke: "#c2410c",
        "stroke-width": 1.3,
      })
    );
    g.appendChild(
      svgEl(
        "text",
        { x: 10, y: 21, "font-size": 10.5, "font-family": "var(--mono)", fill: "#181615" },
        shortLabel(m.label, 25)
      )
    );
    g.appendChild(
      svgEl(
        "text",
        {
          x: boxW - 10,
          y: 21,
          "text-anchor": "end",
          "font-size": 10,
          "font-weight": 700,
          "font-family": "var(--mono)",
          fill: "#c2410c",
        },
        `${m.count}`
      )
    );
    svg.appendChild(g);
  }

  for (const t of targets) {
    const p = pos.get(t.id);
    const isDep = t.kind === "dependency";
    const g = svgEl("g", {
      class: "arch-node-clickable",
      transform: `translate(${p.x}, ${p.y})`,
      tabindex: "0",
      role: "button",
    });
    g.appendChild(
      svgEl("rect", {
        width: boxW,
        height: boxH,
        rx: 5,
        fill: isDep ? "#eefaf7" : "#fffdf9",
        stroke: isDep ? "#0f766e" : "#64748b",
        "stroke-width": 1.3,
      })
    );
    g.appendChild(
      svgEl(
        "text",
        { x: 10, y: 21, "font-size": 10.5, "font-family": "var(--mono)", fill: "#181615" },
        shortLabel(t.label, 24)
      )
    );
    g.appendChild(
      svgEl(
        "text",
        {
          x: boxW - 10,
          y: 21,
          "text-anchor": "end",
          "font-size": 10,
          "font-weight": 700,
          "font-family": "var(--mono)",
          fill: isDep ? "#0f766e" : "#475569",
        },
        `${t.count}r`
      )
    );
    const activate = () => {
      setOverviewOpen(false);
      if (!state.deepSearch && els.routeDeepBtn) {
        state.deepSearch = true;
        els.routeDeepBtn.classList.add("is-active");
        els.routeDeepBtn.setAttribute("aria-pressed", "true");
      }
      state.methodFilter = "ALL";
      renderMethodFilterBar();
      els.routeFilter.value = t.label;
      handleRouteFilterChanged({ immediate: true });
      if (window.innerWidth <= 860) {
        setMobileTab("routes");
      }
    };
    g.addEventListener("click", activate);
    g.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        activate();
      }
    });
    svg.appendChild(g);
  }

  wrap.appendChild(svg);
}

async function loadAndRenderArchitecture() {
  const aid = state.analysis?.analysis_id;
  if (!aid) return;
  if (state.archCache.has(aid)) {
    renderArchitectureMap(state.archCache.get(aid));
    return;
  }
  if (els.overviewArchWrap) {
    els.overviewArchWrap.innerHTML = '<p class="muted" style="padding:16px">Loading architecture…</p>';
  }
  try {
    const res = await fetch(`/api/analyses/${encodeURIComponent(aid)}/architecture`);
    if (!res.ok) return;
    const data = await res.json();
    state.archCache.set(aid, data);
    renderArchitectureMap(data);
  } catch {
    if (els.overviewArchWrap) {
      els.overviewArchWrap.innerHTML = '<p class="muted" style="padding:16px">Could not load architecture map.</p>';
    }
  }
}

function setOverviewOpen(open) {
  if (!els.overviewModal || !els.overviewBtn) return;
  els.overviewModal.hidden = !open;
  els.overviewBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    setOverviewTab(state.overviewTab || "summary");
    els.overviewClose?.focus();
    loadAndRenderOverview();
  }
}

function renderOverview(data) {
  if (els.overviewMethods) {
    els.overviewMethods.innerHTML = "";
    const entries = Object.entries(data.method_counts || {});
    for (const [method, count] of entries) {
      const chip = document.createElement("span");
      chip.className = `overview-method-chip method-${method}`;
      chip.textContent = `${method} · ${count}`;
      els.overviewMethods.appendChild(chip);
    }
    const hooksChip = document.createElement("span");
    hooksChip.className = "overview-method-chip";
    hooksChip.textContent = `${data.hooks_count || 0} hook(s)`;
    els.overviewMethods.appendChild(hooksChip);
    const fws = Array.isArray(state.analysis?.frameworks) ? state.analysis.frameworks : [];
    for (const fw of fws) {
      const key = String(fw || "").toLowerCase();
      const fwPill = document.createElement("span");
      fwPill.className = `fw-pill fw-${key}`;
      fwPill.textContent =
        key === "fastapi"
          ? "FastAPI"
          : key === "flask"
            ? "Flask"
            : key === "django"
              ? "Django"
              : key === "starlette"
                ? "Starlette"
                : fw;
      els.overviewMethods.appendChild(fwPill);
    }
  }

  if (els.overviewCoverage) {
    els.overviewCoverage.innerHTML = "";
    const resolved = Number(data.total_resolved_nodes) || 0;
    const unresolved = Number(data.total_unresolved_nodes) || 0;
    const total = resolved + unresolved;
    const pct = total > 0 ? Math.round((resolved / total) * 100) : 0;

    const summaryRow = document.createElement("div");
    summaryRow.className = "coverage-summary";
    const left = document.createElement("span");
    left.textContent = `${resolved} resolved · ${unresolved} unresolved nodes`;
    const right = document.createElement("span");
    right.textContent = `${pct}% resolved`;
    summaryRow.appendChild(left);
    summaryRow.appendChild(right);

    const bar = document.createElement("div");
    bar.className = "coverage-bar";
    const fill = document.createElement("div");
    fill.className = "coverage-fill";
    fill.style.width = `${pct}%`;
    bar.appendChild(fill);

    els.overviewCoverage.appendChild(summaryRow);
    els.overviewCoverage.appendChild(bar);
  }

  if (els.overviewDeps) {
    els.overviewDeps.innerHTML = "";
    const deps = Array.isArray(data.top_dependencies) ? data.top_dependencies : [];
    if (deps.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "No shared dependencies detected.";
      els.overviewDeps.appendChild(li);
    } else {
      for (const dep of deps) {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "overview-dep-btn";
        const nameSpan = document.createElement("span");
        nameSpan.textContent = dep.name;
        const metaSpan = document.createElement("span");
        metaSpan.className = "overview-dep-meta";
        metaSpan.textContent = `${dep.route_count} route${dep.route_count === 1 ? "" : "s"}`;
        btn.appendChild(nameSpan);
        btn.appendChild(metaSpan);
        btn.title = dep.file ? `${dep.file}:${dep.line || 1} — filter routes using ${dep.name}` : dep.qualname;
        btn.addEventListener("click", () => {
          setOverviewOpen(false);
          if (!state.deepSearch && els.routeDeepBtn) {
            state.deepSearch = true;
            els.routeDeepBtn.classList.add("is-active");
            els.routeDeepBtn.setAttribute("aria-pressed", "true");
          }
          state.methodFilter = "ALL";
          renderMethodFilterBar();
          els.routeFilter.value = dep.name;
          handleRouteFilterChanged({ immediate: true });
          if (window.innerWidth <= 860) {
            setMobileTab("routes");
          }
        });
        li.appendChild(btn);
        els.overviewDeps.appendChild(li);
      }
    }
  }

  if (els.overviewSchemas) {
    els.overviewSchemas.innerHTML = "";
    const schemas = Array.isArray(data.schemas) ? data.schemas : [];
    if (schemas.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "No Pydantic, SQLModel, TypedDict, or dataclass schemas found.";
      els.overviewSchemas.appendChild(li);
    } else {
      for (const schema of schemas) {
        const li = document.createElement("li");
        li.className = "overview-schema-row";

        const left = document.createElement("span");
        left.className = "overview-schema-left";
        const nameEl = document.createElement("strong");
        nameEl.textContent = schema.name;
        const kindEl = document.createElement("span");
        kindEl.className = "schema-kind-pill";
        kindEl.textContent = schema.kind || "model";
        left.append(nameEl, kindEl);

        const right = document.createElement("span");
        right.className = "overview-schema-right";
        const countEl = document.createElement("span");
        const fieldCount = Array.isArray(schema.fields) ? schema.fields.length : 0;
        countEl.textContent = `${fieldCount} field${fieldCount === 1 ? "" : "s"}`;
        right.appendChild(countEl);
        if (schema.github_url) {
          const link = document.createElement("a");
          link.className = "github-link";
          link.href = schema.github_url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = `${schema.file}:${schema.line} ↗`;
          right.appendChild(link);
        } else if (schema.file) {
          const loc = document.createElement("span");
          loc.textContent = `${schema.file}:${schema.line}`;
          right.appendChild(loc);
        }

        li.append(left, right);
        els.overviewSchemas.appendChild(li);
      }
    }
  }
}

async function loadAndRenderOverview() {
  const aid = state.analysis?.analysis_id;
  if (!aid) return;
  if (state.overviewCache.has(aid)) {
    renderOverview(state.overviewCache.get(aid));
    return;
  }
  if (els.overviewDeps) {
    els.overviewDeps.innerHTML = '<li class="muted">Loading overview…</li>';
  }
  if (els.overviewSchemas) {
    els.overviewSchemas.innerHTML = '<li class="muted">Loading schemas…</li>';
  }
  try {
    const [ovRes, scRes] = await Promise.all([
      fetch(`/api/analyses/${encodeURIComponent(aid)}/overview`),
      fetch(`/api/analyses/${encodeURIComponent(aid)}/schemas`),
    ]);
    const data = await ovRes.json();
    if (!ovRes.ok) {
      showError(data.detail || "Could not load repository overview.");
      setOverviewOpen(false);
      return;
    }
    const schemasPayload = scRes.ok ? await scRes.json() : { schemas: [] };
    const schemas = Array.isArray(schemasPayload.schemas) ? schemasPayload.schemas : [];
    state.schemasCache.set(aid, schemas);
    const merged = {
      ...data,
      schemas,
    };
    state.overviewCache.set(aid, merged);
    renderOverview(merged);
  } catch (err) {
    showError(`Failed loading overview: ${err.message}`);
    setOverviewOpen(false);
  }
}

if (els.overviewBtn) {
  els.overviewBtn.addEventListener("click", () =>
    setOverviewOpen(els.overviewModal.hidden)
  );
}
if (els.overviewClose) {
  els.overviewClose.addEventListener("click", () => setOverviewOpen(false));
}
if (els.overviewDocsBtn) {
  els.overviewDocsBtn.addEventListener("click", () => {
    const aid = state.analysis?.analysis_id;
    if (!aid) return;
    const link = document.createElement("a");
    link.href = `/api/analyses/${encodeURIComponent(aid)}/site.html`;
    link.download = `${state.analysis?.repo?.repo || "atlas"}_docs.html`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  });
}
if (els.overviewOpenapiBtn) {
  els.overviewOpenapiBtn.addEventListener("click", () => {
    const aid = state.analysis?.analysis_id;
    if (!aid) return;
    const link = document.createElement("a");
    link.href = `/api/analyses/${encodeURIComponent(aid)}/openapi.json?download=1`;
    link.download = `${state.analysis?.repo?.repo || "atlas"}_openapi.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  });
}
for (const btn of document.querySelectorAll("[data-diag-severity]")) {
  btn.addEventListener("click", () => {
    state.diagFilter = btn.dataset.diagSeverity || "all";
    for (const other of document.querySelectorAll("[data-diag-severity]")) {
      const active = other === btn;
      other.classList.toggle("is-active", active);
      other.setAttribute("aria-pressed", String(active));
    }
    const aid = state.analysis?.analysis_id;
    if (aid && state.diagCache.has(aid)) {
      renderDiagnosticsList(state.diagCache.get(aid));
    }
  });
}
for (const btn of document.querySelectorAll("[data-overview-tab]")) {
  btn.addEventListener("click", () => {
    setOverviewTab(btn.dataset.overviewTab || "summary");
  });
}
if (els.overviewFilesFilter) {
  els.overviewFilesFilter.addEventListener("input", () => {
    const aid = state.analysis?.analysis_id;
    if (aid && state.filesCache.has(aid)) {
      renderFilesList(state.filesCache.get(aid));
    }
  });
}
if (els.overviewModal) {
  els.overviewModal.addEventListener("click", (e) => {
    if (e.target === els.overviewModal) {
      setOverviewOpen(false);
    }
  });
}

function setCompareOpen(open) {
  if (!els.compareModal || !els.compareBtn) return;
  els.compareModal.hidden = !open;
  els.compareBtn.setAttribute("aria-expanded", String(open));
  if (!open) return;

  const active = state.routeDetail?.route;
  const routes = state.analysis?.routes || [];
  if (!active || !els.compareSelect || !els.compareLeftLabel) return;
  els.compareLeftLabel.textContent = `${active.method} ${active.path}`;
  els.compareSelect.innerHTML = "";

  const others = routes.filter((r) => r.id !== active.id);
  if (others.length === 0) {
    if (els.compareResults) {
      els.compareResults.innerHTML = '<p class="muted">No other routes to compare with.</p>';
    }
    return;
  }
  for (const r of others) {
    const opt = document.createElement("option");
    opt.value = r.id;
    opt.textContent = `${r.method} ${r.path}`;
    els.compareSelect.appendChild(opt);
  }
  els.compareClose?.focus();
  loadAndRenderCompare(active.id, others[0].id);
}

function renderCompareResults(data) {
  const wrap = els.compareResults;
  if (!wrap) return;
  wrap.innerHTML = "";

  const groups = [
    {
      title: "Dependencies",
      left: data.left_only_dependencies || [],
      shared: data.shared_dependencies || [],
      right: data.right_only_dependencies || [],
    },
    {
      title: "Calls",
      left: data.left_only_calls || [],
      shared: data.shared_calls || [],
      right: data.right_only_calls || [],
    },
    {
      title: "Parameters",
      left: data.left_only_params || [],
      shared: data.shared_params || [],
      right: data.right_only_params || [],
    },
  ];

  const makeCol = (title, items, extraClass = "") => {
    const col = document.createElement("div");
    col.className = extraClass ? `compare-col ${extraClass}` : "compare-col";
    const head = document.createElement("div");
    head.className = "compare-col-title";
    head.textContent = `${title} (${items.length})`;
    col.appendChild(head);
    const ul = document.createElement("ul");
    ul.className = "compare-list";
    if (items.length === 0) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "—";
      ul.appendChild(li);
    } else {
      for (const item of items) {
        const li = document.createElement("li");
        li.textContent = item;
        ul.appendChild(li);
      }
    }
    col.appendChild(ul);
    return col;
  };

  for (const grp of groups) {
    const sec = document.createElement("div");
    sec.className = "compare-section";
    const h3 = document.createElement("h3");
    h3.textContent = grp.title;
    const grid = document.createElement("div");
    grid.className = "compare-grid";
    grid.append(
      makeCol(`${data.left.method} only`, grp.left),
      makeCol("Shared", grp.shared, "is-shared"),
      makeCol(`${data.right.method} only`, grp.right)
    );
    sec.append(h3, grid);
    wrap.appendChild(sec);
  }
}

async function loadAndRenderCompare(leftId, rightId) {
  const aid = state.analysis?.analysis_id;
  if (!aid || !leftId || !rightId || !els.compareResults) return;
  els.compareResults.innerHTML = '<p class="muted">Comparing routes…</p>';
  try {
    const res = await fetch(
      `/api/analyses/${encodeURIComponent(aid)}/compare?left=${encodeURIComponent(leftId)}&right=${encodeURIComponent(rightId)}`
    );
    if (!res.ok) {
      els.compareResults.innerHTML = '<p class="muted">Could not compare selected routes.</p>';
      return;
    }
    const data = await res.json();
    renderCompareResults(data);
  } catch {
    els.compareResults.innerHTML = '<p class="muted">Failed loading route comparison.</p>';
  }
}

if (els.compareBtn) {
  els.compareBtn.addEventListener("click", () => {
    if (!state.routeDetail?.route) return;
    setCompareOpen(els.compareModal.hidden);
  });
}
if (els.compareClose) {
  els.compareClose.addEventListener("click", () => setCompareOpen(false));
}
if (els.compareSelect) {
  els.compareSelect.addEventListener("change", () => {
    const leftId = state.routeDetail?.route?.id;
    const rightId = els.compareSelect.value;
    if (leftId && rightId) {
      loadAndRenderCompare(leftId, rightId);
    }
  });
}
if (els.compareModal) {
  els.compareModal.addEventListener("click", (e) => {
    if (e.target === els.compareModal) {
      setCompareOpen(false);
    }
  });
}

function setGraphFocused(focused) {
  state.graphFocused = Boolean(focused);
  if (els.workspace) {
    els.workspace.classList.toggle("is-graph-focused", state.graphFocused);
  }
  if (els.graphFocusBtn) {
    els.graphFocusBtn.classList.toggle("is-active", state.graphFocused);
    els.graphFocusBtn.setAttribute("aria-pressed", String(state.graphFocused));
    els.graphFocusBtn.textContent = state.graphFocused ? "Exit focus" : "Focus";
  }
  if (state.routeDetail) {
    window.setTimeout(() => renderer.fitToContainer(), 40);
  }
}

if (els.graphFocusBtn) {
  els.graphFocusBtn.addEventListener("click", () => {
    setGraphFocused(!state.graphFocused);
  });
}

function setShortcutsOpen(open) {
  els.shortcutsModal.hidden = !open;
  els.shortcutsBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    els.shortcutsClose.focus();
  }
}

function applyTheme(theme) {
  const isDark = theme === "dark";
  if (isDark) {
    document.documentElement.dataset.theme = "dark";
  } else {
    delete document.documentElement.dataset.theme;
  }
  if (els.themeToggleBtn) {
    els.themeToggleBtn.textContent = isDark ? "Light" : "Dark";
    els.themeToggleBtn.setAttribute("aria-pressed", String(isDark));
    els.themeToggleBtn.setAttribute(
      "aria-label",
      isDark ? "Switch to light theme" : "Switch to dark theme"
    );
  }
}

function getInitialTheme() {
  try {
    const saved = window.localStorage.getItem(THEME_KEY);
    if (saved === "dark" || saved === "light") return saved;
  } catch (_err) {
    // Ignore storage access errors in restricted contexts.
  }
  if (
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
  ) {
    return "dark";
  }
  return "light";
}

function toggleTheme() {
  const next =
    document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    window.localStorage.setItem(THEME_KEY, next);
  } catch (_err) {
    // Ignore storage access errors in restricted contexts.
  }
}

if (els.themeToggleBtn) {
  els.themeToggleBtn.addEventListener("click", () => toggleTheme());
}
applyTheme(getInitialTheme());

els.shortcutsBtn.addEventListener("click", () =>
  setShortcutsOpen(els.shortcutsModal.hidden)
);
els.shortcutsClose.addEventListener("click", () => setShortcutsOpen(false));
els.shortcutsModal.addEventListener("click", (e) => {
  if (e.target === els.shortcutsModal) {
    setShortcutsOpen(false);
  }
});

function getPaletteActions() {
  const hasAnalysis = Boolean(state.analysis?.analysis_id);
  const actions = [];
  if (hasAnalysis) {
    actions.push(
      {
        id: "overview-summary",
        label: "Open Repository Overview",
        description: "Methods, static coverage, and shared dependencies",
        shortcut: "o",
        run: () => {
          state.overviewTab = "summary";
          setOverviewOpen(true);
        },
      },
      {
        id: "overview-files",
        label: "Browse Analyzed Files",
        description: "Filter Python files and open source reader",
        shortcut: "FILES",
        run: () => {
          state.overviewTab = "files";
          setOverviewOpen(true);
        },
      },
      {
        id: "overview-diagnostics",
        label: "Inspect Static Diagnostics",
        description: "Review route warnings, cycles, and mismatches",
        shortcut: "DIAG",
        run: () => {
          state.overviewTab = "diagnostics";
          setOverviewOpen(true);
        },
      },
      {
        id: "overview-architecture",
        label: "Open Architecture Map",
        description: "Module-to-dependency SVG overview",
        shortcut: "ARCH",
        run: () => {
          state.overviewTab = "architecture";
          setOverviewOpen(true);
        },
      }
    );
  }
  if (state.routeDetail) {
    actions.push(
      {
        id: "graph-fit",
        label: "Fit Graph to View",
        description: "Center and scale active route call graph",
        shortcut: "f",
        run: () => renderer.fitToContainer(),
      },
      {
        id: "graph-focus",
        label: "Toggle Graph Focus Mode",
        description: "Expand the graph panel fullscreen",
        shortcut: "z",
        run: () => setGraphFocused(!state.graphFocused),
      },
      {
        id: "graph-orient",
        label: "Toggle Graph Layout Orientation",
        description: "Switch between horizontal and vertical layers",
        shortcut: "v",
        run: () => toggleOrientation(),
      }
    );
  }
  actions.push(
    {
      id: "theme-toggle",
      label:
        document.documentElement.dataset.theme === "dark"
          ? "Switch to Light Theme"
          : "Switch to Dark Theme",
      description: "Toggle Night Cartography dark mode",
      shortcut: "t",
      run: () => toggleTheme(),
    },
    {
      id: "shortcuts",
      label: "Show Keyboard Shortcuts",
      description: "View all keyboard bindings",
      shortcut: "?",
      run: () => setShortcutsOpen(true),
    }
  );
  return actions;
}

function renderPaletteResults() {
  const listEl = els.paletteList;
  const countEl = els.paletteCount;
  if (!listEl) return;
  const aid = state.analysis?.analysis_id;
  const query = els.paletteInput?.value || "";
  const items = searchCommandPaletteItems(
    {
      routes: state.analysis?.routes || [],
      files: (aid && state.filesCache.get(aid)) || [],
      schemas: (aid && state.schemasCache.get(aid)) || [],
      actions: getPaletteActions(),
    },
    query,
    20
  );
  state.paletteItems = items;
  if (state.paletteIndex >= items.length) {
    state.paletteIndex = Math.max(0, items.length - 1);
  }
  if (countEl) {
    countEl.textContent = items.length ? `${items.length}` : "0";
  }
  listEl.innerHTML = "";
  if (items.length === 0) {
    const li = document.createElement("li");
    li.className = "palette-empty muted";
    li.textContent = query.trim()
      ? `No matches for "${query.trim()}".`
      : "Analyze a repository to search routes, files, and schemas.";
    listEl.appendChild(li);
    return;
  }
  items.forEach((item, idx) => {
    const li = document.createElement("li");
    li.role = "option";
    li.setAttribute("aria-selected", String(idx === state.paletteIndex));
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `palette-item${idx === state.paletteIndex ? " is-selected" : ""}`;
    const badge = document.createElement("span");
    badge.className = `palette-badge palette-kind-${item.kind}`;
    badge.textContent = item.badge;
    const text = document.createElement("span");
    text.className = "palette-item-text";
    const label = document.createElement("span");
    label.className = "palette-item-label mono-meta";
    label.textContent = item.label;
    const sub = document.createElement("span");
    sub.className = "palette-item-sub muted";
    sub.textContent = item.sublabel;
    text.appendChild(label);
    if (item.sublabel) {
      text.appendChild(sub);
    }
    btn.appendChild(badge);
    btn.appendChild(text);
    btn.addEventListener("mouseenter", () => {
      state.paletteIndex = idx;
      updatePaletteActiveRow();
    });
    btn.addEventListener("click", () => executePaletteItem(item));
    li.appendChild(btn);
    listEl.appendChild(li);
  });
}

function updatePaletteActiveRow() {
  if (!els.paletteList) return;
  const rows = els.paletteList.querySelectorAll(".palette-item");
  rows.forEach((btn, idx) => {
    const active = idx === state.paletteIndex;
    btn.classList.toggle("is-selected", active);
    btn.parentElement?.setAttribute("aria-selected", String(active));
    if (active) {
      btn.scrollIntoView({ block: "nearest" });
    }
  });
}

async function ensurePaletteData() {
  const aid = state.analysis?.analysis_id;
  if (!aid) return;
  const tasks = [];
  if (!state.filesCache.has(aid)) {
    tasks.push(
      fetch(`/api/analyses/${encodeURIComponent(aid)}/files`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data && Array.isArray(data.files)) {
            state.filesCache.set(aid, data.files);
          }
        })
        .catch(() => {})
    );
  }
  if (!state.schemasCache.has(aid)) {
    tasks.push(
      fetch(`/api/analyses/${encodeURIComponent(aid)}/schemas`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (data && Array.isArray(data.schemas)) {
            state.schemasCache.set(aid, data.schemas);
          }
        })
        .catch(() => {})
    );
  }
  if (tasks.length > 0) {
    await Promise.all(tasks);
    if (els.paletteModal && !els.paletteModal.hidden) {
      renderPaletteResults();
    }
  }
}

function executePaletteItem(item) {
  if (!item) return;
  setPaletteOpen(false);
  if (item.kind === "route" && item.payload?.id) {
    selectRoute(item.payload.id);
    if (window.innerWidth <= 860) {
      setMobileTab("graph");
    }
    return;
  }
  if (item.kind === "file" && item.payload?.path) {
    openFileViewer(item.payload.path, 1);
    return;
  }
  if (item.kind === "schema") {
    if (item.payload?.file) {
      openFileViewer(item.payload.file, item.payload.line || 1);
    } else {
      state.overviewTab = "schemas";
      setOverviewOpen(true);
    }
    return;
  }
  if (item.kind === "action" && typeof item.payload?.run === "function") {
    item.payload.run();
  }
}

function setPaletteOpen(open) {
  if (!els.paletteModal || !els.paletteBtn) return;
  els.paletteModal.hidden = !open;
  els.paletteBtn.setAttribute("aria-expanded", String(open));
  if (!open) return;
  state.paletteIndex = 0;
  if (els.paletteInput) {
    els.paletteInput.value = "";
  }
  renderPaletteResults();
  setTimeout(() => els.paletteInput?.focus(), 0);
  ensurePaletteData();
}

if (els.paletteBtn) {
  els.paletteBtn.addEventListener("click", () =>
    setPaletteOpen(els.paletteModal.hidden)
  );
}
if (els.paletteClose) {
  els.paletteClose.addEventListener("click", () => setPaletteOpen(false));
}
if (els.paletteModal) {
  els.paletteModal.addEventListener("click", (e) => {
    if (e.target === els.paletteModal) {
      setPaletteOpen(false);
    }
  });
}
if (els.paletteInput) {
  els.paletteInput.addEventListener("input", () => {
    state.paletteIndex = 0;
    renderPaletteResults();
  });
  els.paletteInput.addEventListener("keydown", (e) => {
    const count = state.paletteItems.length;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (count > 0) {
        state.paletteIndex = (state.paletteIndex + 1) % count;
        updatePaletteActiveRow();
      }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (count > 0) {
        state.paletteIndex = (state.paletteIndex - 1 + count) % count;
        updatePaletteActiveRow();
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      executePaletteItem(state.paletteItems[state.paletteIndex]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      setPaletteOpen(false);
    }
  });
}

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
    e.preventDefault();
    setPaletteOpen(els.paletteModal ? els.paletteModal.hidden : false);
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;

  if (els.paletteModal && !els.paletteModal.hidden && e.key === "Escape") {
    e.preventDefault();
    setPaletteOpen(false);
    return;
  }

  if (els.fileViewerModal && !els.fileViewerModal.hidden && e.key === "Escape") {
    e.preventDefault();
    setFileViewerOpen(false);
    return;
  }

  if (els.compareModal && !els.compareModal.hidden && e.key === "Escape") {
    e.preventDefault();
    setCompareOpen(false);
    return;
  }

  if (els.overviewModal && !els.overviewModal.hidden && e.key === "Escape") {
    e.preventDefault();
    setOverviewOpen(false);
    return;
  }

  if (!els.shortcutsModal.hidden && e.key === "Escape") {
    e.preventDefault();
    setShortcutsOpen(false);
    return;
  }

  if (state.graphFocused && e.key === "Escape") {
    e.preventDefault();
    setGraphFocused(false);
    return;
  }

  const target = e.target;
  if (target === els.routeFilter && e.key === "Escape") {
    if (els.routeFilter.value) {
      els.routeFilter.value = "";
      handleRouteFilterChanged();
    }
    return;
  }

  const tag = target?.tagName;
  if (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target?.isContentEditable
  ) {
    return;
  }

  if (e.key === "?") {
    e.preventDefault();
    setShortcutsOpen(els.shortcutsModal.hidden);
    return;
  }

  if (e.key === "/" && state.analysis) {
    e.preventDefault();
    if (window.innerWidth <= 860) {
      setMobileTab("routes");
    }
    setTimeout(() => els.routeFilter.focus(), 0);
    return;
  }

  if (e.key === "f" && state.routeDetail) {
    e.preventDefault();
    renderer.fitToContainer();
    return;
  }

  if (e.key === "z" && state.routeDetail) {
    e.preventDefault();
    setGraphFocused(!state.graphFocused);
    return;
  }

  if (e.key === "v" && state.routeDetail) {
    e.preventDefault();
    toggleOrientation();
    return;
  }

  if (e.key === "t") {
    e.preventDefault();
    toggleTheme();
    return;
  }

  if (e.key === "o" && state.analysis) {
    e.preventDefault();
    setOverviewOpen(els.overviewModal.hidden);
    return;
  }

  if (e.key === "+" || e.key === "=") {
    if (state.routeDetail?.graph) {
      e.preventDefault();
      renderer.zoomBy(1.18);
    }
    return;
  }

  if (e.key === "-") {
    if (state.routeDetail?.graph) {
      e.preventDefault();
      renderer.zoomBy(0.84);
    }
    return;
  }

  if (e.key === "0") {
    if (state.routeDetail?.graph) {
      e.preventDefault();
      renderer.resetZoom();
    }
    return;
  }

  if ((e.key === "j" || e.key === "k") && state.visibleRoutes.length > 0) {
    const delta = e.key === "j" ? 1 : -1;
    const nextId = nextRouteId(state.visibleRoutes, state.selectedRouteId, delta);
    if (nextId && nextId !== state.selectedRouteId) {
      e.preventDefault();
      selectRoute(nextId);
    }
    return;
  }

  const steps = state.routeDetail?.lesson || [];
  if (steps.length === 0) return;

  if (e.key === "ArrowRight") {
    e.preventDefault();
    if (state.stepIndex < steps.length - 1) {
      renderLessonStep(state.stepIndex + 1, { scrollIntoView: true });
    }
  } else if (e.key === "ArrowLeft") {
    e.preventDefault();
    if (state.stepIndex > 0) {
      renderLessonStep(state.stepIndex - 1, { scrollIntoView: true });
    }
  }
});

for (const btn of els.mobileTabs.querySelectorAll(".tab-btn")) {
  btn.addEventListener("click", () => setMobileTab(btn.dataset.tab));
}

updateOrientButton();
setMobileTab("routes");
renderRecentRepos();

const initialHash = parseHashState(window.location.hash);
if (initialHash.repo) {
  els.urlInput.value = initialHash.repo;
  handleAnalyze(initialHash.repo, {
    initialRouteId: initialHash.route,
    initialStep: initialHash.step,
  });
} else {
  loadLocalAnalysis();
}
