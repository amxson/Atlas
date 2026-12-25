"""API integration tests using FastAPI TestClient and mocked GitHub transport."""

import io
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest

from atlas.app import create_app
from atlas.github import (
    RepoNotFoundError,
    RepoTooLargeError,
    UpstreamTimeoutError,
    fetch_public_repo,
)
from atlas.service import AnalysisService

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "bookstore_api"


def _fixture_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(FIXTURE_DIR.rglob("*.py")):
            rel = path.relative_to(FIXTURE_DIR).as_posix()
            zf.writestr(f"bookstore-main/{rel}", path.read_text(encoding="utf-8"))
    return buf.getvalue()


def test_health_and_static_assets():
    app = create_app(AnalysisService())
    client = TestClient(app)

    assert client.get("/api/health").json() == {"status": "ok"}

    home = client.get("/")
    assert home.status_code == 200
    assert "Atlas" in home.text

    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/export.js").status_code == 200
    assert client.get("/static/graph.js").status_code == 200
    assert client.get("/static/layout.js").status_code == 200
    assert client.get("/static/navigation.js").status_code == 200
    assert client.get("/static/styles.css").status_code == 200


def test_analyze_and_route_detail_flow():
    zip_bytes = _fixture_zip_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        return httpx.Response(200, content=zip_bytes)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    service = AnalysisService(
        fetcher=lambda target: fetch_public_repo(target, client=http_client)
    )
    app = create_app(service)
    client = TestClient(app)

    res = client.post(
        "/api/analyze", json={"url": "https://github.com/example/bookstore"}
    )
    assert res.status_code == 200
    data = res.json()
    assert data["stats"]["routes_found"] == 7

    get_book = next(
        r for r in data["routes"] if r["path"] == "/api/v1/books/{book_id}"
    )
    detail_res = client.get(
        f"/api/analyses/{data['analysis_id']}/routes/{get_book['id']}"
    )
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert len(detail["graph"]["nodes"]) >= 6
    assert len(detail["graph"]["edges"]) >= 5
    assert len(detail["lesson"]) >= 5
    assert any(not n["resolved"] for n in detail["graph"]["nodes"])
    param_sources = {p["name"]: p["source"] for p in detail["params"]}
    assert param_sources["book_id"] == "path"
    assert param_sources["db"] == "depends"
    assert param_sources["key"] == "depends"
    assert any("404" in err["status_code"] for err in detail["errors"])


def test_api_error_responses():
    def failing_fetcher(target):
        if target.repo == "missing":
            raise RepoNotFoundError("Repository not found or private.")
        if target.repo == "timeout":
            raise UpstreamTimeoutError("Timed out contacting GitHub.")
        if target.repo == "huge":
            raise RepoTooLargeError("Archive exceeds 15 MB limit.")
        raise AssertionError("unexpected")

    app = create_app(AnalysisService(fetcher=failing_fetcher))
    client = TestClient(app)

    bad = client.post("/api/analyze", json={"url": "https://gitlab.com/a/b"})
    assert bad.status_code == 400
    assert bad.json()["code"] == "invalid_github_url"

    missing = client.post("/api/analyze", json={"url": "https://github.com/a/missing"})
    assert missing.status_code == 404

    timed = client.post("/api/analyze", json={"url": "https://github.com/a/timeout"})
    assert timed.status_code == 504

    huge = client.post("/api/analyze", json={"url": "https://github.com/a/huge"})
    assert huge.status_code == 413

    unknown_analysis = client.get("/api/analyses/nope/routes/nope")
    assert unknown_analysis.status_code == 404


def test_local_directory_endpoint_and_cli_parser():
    from atlas.__main__ import build_parser

    default_client = TestClient(create_app(AnalysisService()))
    assert default_client.get("/api/local").status_code == 404

    local_app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    local_client = TestClient(local_app)
    local_res = local_client.get("/api/local")
    assert local_res.status_code == 200
    payload = local_res.json()
    assert payload["repo"]["source_type"] == "local"
    assert payload["stats"]["routes_found"] == 7

    first_route = payload["routes"][0]
    detail_res = local_client.get(
        f"/api/analyses/{payload['analysis_id']}/routes/{first_route['id']}"
    )
    assert detail_res.status_code == 200
    assert detail_res.json()["graph"]["nodes"]

    args = build_parser().parse_args(["--dir", str(FIXTURE_DIR), "--port", "9001"])
    assert args.dir == FIXTURE_DIR
    assert args.port == 9001


