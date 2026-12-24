# Atlas

Atlas is a local web tool for reading FastAPI, Flask, Django/DRF, and Starlette codebases without running them. Paste a public GitHub repository URL—or point the CLI at a local folder—pick a detected route, and step through an interactive call and dependency graph where every edge links back to the source line behind it.

## What Atlas does today

- Downloads a GitHub repository archive strictly in memory (up to 15 MB zip, 250 Python files, 2.5 MB of source text), or scans a local directory passed with `--dir`. Set optional `ATLAS_GITHUB_TOKEN` (or `--token`) to raise API rate limits or access repositories your token can read.
- Parses Python source files as text using Python's standard `ast` module. Nothing from the target repository is imported or executed.
- Discovers FastAPI routes from literal and static f-string `@app.<method>` and `@router.<method>` decorators (for example `f"{API_PREFIX}/books"`), `@router.api_route(...)`, `@app.websocket` / `@router.websocket` (`WS`), imperative `add_api_route(...)` calls, `app.mount(...)` sub-applications, and chained `include_router(...)` prefixes backed by imported constants or static `Settings` class defaults.
- Discovers Flask routes from `@app.route(...)`, `@bp.route(...)`, shorthand HTTP verb decorators, `Blueprint(..., url_prefix=...)`, nested `register_blueprint(...)` chains, and `add_url_rule(...)` calls, extracting `<type:name>` path converters and surfacing `FastAPI`, `Flask`, `Django`, and `Starlette` framework badges in the repo bar and Overview modal.
- Discovers Django and Django REST Framework routes from `urlpatterns` (`path`, `re_path`, `url`), nested `include(...)` chains, function-based view decorators (`@api_view`, `@require_http_methods`, `@require_GET`, `@require_POST`, `@require_safe`), class-based views (`.as_view()` and DRF generic `APIView` subclasses), and `DefaultRouter` / `SimpleRouter` ViewSet registrations plus `@action` endpoints, extracting `<converter:name>` and regex `(?P<name>...)` path parameters.
- Discovers Starlette routes from `Route(...)`, `WebSocketRoute(...)`, nested `Mount(...)` trees, and imperative `app.add_route(...)` calls, extracting `{name:type}` path converters and surfacing `Middleware`, `lifespan`, and `exception_handlers` hooks.
- Detects FastAPI middleware, exception handlers, and lifespan hooks (`lifespan=`, `@app.on_event(...)`, `app.add_event_handler(...)`), Flask lifecycle hooks (`before_request`, `after_request`, `teardown_appcontext`, `teardown_request`, `@app.errorhandler(...)`, curried `app.errorhandler(Exc)(fn)`, and `register_error_handler(...)`), Django `MIDDLEWARE` entries in settings modules, and Starlette `middleware`, `lifespan`, and `exception_handlers`, listed in a collapsible hooks drawer in the repo bar.
- Extracts route metadata (`summary`, `deprecated`, `response_model`, `response_class`, `status_code`, `tags`, and `async` handler flags) shown as badges, summary chips, and resolved vs. unresolved counts alongside the prefix chain.
- Traces `Depends(...)` / `Security(...)` injections (including app-level `FastAPI(dependencies=[...])`, bare `Depends()` class-annotation shortcuts, `Annotated[..., Depends(...)]` and nested `Annotated` aliases, `Optional` / `Union` / `| None` type annotations, dependency factories, callable dependency classes, and `yield` cleanup dependencies), `BackgroundTasks.add_task(...)` callbacks, direct/module calls, and class methods (including inherited base-class methods on `self`, `cls`, or typed instances) up to 4 hops deep (capped at 28 nodes).
- Indexes Pydantic `BaseModel`, `SQLModel`, `TypedDict`, `@dataclass`, and DRF `Serializer` / `ModelSerializer` schemas (including inherited fields, `Field(...)` requiredness, and `Meta.fields`), attaching matched schemas and CBV/ViewSet `serializer_class` definitions to each route's collapsible Schema Inspector drawer and exposing `/api/analyses/{id}/schemas`.
- Extracts raised `HTTPException`, `WebSocketException`, Flask `abort(...)`, and Django/DRF `Http404`, `get_object_or_404(...)`, `PermissionDenied`, `NotFound`, `AuthenticationFailed`, `NotAuthenticated`, `ValidationError`, and `ParseError` errors across each route handler and its resolved helpers/dependencies (plus Django/DRF auth decorators and `permission_classes` / `authentication_classes` links) into clickable error chips that jump straight to the raise snippet in the evidence card.
- Shows a route parameter strip with color-coded source tags (`PATH`, `QUERY`, `HEADER`, `COOKIE`, `BODY`, `FORM`, `FILE`, `DEPENDS`, `INPUT`) above a clickable SVG graph (with `ASYNC` / `YIELD` badges, in-graph node search + `Enter` match stepping, connected neighborhood highlighting, clicking empty canvas to clear dimming, `100%` zoom reset, double-click `Fit`, `All` / `Resolved` / `Unresolved` filtering, hop-depth pills for `1–3` hops, an interactive corner SVG minimap when zoomed or on wide graphs, and fullscreen `Focus` mode via `z`) paired with a step-by-step walkthrough featuring syntax-highlighted Python snippets, **Call site** / **Definition** snippet tabs, `Copy file:line` / `Copy link` buttons, `#L` links back to GitHub, and reverse `"used by N routes"` pills in the evidence card (backed by `/api/analyses/{id}/usages`).
- Includes a tabbed Repository Overview modal (**Summary** / **Architecture** / **Schemas** / **Diagnostics** / **Files**, backed by `/overview`, `/architecture`, `/schemas`, `/diagnostics`, and `/files`) with method counts, a resolution coverage bar, app hooks, clickable shared dependencies, an interactive SVG module-to-dependency Architecture Map, indexed schemas, severity-filtered static diagnostics (`duplicate_route`, `unprotected_write`, `missing_response_model`, `high_unresolved_ratio`, `high_fanout`, `deprecated_route`, `path_param_mismatch`, `call_cycle`) with matching route badges, a searchable **Files** browser that opens any parsed file in the Source Reader, downloadable static **OpenAPI 3.1.0** (`/api/analyses/{id}/openapi.json`, preserving path converter types) and single-file offline **HTML Docs Site** (`/api/analyses/{id}/site.html`) exports, plus a **Compare** modal (backed by `/api/analyses/{id}/compare`) to diff dependencies, calls, and parameters between any two routes.
- Includes a `Ctrl+K` / `⌘K` **Command Palette** (`Search ⌘K` button) to search and jump across routes, analyzed files, schemas, and quick actions, plus a **Night Cartography** dark theme toggle (`Dark` / `Light` button or `t` key, saved in `localStorage` with `prefers-color-scheme` fallback).
- Includes a read-only **View file** Source Reader modal (backed by `/api/analyses/{id}/files` and `/api/analyses/{id}/file`, served strictly from memory with traversal checks) that opens the full syntax-highlighted file scrolled straight to the target line with clickable line-number copying, route quick-jump chips, and GitHub links.
- Supports filtering routes by HTTP method, grouping by tag or prefix, searching inside called functions and dependencies (`Calls` toggle backed by `/api/analyses/{id}/search`), recent repository history, keyboard shortcuts (`Ctrl+K` / `⌘K`, `←` / `→`, `j` / `k` routes, `o` overview, `z` focus, `f` Fit, `+` / `-` / `0` zoom, `v` orientation, `t` theme, `/`, `Esc`, `?`), URL hash state (`#repo=...&route=...&step=...`), snapshot diffing (`--diff` / `--diff-json`), and exporting the active route graph as `Mermaid`, Graphviz `DOT` (`--export-dot`), standalone `SVG`, 2x `PNG`, `JSON`, a copied `cURL` request snippet, a copied Markdown (`MD`) report (including `response_class`, raised errors, and schemas), or a self-contained downloadable `HTML` report (`/api/analyses/{id}/routes/{route_id}/report.html`).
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

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser. Installing the package also adds the `atlas` console script (`atlas --version`). You can pass `--dir <path>` to inspect a local FastAPI, Flask, Django, or Starlette project directly on startup, set `--host` / `--port` / `--token` (or `ATLAS_HOST`, `ATLAS_PORT`, `ATLAS_GITHUB_TOKEN`), or run headless commands and CI coverage gates:

