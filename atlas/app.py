"""FastAPI web application serving the Atlas UI and analysis endpoints."""

from __future__ import annotations

import os
from pathlib import Path
import re

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from atlas import __version__
from atlas.export import repo_to_html_bundle, route_detail_to_html
from atlas.github import AtlasError, RepoNotFoundError
from atlas.models import (
    AnalysisSummary,
    RepoArchitecture,
    RepoDiagnosticsResponse,
    RepoFileContent,
    RepoFilesResponse,
    RepoOverview,
    RepoSchemasResponse,
    RouteComparison,
    RouteDetail,
    RouteSearchResponse,
    SymbolUsagesResponse,
)
from atlas.service import AnalysisService

STATIC_DIR = Path(__file__).parent / "static"


class AnalyzeRequest(BaseModel):
    """Payload accepted by POST /api/analyze."""

    url: str = Field(..., min_length=1, max_length=500)


def create_app(
    service: AnalysisService | None = None,
    local_dir: Path | None = None,
) -> FastAPI:
    """Build and configure the Atlas FastAPI application."""
    svc = service or AnalysisService()
    app = FastAPI(title="Atlas", version=__version__)

    target_dir = local_dir
    if target_dir is None:
        env_dir = os.environ.get("ATLAS_LOCAL_DIR")
        if env_dir:
            target_dir = Path(env_dir)

    local_summary: AnalysisSummary | None = (
        svc.analyze_local_directory(target_dir) if target_dir is not None else None
    )

    @app.exception_handler(AtlasError)
    async def handle_atlas_error(_request: Request, exc: AtlasError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "detail": exc.message},
        )

    @app.middleware("http")
    async def revalidate_static_assets(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/local", response_model=AnalysisSummary)
    async def local_analysis() -> AnalysisSummary:
        if local_summary is None:
            raise RepoNotFoundError("No local directory was loaded at startup.")
        return local_summary

    @app.post("/api/analyze", response_model=AnalysisSummary)
    async def analyze(payload: AnalyzeRequest) -> AnalysisSummary:
        return svc.analyze_github_url(payload.url)

    @app.get(
        "/api/analyses/{analysis_id}/routes/{route_id}",
        response_model=RouteDetail,
    )
    async def route_detail(analysis_id: str, route_id: str) -> RouteDetail:
        return svc.get_route_detail(analysis_id, route_id)

    @app.get(
        "/api/analyses/{analysis_id}/routes/{route_id}/report.html",
        response_class=HTMLResponse,
    )
    async def route_report_html(analysis_id: str, route_id: str) -> HTMLResponse:
        detail = svc.get_route_detail(analysis_id, route_id)
        cached = svc._cache.get(analysis_id)
        repo_meta = cached.summary.repo if cached is not None else None
        html_doc = route_detail_to_html(detail, repo_meta)
        raw_slug = f"{detail.route.method}_{detail.route.path}"
        slug = re.sub(r"[^A-Za-z0-9]+", "_", raw_slug).strip("_") or "route"
        return HTMLResponse(
            content=html_doc,
            headers={
                "Content-Disposition": f'attachment; filename="atlas_{slug}.html"'
            },
        )

    @app.get(
        "/api/analyses/{analysis_id}/search",
        response_model=RouteSearchResponse,
    )
    async def search_routes(analysis_id: str, q: str = "") -> RouteSearchResponse:
        return svc.search_routes(analysis_id, q)

    @app.get(
        "/api/analyses/{analysis_id}/overview",
        response_model=RepoOverview,
    )
    async def repo_overview(analysis_id: str) -> RepoOverview:
        return svc.get_overview(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/schemas",
        response_model=RepoSchemasResponse,
    )
    async def repo_schemas(analysis_id: str) -> RepoSchemasResponse:
        return svc.get_schemas(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/usages",
        response_model=SymbolUsagesResponse,
    )
    async def symbol_usages(
        analysis_id: str, symbol: str = ""
    ) -> SymbolUsagesResponse:
        return svc.find_symbol_usages(analysis_id, symbol)

    @app.get(
        "/api/analyses/{analysis_id}/architecture",
        response_model=RepoArchitecture,
    )
    async def repo_architecture(analysis_id: str) -> RepoArchitecture:
        return svc.get_architecture(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/compare",
        response_model=RouteComparison,
    )
    async def compare_routes(
        analysis_id: str, left: str, right: str
    ) -> RouteComparison:
        return svc.compare_routes(analysis_id, left, right)

    @app.get(
        "/api/analyses/{analysis_id}/diagnostics",
        response_model=RepoDiagnosticsResponse,
    )
    async def repo_diagnostics(analysis_id: str) -> RepoDiagnosticsResponse:
        return svc.get_diagnostics(analysis_id)

    @app.get("/api/analyses/{analysis_id}/openapi.json")
    async def repo_openapi(analysis_id: str, download: int = 0) -> JSONResponse:
        spec = svc.get_openapi_spec(analysis_id)
        headers: dict[str, str] = {}
        if download:
            cached = svc._cache.get(analysis_id)
            slug = (
                re.sub(r"[^A-Za-z0-9_-]+", "_", cached.summary.repo.repo).strip("_")
                if cached is not None
                else "atlas"
            )
            headers["Content-Disposition"] = (
                f'attachment; filename="{slug or "atlas"}_openapi.json"'
            )
        return JSONResponse(content=spec, headers=headers)

    @app.get(
        "/api/analyses/{analysis_id}/site.html",
        response_class=HTMLResponse,
    )
    async def repo_docs_site(analysis_id: str) -> HTMLResponse:
        cached = svc._cache.get(analysis_id)
        if cached is None:
            raise RepoNotFoundError(
                "Analysis session not found or expired. Re-analyze the repository URL."
            )
        details = [
            svc.get_route_detail(analysis_id, r.id) for r in cached.summary.routes
        ]
        overview = svc.get_overview(analysis_id)
        diagnostics = svc.get_diagnostics(analysis_id)
        html_doc = repo_to_html_bundle(cached.summary, details, overview, diagnostics)
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", cached.summary.repo.repo).strip("_") or "atlas"
        return HTMLResponse(
            content=html_doc,
            headers={
                "Content-Disposition": f'attachment; filename="{slug}_docs.html"'
            },
        )

    @app.get(
        "/api/analyses/{analysis_id}/files",
        response_model=RepoFilesResponse,
    )
    async def repo_files(analysis_id: str) -> RepoFilesResponse:
        return svc.list_files(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/file",
        response_model=RepoFileContent,
    )
    async def repo_file(analysis_id: str, path: str = "") -> RepoFileContent:
        return svc.get_file_content(analysis_id, path)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
