"""FastAPI web application serving the Atlas UI and analysis endpoints."""

from __future__ import annotations

import os
from pathlib import Path
import re

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from atlas import __version__
from atlas.export import repo_to_html_bundle, route_detail_to_html
from atlas.github import (
    HOSTED_LIMITS,
    AtlasError,
    RepoNotFoundError,
    fetch_public_repo,
)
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
from atlas.ratelimit import RateLimiter, client_address
from atlas.service import AnalysisService

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
}

STATIC_DIR = Path(__file__).parent / "static"


class AnalyzeRequest(BaseModel):
    """Payload accepted by POST /api/analyze."""

    url: str = Field(..., min_length=1, max_length=500)


def hosted_service() -> AnalysisService:
    return AnalysisService(
        fetcher=lambda target: fetch_public_repo(target, token="", limits=HOSTED_LIMITS),
        max_cached_bytes=20_000_000,
    )


def create_app(
    service: AnalysisService | None = None,
    local_dir: Path | None = None,
    hosted: bool = False,
) -> FastAPI:
    """Build and configure the Atlas FastAPI application.

    `hosted` is for a server strangers can reach: smaller limits, a rate limit, no GitHub
    token (it could expose the owner's private repositories) and no local directory.
    """
    svc = service or (hosted_service() if hosted else AnalysisService())
    app = FastAPI(
        title="Atlas",
        version=__version__,
        docs_url=None if hosted else "/docs",
        redoc_url=None if hosted else "/redoc",
    )
    limiter = RateLimiter(limit=30, window_seconds=600) if hosted else None

    target_dir = local_dir
    if target_dir is None and not hosted:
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

    # A large repository's docs page is several megabytes of repetitive HTML.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    def needs_download(request: Request) -> bool:
        if request.url.path == "/api/analyze":
            return True
        found = re.match(r"/api/analyses/([^/]+)", request.url.path)
        return found is not None and not svc.is_loaded(found.group(1))

    @app.middleware("http")
    async def guard_and_label_responses(request: Request, call_next):
        if limiter is not None and needs_download(request):
            if not limiter.allow(client_address(request)):
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "600"},
                    content={
                        "code": "too_many_requests",
                        "detail": "Too many analyses from your address. Try again in ten minutes.",
                    },
                )
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if request.url.path not in ("/docs", "/redoc"):
            response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/local", response_model=AnalysisSummary)
    def local_analysis() -> AnalysisSummary:
        if local_summary is None:
            raise RepoNotFoundError("No local directory was loaded at startup.")
        return local_summary

    @app.post("/api/analyze", response_model=AnalysisSummary)
    def analyze(payload: AnalyzeRequest) -> AnalysisSummary:
        return svc.analyze_github_url(payload.url)

    @app.get(
        "/api/analyses/{analysis_id}/routes/{route_id}",
        response_model=RouteDetail,
    )
    def route_detail(analysis_id: str, route_id: str) -> RouteDetail:
        return svc.get_route_detail(analysis_id, route_id)

    @app.get(
        "/api/analyses/{analysis_id}/routes/{route_id}/report.html",
        response_class=HTMLResponse,
    )
    def route_report_html(analysis_id: str, route_id: str) -> HTMLResponse:
        detail = svc.get_route_detail(analysis_id, route_id)
        repo_meta = svc.get(analysis_id).summary.repo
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
    def search_routes(analysis_id: str, q: str = "") -> RouteSearchResponse:
        return svc.search_routes(analysis_id, q)

    @app.get(
        "/api/analyses/{analysis_id}/overview",
        response_model=RepoOverview,
    )
    def repo_overview(analysis_id: str) -> RepoOverview:
        return svc.get_overview(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/schemas",
        response_model=RepoSchemasResponse,
    )
    def repo_schemas(analysis_id: str) -> RepoSchemasResponse:
        return svc.get_schemas(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/usages",
        response_model=SymbolUsagesResponse,
    )
    def symbol_usages(
        analysis_id: str, symbol: str = ""
    ) -> SymbolUsagesResponse:
        return svc.find_symbol_usages(analysis_id, symbol)

    @app.get(
        "/api/analyses/{analysis_id}/architecture",
        response_model=RepoArchitecture,
    )
    def repo_architecture(analysis_id: str) -> RepoArchitecture:
        return svc.get_architecture(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/compare",
        response_model=RouteComparison,
    )
    def compare_routes(
        analysis_id: str, left: str, right: str
    ) -> RouteComparison:
        return svc.compare_routes(analysis_id, left, right)

    @app.get(
        "/api/analyses/{analysis_id}/diagnostics",
        response_model=RepoDiagnosticsResponse,
    )
    def repo_diagnostics(analysis_id: str) -> RepoDiagnosticsResponse:
        return svc.get_diagnostics(analysis_id)

    @app.get("/api/analyses/{analysis_id}/openapi.json")
    def repo_openapi(analysis_id: str, download: int = 0) -> JSONResponse:
        spec = svc.get_openapi_spec(analysis_id)
        headers: dict[str, str] = {}
        if download:
            repo_name = svc.get(analysis_id).summary.repo.repo
            slug = re.sub(r"[^A-Za-z0-9_-]+", "_", repo_name).strip("_")
            headers["Content-Disposition"] = (
                f'attachment; filename="{slug or "atlas"}_openapi.json"'
            )
        return JSONResponse(content=spec, headers=headers)

    @app.get(
        "/api/analyses/{analysis_id}/site.html",
        response_class=HTMLResponse,
    )
    def repo_docs_site(analysis_id: str) -> HTMLResponse:
        svc.ensure_loaded(analysis_id)
        cached = svc.get(analysis_id)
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
    def repo_files(analysis_id: str) -> RepoFilesResponse:
        return svc.list_files(analysis_id)

    @app.get(
        "/api/analyses/{analysis_id}/file",
        response_model=RepoFileContent,
    )
    def repo_file(analysis_id: str, path: str = "") -> RepoFileContent:
        return svc.get_file_content(analysis_id, path)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()
