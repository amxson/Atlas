# Atlas

Atlas is a local web tool for reading FastAPI codebases without running them. Paste a public GitHub repository URL—or point the CLI at a local folder—pick a detected route, and step through an interactive call and dependency graph where every edge links back to the source line behind it.

## What Atlas does today

- Downloads a GitHub repository archive strictly in memory (up to 15 MB zip, 250 Python files, 2.5 MB of source text), or scans a local directory passed with `--dir`. Set optional `ATLAS_GITHUB_TOKEN` (or `--token`) to raise API rate limits or access repositories your token can read.
- Parses Python source files as text using Python's standard `ast` module. Nothing from the target repository is imported or executed.
- Discovers FastAPI routes from literal and static f-string `@app.<method>` and `@router.<method>` decorators (for example `f"{API_PREFIX}/books"`), `@router.api_route(...)`, `@app.websocket` / `@router.websocket` (`WS`), imperative `add_api_route(...)` calls, `app.mount(...)` sub-applications, and chained `include_router(...)` prefixes backed by imported constants or static `Settings` class defaults.
- Detects app-level FastAPI middleware, exception handlers, and lifespan hooks (`lifespan=`, `@app.on_event(...)`, and `app.add_event_handler(...)`), listed in a collapsible hooks drawer in the repo bar, plus route metadata (`summary`, `deprecated`, `response_model`, `response_class`, `status_code`, `tags`, and `async` handler flags) shown as badges, summary chips, and resolved vs. unresolved counts alongside the prefix chain.
- Traces `Depends(...)` / `Security(...)` injections (including app-level `FastAPI(dependencies=[...])`, bare `Depends()` class-annotation shortcuts, `Annotated[..., Depends(...)]` and nested `Annotated` aliases, `Optional` / `Union` / `| None` type annotations, dependency factories, callable dependency classes, and `yield` cleanup dependencies), `BackgroundTasks.add_task(...)` callbacks, direct/module calls, and class methods (including inherited base-class methods on `self`, `cls`, or typed instances) up to 4 hops deep (capped at 28 nodes).
- Indexes Pydantic `BaseModel`, `SQLModel`, `TypedDict`, and `@dataclass` schemas (including inherited fields and `Field(...)` requiredness), attaching matched schemas to each route's collapsible Schema Inspector drawer and exposing `/api/analyses/{id}/schemas`.
- Extracts raised `HTTPException` and `WebSocketException` errors across each route handler and its resolved helpers/dependencies into clickable error chips that jump straight to the raise snippet in the evidence card.
- Shows a route parameter strip with color-coded source tags (`PATH`, `QUERY`, `HEADER`, `COOKIE`, `BODY`, `FORM`, `FILE`, `DEPENDS`, `INPUT`) above a clickable SVG graph (with `ASYNC` / `YIELD` badges, in-graph node search + `Enter` match stepping, connected neighborhood highlighting, clicking empty canvas to clear dimming, `100%` zoom reset, double-click `Fit`, `All` / `Resolved` / `Unresolved` filtering, and fullscreen `Focus` mode via `z`) paired with a step-by-step walkthrough featuring **Call site** / **Definition** snippet tabs, `Copy file:line` / `Copy link` buttons, `#L` links back to GitHub, and reverse `"used by N routes"` pills in the evidence card (backed by `/api/analyses/{id}/usages`).
- Includes a tabbed Repository Overview modal (**Summary** / **Architecture** / **Schemas**, backed by `/overview`, `/architecture`, and `/schemas`) with method counts, a resolution coverage bar, app hooks, clickable shared dependencies, an interactive SVG module-to-dependency Architecture Map, and indexed schemas, plus a **Compare** modal (backed by `/api/analyses/{id}/compare`) to diff dependencies, calls, and parameters between any two routes.
- Supports filtering routes by HTTP method, grouping by tag or prefix, searching inside called functions and dependencies (`Calls` toggle backed by `/api/analyses/{id}/search`), recent repository history, keyboard shortcuts (`←` / `→`, `j` / `k` routes, `o` overview, `z` focus, `f` Fit, `v` orientation, `/`, `Esc`, `?`), URL hash state (`#repo=...&route=...&step=...`), and exporting the active route graph as `Mermaid`, standalone `SVG`, 2x `PNG`, `JSON`, or a copied Markdown (`MD`) report (including `response_class`, raised errors, and schemas).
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

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. You can pass `--dir <path>` to inspect a local FastAPI project directly on startup, set `--host` / `--port` / `--token` (or `ATLAS_HOST`, `ATLAS_PORT`, `ATLAS_GITHUB_TOKEN`), or inspect data headlessly with `--list-routes`, `--list-schemas`, `--overview`, `--architecture`, `--usages`, `--export-mermaid`, `--export-json`, and `--export-markdown`:

```powershell
.\.venv\Scripts\python.exe -m atlas --dir ..\my-fastapi-app --port 8080
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --list-routes
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --list-schemas
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --overview
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --architecture
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --usages get_db
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --export-mermaid "/api/v1/books/{book_id}"
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --export-json "/api/v1/books/{book_id}"
.\.venv\Scripts\python.exe -m atlas --dir tests/fixtures/bookstore_api --export-markdown "/api/v1/books/{book_id}"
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

- **Non-static or runtime route paths and prefixes**: static f-strings backed by module constants or `Settings` defaults are evaluated, while runtime expressions (like `f"/{DYNAMIC}"`) and env-loaded settings without static defaults are skipped with a warning or fall back to the literal segments around them.
- **Files with syntax newer than the host Python version** (for example, unparenthesized `except A, B:` from Python 3.14 when running on Python 3.13; Atlas skips the file with a warning instead of crashing).
- **Dynamic dispatch, monkeypatched routers, and unannotated attribute calls**, such as `db.execute(...)` or chained ORM calls like `notes.select().where(...)`.
- **Skipped directories and large repos**: `tests/`, `test/`, `migrations/`, `alembic/`, `docs/`, virtualenvs, and files over 256 KB are ignored, and repositories exceeding the archive or file caps are stopped cleanly with a notice.
- **Out of scope today**: user accounts, non-FastAPI frameworks, and runtime tracing. (Private GitHub repositories require setting `ATLAS_GITHUB_TOKEN` or `--token`.)

## Third-party notices

Atlas relies on FastAPI, Starlette, Pydantic, Uvicorn, HTTPX, and pytest. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for package licenses and copyright notices.
