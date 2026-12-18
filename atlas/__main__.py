"""CLI entrypoint to launch the Atlas web server (`python -m atlas`)."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import uvicorn

from atlas.app import create_app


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
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    local_dir: Path | None = None
    if args.dir is not None:
        resolved = args.dir.expanduser().resolve()
        if not resolved.is_dir():
            print(f"Error: directory not found: {args.dir}", file=sys.stderr)
            raise SystemExit(2)
        local_dir = resolved

    if local_dir is not None:
        uvicorn.run(create_app(local_dir=local_dir), host=args.host, port=args.port)
    else:
        uvicorn.run("atlas.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
