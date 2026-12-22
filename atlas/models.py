"""Pydantic data models shared across the analyzer, lesson builder, and HTTP API."""

from typing import Literal

from pydantic import BaseModel, Field


class SourceLine(BaseModel):
    """One line of repository source code."""

    num: int
    text: str


class SourceSnippet(BaseModel):
    """A contextual slice of source code highlighting a specific line."""

    file: str
    start_line: int
    highlight_line: int
    lines: list[SourceLine]
    github_url: str | None = None


class RepoMetadata(BaseModel):
    """Normalized metadata for the analyzed repository."""

    owner: str
    repo: str
    ref: str
    html_url: str
    source_type: Literal["github", "local"] = "github"


class AnalysisStats(BaseModel):
    """Counts recorded during repository intake and AST parsing."""

    files_total: int
    files_parsed: int
    files_skipped: int
    routes_found: int
    truncated_files: bool = False


class RouteSummary(BaseModel):
    """Summary of one discovered FastAPI route."""

    id: str
    method: str
    path: str
    local_path: str
    handler_name: str
    file: str
    line: int
    decorator_line: int
    tags: list[str] = Field(default_factory=list)
    summary: str | None = None
    response_model: str | None = None
    response_class: str | None = None
    status_code: str | None = None
    deprecated: bool = False
    is_async: bool = False
    framework: Literal["fastapi", "flask", "django", "starlette"] = "fastapi"
    github_url: str | None = None
    prefix_chain: list[str] = Field(default_factory=list)


class GraphNode(BaseModel):
    """A node in a route's dependency and call graph."""

    id: str
    label: str
    qualname: str
    kind: Literal["route", "dependency", "function", "class", "unresolved"]
    resolved: bool
    depth: int
    file: str | None = None
    line: int | None = None
    end_line: int | None = None
    is_async: bool = False
    is_generator: bool = False
    reason: str | None = None
    github_url: str | None = None
    snippet: SourceSnippet | None = None


class GraphEdge(BaseModel):
    """A directed dependency or call edge backed by source line evidence."""

    id: str
    source: str
    target: str
    kind: Literal["depends", "call", "unresolved_depends", "unresolved_call"]
    resolved: bool
    file: str
    line: int
    lines: list[int] = Field(default_factory=list)
    code: str
    label: str
    github_url: str | None = None
    snippet: SourceSnippet | None = None


class RouteGraph(BaseModel):
    """Bounded graph of dependencies and calls starting from a single route."""

    route_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool = False
    truncation_note: str | None = None


class LessonStep(BaseModel):
    """One deterministic walkthrough step derived from a route graph."""

    index: int
    title: str
    kind: Literal["entry", "dependency", "call", "unresolved"]
    summary: str
    node_id: str
    edge_id: str | None = None
    file: str | None = None
    line: int | None = None
    github_url: str | None = None
    call_snippet: SourceSnippet | None = None
    target_snippet: SourceSnippet | None = None
    unresolved_reason: str | None = None


class RouteParam(BaseModel):
    """Parameter extracted from a FastAPI route handler signature."""

    name: str
    annotation: str | None = None
    source: Literal[
        "path",
        "query",
        "header",
        "cookie",
        "body",
        "form",
        "file",
        "depends",
        "body_or_query",
    ]
    default: str | None = None


class RaisedError(BaseModel):
    """An HTTPException or WebSocketException raised within a route call graph."""

    status_code: str
    detail: str | None = None
    file: str
    line: int
    in_symbol: str
    github_url: str | None = None
    snippet: SourceSnippet | None = None


class SchemaField(BaseModel):
    """One field declared on a Pydantic, SQLModel, TypedDict, or dataclass schema."""

    name: str
    annotation: str | None = None
    default: str | None = None
    required: bool = True


class SchemaModel(BaseModel):
    """Indexed request/response schema definition discovered in repository source."""

    name: str
    qualname: str
    kind: Literal["pydantic", "sqlmodel", "dataclass", "typeddict", "drf"]
    bases: list[str] = Field(default_factory=list)
    fields: list[SchemaField] = Field(default_factory=list)
    file: str
    line: int
    github_url: str | None = None


class RouteDetail(BaseModel):
    """Full payload returned when a user selects a route."""

    route: RouteSummary
    graph: RouteGraph
    lesson: list[LessonStep]
    params: list[RouteParam] = Field(default_factory=list)
    errors: list[RaisedError] = Field(default_factory=list)
    schemas: list[SchemaModel] = Field(default_factory=list)


class AppHook(BaseModel):
    """App-level middleware, exception handler, or lifespan hook."""

    kind: Literal["middleware", "exception_handler", "lifespan"]
    name: str
    target: str | None = None
    file: str
    line: int
    github_url: str | None = None


class AnalysisSummary(BaseModel):
    """Top-level analysis response listing detected FastAPI routes."""

    analysis_id: str
    repo: RepoMetadata
    stats: AnalysisStats
    frameworks: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    hooks: list[AppHook] = Field(default_factory=list)
    routes: list[RouteSummary]


class RouteSearchMatch(BaseModel):
    """Matching route and any matching dependency or called symbol labels."""

    route_id: str
    matched_symbols: list[str] = Field(default_factory=list)


class RouteSearchResponse(BaseModel):
    """Response payload for searching routes and called symbols."""

    query: str
    matches: list[RouteSearchMatch] = Field(default_factory=list)


