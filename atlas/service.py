"""In-memory orchestration and bounded LRU cache for analyzed repositories."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import uuid

from atlas.analyzer import RepositoryAnalyzer
from atlas.github import (
    MAX_PYTHON_FILES,
    MAX_SINGLE_FILE_BYTES,
    GitHubTarget,
    NoRoutesFoundError,
    RepoNotFoundError,
    RepoSnapshot,
    _is_excluded_path,
    fetch_public_repo,
    parse_github_url,
)
from atlas.lesson import build_lesson
from atlas.models import AnalysisSummary, RepoMetadata, RouteDetail


@dataclass
class CachedAnalysis:
    summary: AnalysisSummary
    analyzer: RepositoryAnalyzer


class AnalysisService:
    """Runs repository intake, AST analysis, and route lesson generation."""

    def __init__(
        self,
        max_cached: int = 20,
        fetcher: Callable[[GitHubTarget], RepoSnapshot] | None = None,
    ):
        self.max_cached = max_cached
        self.fetcher = fetcher or fetch_public_repo
        self._cache: OrderedDict[str, CachedAnalysis] = OrderedDict()

    def _store(self, cached: CachedAnalysis) -> None:
        aid = cached.summary.analysis_id
        self._cache[aid] = cached
        self._cache.move_to_end(aid)
        while len(self._cache) > self.max_cached:
            self._cache.popitem(last=False)

    def analyze_snapshot(self, snapshot: RepoSnapshot) -> AnalysisSummary:
        if not snapshot.files:
            raise NoRoutesFoundError(
                "No Python files were found in this repository outside excluded test/build folders."
            )

        meta = RepoMetadata(
            owner=snapshot.owner,
            repo=snapshot.repo,
            ref=snapshot.ref,
            html_url=snapshot.html_url,
            source_type="github",
        )
        analyzer = RepositoryAnalyzer(snapshot.files, meta)
        analyzer.warnings = [*snapshot.warnings, *analyzer.warnings]

        analysis_id = uuid.uuid4().hex[:12]
        summary = analyzer.build_summary(
            analysis_id=analysis_id,
            truncated_files=snapshot.truncated_files,
        )
        if not summary.routes:
            raise NoRoutesFoundError(
                f"No FastAPI routes were detected across {summary.stats.files_parsed} Python file(s)."
            )

        self._store(CachedAnalysis(summary=summary, analyzer=analyzer))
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
            raise NoRoutesFoundError("No FastAPI routes were detected in directory.")
        self._store(CachedAnalysis(summary=summary, analyzer=analyzer))
        return summary

    def get_route_detail(self, analysis_id: str, route_id: str) -> RouteDetail:
        cached = self._cache.get(analysis_id)
        if cached is None:
            raise RepoNotFoundError(
                "Analysis session not found or expired. Re-analyze the repository URL."
            )
        self._cache.move_to_end(analysis_id)

        entry = cached.analyzer.routes_by_id.get(route_id)
        if entry is None:
            raise RepoNotFoundError("Requested route was not found in this analysis.")

        graph = cached.analyzer.build_route_graph(route_id)
        lesson = build_lesson(entry.summary, graph)
        return RouteDetail(route=entry.summary, graph=graph, lesson=lesson)
