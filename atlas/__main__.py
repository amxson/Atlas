"""CLI entrypoint to launch the Atlas web server (`python -m atlas`)."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    host = os.environ.get("ATLAS_HOST", "127.0.0.1")
    port = int(os.environ.get("ATLAS_PORT", "8000"))
    uvicorn.run("atlas.app:app", host=host, port=port)


if __name__ == "__main__":
    main()