def test_search_routes_by_dependency_and_called_symbol():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)

    local_payload = client.get("/api/local").json()
    aid = local_payload["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/search", params={"q": "add_book"})
    assert res.status_code == 200
    data = res.json()
    assert data["query"] == "add_book"
    assert len(data["matches"]) >= 1
    assert any(
        any("add_book" in sym for sym in match["matched_symbols"])
        for match in data["matches"]
    )

    dep_res = client.get(f"/api/analyses/{aid}/search", params={"q": "get_db"})
    assert dep_res.status_code == 200
    assert any(
        "get_db" in match["matched_symbols"] for match in dep_res.json()["matches"]
    )

    miss = client.get(
        f"/api/analyses/{aid}/search", params={"q": "nonexistent_symbol_xyz"}
    )
    assert miss.status_code == 200
    assert miss.json()["matches"] == []

    missing_aid = client.get("/api/analyses/nope/search", params={"q": "get_db"})
    assert missing_aid.status_code == 404


def test_cli_list_routes_and_export_mermaid(capsys):
    from atlas.__main__ import main

    with pytest.raises(SystemExit) as missing_dir_exc:
        main(["--list-routes"])
    assert missing_dir_exc.value.code == 2

    main(["--dir", str(FIXTURE_DIR), "--list-routes"])
    list_out = capsys.readouterr().out
    assert "/api/v1/books/{book_id}" in list_out
    assert "GET" in list_out

    main(["--dir", str(FIXTURE_DIR), "--export-mermaid", "/api/v1/books/{book_id}"])
    mermaid_out = capsys.readouterr().out
    assert "flowchart LR" in mermaid_out
    assert "GET /api/v1/books/{book_id}" in mermaid_out
    assert "classDef routeNode" in mermaid_out

    with pytest.raises(SystemExit) as no_match_exc:
        main(["--dir", str(FIXTURE_DIR), "--export-mermaid", "/does/not/exist"])
    assert no_match_exc.value.code == 1


def test_repo_overview_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)

    local_payload = client.get("/api/local").json()
    aid = local_payload["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/overview")
    assert res.status_code == 200
    data = res.json()
    assert data["total_routes"] == 7
    assert data["method_counts"]["GET"] >= 4
    assert data["total_resolved_nodes"] > 0
    assert data["total_unresolved_nodes"] > 0
    assert any(d["name"] == "get_db" for d in data["top_dependencies"])
    assert data["top_dependencies"][0]["route_count"] >= 2

    missing = client.get("/api/analyses/nope/overview")
    assert missing.status_code == 404


def test_cli_overview_and_export_json(capsys):
    import json
    from atlas.__main__ import main

    with pytest.raises(SystemExit) as missing_exc:
        main(["--overview"])
    assert missing_exc.value.code == 2

    main(["--dir", str(FIXTURE_DIR), "--overview"])
    overview_out = capsys.readouterr().out
    assert "Routes: 7" in overview_out
    assert "Shared dependencies:" in overview_out
    assert "get_db" in overview_out

    main(["--dir", str(FIXTURE_DIR), "--export-json", "/api/v1/books/{book_id}"])
    json_out = capsys.readouterr().out
    parsed = json.loads(json_out)
    assert parsed["route"]["path"] == "/api/v1/books/{book_id}"
    assert parsed["params"]
    assert parsed["graph"]["nodes"]


def test_route_and_repo_schemas_endpoint():
    from atlas.github import RepoSnapshot

    snapshot = RepoSnapshot(
        owner="example",
        repo="schemas-demo",
        ref="main",
        html_url="https://github.com/example/schemas-demo",
        files={
            "models.py": """
from pydantic import BaseModel


class CreateNote(BaseModel):
    title: str
    body: str = ""


class NoteOut(BaseModel):
    id: int
    title: str


class UnusedModel(BaseModel):
    flag: bool = False
""",
            "main.py": """
from typing import Optional
from fastapi import FastAPI
from models import CreateNote, NoteOut

app = FastAPI()


@app.post("/notes", response_model=list[NoteOut])
def create_note(payload: Optional[CreateNote] = None):
    return []
""",
        },
        warnings=[],
    )
    service = AnalysisService()
    summary = service.analyze_snapshot(snapshot)
    app = create_app(service)
    client = TestClient(app)

    all_res = client.get(f"/api/analyses/{summary.analysis_id}/schemas")
    assert all_res.status_code == 200
    all_names = {s["name"] for s in all_res.json()["schemas"]}
    assert all_names == {"CreateNote", "NoteOut", "UnusedModel"}

    route_id = summary.routes[0].id
    detail_res = client.get(f"/api/analyses/{summary.analysis_id}/routes/{route_id}")
    assert detail_res.status_code == 200
    matched = {s["name"] for s in detail_res.json()["schemas"]}
    assert matched == {"CreateNote", "NoteOut"}

    missing = client.get("/api/analyses/nope/schemas")
    assert missing.status_code == 404


