"""CLI entrypoint to launch the Atlas web server (`python -m atlas`)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import uvicorn

from atlas.app import create_app
from atlas.export import graph_to_mermaid
from atlas.service import AnalysisService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m atlas",
        description="Run the Atlas FastAPI route and call-graph explorer.",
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
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if (args.list_routes or args.export_mermaid is not None) and args.dir is None:
        print(
            "Error: --dir is required with --list-routes or --export-mermaid.",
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

    if local_dir is not None and (
        args.list_routes or args.export_mermaid is not None
    ):
        svc = AnalysisService()
        summary = svc.analyze_local_directory(local_dir)
        if args.list_routes:
            for route in summary.routes:
                print(
                    f"{route.method:<7} {route.path}  ({route.handler_name} @ {route.file}:{route.decorator_line})"
                )
            return

        query = (args.export_mermaid or "").strip().lower()
        match = next(
            (
                r
                for r in summary.routes
                if query in f"{r.method} {r.path}".lower()
            ),
            None,
        )
        if match is None:
            print(
                f"Error: no route matching '{args.export_mermaid}' found.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        detail = svc.get_route_detail(summary.analysis_id, match.id)
        print(graph_to_mermaid(detail.route, detail.graph))
        return

    if local_dir is not None:
        uvicorn.run(create_app(local_dir=local_dir), host=args.host, port=args.port)
    else:
        uvicorn.run("atlas.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
