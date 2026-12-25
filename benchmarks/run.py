"""Score Atlas against real repositories whose routes are already known.

Large projects are compared with the OpenAPI file they publish. Small ones are compared with
complete route lists read from their source (`benchmarks/expected/`). Nothing is imported
or executed. Every repository is pinned to a commit.

    pip install -e ".[bench]"
    python benchmarks/run.py            # everything, downloads about 600 MB
    python benchmarks/run.py flasky     # one repository
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import urllib.request
import zipfile

import yaml

from atlas.analyzer import RepositoryAnalyzer
from atlas.github import MAX_SINGLE_FILE_BYTES, _is_excluded_path
from atlas.models import RepoMetadata

HERE = Path(__file__).parent
METHODS = {"get", "post", "put", "patch", "delete"}
_REGEX_GROUP = re.compile(r"\(\?P<\w+>(?:[^()\[\]]|\[[^\]]*\]|\([^()]*\))*\)")

Route = tuple[str, str]


def shape(path: str) -> str:
    """Blank out parameter names, which OpenAPI generators are free to rename."""
    path = _REGEX_GROUP.sub("{}", path)
    path = re.sub(r"<[^<>]+>", "{}", path)
    return re.sub(r"\{[^{}]+\}", "{}", path)


def open_archive(entry: dict, cache: Path) -> zipfile.ZipFile:
    target = cache / f"{entry['repo'].replace('/', '__')}-{entry['commit'][:12]}.zip"
    if not target.exists():
        url = f"https://codeload.github.com/{entry['repo']}/zip/{entry['commit']}"
        partial = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        partial.rename(target)
    return zipfile.ZipFile(target)


def expected_routes(entry: dict, archive: zipfile.ZipFile, root: str) -> set[Route]:
    if "spec" not in entry:
        name = entry["repo"].split("/")[1]
        routes = set()
        for line in (HERE / "expected" / f"{name}.txt").read_text().splitlines():
            *verbs, path = line.split()
            routes.update((verb, shape(path)) for verb in verbs)
        return routes
    raw = archive.read(root + entry["spec"])
    is_json = entry["spec"].endswith(".json")
    spec = json.loads(raw) if is_json else yaml.load(raw, Loader=yaml.CSafeLoader)
    prefix = entry.get("spec_prefix", "")
    return {
        (method.upper(), shape(prefix + path))
        for path, operations in spec["paths"].items()
        for method in operations
        if method in METHODS
    }


def found_routes(entry: dict, archive: zipfile.ZipFile, root: str) -> set[Route]:
    base = root + entry.get("subdir", "")
    files = {
        info.filename[len(base) :]: archive.read(info).decode("utf-8", errors="replace")
        for info in archive.infolist()
        if info.filename.startswith(base)
        and info.filename.endswith(".py")
        and info.file_size <= MAX_SINGLE_FILE_BYTES
        and not _is_excluded_path(info.filename[len(base) :])
    }
    owner, repo = entry["repo"].split("/")
    meta = RepoMetadata(
        owner=owner,
        repo=repo,
        ref=entry["commit"],
        html_url=f"https://github.com/{entry['repo']}",
        source_type="github",
    )
    summary = RepositoryAnalyzer(files, meta).build_summary("benchmark")
    return {(r.method, shape(r.path)) for r in summary.routes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("only", nargs="*", help="repository names to run")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "atlas-bench")
    parser.add_argument("--misses", action="store_true", help="list routes Atlas did not find")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)

    print("| Repository | Framework | Checked against | Routes found | Wrong extras | Time |")
    print("|---|---|---|---:|---:|---:|")
    for entry in json.loads((HERE / "repos.json").read_text()):
        name = entry["repo"].split("/")[1]
        if args.only and name not in args.only:
            continue
        with open_archive(entry, args.cache) as archive:
            root = archive.namelist()[0].split("/")[0] + "/"
            expected = expected_routes(entry, archive, root)
            started = time.perf_counter()
            found = found_routes(entry, archive, root)
            elapsed = time.perf_counter() - started
        hits = expected & found
        # Published specs leave out internal routes, so extras only mean something for full lists.
        extras = "n/a" if "spec" in entry else str(len(found - expected))
        source = "published OpenAPI" if "spec" in entry else "list read from source"
        print(
            f"| [{name}](https://github.com/{entry['repo']}) | {entry['framework']} | {source} "
            f"| {len(hits)} of {len(expected)} ({len(hits) / len(expected):.0%}) "
            f"| {extras} | {elapsed:.1f}s |",
            flush=True,
        )
        if args.misses:
            for method, path in sorted(expected - found, key=lambda r: r[1]):
                print(f"    missed {method} {path}")


if __name__ == "__main__":
    main()
