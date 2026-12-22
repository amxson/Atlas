"""Unit tests for the deterministic lesson generator."""

from pathlib import Path

from atlas.analyzer import RepositoryAnalyzer
from atlas.lesson import build_lesson
from atlas.models import RepoMetadata

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "bookstore_api"


def _load_fixture_files() -> dict[str, str]:
    return {
        p.relative_to(FIXTURE_DIR).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(FIXTURE_DIR.rglob("*.py"))
    }


def test_lesson_steps_preserve_order_and_mark_unresolved():
    meta = RepoMetadata(
        owner="example",
        repo="bookstore-api",
        ref="main",
        html_url="https://github.com/example/bookstore-api",
        source_type="github",
    )
    analyzer = RepositoryAnalyzer(_load_fixture_files(), meta)
    summary = analyzer.build_summary("lesson-id")
    get_book = next(r for r in summary.routes if r.path == "/api/v1/books/{book_id}")
    graph = analyzer.build_route_graph(get_book.id)

    steps = build_lesson(get_book, graph)
    assert [s.index for s in steps] == list(range(1, len(steps) + 1))
    assert steps[0].kind == "entry"
    assert steps[0].file == "app/routers/books.py"
    assert steps[0].target_snippet is not None

    kinds = [s.kind for s in steps]
    assert "dependency" in kinds
    assert "call" in kinds
    assert "unresolved" in kinds

    # Dependencies should appear right after the entry step.
    assert steps[1].kind == "dependency"

    unresolved_steps = [s for s in steps if s.kind == "unresolved"]
    assert any("HTTPException" in s.title for s in unresolved_steps)
    assert all(s.unresolved_reason for s in unresolved_steps)
    assert all(s.call_snippet is not None for s in steps[1:])


def test_lesson_mentions_yield_dependency_lifecycle():
    files = {
        "main.py": """
from fastapi import Depends, FastAPI

app = FastAPI()


def get_db():
    yield "session"


@app.get("/items")
async def list_items(db=Depends(get_db)):
    return []
""",
    }
    meta = RepoMetadata(
        owner="example",
        repo="yield-demo",
        ref="main",
        html_url="https://github.com/example/yield-demo",
        source_type="github",
    )
    analyzer = RepositoryAnalyzer(files, meta)
    summary = analyzer.build_summary("yield-lesson")
    route = summary.routes[0]
    graph = analyzer.build_route_graph(route.id)
    steps = build_lesson(route, graph)

    assert "async handler" in steps[0].summary
    dep_step = next(s for s in steps if s.kind == "dependency")
    assert "yield dependency" in dep_step.summary


def test_lesson_mentions_response_class():
    files = {
        "main.py": """
from fastapi import FastAPI
from fastapi.responses import FileResponse

app = FastAPI()


@app.get("/export")
def export_report():
    return FileResponse("out.csv")
""",
    }
    meta = RepoMetadata(
        owner="example",
        repo="resp-lesson",
        ref="main",
        html_url="https://github.com/example/resp-lesson",
        source_type="github",
    )
    analyzer = RepositoryAnalyzer(files, meta)
    summary = analyzer.build_summary("resp-lesson-id")
    route = summary.routes[0]
    graph = analyzer.build_route_graph(route.id)
    steps = build_lesson(route, graph)
    assert "Returns FileResponse." in steps[0].summary


def test_lesson_uses_framework_aware_dependency_prose():
    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    files = {
        p.relative_to(django_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(django_dir.rglob("*.py"))
    }
    meta = RepoMetadata(
        owner="example",
        repo="django-demo",
        ref="main",
        html_url="https://github.com/example/django-demo",
        source_type="github",
    )
    analyzer = RepositoryAnalyzer(files, meta)
    summary = analyzer.build_summary("dj-lesson-id")
    route = next(r for r in summary.routes if r.handler_name == "TaskDetailView.get")
    graph = analyzer.build_route_graph(route.id)
    steps = build_lesson(route, graph)
    dep_step = next(s for s in steps if s.kind == "dependency")
    assert "Django checks permission/auth dependency" in dep_step.summary
    assert "FastAPI" not in dep_step.summary