def test_cli_list_schemas_and_export_markdown(tmp_path, capsys):
    from atlas.__main__ import main

    (tmp_path / "main.py").write_text(
        """
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()


class NoteIn(BaseModel):
    title: str
    archived: bool = False


@app.post("/notes")
def create_note(note: NoteIn):
    if not note.title:
        raise HTTPException(400, detail="Title required")
    return note
""",
        encoding="utf-8",
    )

    with pytest.raises(SystemExit) as missing_exc:
        main(["--list-schemas"])
    assert missing_exc.value.code == 2

    main(["--dir", str(tmp_path), "--list-schemas"])
    schemas_out = capsys.readouterr().out
    assert "NoteIn (pydantic, 2 fields)" in schemas_out

    main(["--dir", str(tmp_path), "--export-markdown", "POST /notes"])
    md_out = capsys.readouterr().out
    assert "## POST /notes" in md_out
    assert "### Raised HTTP Errors" in md_out
    assert "Title required" in md_out
    assert "### Schemas" in md_out
    assert "**NoteIn**" in md_out
    assert "```mermaid" in md_out


def test_symbol_usages_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    aid = client.get("/api/local").json()["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/usages", params={"symbol": "get_db"})
    assert res.status_code == 200
    payload = res.json()
    assert payload["symbol"] == "get_db"
    assert len(payload["usages"]) >= 2
    assert all(u["relation"] == "dependency" for u in payload["usages"])

    miss = client.get(
        f"/api/analyses/{aid}/usages", params={"symbol": "missing_symbol_xyz"}
    )
    assert miss.status_code == 200
    assert miss.json()["usages"] == []

    missing_aid = client.get("/api/analyses/nope/usages", params={"symbol": "get_db"})
    assert missing_aid.status_code == 404


def test_repo_architecture_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    aid = client.get("/api/local").json()["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/architecture")
    assert res.status_code == 200
    data = res.json()
    assert data["modules_count"] >= 1
    assert data["shared_deps_count"] >= 1
    node_kinds = {n["kind"] for n in data["nodes"]}
    assert "module" in node_kinds
    assert "dependency" in node_kinds
    assert data["edges"]
    assert all(e["weight"] >= 1 for e in data["edges"])

    missing = client.get("/api/analyses/nope/architecture")
    assert missing.status_code == 404


