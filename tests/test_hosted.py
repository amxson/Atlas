"""Behaviour that keeps the public website safe and working across server processes."""

import io
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest

from atlas.app import create_app, hosted_service
from atlas.github import (
    RepoSnapshot,
    decode_analysis_id,
    encode_analysis_id,
    fetch_public_repo,
    parse_github_url,
)
from atlas.ratelimit import RateLimiter
from atlas.service import AnalysisService

COMMIT = "a" * 40
SOURCE = (
    "from fastapi import FastAPI\n"
    "app = FastAPI()\n\n"
    '@app.get("/ping")\n'
    "def ping():\n"
    "    return 1\n"
)


def make_zip(commit: str = COMMIT) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("repo-main/app.py", SOURCE)
        zf.comment = commit.encode()
    return buf.getvalue()


class FakeGitHub:
    def __init__(self, api_status: int = 200):
        self.api_status = api_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "api.github.com":
            return httpx.Response(
                self.api_status, json={"private": False, "default_branch": "main"}
            )
        return httpx.Response(200, content=make_zip())

    def service(self) -> AnalysisService:
        client = httpx.Client(transport=httpx.MockTransport(self))
        return AnalysisService(fetcher=lambda target: fetch_public_repo(target, client=client))


def snapshot(**changes) -> RepoSnapshot:
    values = dict(
        owner="a", repo="b", ref="feature/x", html_url="", files={}, warnings=[], commit=COMMIT
    )
    return RepoSnapshot(**{**values, **changes})


def test_analysis_id_round_trips():
    target = decode_analysis_id(encode_analysis_id(snapshot()))
    assert (target.owner, target.repo, target.ref, target.commit) == (
        "a",
        "b",
        "feature/x",
        COMMIT,
    )


@pytest.mark.parametrize(
    "forged",
    [
        "",
        "not base64!",
        "é",
        "abcdef123456",
        "A" * 5000,
        encode_analysis_id(snapshot(owner="..")),
        encode_analysis_id(snapshot(repo="..")),
        encode_analysis_id(snapshot(ref="../../x")),
        encode_analysis_id(snapshot(commit="main")),
        encode_analysis_id(snapshot(commit=COMMIT + "\n")),
    ],
)
def test_forged_analysis_ids_are_refused(forged):
    assert decode_analysis_id(forged) is None


def test_another_process_can_answer_for_an_analysis_it_never_ran():
    first = TestClient(create_app(FakeGitHub().service(), hosted=True))
    summary = first.post("/api/analyze", json={"url": "https://github.com/a/b"}).json()

    github = FakeGitHub()
    second = TestClient(create_app(github.service(), hosted=True))
    base = f"/api/analyses/{summary['analysis_id']}"
    detail = second.get(f"{base}/routes/{summary['routes'][0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["route"]["path"] == "/ping"
    assert [r.url.path for r in github.requests] == [f"/a/b/zip/{COMMIT}"]

    assert second.get(f"{base}/site.html").status_code == 200
    assert len(github.requests) == 1


def test_default_branch_still_works_when_the_github_api_is_rate_limited():
    github = FakeGitHub(api_status=403)
    summary = github.service().analyze_github_url("https://github.com/a/b")
    assert summary.repo.ref == "HEAD"
    assert github.requests[-1].url.path == "/a/b/zip/HEAD"


def test_cache_is_bounded_by_source_size():
    service = AnalysisService(max_cached_bytes=len(SOURCE))
    ids = [
        service.analyze_snapshot(
            snapshot(repo=name, files={"app.py": SOURCE})
        ).analysis_id
        for name in ("one", "two")
    ]
    assert [service.is_loaded(i) for i in ids] == [False, True]


def test_hosted_app_ignores_the_owners_token_and_local_directory(monkeypatch):
    monkeypatch.setenv("ATLAS_GITHUB_TOKEN", "secret")
    monkeypatch.setenv("ATLAS_LOCAL_DIR", str(Path(__file__).parent))
    seen: list[str | None] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"private": False, "default_branch": "main"})
        return httpx.Response(200, content=make_zip(), request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handler)
    client = TestClient(create_app(hosted_service(), hosted=True))
    assert client.get("/api/local").status_code == 404
    assert client.post("/api/analyze", json={"url": "https://github.com/a/b"}).is_success
    assert seen == [None, None]


def test_hosted_app_limits_downloads_per_address_but_not_queries():
    client = TestClient(create_app(FakeGitHub().service(), hosted=True))
    body = {"url": "https://github.com/a/b"}
    visitor = {"x-real-ip": "203.0.113.1"}
    replies = [client.post("/api/analyze", json=body, headers=visitor) for _ in range(31)]
    assert [r.status_code for r in replies] == [200] * 30 + [429]

    overview = f"/api/analyses/{replies[0].json()['analysis_id']}/overview"
    assert client.get(overview, headers=visitor).status_code == 200
    other = client.post("/api/analyze", json=body, headers={"x-real-ip": "203.0.113.2"})
    assert other.status_code == 200


def test_rate_limit_window_slides():
    now = [0.0]
    limiter = RateLimiter(limit=1, window_seconds=10, clock=lambda: now[0])
    assert limiter.allow("a")
    assert not limiter.allow("a")
    now[0] = 10.0
    assert limiter.allow("a")


def test_pages_carry_security_headers():
    client = TestClient(create_app(FakeGitHub().service(), hosted=True))
    headers = client.get("/").headers
    assert "script-src 'self';" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
