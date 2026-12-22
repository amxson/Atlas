"""CLI entrypoint to launch the Atlas web server (`python -m atlas`)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import uvicorn

from atlas import __version__
from atlas.app import create_app
from atlas.diff import diff_analyses, format_diff_text
from atlas.export import (
    graph_to_dot,
    graph_to_mermaid,
    repo_to_html_bundle,
    route_detail_to_html,
    route_detail_to_markdown,
)
from atlas.service import AnalysisService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m atlas",
        description="Run the Atlas FastAPI and Flask route call-graph explorer.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"atlas {__version__}",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="Optional path to a local FastAPI repository directory to load at startup.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("ATLAS_HOST", "127.0.0.1"),
        help="Bind host (default: ATLAS_HOST or 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("ATLAS_PORT", "8000")),
        help="Bind port (default: ATLAS_PORT or 8000).",
    )
    parser.add_argument(
        "--token",
        type=str,
        default=None,
        help="Optional GitHub token (defaults to ATLAS_GITHUB_TOKEN env var) for higher rate limits or private repos.",
    )
    parser.add_argument(
        "--list-routes",
        action="store_true",
        help="Print discovered routes for --dir and exit without starting the server.",
    )
    parser.add_argument(
        "--export-mermaid",
        type=str,
        default=None,
        metavar="QUERY",
        help="Print a Mermaid flowchart for the first route in --dir matching QUERY and exit.",
    )
    parser.add_argument(
        "--export-dot",
        type=str,
        default=None,
        metavar="QUERY",
        help="Print a Graphviz DOT digraph for the first route in --dir matching QUERY and exit.",
    )
    parser.add_argument(
        "--export-json",
        type=str,
        default=None,
        metavar="QUERY",
        help="Print formatted RouteDetail JSON for the first route in --dir matching QUERY and exit.",
    )
    parser.add_argument(
        "--overview",
        action="store_true",
        help="Print route counts, static coverage, hooks, and shared dependencies for --dir and exit.",
    )
    parser.add_argument(
        "--overview-json",
        action="store_true",
        help="Print repository overview JSON for --dir and exit.",
    )
    parser.add_argument(
        "--list-schemas",
        action="store_true",
        help="Print discovered Pydantic, SQLModel, TypedDict, and dataclass schemas for --dir and exit.",
    )
    parser.add_argument(
        "--architecture",
        action="store_true",
        help="Print router module to shared dependency topology for --dir and exit.",
    )
    parser.add_argument(
        "--usages",
        type=str,
        default=None,
        metavar="SYMBOL",
        help="Print all routes in --dir referencing SYMBOL as a dependency or call and exit.",
    )
    parser.add_argument(
        "--export-markdown",
        type=str,
        default=None,
        metavar="QUERY",
        help="Print a Markdown route report for the first route in --dir matching QUERY and exit.",
    )
    parser.add_argument(
        "--export-html",
        type=str,
        default=None,
        metavar="QUERY",
        help="Print a standalone HTML route report for the first route in --dir matching QUERY and exit.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        metavar="PATH",
        help="Write --export-mermaid, --export-json, --export-markdown, or --export-html output to PATH.",
    )
    parser.add_argument(
        "--check-coverage",
        type=float,
        default=None,
        metavar="MIN_PCT",
        help="Fail with exit code 1 if resolved node coverage percentage for --dir is below MIN_PCT.",
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Print static diagnostic findings for --dir and exit.",
    )
    parser.add_argument(
        "--diagnostics-json",
        action="store_true",
        help="Print static diagnostic findings as JSON for --dir and exit.",
    )
    parser.add_argument(
        "--fail-on-errors",
        action="store_true",
        help="When used with --diagnostics or --diagnostics-json, exit with code 1 if any error-severity finding is reported.",
    )
    parser.add_argument(
        "--export-openapi",
        action="store_true",
        help="Print a static OpenAPI 3.1.0 JSON specification for --dir and exit.",
    )
    parser.add_argument(
        "--export-site",
        action="store_true",
        help="Print a self-contained single-file HTML docs site for all routes in --dir and exit.",
    )
    parser.add_argument(
        "--diff",
        type=Path,
        default=None,
        metavar="AFTER_DIR",
        help="Compare --dir (before) against AFTER_DIR (after) and print route/schema changes.",
    )
    parser.add_argument(
        "--diff-json",
        action="store_true",
        help="Emit --diff output as JSON instead of plain text.",
    )
    return parser


def _emit_output(text: str, out_path: Path | None) -> None:
    if out_path is not None:
        resolved = out_path.expanduser().resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(text, encoding="utf-8")
        print(f"Wrote {resolved}")
    else:
        print(text)


def _find_matching_route(routes, raw_query: str):
    query = (raw_query or "").strip().lower()
    match = next(
        (r for r in routes if query in f"{r.method} {r.path}".lower()),
        None,
    )
    if match is None:
        print(
            f"Error: no route matching '{raw_query}' found.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return match


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.token is not None and args.token.strip():
        os.environ["ATLAS_GITHUB_TOKEN"] = args.token.strip()
    headless = (
        args.list_routes
        or args.list_schemas
        or args.overview
        or args.overview_json
        or args.architecture
        or args.usages is not None
        or args.check_coverage is not None
        or args.diagnostics
        or args.diagnostics_json
        or args.export_openapi
        or args.export_site
        or args.diff is not None
        or args.export_dot is not None
        or args.export_mermaid is not None
        or args.export_json is not None
        or args.export_markdown is not None
        or args.export_html is not None
    )
    if headless and args.dir is None:
        print(
            "Error: --dir is required for headless analysis, export, or --check-coverage modes.",
            file=sys.stderr,
        )
        raise SystemExit(2)

    local_dir: Path | None = None
    if args.dir is not None:
        resolved = args.dir.expanduser().resolve()
        if not resolved.is_dir():
            print(f"Error: directory not found: {args.dir}", file=sys.stderr)
            raise SystemExit(2)
        local_dir = resolved

    if local_dir is not None and headless:
        svc = AnalysisService()
        summary = svc.analyze_local_directory(local_dir)
        if args.list_routes:
            for route in summary.routes:
                print(
                    f"{route.method:<7} {route.path}  ({route.handler_name} @ {route.file}:{route.decorator_line})"
                )
            return

        if args.overview_json:
            overview = svc.get_overview(summary.analysis_id)
            _emit_output(overview.model_dump_json(indent=2), args.out)
            return

        if args.overview:
            overview = svc.get_overview(summary.analysis_id)
            methods_str = ", ".join(
                f"{m}:{c}" for m, c in overview.method_counts.items()
            )
            print(f"Routes: {overview.total_routes} ({methods_str})")
            print(
                f"Nodes: {overview.total_resolved_nodes} resolved, {overview.total_unresolved_nodes} unresolved"
            )
            print(f"Hooks: {overview.hooks_count}")
            if overview.top_dependencies:
                print("Shared dependencies:")
                for dep in overview.top_dependencies:
                    print(f"  - {dep.name} ({dep.route_count} routes)")
            return

        if args.list_schemas:
            schemas = svc.get_schemas(summary.analysis_id).schemas
            if not schemas:
                print("No schemas found.")
                return
            for schema in schemas:
                print(
                    f"{schema.name} ({schema.kind}, {len(schema.fields)} fields)  {schema.file}:{schema.line}"
                )
            return

        if args.architecture:
            arch = svc.get_architecture(summary.analysis_id)
            print(
                f"Modules: {arch.modules_count}  Shared dependencies: {arch.shared_deps_count}"
            )
            by_id = {n.id: n for n in arch.nodes}
            for edge in arch.edges:
                src = by_id.get(edge.source)
                dst = by_id.get(edge.target)
                if src and dst:
                    print(
                        f"  {src.label} -> {dst.label} ({dst.kind}, {edge.weight} route(s))"
                    )
            return

        if args.usages is not None:
            res = svc.find_symbol_usages(summary.analysis_id, args.usages)
            if not res.usages:
                print(f"No routes use '{res.symbol}'.")
                return
            for item in res.usages:
                print(
                    f"{item.method:<7} {item.path}  [{item.relation}] ({item.handler_name})"
                )
            return

        if args.check_coverage is not None:
            overview = svc.get_overview(summary.analysis_id)
            total = overview.total_resolved_nodes + overview.total_unresolved_nodes
            pct = (overview.total_resolved_nodes / total * 100.0) if total > 0 else 0.0
            print(
                f"Coverage: {pct:.1f}% ({overview.total_resolved_nodes}/{total} resolved nodes)"
            )
            if pct < args.check_coverage:
                print(
                    f"Error: coverage {pct:.1f}% is below threshold {args.check_coverage:.1f}%.",
                    file=sys.stderr,
                )
                raise SystemExit(1)
            return

        if args.diagnostics_json:
            diag = svc.get_diagnostics(summary.analysis_id)
            _emit_output(diag.model_dump_json(indent=2), args.out)
            if args.fail_on_errors and diag.counts.get("error", 0) > 0:
                raise SystemExit(1)
            return

        if args.diagnostics:
            diag = svc.get_diagnostics(summary.analysis_id)
            print(
                f"Diagnostics: {diag.total} total "
                f"(error:{diag.counts.get('error', 0)}, "
                f"warning:{diag.counts.get('warning', 0)}, "
                f"info:{diag.counts.get('info', 0)})"
            )
            for item in diag.items:
                print(
                    f"  [{item.severity.upper()}] {item.code} — {item.message} ({item.file}:{item.line})"
                )
            if args.fail_on_errors and diag.counts.get("error", 0) > 0:
                raise SystemExit(1)
            return

        if args.export_openapi:
            spec = svc.get_openapi_spec(summary.analysis_id)
            _emit_output(json.dumps(spec, indent=2), args.out)
            return

        if args.export_site:
            details = [
                svc.get_route_detail(summary.analysis_id, r.id)
                for r in summary.routes
            ]
            overview = svc.get_overview(summary.analysis_id)
            diagnostics = svc.get_diagnostics(summary.analysis_id)
            _emit_output(
                repo_to_html_bundle(summary, details, overview, diagnostics),
                args.out,
            )
            return

        if args.diff is not None:
            after_dir = args.diff.expanduser().resolve()
            if not after_dir.is_dir():
                print(f"Error: directory not found: {args.diff}", file=sys.stderr)
                raise SystemExit(2)
            after_summary = svc.analyze_local_directory(after_dir)
            diff = diff_analyses(
                svc, summary.analysis_id, svc, after_summary.analysis_id
            )
            payload = (
                diff.model_dump_json(indent=2)
                if args.diff_json
                else format_diff_text(diff)
            )
            _emit_output(payload, args.out)
            return

        if args.export_html is not None:
            match = _find_matching_route(summary.routes, args.export_html)
            detail = svc.get_route_detail(summary.analysis_id, match.id)
            _emit_output(route_detail_to_html(detail, summary.repo), args.out)
            return

        if args.export_markdown is not None:
            match = _find_matching_route(summary.routes, args.export_markdown)
            detail = svc.get_route_detail(summary.analysis_id, match.id)
            _emit_output(route_detail_to_markdown(detail), args.out)
            return

        if args.export_json is not None:
            match = _find_matching_route(summary.routes, args.export_json)
            detail = svc.get_route_detail(summary.analysis_id, match.id)
            _emit_output(detail.model_dump_json(indent=2), args.out)
            return

        if args.export_dot is not None:
            match = _find_matching_route(summary.routes, args.export_dot)
            detail = svc.get_route_detail(summary.analysis_id, match.id)
            _emit_output(graph_to_dot(detail.route, detail.graph), args.out)
            return

        match = _find_matching_route(summary.routes, args.export_mermaid or "")
        detail = svc.get_route_detail(summary.analysis_id, match.id)
        _emit_output(graph_to_mermaid(detail.route, detail.graph), args.out)
        return

    if local_dir is not None:
        uvicorn.run(create_app(local_dir=local_dir), host=args.host, port=args.port)
    else:
        uvicorn.run("atlas.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
