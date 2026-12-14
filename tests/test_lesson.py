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