class DependencyUsage(BaseModel):
    """A resolved dependency shared across one or more routes."""

    name: str
    qualname: str
    file: str | None = None
    line: int | None = None
    route_count: int
    route_ids: list[str] = Field(default_factory=list)


class RepoOverview(BaseModel):
    """Aggregate route, coverage, hook, and dependency summary for an analysis."""

    method_counts: dict[str, int] = Field(default_factory=dict)
    total_routes: int = 0
    total_resolved_nodes: int = 0
    total_unresolved_nodes: int = 0
    hooks_count: int = 0
    top_dependencies: list[DependencyUsage] = Field(default_factory=list)


class RepoSchemasResponse(BaseModel):
    """All indexed schema models discovered in an analyzed repository."""

    schemas: list[SchemaModel] = Field(default_factory=list)


class SymbolUsageItem(BaseModel):
    """One route referencing a given symbol as a dependency or call."""

    route_id: str
    method: str
    path: str
    handler_name: str
    relation: Literal["dependency", "call"]
    file: str | None = None
    line: int | None = None


class SymbolUsagesResponse(BaseModel):
    """Reverse lookup of routes using a given symbol."""

    symbol: str
    usages: list[SymbolUsageItem] = Field(default_factory=list)


class ArchitectureNode(BaseModel):
    """A router module or shared dependency/service node in the repo topology."""

    id: str
    label: str
    kind: Literal["module", "dependency", "service"]
    count: int = 0
    file: str | None = None


class ArchitectureEdge(BaseModel):
    """Weighted link from a router module to a shared dependency or service."""

    source: str
    target: str
    weight: int = 1


class RepoArchitecture(BaseModel):
    """Cross-route module-to-dependency topology summary for an analysis."""

    nodes: list[ArchitectureNode] = Field(default_factory=list)
    edges: list[ArchitectureEdge] = Field(default_factory=list)
    modules_count: int = 0
    shared_deps_count: int = 0


class RouteComparison(BaseModel):
    """Side-by-side comparison of dependencies, calls, and parameters between two routes."""

    left: RouteSummary
    right: RouteSummary
    shared_dependencies: list[str] = Field(default_factory=list)
    left_only_dependencies: list[str] = Field(default_factory=list)
    right_only_dependencies: list[str] = Field(default_factory=list)
    shared_calls: list[str] = Field(default_factory=list)
    left_only_calls: list[str] = Field(default_factory=list)
    right_only_calls: list[str] = Field(default_factory=list)
    shared_params: list[str] = Field(default_factory=list)
    left_only_params: list[str] = Field(default_factory=list)
    right_only_params: list[str] = Field(default_factory=list)


class DiagnosticItem(BaseModel):
    """One deterministic static check finding for a route or repository."""

    severity: Literal["error", "warning", "info"]
    code: str
    message: str
    route_id: str | None = None
    method: str | None = None
    path: str | None = None
    file: str
    line: int
    github_url: str | None = None


class RepoDiagnosticsResponse(BaseModel):
    """Aggregated static diagnostic findings for an analyzed repository."""

    total: int = 0
    counts: dict[str, int] = Field(default_factory=dict)
    items: list[DiagnosticItem] = Field(default_factory=list)


class RepoFileSummary(BaseModel):
    """Summary entry for one parsed Python file in an analyzed repository."""

    path: str
    line_count: int
    route_count: int = 0


class RepoFilesResponse(BaseModel):
    """List of all parsed Python files stored in memory for an analysis."""

    files: list[RepoFileSummary] = Field(default_factory=list)


class RepoFileContent(BaseModel):
    """Read-only full source content for one analyzed repository file."""

    path: str
    lines: list[SourceLine] = Field(default_factory=list)
    routes: list[RouteSummary] = Field(default_factory=list)
    github_url: str | None = None


class RouteDiffChange(BaseModel):
    """Field-level diff for one route present in both snapshots."""

    key: str
    method: str
    path: str
    added_deps: list[str] = Field(default_factory=list)
    removed_deps: list[str] = Field(default_factory=list)
    added_calls: list[str] = Field(default_factory=list)
    removed_calls: list[str] = Field(default_factory=list)
    added_params: list[str] = Field(default_factory=list)
    removed_params: list[str] = Field(default_factory=list)
    added_errors: list[str] = Field(default_factory=list)
    removed_errors: list[str] = Field(default_factory=list)
    status_changed: str | None = None
    response_model_changed: str | None = None
    deprecated_changed: str | None = None


class SchemaDiffChange(BaseModel):
    """Field-level diff for one schema present in both snapshots."""

    name: str
    added_fields: list[str] = Field(default_factory=list)
    removed_fields: list[str] = Field(default_factory=list)


class AnalysisDiff(BaseModel):
    """Static comparison between two Atlas analysis snapshots."""

    before_label: str
    after_label: str
    added_routes: list[str] = Field(default_factory=list)
    removed_routes: list[str] = Field(default_factory=list)
    changed_routes: list[RouteDiffChange] = Field(default_factory=list)
    added_schemas: list[str] = Field(default_factory=list)
    removed_schemas: list[str] = Field(default_factory=list)
    changed_schemas: list[SchemaDiffChange] = Field(default_factory=list)
    before_coverage_pct: float = 0.0
    after_coverage_pct: float = 0.0
    coverage_delta_pct: float = 0.0
