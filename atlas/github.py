"""Bounded, text-only public GitHub repository fetcher."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import io
import os
import posixpath
import re
import time
from urllib.parse import urlparse
import zipfile

import httpx

MAX_ARCHIVE_BYTES = 150 * 1024 * 1024
MAX_PYTHON_FILES = 3000
MAX_SINGLE_FILE_BYTES = 1024 * 1024
MAX_TOTAL_SOURCE_BYTES = 25_000_000


@dataclass(frozen=True)
class SourceLimits:
    """How much of a repository one analysis may read."""

    archive_bytes: int = MAX_ARCHIVE_BYTES
    files: int = MAX_PYTHON_FILES
    single_file_bytes: int = MAX_SINGLE_FILE_BYTES
    total_bytes: int = MAX_TOTAL_SOURCE_BYTES


# A shared server has to fit several analyses in about 2 GB of memory.
HOSTED_LIMITS = SourceLimits(
    archive_bytes=100 * 1024 * 1024,
    files=2000,
    single_file_bytes=512 * 1024,
    total_bytes=20_000_000,
)

DOWNLOAD_DEADLINE_SECONDS = 45.0
DEFAULT_TIMEOUT = httpx.Timeout(connect=8.0, read=15.0, write=8.0, pool=8.0)

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}\Z")
_REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,120}$")

_EXCLUDED_DIRS = {
    ".git",
    ".github",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "alembic",
    "build",
    "dist",
    "docs",
    "env",
    "migrations",
    "node_modules",
    "site-packages",
    "test",
    "tests",
    "venv",
}

_EXCLUDED_FILES = {"conftest.py"}


class AtlasError(Exception):
    """Base error mapped cleanly to HTTP responses."""

    status_code = 500
    code = "atlas_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InvalidGitHubUrlError(AtlasError):
    status_code = 400
    code = "invalid_github_url"


class RepoNotFoundError(AtlasError):
    status_code = 404
    code = "repo_not_found"


class RateLimitError(AtlasError):
    status_code = 429
    code = "github_rate_limited"


class UpstreamTimeoutError(AtlasError):
    status_code = 504
    code = "upstream_timeout"


class RepoTooLargeError(AtlasError):
    status_code = 413
    code = "repo_too_large"


class InvalidArchiveError(AtlasError):
    status_code = 502
    code = "invalid_archive"


class NoRoutesFoundError(AtlasError):
    status_code = 422
    code = "no_routes_found"


class UpstreamFetchError(AtlasError):
    status_code = 502
    code = "upstream_fetch_failed"


@dataclass(frozen=True)
class GitHubTarget:
    owner: str
    repo: str
    ref: str | None = None
    commit: str | None = None

    @property
    def html_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"


@dataclass
class RepoSnapshot:
    owner: str
    repo: str
    ref: str
    html_url: str
    files: dict[str, str]
    warnings: list[str]
    truncated_files: bool = False
    commit: str | None = None


def parse_github_url(raw_url: str) -> GitHubTarget:
    """Validate and normalize a public GitHub repository URL."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise InvalidGitHubUrlError("Enter a public GitHub repository URL.")

    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise InvalidGitHubUrlError(
            "Only https://github.com/<owner>/<repo> URLs are supported."
        )
    if parsed.username or parsed.password or parsed.port:
        raise InvalidGitHubUrlError("URL must not include credentials or a custom port.")
    if parsed.netloc.lower() != "github.com":
        raise InvalidGitHubUrlError(
            "Only public repositories hosted on github.com are supported."
        )
    if parsed.query or parsed.fragment:
        raise InvalidGitHubUrlError("Remove query parameters or fragments from the URL.")

    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise InvalidGitHubUrlError(
            "URL must include both owner and repository name (https://github.com/owner/repo)."
        )

    owner = parts[0]
    repo = parts[1]
    if repo.endswith(".git"):
        repo = repo[:-4]

    if not _OWNER_RE.match(owner) or not _REPO_RE.match(repo) or repo in (".", ".."):
        raise InvalidGitHubUrlError("Invalid GitHub owner or repository name.")

    ref: str | None = None
    if len(parts) > 2:
        if len(parts) >= 4 and parts[2] == "tree":
            candidate_ref = "/".join(parts[3:])
            if (
                not _REF_RE.match(candidate_ref)
                or ".." in candidate_ref.split("/")
                or candidate_ref.startswith("/")
            ):
                raise InvalidGitHubUrlError("Invalid branch or tag reference in URL.")
            ref = candidate_ref
        else:
            raise InvalidGitHubUrlError(
                "Use a repository root URL like https://github.com/owner/repo or /tree/<branch>."
            )

    return GitHubTarget(owner=owner, repo=repo, ref=ref)


