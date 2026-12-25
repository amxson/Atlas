# Atlas

Paste a GitHub link to a FastAPI, Flask, Django or Starlette project and see every route it serves, what each one calls, and the source line behind every step. Atlas reads the code as text. It never imports or runs it.

**[Try it at atlas.amarasfaw.com](https://atlas.amarasfaw.com)**

![A DELETE route traced through its helper functions, with the source shown beside the graph](docs/screenshot.png)

## Does it find the right routes?

Measured on 13 public projects at pinned commits, against the OpenAPI file each one publishes or a complete route list read from the source:

| Repository | Framework | Checked against | Routes found | Wrong extras |
|---|---|---|---:|---:|
| [fastapi-crud-async](https://github.com/testdrivenio/fastapi-crud-async) | FastAPI | list read from source | 6 of 6 (100%) | 0 |
| [fastapi-realworld-example-app](https://github.com/nsidnev/fastapi-realworld-example-app) | FastAPI | list read from source | 19 of 19 (100%) | 0 |
| [polar](https://github.com/polarsource/polar) | FastAPI | published OpenAPI | 178 of 178 (100%) | n/a |
| [prefect](https://github.com/PrefectHQ/prefect) | FastAPI | published OpenAPI | 179 of 180 (99%) | n/a |
| [airflow](https://github.com/apache/airflow) | FastAPI | published OpenAPI | 140 of 140 (100%) | n/a |
| [skyvern](https://github.com/Skyvern-AI/skyvern) | FastAPI | published OpenAPI | 76 of 105 (72%) | n/a |
| [flasky](https://github.com/miguelgrinberg/flasky) | Flask | list read from source | 50 of 50 (100%) | 0 |
| [microblog-api](https://github.com/miguelgrinberg/microblog-api) | Flask | list read from source | 27 of 27 (100%) | 0 |
| [flask-realworld-example-app](https://github.com/gothinkster/flask-realworld-example-app) | Flask | list read from source | 19 of 19 (100%) | 0 |
| [django-realworld-example-app](https://github.com/gothinkster/django-realworld-example-app) | Django | list read from source | 19 of 19 (100%) | 0 |
| [weblate](https://github.com/WeblateOrg/weblate) | Django | published OpenAPI | 180 of 224 (80%) | n/a |
| [netbox](https://github.com/netbox-community/netbox) | Django | published OpenAPI | 858 of 1256 (68%) | n/a |
| [authentik](https://github.com/goauthentik/authentik) | Django | published OpenAPI | 0 of 1212 (0%) | n/a |

Projects that build their routes while running are the weak spot, and authentik is the clearest case. Atlas was improved using these projects, so expect lower scores on unusual code it has not met. [benchmarks/](benchmarks/) has the method, the first scores before tuning, and a script to repeat it.

## What you get

- **Routes** with their full prefix, parameters, response model, raised errors and schemas.
- **A call graph** per route through dependencies, helpers and class methods, up to four hops deep. Calls Atlas cannot follow are marked *Unresolved* instead of guessed.
- **A walkthrough** that steps through the graph with the code beside it.
- **Checks** for duplicate routes, writes with no visible auth, path parameters that do not match the handler, and call cycles.
- **Exports** to OpenAPI, Mermaid, Graphviz, Markdown and a single offline HTML page.

## Run it yourself

Requires Python 3.11 or newer.

```bash
git clone https://github.com/amxson/Atlas.git
cd Atlas
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
atlas                            # opens on http://127.0.0.1:8000
```

Or with Docker: `docker build -t atlas . && docker run --rm -p 8000:8000 atlas`

Local copies can also read a folder on your computer, and private repositories if you set `ATLAS_GITHUB_TOKEN`:

```bash
atlas --dir path/to/project                                    # browse it in the web UI
atlas --dir path/to/project --list-routes
atlas --dir path/to/project --export-openapi --out openapi.json
atlas --dir path/to/project --diagnostics --fail-on-errors     # for CI
atlas --dir old_version --diff new_version                     # what changed between two versions
atlas --help                                                   # everything else
```

## Limits

- Routes, prefixes and calls decided at runtime are skipped, with a warning where Atlas can tell. Database calls such as `db.execute(...)` usually show as unresolved.
- `tests/`, `migrations/`, `alembic/`, `docs/` and virtual environments are ignored.
- "No visible auth" means none was found in the code. Protection added by middleware or a gateway may not be seen.
- One analysis reads up to 3,000 Python files, 25 MB of source and 1 MB per file. The public site allows 2,000 files, 20 MB and 512 KB, and 30 analyses per visitor every ten minutes. Results that were cut short say so.

## Tests

```bash
pytest
node --test tests/*.mjs
```

The page is plain JavaScript with no build step. Dependencies and their licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
