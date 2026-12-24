"""Unit tests for static OpenAPI 3.1.0 export across FastAPI, Flask, Django, and Starlette."""

from pathlib import Path

from atlas.openapi_export import build_openapi_spec, normalize_openapi_path
from atlas.service import AnalysisService

FIXTURES = Path(__file__).parent / "fixtures"


def _spec_for_fixture(name: str) -> dict:
    svc = AnalysisService()
    summary = svc.analyze_local_directory(FIXTURES / name)
    details = [svc.get_route_detail(summary.analysis_id, r.id) for r in summary.routes]
    schemas = svc.get_schemas(summary.analysis_id).schemas
    return build_openapi_spec(summary, details, schemas)


def test_normalize_openapi_path():
    assert normalize_openapi_path("/api/notes/<int:note_id>") == "/api/notes/{note_id}"
    assert normalize_openapi_path("/api/v1/reports/(?P<slug>[-\\w]+)/") == "/api/v1/reports/{slug}/"
    assert normalize_openapi_path("/items/{id:str}") == "/items/{id}"


def test_openapi_export_fastapi_flask_django_fixtures():
    fa_spec = _spec_for_fixture("bookstore_api")
    assert fa_spec["openapi"] == "3.1.0"
    assert "/api/v1/books/{book_id}" in fa_spec["paths"]
    assert "get" in fa_spec["paths"]["/api/v1/books/{book_id}"]

    fl_spec = _spec_for_fixture("flask_notes_api")
    assert fl_spec["openapi"] == "3.1.0"
    assert any("{" in p for p in fl_spec["paths"])

    dj_spec = _spec_for_fixture("django_tasks_api")
    assert dj_spec["openapi"] == "3.1.0"
    assert "/api/v1/tasks/{pk}/" in dj_spec["paths"]
    assert "TaskSerializer" in dj_spec["components"]["schemas"]
    assert "404" in dj_spec["paths"]["/api/v1/tasks/{pk}/"]["get"]["responses"]

    st_spec = _spec_for_fixture("starlette_api")
    assert st_spec["openapi"] == "3.1.0"
    assert "/api/v1/items/{item_id}" in st_spec["paths"]
    item_get = st_spec["paths"]["/api/v1/items/{item_id}"]["get"]
    params = item_get.get("parameters", [])
    assert any(
        p["name"] == "item_id"
        and p["in"] == "path"
        and p.get("schema", {}).get("type") == "integer"
        for p in params
    )
    assert "404" in item_get["responses"]
