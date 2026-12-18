# Atlas

Atlas is a local web tool for reading FastAPI codebases without running them. Paste a public GitHub repository URL—or point the CLI at a local folder—pick a detected route, and step through an interactive call and dependency graph where every edge links back to the source line behind it.

## What Atlas does today

- Downloads a public GitHub repository archive strictly in memory (up to 15 MB zip, 250 Python files, 2.5 MB of source text), or scans a local directory passed with `--dir`.
- Parses Python source files as text using Python's standard `ast` module. Nothing from the target repository is imported or executed.
- Discovers FastAPI routes from literal `@app.<method>` and `@router.<method>` decorators, `@router.api_route(...)`, `@app.websocket` / `@router.websocket` (`WS`), imperative `add_api_route(...)` calls, and chained `include_router(...)` prefixes (including imported constants and static `Settings` class defaults).
- Extracts route metadata (`response_model`, `status_code`, and tags) and displays resolved vs. unresolved counts alongside the prefix chain.
- Traces `Depends(...)` / `Security(...)` injections (including `Annotated[..., Depends(...)]`, dependency factories, and callable dependency classes), direct function calls, module calls, and class instance calls inferred from annotations or `Depends(...)` up to 4 hops deep (capped at 28 nodes).
- Builds a clickable SVG graph (with connected neighborhood highlighting) and a matching step-by-step walkthrough with line-numbered code snippets, `Copy file:line` / `Copy link` buttons, and `#L` links back to GitHub.
- Supports grouping routes by tag or prefix, keyboard navigation (`←` / `→`, `/`, `Esc`, `?`), shareable URL hash state (`#repo=...&route=...&step=...`), and copying the active route graph as `Mermaid` or `JSON`.
- Marks external imports, unannotated object methods, and chained or dynamic calls clearly as **Unresolved** instead of guessing.

## How to run it

Requires Python 3.11+ (tested on Python 3.13.16).

### Windows (PowerShell)

```powershell
git clone https://github.com/amxson/Atlas.git
cd Atlas
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m atlas
```

### macOS / Linux

```bash
git clone https://github.com/amxson/Atlas.git
cd Atlas
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m atlas
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. You can pass `--dir <path>` to inspect a local FastAPI project directly on startup, or set `--host` / `--port` (or `ATLAS_HOST` and `ATLAS_PORT`):

```powershell
.\.venv\Scripts\python.exe -m atlas --dir ..\my-fastapi-app --port 8080
```

To run the test suites (also checked by `.github/workflows/ci.yml`):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
node --test tests/test_layout.mjs tests/test_navigation.mjs tests/test_export.mjs
```

## Example

1. Start Atlas and click **Sample repo** (or paste `https://github.com/testdrivenio/fastapi-crud-async` and click **Analyze**).
2. Atlas parses the 8 Python files and lists 6 routes (`GET /notes`, `POST /notes`, `GET /notes/{id}`, `PUT /notes/{id}`, `DELETE /notes/{id}`, `GET /ping`).
3. Click `DELETE /notes/{id}` (`delete_note` at `src/app/api/notes.py:52`):
   - Line 54 jumps to `crud.get` (`src/app/api/crud.py:10`), which highlights unresolved SQLAlchemy/database calls at lines 11 and 12.
   - Line 56 shows an unresolved external call to `fastapi.HTTPException`.
   - Line 58 jumps to `crud.delete` (`src/app/api/crud.py:31`), which highlights unresolved calls at lines 32 and 33.

## What the parser misses

Because Atlas reads static Python ASTs without executing code, it currently skips or leaves unlinked:

- **Dynamic or non-literal route paths and prefixes**, such as `f"/{DYNAMIC}"` or runtime/env-loaded settings without static defaults in `Settings`. (Dynamic paths are skipped with a warning; unresolved runtime prefixes fall back to the literal segments around them.)
- **Files with syntax newer than the host Python version** (for example, unparenthesized `except A, B:` from Python 3.14 when running on Python 3.13; Atlas skips the file with a warning instead of crashing).
- **Dynamic dispatch, monkeypatched routers, and unannotated attribute calls**, such as `db.execute(...)` or chained ORM calls like `notes.select().where(...)`.
- **Skipped directories and large repos**: `tests/`, `test/`, `migrations/`, `alembic/`, `docs/`, virtualenvs, and files over 256 KB are ignored, and repositories exceeding the archive or file caps are stopped cleanly with a notice.
- **Out of scope today**: user accounts, non-FastAPI frameworks, runtime tracing, and private GitHub repositories.

## Third-party notices

Atlas relies on FastAPI, Starlette, Pydantic, Uvicorn, HTTPX, and pytest. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for package licenses and copyright notices.