```powershell
atlas --version
atlas --dir tests/fixtures/bookstore_api --list-routes
atlas --dir tests/fixtures/bookstore_api --list-schemas
atlas --dir tests/fixtures/bookstore_api --overview
atlas --dir tests/fixtures/bookstore_api --overview-json --out overview.json
atlas --dir tests/fixtures/flask_notes_api --overview
atlas --dir tests/fixtures/django_tasks_api --overview
atlas --dir tests/fixtures/starlette_api --overview
atlas --dir tests/fixtures/bookstore_api --architecture
atlas --dir tests/fixtures/bookstore_api --usages get_db
atlas --dir tests/fixtures/bookstore_api --check-coverage 50
atlas --dir tests/fixtures/bookstore_api --diagnostics
atlas --dir tests/fixtures/bookstore_api --diagnostics --fail-on-errors
atlas --dir tests/fixtures/bookstore_api --diagnostics-json --fail-on-errors --out diagnostics.json
atlas --dir tests/fixtures/bookstore_api --export-openapi --out openapi.json
atlas --dir tests/fixtures/bookstore_api --export-site --out docs.html
atlas --dir v1_api --diff v2_api
atlas --dir v1_api --diff v2_api --diff-json --out diff.json
atlas --dir tests/fixtures/bookstore_api --export-mermaid "/api/v1/books/{book_id}"
atlas --dir tests/fixtures/bookstore_api --export-dot "/api/v1/books/{book_id}" --out route.dot
atlas --dir tests/fixtures/bookstore_api --export-json "/api/v1/books/{book_id}"
atlas --dir tests/fixtures/bookstore_api --export-markdown "/api/v1/books/{book_id}"
atlas --dir tests/fixtures/bookstore_api --export-html "/api/v1/books/{book_id}" --out report.html
```

Or run Atlas inside Docker:

```bash
docker build -t atlas .
docker run --rm -p 8000:8000 atlas
```

To run the test suites (also checked by `.github/workflows/ci.yml`):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
node --test tests/test_layout.mjs tests/test_navigation.mjs tests/test_export.mjs tests/test_highlight.mjs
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
- **Out of scope today**: user accounts, frameworks other than FastAPI, Flask, Django/DRF, and Starlette (such as Express or Go), and runtime tracing. (Private GitHub repositories require setting `ATLAS_GITHUB_TOKEN` or `--token`.)

## Third-party notices

Atlas relies on FastAPI, Starlette, Pydantic, Uvicorn, HTTPX, and pytest. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for package licenses and copyright notices.