def test_route_compare_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]
    routes = local["routes"]
    left = next(r for r in routes if r["path"] == "/api/v1/books/{book_id}")
    right = next(r for r in routes if r["method"] == "POST")

    res = client.get(
        f"/api/analyses/{aid}/compare",
        params={"left": left["id"], "right": right["id"]},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["left"]["id"] == left["id"]
    assert data["right"]["id"] == right["id"]
    assert "get_db" in data["shared_dependencies"]
    assert "book_id (path)" in data["left_only_params"]

    missing_route = client.get(
        f"/api/analyses/{aid}/compare",
        params={"left": left["id"], "right": "bad-route"},
    )
    assert missing_route.status_code == 404


def test_cli_architecture_and_usages(capsys):
    from atlas.__main__ import main

    with pytest.raises(SystemExit) as missing_exc:
        main(["--architecture"])
    assert missing_exc.value.code == 2

    main(["--dir", str(FIXTURE_DIR), "--architecture"])
    arch_out = capsys.readouterr().out
    assert "Modules:" in arch_out
    assert "get_db" in arch_out
    assert "->" in arch_out

    main(["--dir", str(FIXTURE_DIR), "--usages", "get_db"])
    usages_out = capsys.readouterr().out
    assert "[dependency]" in usages_out
    assert "/api/v1/books/{book_id}" in usages_out


def test_route_detail_to_html_escapes_and_includes_sections():
    from atlas.export import route_detail_to_html

    svc = AnalysisService()
    summary = svc.analyze_local_directory(FIXTURE_DIR)
    get_book = next(r for r in summary.routes if r.path == "/api/v1/books/{book_id}")
    detail = svc.get_route_detail(summary.analysis_id, get_book.id)
    detail.route.summary = "Load <script>alert(1)</script> book"

    doc = route_detail_to_html(detail, summary.repo)
    assert "<!DOCTYPE html>" in doc
    assert "GET /api/v1/books/{book_id}" in doc
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in doc
    assert "<h2>Parameters</h2>" in doc
    assert "<h2>Call Graph (Mermaid)</h2>" in doc
    assert "<h2>Walkthrough</h2>" in doc
    assert "https://" not in doc and "http://" not in doc


def test_django_fixture_html_report_and_framework_badge():
    from pathlib import Path
    from atlas.export import route_detail_to_html

    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    svc = AnalysisService()
    summary = svc.analyze_local_directory(django_dir)
    assert summary.frameworks == ["django"]
    detail_route = next(
        r for r in summary.routes if r.handler_name == "TaskDetailView.get"
    )
    detail = svc.get_route_detail(summary.analysis_id, detail_route.id)
    doc = route_detail_to_html(detail, summary.repo)
    assert "fw-django" in doc
    assert "DJANGO" in doc
    assert "TaskSerializer" in doc
    assert "DRF" in doc


def test_starlette_fixture_html_report_and_framework_badge():
    from atlas.export import route_detail_to_html

    st_dir = Path(__file__).parent / "fixtures" / "starlette_api"
    svc = AnalysisService()
    summary = svc.analyze_local_directory(st_dir)
    assert summary.frameworks == ["starlette"]
    item_route = next(
        r for r in summary.routes if r.path == "/api/v1/items/{item_id:int}"
    )
    detail = svc.get_route_detail(summary.analysis_id, item_route.id)
    doc = route_detail_to_html(detail, summary.repo)
    assert "fw-starlette" in doc
    assert "STARLETTE" in doc


def test_graph_to_dot_and_cli_export_dot(tmp_path):
    from atlas.__main__ import main
    from atlas.export import graph_to_dot

    svc = AnalysisService()
    summary = svc.analyze_local_directory(FIXTURE_DIR)
    get_book = next(r for r in summary.routes if r.path == "/api/v1/books/{book_id}")
    detail = svc.get_route_detail(summary.analysis_id, get_book.id)

    dot = graph_to_dot(detail.route, detail.graph)
    assert "digraph AtlasRoute" in dot
    assert "GET /api/v1/books/{book_id}" in dot
    assert "->" in dot
    assert "dashed" in dot

    out_dot = tmp_path / "route.dot"
    main(
        [
            "--dir",
            str(FIXTURE_DIR),
            "--export-dot",
            "/api/v1/books/{book_id}",
            "--out",
            str(out_dot),
        ]
    )
    assert out_dot.exists()
    assert "digraph AtlasRoute" in out_dot.read_text(encoding="utf-8")


def test_repo_diagnostics_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/diagnostics")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == len(body["items"])
    assert set(body["counts"].keys()) >= {"error", "warning", "info"}
    assert body["total"] >= 1

    missing = client.get("/api/analyses/nope/diagnostics")
    assert missing.status_code == 404


def test_repo_openapi_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/openapi.json")
    assert res.status_code == 200
    spec = res.json()
    assert spec["openapi"] == "3.1.0"
    assert "/api/v1/books/{book_id}" in spec["paths"]
    assert "content-disposition" not in res.headers

    dl = client.get(f"/api/analyses/{aid}/openapi.json?download=1")
    assert dl.status_code == 200
    assert "attachment;" in dl.headers.get("content-disposition", "")

    missing = client.get("/api/analyses/nope/openapi.json")
    assert missing.status_code == 404


def test_cli_diagnostics_and_export_openapi(tmp_path, capsys):
    import json
    from atlas.__main__ import main

    main(["--dir", str(FIXTURE_DIR), "--diagnostics"])
    diag_out = capsys.readouterr().out
    assert "Diagnostics:" in diag_out

    spec_file = tmp_path / "openapi.json"
    main(["--dir", str(FIXTURE_DIR), "--export-openapi", "--out", str(spec_file)])
    assert spec_file.exists()
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"
    assert "/api/v1/books/{book_id}" in spec["paths"]

    dup_dir = tmp_path / "dup_app"
    dup_dir.mkdir()
    (dup_dir / "main.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n"
        "@app.get('/dup')\ndef a(): return 1\n"
        "@app.get('/dup')\ndef b(): return 2\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exc:
        main(["--dir", str(dup_dir), "--diagnostics", "--fail-on-errors"])
    assert exc.value.code == 1


def test_repo_files_and_file_content_endpoints():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]

    files_res = client.get(f"/api/analyses/{aid}/files")
    assert files_res.status_code == 200
    paths = [f["path"] for f in files_res.json()["files"]]
    assert "app/routers/books.py" in paths

    file_res = client.get(f"/api/analyses/{aid}/file", params={"path": "app/routers/books.py"})
    assert file_res.status_code == 200
    payload = file_res.json()
    assert payload["path"] == "app/routers/books.py"
    assert len(payload["lines"]) > 5
    assert payload["lines"][0]["num"] == 1
    assert len(payload["routes"]) >= 1

    # Path traversal and unknown files must return 404.
    assert (
        client.get(f"/api/analyses/{aid}/file", params={"path": "../../pyproject.toml"}).status_code
        == 404
    )
    assert (
        client.get(f"/api/analyses/{aid}/file", params={"path": "/etc/passwd"}).status_code
        == 404
    )
    assert (
        client.get(f"/api/analyses/{aid}/file", params={"path": "missing.py"}).status_code
        == 404
    )


def test_site_html_endpoint_and_cli_export_site(tmp_path):
    from atlas.__main__ import main

    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]

    res = client.get(f"/api/analyses/{aid}/site.html")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "attachment;" in res.headers.get("content-disposition", "")
    assert "Atlas offline API documentation" in res.text
    assert "/api/v1/books/{book_id}" in res.text
    assert "https://" not in res.text and "http://" not in res.text

    out_site = tmp_path / "docs.html"
    main(["--dir", str(FIXTURE_DIR), "--export-site", "--out", str(out_site)])
    assert out_site.exists()
    content = out_site.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "bookstore_api" in content


