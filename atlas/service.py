"""In-memory orchestration and bounded LRU cache for analyzed repositories."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
import threading
from typing import Callable, TypeVar
import uuid

from atlas.analyzer import RepositoryAnalyzer
from atlas.diagnostics import run_diagnostics
from atlas.github import (
    MAX_PYTHON_FILES,
    MAX_SINGLE_FILE_BYTES,
    GitHubTarget,
    NoRoutesFoundError,
    RepoNotFoundError,
    RepoSnapshot,
    _is_excluded_path,
    decode_analysis_id,
    encode_analysis_id,
    fetch_public_repo,
    parse_github_url,
)
from atlas.lesson import build_lesson
from atlas.openapi_export import build_openapi_spec
from atlas.models import (
    AnalysisSummary,
    ArchitectureEdge,
    ArchitectureNode,
    DependencyUsage,
    RepoArchitecture,
    RepoDiagnosticsResponse,
    RepoFileContent,
    RepoFilesResponse,
    RepoFileSummary,
    RepoMetadata,
    RepoOverview,
    RepoSchemasResponse,
    RouteComparison,
    RouteDetail,
    RouteGraph,
    RouteSearchMatch,
    RouteSearchResponse,
    SourceLine,
    SymbolUsageItem,
    SymbolUsagesResponse,
)

_T = TypeVar("_T")


def _exclusive(method: Callable[..., _T]) -> Callable[..., _T]:
    """Make sure the analysis is loaded, then run one query at a time.

    Analyzers fill their caches lazily and are not safe to share between threads. Downloads
    happen before the lock is taken, so a slow one never blocks other visitors' queries.
    """

    @wraps(method)
    def wrapper(self: "AnalysisService", analysis_id: str, *args, **kwargs) -> _T:
        self.ensure_loaded(analysis_id)
        with self._lock:
            return method(self, analysis_id, *args, **kwargs)

    return wrapper


@dataclass
class CachedAnalysis:
    summary: AnalysisSummary
    analyzer: RepositoryAnalyzer
    route_graphs: dict[str, RouteGraph] = field(default_factory=dict)
    source_bytes: int = 0


class AnalysisService:
    """Runs repository intake, AST analysis, and route lesson generation."""

    def __init__(
        self,
        max_cached: int = 20,
        fetcher: Callable[[GitHubTarget], RepoSnapshot] | None = None,
        max_cached_bytes: int | None = None,
    ):
        self.max_cached = max_cached
        self.max_cached_bytes = max_cached_bytes
        self._lock = threading.RLock()
        self._restore_lock = threading.Lock()
        self.fetcher = fetcher or fetch_public_repo
        self._cache: OrderedDict[str, CachedAnalysis] = OrderedDict()

    def _store(self, cached: CachedAnalysis) -> None:
        aid = cached.summary.analysis_id
        self._cache[aid] = cached
        self._cache.move_to_end(aid)
        while len(self._cache) > self.max_cached:
            self._cache.popitem(last=False)

    def _make_room(self, incoming_bytes: int) -> None:
        """Drop old analyses before a new one is parsed, which is when memory peaks."""
        if self.max_cached_bytes is None:
            return
        room = self.max_cached_bytes - incoming_bytes
        while self._cache and sum(c.source_bytes for c in self._cache.values()) > room:
            self._cache.popitem(last=False)

    def is_loaded(self, analysis_id: str) -> bool:
        return analysis_id in self._cache

    def ensure_loaded(self, analysis_id: str) -> None:
        """Rebuild an analysis this process no longer has, or never had, from its ID."""
        if self.is_loaded(analysis_id):
            return
        target = decode_analysis_id(analysis_id)
        if target is None:
            return
        with self._restore_lock:
            if not self.is_loaded(analysis_id):
                self.analyze_snapshot(self.fetcher(target))

    def get(self, analysis_id: str) -> CachedAnalysis:
        cached = self._cache.get(analysis_id)
        if cached is None:
            raise RepoNotFoundError(
                "Analysis session not found or expired. Re-analyze the repository URL."
            )
        self._cache.move_to_end(analysis_id)
        return cached

    def analyze_snapshot(self, snapshot: RepoSnapshot) -> AnalysisSummary:
        if not snapshot.files:
            raise NoRoutesFoundError(
                "No Python files were found in this repository outside excluded test/build folders."
            )

        analysis_id = encode_analysis_id(snapshot) or uuid.uuid4().hex[:12]
        with self._lock:
            if analysis_id in self._cache:
                return self.get(analysis_id).summary
            source_bytes = sum(map(len, snapshot.files.values()))
            self._make_room(source_bytes)
            return self._analyze_snapshot(snapshot, analysis_id, source_bytes)

    def _analyze_snapshot(
        self, snapshot: RepoSnapshot, analysis_id: str, source_bytes: int
    ) -> AnalysisSummary:
        meta = RepoMetadata(
            owner=snapshot.owner,
            repo=snapshot.repo,
            ref=snapshot.ref,
            html_url=snapshot.html_url,
            source_type="github",
        )
        analyzer = RepositoryAnalyzer(snapshot.files, meta)
        analyzer.warnings = [*snapshot.warnings, *analyzer.warnings]

        summary = analyzer.build_summary(
            analysis_id=analysis_id,
            truncated_files=snapshot.truncated_files,
        )
        if not summary.routes:
            raise NoRoutesFoundError(
                f"No FastAPI, Flask, Django, or Starlette routes were detected across {summary.stats.files_parsed} Python file(s)."
            )

        self._store(
            CachedAnalysis(
                summary=summary,
                analyzer=analyzer,
                source_bytes=source_bytes,
            )
        )
        return summary

    def analyze_github_url(self, raw_url: str) -> AnalysisSummary:
        target = parse_github_url(raw_url)
        snapshot = self.fetcher(target)
        return self.analyze_snapshot(snapshot)

    def analyze_local_directory(
        self, root: Path, owner: str = "local", repo: str | None = None, ref: str = "local"
    ) -> AnalysisSummary:
        files: dict[str, str] = {}
        warnings: list[str] = []
        truncated = False
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            if _is_excluded_path(rel):
                continue
            if path.stat().st_size > MAX_SINGLE_FILE_BYTES:
                warnings.append(f"Skipped {rel}: file exceeds size limit.")
                continue
            if len(files) >= MAX_PYTHON_FILES:
                truncated = True
                warnings.append(f"Stopped after {MAX_PYTHON_FILES} Python files.")
                break
            files[rel] = path.read_text(encoding="utf-8", errors="replace")

        meta = RepoMetadata(
            owner=owner,
            repo=repo or root.name,
            ref=ref,
            html_url="",
            source_type="local",
        )
        analyzer = RepositoryAnalyzer(files, meta)
        analyzer.warnings = [*warnings, *analyzer.warnings]
        analysis_id = uuid.uuid4().hex[:12]
        summary = analyzer.build_summary(
            analysis_id=analysis_id, truncated_files=truncated
        )
        if not summary.routes:
            raise NoRoutesFoundError(
                "No FastAPI, Flask, Django, or Starlette routes were detected in directory."
            )
        self._store(CachedAnalysis(summary=summary, analyzer=analyzer))
        return summary

    def _get_or_build_graph(
        self, cached: CachedAnalysis, route_id: str
    ) -> RouteGraph:
        graph = cached.route_graphs.get(route_id)
        if graph is None:
            graph = cached.analyzer.build_route_graph(route_id)
            cached.route_graphs[route_id] = graph
        return graph

    @_exclusive
    def get_route_detail(self, analysis_id: str, route_id: str) -> RouteDetail:
        cached = self.get(analysis_id)

        entry = cached.analyzer.routes_by_id.get(route_id)
        if entry is None:
            raise RepoNotFoundError("Requested route was not found in this analysis.")

        graph = self._get_or_build_graph(cached, route_id)
        lesson = build_lesson(entry.summary, graph)
        params = cached.analyzer.extract_route_params(route_id)
        errors = cached.analyzer.extract_route_errors(route_id, graph)
        schemas = cached.analyzer.extract_route_schemas(route_id)
        return RouteDetail(
            route=entry.summary,
            graph=graph,
            lesson=lesson,
            params=params,
            errors=errors,
            schemas=schemas,
        )

    @_exclusive
    def search_routes(self, analysis_id: str, query: str) -> RouteSearchResponse:
        cached = self.get(analysis_id)

        cleaned = (query or "").strip()
        q = cleaned.lower()
        if not q:
            return RouteSearchResponse(
                query="",
                matches=[
                    RouteSearchMatch(route_id=r.id) for r in cached.summary.routes
                ],
            )

        matches: list[RouteSearchMatch] = []
        for route in cached.summary.routes:
            meta_fields = [
                route.path,
                route.method,
                route.handler_name,
                route.file,
                *route.tags,
            ]
            meta_matched = any(q in field.lower() for field in meta_fields if field)

            matched_symbols: list[str] = []
            graph = self._get_or_build_graph(cached, route.id)
            for node in graph.nodes:
                if node.kind == "route":
                    continue
                if (
                    q in node.label.lower()
                    or q in node.qualname.lower()
                    or (node.file and q in node.file.lower())
                ):
                    if node.label not in matched_symbols:
                        matched_symbols.append(node.label)

            if meta_matched or matched_symbols:
                matches.append(
                    RouteSearchMatch(
                        route_id=route.id,
                        matched_symbols=matched_symbols[:4],
                    )
                )

        return RouteSearchResponse(query=cleaned, matches=matches)

    @_exclusive
    def get_overview(self, analysis_id: str) -> RepoOverview:
        cached = self.get(analysis_id)

        method_counts: dict[str, int] = {}
        resolved_ids: set[str] = set()
        unresolved_ids: set[str] = set()
        dep_map: dict[str, dict[str, object]] = {}

        for route in cached.summary.routes:
            method_counts[route.method] = method_counts.get(route.method, 0) + 1
            graph = self._get_or_build_graph(cached, route.id)
            for node in graph.nodes:
                if node.resolved:
                    resolved_ids.add(node.id)
                else:
                    unresolved_ids.add(node.id)
                if node.kind == "dependency" and node.resolved:
                    entry = dep_map.get(node.qualname)
                    if entry is None:
                        dep_map[node.qualname] = {
                            "name": node.label,
                            "qualname": node.qualname,
                            "file": node.file,
                            "line": node.line,
                            "route_ids": [route.id],
                        }
                    else:
                        rids = entry["route_ids"]
                        assert isinstance(rids, list)
                        if route.id not in rids:
                            rids.append(route.id)

        top_deps = [
            DependencyUsage(
                name=str(item["name"]),
                qualname=str(item["qualname"]),
                file=item["file"] if isinstance(item["file"], str) else None,
                line=item["line"] if isinstance(item["line"], int) else None,
                route_count=len(item["route_ids"]),  # type: ignore[arg-type]
                route_ids=list(item["route_ids"]),  # type: ignore[arg-type]
            )
            for item in dep_map.values()
        ]
        top_deps.sort(key=lambda d: (-d.route_count, d.name.lower()))

        return RepoOverview(
            method_counts=dict(sorted(method_counts.items())),
            total_routes=len(cached.summary.routes),
            total_resolved_nodes=len(resolved_ids),
            total_unresolved_nodes=len(unresolved_ids),
            hooks_count=len(cached.summary.hooks),
            top_dependencies=top_deps[:12],
        )

    @_exclusive
    def get_schemas(self, analysis_id: str) -> RepoSchemasResponse:
        cached = self.get(analysis_id)
        ordered = sorted(
            cached.analyzer.schemas_by_qualname.values(),
            key=lambda s: (s.file, s.line, s.name.lower()),
        )
        return RepoSchemasResponse(schemas=ordered)

    @_exclusive
    def find_symbol_usages(
        self, analysis_id: str, symbol: str
    ) -> SymbolUsagesResponse:
        cached = self.get(analysis_id)

        cleaned = (symbol or "").strip()
        needle = cleaned.lower()
        if not needle:
            return SymbolUsagesResponse(symbol="", usages=[])

        usages: list[SymbolUsageItem] = []
        for route in cached.summary.routes:
            graph = self._get_or_build_graph(cached, route.id)
            matched_relation: str | None = None
            matched_file: str | None = None
            matched_line: int | None = None
            for node in graph.nodes:
                if node.kind == "route":
                    continue
                if (
                    node.qualname.lower() == needle
                    or node.label.lower() == needle
                ):
                    rel = "dependency" if node.kind == "dependency" else "call"
                    if matched_relation is None or (
                        matched_relation == "call" and rel == "dependency"
                    ):
                        matched_relation = rel
                        matched_file = node.file
                        matched_line = node.line
            if matched_relation is not None:
                usages.append(
                    SymbolUsageItem(
                        route_id=route.id,
                        method=route.method,
                        path=route.path,
                        handler_name=route.handler_name,
                        relation=matched_relation,  # type: ignore[arg-type]
                        file=matched_file,
                        line=matched_line,
                    )
                )

        return SymbolUsagesResponse(symbol=cleaned, usages=usages)

    @_exclusive
    def get_architecture(self, analysis_id: str) -> RepoArchitecture:
        cached = self.get(analysis_id)

        module_counts: dict[str, int] = {}
        target_info: dict[str, dict[str, object]] = {}
        edge_weights: dict[tuple[str, str], int] = {}

        for route in cached.summary.routes:
            mod_id = f"mod:{route.file}"
            module_counts[route.file] = module_counts.get(route.file, 0) + 1
            graph = self._get_or_build_graph(cached, route.id)
            seen_targets_for_route: set[str] = set()
            for node in graph.nodes:
                if not node.resolved or node.kind == "route":
                    continue
                target_kind = "dependency" if node.kind == "dependency" else "service"
                tid = f"sym:{node.qualname}"
                if tid in seen_targets_for_route:
                    continue
                seen_targets_for_route.add(tid)
                info = target_info.get(tid)
                if info is None:
                    target_info[tid] = {
                        "label": node.label,
                        "kind": target_kind,
                        "file": node.file,
                        "route_ids": {route.id},
                    }
                else:
                    rids = info["route_ids"]
                    assert isinstance(rids, set)
                    rids.add(route.id)
                    if target_kind == "dependency":
                        info["kind"] = "dependency"
                key = (mod_id, tid)
                edge_weights[key] = edge_weights.get(key, 0) + 1

        ranked_targets = sorted(
            target_info.items(),
            key=lambda kv: (
                0 if kv[1]["kind"] == "dependency" else 1,
                -len(kv[1]["route_ids"]),  # type: ignore[arg-type]
                str(kv[1]["label"]).lower(),
            ),
        )
        shared_deps_count = sum(
            1
            for _, info in ranked_targets
            if info["kind"] == "dependency" and len(info["route_ids"]) >= 2  # type: ignore[arg-type]
        )
        kept_targets = ranked_targets[:14]
        kept_target_ids = {tid for tid, _ in kept_targets}

        nodes: list[ArchitectureNode] = [
            ArchitectureNode(
                id=f"mod:{file_path}",
                label=file_path,
                kind="module",
                count=count,
                file=file_path,
            )
            for file_path, count in sorted(module_counts.items())
        ]
        for tid, info in kept_targets:
            nodes.append(
                ArchitectureNode(
                    id=tid,
                    label=str(info["label"]),
                    kind=str(info["kind"]),  # type: ignore[arg-type]
                    count=len(info["route_ids"]),  # type: ignore[arg-type]
                    file=info["file"] if isinstance(info["file"], str) else None,
                )
            )

        edges = [
            ArchitectureEdge(source=src, target=dst, weight=weight)
            for (src, dst), weight in sorted(edge_weights.items())
            if dst in kept_target_ids
        ]

        return RepoArchitecture(
            nodes=nodes,
            edges=edges,
            modules_count=len(module_counts),
            shared_deps_count=shared_deps_count,
        )

    @_exclusive
    def compare_routes(
        self, analysis_id: str, left_id: str, right_id: str
    ) -> RouteComparison:
        cached = self.get(analysis_id)

        left_entry = cached.analyzer.routes_by_id.get(left_id)
        right_entry = cached.analyzer.routes_by_id.get(right_id)
        if left_entry is None or right_entry is None:
            raise RepoNotFoundError("One or both routes were not found in this analysis.")

        left_graph = self._get_or_build_graph(cached, left_id)
        right_graph = self._get_or_build_graph(cached, right_id)

        left_deps = {
            n.label for n in left_graph.nodes if n.resolved and n.kind == "dependency"
        }
        right_deps = {
            n.label for n in right_graph.nodes if n.resolved and n.kind == "dependency"
        }
        left_calls = {
            n.label
            for n in left_graph.nodes
            if n.resolved and n.kind in ("function", "class")
        }
        right_calls = {
            n.label
            for n in right_graph.nodes
            if n.resolved and n.kind in ("function", "class")
        }
        left_params = {
            f"{p.name} ({p.source})"
            for p in cached.analyzer.extract_route_params(left_id)
        }
        right_params = {
            f"{p.name} ({p.source})"
            for p in cached.analyzer.extract_route_params(right_id)
        }

        return RouteComparison(
            left=left_entry.summary,
            right=right_entry.summary,
            shared_dependencies=sorted(left_deps & right_deps),
            left_only_dependencies=sorted(left_deps - right_deps),
            right_only_dependencies=sorted(right_deps - left_deps),
            shared_calls=sorted(left_calls & right_calls),
            left_only_calls=sorted(left_calls - right_calls),
            right_only_calls=sorted(right_calls - left_calls),
            shared_params=sorted(left_params & right_params),
            left_only_params=sorted(left_params - right_params),
            right_only_params=sorted(right_params - left_params),
        )

    @_exclusive
    def get_diagnostics(self, analysis_id: str) -> RepoDiagnosticsResponse:
        cached = self.get(analysis_id)
        graphs: dict[str, RouteGraph] = {}
        return_anns: dict[str, str | None] = {}
        params_map: dict[str, list] = {}
        kwargs_map: dict[str, bool] = {}
        dependency_params: dict[str, set[str] | None] = {}
        for route in cached.summary.routes:
            graphs[route.id] = self._get_or_build_graph(cached, route.id)
            dependency_params[route.id] = cached.analyzer.dependency_param_names(
                graphs[route.id]
            )
            params_map[route.id] = cached.analyzer.extract_route_params(route.id)
            entry = cached.analyzer.routes_by_id.get(route.id)
            return_anns[route.id] = (
                entry.handler.return_annotation if entry is not None else None
            )
            kwargs_map[route.id] = bool(
                entry is not None
                and (
                    entry.handler.node.args.kwarg is not None
                    # Class-based Django views read `self.kwargs` instead.
                    or (route.framework == "django" and entry.handler.class_qualname)
                )
            )
        return run_diagnostics(
            cached.summary.routes,
            graphs,
            return_anns,
            params_by_route_id=params_map,
            has_var_kwargs=kwargs_map,
            dependency_params=dependency_params,
            dependency_labels={
                route.id: cached.analyzer.direct_dependency_labels(route.id)
                for route in cached.summary.routes
            },
        )

    @_exclusive
    def get_openapi_spec(self, analysis_id: str) -> dict[str, object]:
        cached = self.get(analysis_id)
        details = [
            self.get_route_detail(analysis_id, r.id) for r in cached.summary.routes
        ]
        schemas = self.get_schemas(analysis_id).schemas
        return build_openapi_spec(cached.summary, details, schemas)

    @_exclusive
    def list_files(self, analysis_id: str) -> RepoFilesResponse:
        cached = self.get(analysis_id)
        route_counts: dict[str, int] = {}
        for r in cached.summary.routes:
            route_counts[r.file] = route_counts.get(r.file, 0) + 1
        items = [
            RepoFileSummary(
                path=rel,
                line_count=len(src.splitlines()),
                route_count=route_counts.get(rel, 0),
            )
            for rel, src in sorted(cached.analyzer.files.items())
        ]
        return RepoFilesResponse(files=items)

    @_exclusive
    def get_file_content(self, analysis_id: str, file_path: str) -> RepoFileContent:
        cached = self.get(analysis_id)
        # Look up strictly by exact in-memory repository key; reject traversal or missing files.
        cleaned = (file_path or "").replace("\\", "/").strip()
        if not cleaned or cleaned.startswith("/") or ".." in cleaned.split("/"):
            raise RepoNotFoundError("Requested file was not found in this analysis.")
        src = cached.analyzer.files.get(cleaned)
        if src is None:
            raise RepoNotFoundError("Requested file was not found in this analysis.")
        lines = [
            SourceLine(num=idx, text=text)
            for idx, text in enumerate(src.splitlines(), start=1)
        ]
        routes = [r for r in cached.summary.routes if r.file == cleaned]
        gh_url = (
            f"{cached.summary.repo.html_url}/blob/{cached.summary.repo.ref}/{cleaned}"
            if cached.summary.repo.source_type == "github"
            and cached.summary.repo.html_url
            else None
        )
        return RepoFileContent(
            path=cleaned,
            lines=lines,
            routes=routes,
            github_url=gh_url,
        )
