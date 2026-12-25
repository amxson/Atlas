# Benchmark

`run.py` downloads 13 public repositories at pinned commits, lists their routes with Atlas, and compares the result with a known answer. Nothing from those repositories is imported or run.

- **Large projects** publish an OpenAPI file. The score is how many of its method and path pairs Atlas finds. Parameter names are ignored because generators rename them. Extra routes are not counted, since published specs leave out internal ones.
- **Small projects** are compared with a complete list in `expected/`, made by reading their source, so routes Atlas invents are counted too.

```bash
pip install -e ".[bench]"
python benchmarks/run.py                    # about 600 MB of downloads
python benchmarks/run.py flasky --misses    # one repository, listing what was missed
```

## Results for 0.5.0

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

## How far to trust these numbers

Atlas was fixed while looking at these repositories, so they show what it handles, not what it will score on a project it has never seen. Six of the large ones were first scored before any fix aimed at them:

| | First score | Now |
|---|---:|---:|
| airflow | 100% | 100% |
| prefect | 99% | 99% |
| skyvern | 35% | 72% |
| weblate | 6% | 80% |
| netbox | failed to analyze | 68% |
| authentik | 0% | 0% |

Polar was used while fixing the FastAPI patterns, so it has no untouched first score.

## What is still missed

- **authentik** builds its URL list in a loop over installed apps at runtime. There is nothing in the source to read.
- **netbox** uses its own router class that adds bulk `PUT`, `PATCH` and `DELETE` routes at runtime.
- **skyvern** serves the same handlers under a second set of paths added at runtime, and its published spec includes endpoints that exist only in its cloud product.
- **weblate** has lookups made of several fields, and URL lists assembled by a function call.