def _download_zip_bytes(
    client: httpx.Client,
    url: str,
    max_bytes: int = MAX_ARCHIVE_BYTES,
    headers: dict[str, str] | None = None,
) -> bytes:
    buf = io.BytesIO()
    total = 0
    deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
    try:
        with client.stream(
            "GET", url, follow_redirects=True, headers=headers
        ) as resp:
            if resp.status_code == 404:
                raise RepoNotFoundError(
                    "Repository or branch not found (private repositories are not accessible)."
                )
            if resp.status_code in (403, 429):
                raise RateLimitError(
                    "GitHub rate limit reached while downloading repository archive."
                )
            if resp.status_code >= 400:
                raise UpstreamFetchError(
                    f"GitHub returned HTTP {resp.status_code} while downloading archive."
                )

            content_len = resp.headers.get("content-length")
            if content_len and content_len.isdigit() and int(content_len) > max_bytes:
                raise RepoTooLargeError(
                    f"Repository archive exceeds the {max_bytes // (1024 * 1024)} MB download limit."
                )

            for chunk in resp.iter_bytes(chunk_size=65536):
                if time.monotonic() > deadline:
                    raise UpstreamTimeoutError(
                        "GitHub was too slow sending this repository. Try again shortly."
                    )
                total += len(chunk)
                if total > max_bytes:
                    raise RepoTooLargeError(
                        f"Repository archive exceeds the {max_bytes // (1024 * 1024)} MB download limit."
                    )
                buf.write(chunk)
    except httpx.TimeoutException as exc:
        raise UpstreamTimeoutError(
            "Timed out while downloading repository archive from GitHub."
        ) from exc
    except httpx.HTTPError as exc:
        raise UpstreamFetchError(f"Network error talking to GitHub: {exc}") from exc

    return buf.getvalue()


def _is_excluded_path(rel_path: str) -> bool:
    parts = [p for p in rel_path.split("/") if p]
    if not parts:
        return True
    if any(part in _EXCLUDED_DIRS for part in parts[:-1]):
        return True
    filename = parts[-1]
    if filename in _EXCLUDED_FILES:
        return True
    if filename.startswith("test_") or filename.endswith("_test.py"):
        return True
    return False


