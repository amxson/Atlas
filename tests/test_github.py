"""Unit tests for GitHub URL validation, bounded archive intake, and failure modes."""

import io
from pathlib import Path
import zipfile

import httpx
import pytest

from atlas.github import (
    MAX_ARCHIVE_BYTES,
    InvalidArchiveError,
    InvalidGitHubUrlError,
    NoRoutesFoundError,
    RateLimitError,
    RepoNotFoundError,
    RepoTooLargeError,
    UpstreamTimeoutError,
    extract_python_files_from_zip,
    fetch_public_repo,
    parse_github_url,
)
from atlas.service import AnalysisService

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "bookstore_api"


def _make_zip_bytes(entries: dict[str, bytes | str], wrapper: str = "repo-main") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, content in entries.items():
            full_name = f"{wrapper}/{rel}" if wrapper else rel
            data = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(full_name, data)
    return buf.getvalue()


def test_parse_valid_github_urls():
    t1 = parse_github_url("https://github.com/tiangolo/fastapi")
    assert (t1.owner, t1.repo, t1.ref) == ("tiangolo", "fastapi", None)

    t2 = parse_github_url("https://github.com/example/my-app.git/")
    assert (t2.owner, t2.repo, t2.ref) == ("example", "my-app", None)

    t3 = parse_github_url("https://github.com/example/my-app/tree/feature/v1")
    assert (t3.owner, t3.repo, t3.ref) == ("example", "my-app", "feature/v1")


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://localhost/owner/repo",
        "git@github.com:owner/repo.git",
        "https://github.com/owner",
        "https://github.com/owner/repo?tab=readme",
        "https://user:pass@github.com/owner/repo",
        "https://github.com/owner/repo/blob/main/app.py",
        "C:\\workspace\\repo",
    ],
)
def test_parse_invalid_github_urls(bad_url: str):
    with pytest.raises(InvalidGitHubUrlError):
        parse_github_url(bad_url)


def test_fetch_rejects_private_and_missing_and_timeout_and_rate_limit():
    def private_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"private": True, "default_branch": "main"})

    with httpx.Client(transport=httpx.MockTransport(private_handler)) as client:
        with pytest.raises(RepoNotFoundError):
            fetch_public_repo(parse_github_url("https://github.com/a/b"), client=client)

    def missing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(missing_handler)) as client:
        with pytest.raises(RepoNotFoundError):
            fetch_public_repo(parse_github_url("https://github.com/a/b"), client=client)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with httpx.Client(transport=httpx.MockTransport(timeout_handler)) as client:
        with pytest.raises(UpstreamTimeoutError):
            fetch_public_repo(parse_github_url("https://github.com/a/b"), client=client)

    def ratelimit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(ratelimit_handler)) as client:
        with pytest.raises(RateLimitError):
            fetch_public_repo(parse_github_url("https://github.com/a/b"), client=client)


def test_fetch_uses_optional_github_token_header_and_env(monkeypatch):
    seen_headers: list[str | None] = []
    zip_bytes = _make_zip_bytes({"app/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"})

    def private_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers.get("authorization"))
        if "api.github.com" in str(request.url):
            return httpx.Response(200, json={"private": True, "default_branch": "main"})
        return httpx.Response(200, content=zip_bytes)

    with httpx.Client(transport=httpx.MockTransport(private_handler)) as client:
        snap = fetch_public_repo(
            parse_github_url("https://github.com/a/priv"),
            client=client,
            token="tok_example_123",
        )
        assert "app/main.py" in snap.files
        assert seen_headers == ["Bearer tok_example_123", "Bearer tok_example_123"]

    seen_headers.clear()
    monkeypatch.setenv("ATLAS_GITHUB_TOKEN", "env_tok_456")
    with httpx.Client(transport=httpx.MockTransport(private_handler)) as client:
        snap = fetch_public_repo(
            parse_github_url("https://github.com/a/priv"),
            client=client,
        )
        assert "app/main.py" in snap.files
        assert seen_headers == ["Bearer env_tok_456", "Bearer env_tok_456"]

    seen_headers.clear()
    monkeypatch.delenv("ATLAS_GITHUB_TOKEN", raising=False)
    with httpx.Client(transport=httpx.MockTransport(private_handler)) as client:
        with pytest.raises(RepoNotFoundError):
            fetch_public_repo(
                parse_github_url("https://github.com/a/priv"),
                client=client,
            )
        assert seen_headers == [None]


def test_fetch_rejects_oversized_archive():
    def big_handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        return httpx.Response(
            200,
            headers={"content-length": str(MAX_ARCHIVE_BYTES + 1)},
            content=b"0" * 1024,
        )

    with httpx.Client(transport=httpx.MockTransport(big_handler)) as client:
        with pytest.raises(RepoTooLargeError):
            fetch_public_repo(parse_github_url("https://github.com/a/b"), client=client)


def test_extract_filters_zip_slip_tests_and_caps():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("repo-main/app/main.py", "from fastapi import FastAPI\napp = FastAPI()\n")
        zf.writestr("repo-main/tests/test_main.py", "def test_x(): pass\n")
        zf.writestr("repo-main/README.md", "# ignore")
        zf.writestr("../../evil.py", "print('nope')")
        zf.writestr("repo-main/huge.py", "x = 1\n" * 60_000)

    files, warnings, truncated = extract_python_files_from_zip(
        buf.getvalue(), max_files=10, max_single_bytes=10_000, max_total_bytes=50_000
    )
    assert list(files.keys()) == ["app/main.py"]
    assert truncated is False
    assert any("huge.py" in w for w in warnings)

    with pytest.raises(InvalidArchiveError):
        extract_python_files_from_zip(b"not-a-zip")


def test_service_end_to_end_fixture_and_no_routes():
    fixture_entries = {
        p.relative_to(FIXTURE_DIR).as_posix(): p.read_text(encoding="utf-8")
        for p in FIXTURE_DIR.rglob("*.py")
    }
    zip_bytes = _make_zip_bytes(fixture_entries, wrapper="bookstore-main")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        return httpx.Response(200, content=zip_bytes)

    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
        service = AnalysisService(
            fetcher=lambda target: fetch_public_repo(target, client=client)
        )
        summary = service.analyze_github_url("https://github.com/example/bookstore")
        assert summary.stats.routes_found == 7
        detail = service.get_route_detail(summary.analysis_id, summary.routes[0].id)
        assert detail.graph.nodes
        assert detail.lesson

    empty_routes_zip = _make_zip_bytes({"app.py": "def plain():\n    return 1\n"})

    def no_route_handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        return httpx.Response(200, content=empty_routes_zip)

    with httpx.Client(transport=httpx.MockTransport(no_route_handler)) as client:
        service = AnalysisService(
            fetcher=lambda target: fetch_public_repo(target, client=client)
        )
        with pytest.raises(NoRoutesFoundError, match="FastAPI, Flask, Django, or Starlette"):
            service.analyze_github_url("https://github.com/example/plain-python")