def test_route_report_html_endpoint():
    app = create_app(AnalysisService(), local_dir=FIXTURE_DIR)
    client = TestClient(app)
    local = client.get("/api/local").json()
    aid = local["analysis_id"]
    route = local["routes"][0]

    res = client.get(f"/api/analyses/{aid}/routes/{route['id']}/report.html")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "attachment;" in res.headers.get("content-disposition", "")
    assert "<!DOCTYPE html>" in res.text
    assert f"{route['method']} {route['path']}" in res.text

    missing = client.get("/api/analyses/nope/routes/nope/report.html")
    assert missing.status_code == 404


def test_cli_export_html_out_and_check_coverage(tmp_path, capsys):
    from atlas.__main__ import main

    out_file = tmp_path / "reports" / "book.html"
    main(
        [
            "--dir",
            str(FIXTURE_DIR),
            "--export-html",
            "/api/v1/books/{book_id}",
            "--out",
            str(out_file),
        ]
    )
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in content
    assert "GET /api/v1/books/{book_id}" in content

    # Coverage threshold pass (fixture has > 50% resolved).
    main(["--dir", str(FIXTURE_DIR), "--check-coverage", "50"])
    cov_out = capsys.readouterr().out
    assert "Coverage:" in cov_out

    # Coverage threshold fail.
    with pytest.raises(SystemExit) as fail_exc:
        main(["--dir", str(FIXTURE_DIR), "--check-coverage", "99.9"])
    assert fail_exc.value.code == 1


def test_app_version_and_packaging_script():
    import tomllib
    from atlas import __version__

    app = create_app(AnalysisService())
    assert app.version == __version__ == "0.5.0"

    pyproject = tomllib.loads(
        (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["version"] == __version__
    assert pyproject["project"]["scripts"]["atlas"] == "atlas.__main__:main"
    assert (Path(__file__).parent.parent / "Dockerfile").is_file()


def test_cli_version_flag(capsys):
    from atlas import __version__
    from atlas.__main__ import main

    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert f"atlas {__version__}" in capsys.readouterr().out


def test_cli_overview_and_diagnostics_json(tmp_path, capsys):
    import json
    from atlas.__main__ import main

    ov_out = tmp_path / "overview.json"
    main(["--dir", str(FIXTURE_DIR), "--overview-json", "--out", str(ov_out)])
    capsys.readouterr()
    ov = json.loads(ov_out.read_text(encoding="utf-8"))
    assert ov["total_routes"] >= 1
    assert "method_counts" in ov
    assert "total_resolved_nodes" in ov

    diag_out = tmp_path / "diag.json"
    main(["--dir", str(FIXTURE_DIR), "--diagnostics-json", "--out", str(diag_out)])
    capsys.readouterr()
    diag = json.loads(diag_out.read_text(encoding="utf-8"))
    assert "total" in diag
    assert "counts" in diag
    assert isinstance(diag["items"], list)

    # Error-severity fixture should exit 1 with --diagnostics-json --fail-on-errors.
    err_dir = tmp_path / "err_app"
    err_dir.mkdir()
    (err_dir / "main.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/dup')\n"
        "def a(): return 1\n"
        "@app.get('/dup')\n"
        "def b(): return 2\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as exc:
        main(["--dir", str(err_dir), "--diagnostics-json", "--fail-on-errors"])
    assert exc.value.code == 1
    stdout_diag = json.loads(capsys.readouterr().out)
    assert stdout_diag["counts"].get("error", 0) >= 1