def extract_python_files_from_zip(
    archive_bytes: bytes,
    max_files: int = MAX_PYTHON_FILES,
    max_single_bytes: int = MAX_SINGLE_FILE_BYTES,
    max_total_bytes: int = MAX_TOTAL_SOURCE_BYTES,
) -> tuple[dict[str, str], list[str], bool]:
    """Extract bounded `.py` source text strictly in memory."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise InvalidArchiveError("Downloaded archive is not a valid ZIP file.") from exc

    files: dict[str, str] = {}
    warnings: list[str] = []
    truncated = False
    total_source_bytes = 0

    with zf:
        infos = sorted(zf.infolist(), key=lambda i: i.filename)
        for info in infos:
            if info.is_dir():
                continue

            # Ignore symlinks inside archives.
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                continue

            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or ":" in raw_name.split("/")[0]:
                continue
            normalized = posixpath.normpath(raw_name)
            if normalized.startswith("../") or normalized == "..":
                continue

            # Strip top-level GitHub wrapper directory (`repo-ref/...`).
            segments = normalized.split("/", 1)
            if len(segments) < 2 or not segments[1]:
                continue
            rel_path = segments[1]

            if not rel_path.endswith(".py"):
                continue
            if _is_excluded_path(rel_path):
                continue

            if info.file_size > max_single_bytes:
                warnings.append(
                    f"Skipped {rel_path}: file exceeds {max_single_bytes // 1024} KB limit."
                )
                continue

            if len(files) >= max_files:
                truncated = True
                warnings.append(
                    f"Stopped after {max_files} Python files (repository exceeds file cap). "
                    "Some routes or prefixes may be missing."
                )
                break

            raw_bytes = zf.read(info)
            if len(raw_bytes) > max_single_bytes:
                warnings.append(
                    f"Skipped {rel_path}: file exceeds {max_single_bytes // 1024} KB limit."
                )
                continue

            if total_source_bytes + len(raw_bytes) > max_total_bytes:
                truncated = True
                warnings.append(
                    f"Stopped reading additional files after reaching {max_total_bytes // 1000} KB source cap. "
                    "Some routes or prefixes may be missing."
                )
                break

            total_source_bytes += len(raw_bytes)
            files[rel_path] = raw_bytes.decode("utf-8", errors="replace")

    return files, warnings, truncated


def _archive_commit(archive_bytes: bytes) -> str | None:
    """GitHub stores the commit an archive was made from in the ZIP comment."""
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        comment = zf.comment.decode("ascii", errors="replace")
    return comment if _COMMIT_RE.match(comment) else None


def encode_analysis_id(snapshot: RepoSnapshot) -> str | None:
    """Name an analysis after its commit, so any server process can rebuild it."""
    if snapshot.commit is None:
        return None
    raw = f"{snapshot.owner}/{snapshot.repo}/{snapshot.commit}/{snapshot.ref}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_analysis_id(analysis_id: str) -> GitHubTarget | None:
    """Reverse `encode_analysis_id`. The value comes from the client, so validate it all."""
    if len(analysis_id) > 500:
        return None
    try:
        padded = analysis_id + "=" * (-len(analysis_id) % 4)
        raw = base64.b64decode(padded, altchars=b"-_", validate=True).decode("ascii")
        owner, repo, commit, ref = raw.split("/", 3)
        target = parse_github_url(f"https://github.com/{owner}/{repo}/tree/{ref}")
    except (ValueError, InvalidGitHubUrlError):
        return None
    if not _COMMIT_RE.match(commit) or (target.owner, target.repo) != (owner, repo):
        return None
    return GitHubTarget(owner=owner, repo=repo, ref=target.ref, commit=commit)


def fetch_public_repo(
    target: GitHubTarget,
    client: httpx.Client | None = None,
    token: str | None = None,
    limits: SourceLimits = SourceLimits(),
) -> RepoSnapshot:
    """Confirm repo access and fetch bounded `.py` source files in memory."""
    raw_token = token if token is not None else os.environ.get("ATLAS_GITHUB_TOKEN")
    resolved_token = raw_token.strip() if raw_token and raw_token.strip() else None
    auth_headers = (
        {"Authorization": f"Bearer {resolved_token}"} if resolved_token else None
    )

    owns_client = client is None
    if client is None:
        base_headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Atlas-FastAPI-Explorer/0.1",
        }
        client = httpx.Client(
            timeout=DEFAULT_TIMEOUT,
            headers=base_headers,
        )

    try:
        ref = target.ref
        rate_limited_api = False

        if ref is None and target.commit is None:
            api_url = f"https://api.github.com/repos/{target.owner}/{target.repo}"
            try:
                meta_resp = client.get(
                    api_url, follow_redirects=True, headers=auth_headers
                )
            except httpx.TimeoutException as exc:
                raise UpstreamTimeoutError(
                    "Timed out checking repository metadata on GitHub."
                ) from exc
            except httpx.HTTPError as exc:
                raise UpstreamFetchError(f"Failed contacting GitHub: {exc}") from exc

            if meta_resp.status_code == 404:
                raise RepoNotFoundError(
                    "Repository not found or is private (only public GitHub repositories are supported)."
                )
            if meta_resp.status_code in (403, 429):
                rate_limited_api = True
            elif meta_resp.status_code >= 400:
                raise UpstreamFetchError(
                    f"GitHub returned HTTP {meta_resp.status_code} for repository metadata."
                )
            else:
                data = meta_resp.json()
                if data.get("private") is True and not resolved_token:
                    raise RepoNotFoundError(
                        "Repository is private. Atlas only analyzes public GitHub repositories."
                    )
                ref = data.get("default_branch") or "main"

        # Without the API, GitHub's own HEAD alias still points at the default branch.
        candidate_refs = [ref or "HEAD"]
        archive_bytes: bytes | None = None
        chosen_ref = candidate_refs[0]

        for idx, candidate in enumerate(candidate_refs):
            # Try branch archive first, then generic ref archive if explicit ref might be a tag/commit.
            zip_urls = [
                f"https://codeload.github.com/{target.owner}/{target.repo}/zip/"
                + (
                    target.commit
                    or ("HEAD" if candidate == "HEAD" else f"refs/heads/{candidate}")
                )
            ]
            if target.ref is not None and target.commit is None:
                zip_urls.append(
                    f"https://codeload.github.com/{target.owner}/{target.repo}/zip/{candidate}"
                )

            last_not_found: RepoNotFoundError | None = None
            for zip_url in zip_urls:
                try:
                    archive_bytes = _download_zip_bytes(
                        client,
                        zip_url,
                        max_bytes=limits.archive_bytes,
                        headers=auth_headers,
                    )
                    chosen_ref = candidate
                    last_not_found = None
                    break
                except RepoNotFoundError as exc:
                    last_not_found = exc
                    continue
                except RateLimitError as exc:
                    if rate_limited_api:
                        raise RateLimitError(
                            "GitHub API and archive download rate limits exceeded. Try again shortly."
                        ) from exc
                    raise

            if archive_bytes is not None:
                break
            if last_not_found is not None and idx == len(candidate_refs) - 1:
                raise last_not_found

        if archive_bytes is None:
            raise RepoNotFoundError("Could not download repository archive.")

        files, warnings, truncated = extract_python_files_from_zip(
            archive_bytes,
            max_files=limits.files,
            max_single_bytes=limits.single_file_bytes,
            max_total_bytes=limits.total_bytes,
        )
        return RepoSnapshot(
            owner=target.owner,
            repo=target.repo,
            ref=chosen_ref,
            html_url=target.html_url,
            files=files,
            warnings=warnings,
            truncated_files=truncated,
            commit=target.commit or _archive_commit(archive_bytes),
        )
    finally:
        if owns_client:
            client.close()
