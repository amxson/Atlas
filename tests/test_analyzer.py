"""Unit tests for the static AST FastAPI analyzer."""

from pathlib import Path

from atlas.analyzer import RepositoryAnalyzer
from atlas.models import RepoMetadata

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "bookstore_api"


def _load_fixture_files() -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(FIXTURE_DIR.rglob("*.py")):
        rel = path.relative_to(FIXTURE_DIR).as_posix()
        files[rel] = path.read_text(encoding="utf-8")
    return files


def _github_meta() -> RepoMetadata:
    return RepoMetadata(
        owner="example",
        repo="bookstore-api",
        ref="main",
        html_url="https://github.com/example/bookstore-api",
        source_type="github",
    )


def test_discover_routes_from_bookstore_fixture():
    analyzer = RepositoryAnalyzer(_load_fixture_files(), _github_meta())
    summary = analyzer.build_summary("test-id")

    assert summary.stats.files_parsed == 8
    assert summary.stats.files_skipped == 0
    assert any("dynamic route path" in w.lower() for w in summary.warnings)

    route_pairs = {(r.method, r.path) for r in summary.routes}
    assert route_pairs == {
        ("GET", "/health"),
        ("GET", "/api/v1/books/"),
        ("GET", "/api/v1/books/{book_id}"),
        ("POST", "/api/v1/books/"),
        ("GET", "/api/v1/books/stats"),
        ("HEAD", "/api/v1/books/stats"),
        ("GET", "/api/v1/books/nested/literal"),
    }

    get_book = next(r for r in summary.routes if r.path == "/api/v1/books/{book_id}")
    assert get_book.handler_name == "get_book"
    assert get_book.file == "app/routers/books.py"
    assert get_book.prefix_chain == ["/api/v1", "/books"]
    assert get_book.tags == ["books"]
    assert get_book.github_url == (
        f"https://github.com/example/bookstore-api/blob/main/app/routers/books.py#L{get_book.decorator_line}"
    )


def test_route_graph_resolves_depends_calls_and_unresolved_links():
    files = _load_fixture_files()
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("test-id")

    get_book = next(r for r in summary.routes if r.path == "/api/v1/books/{book_id}")
    graph = analyzer.build_route_graph(get_book.id)

    labels = {n.label: n for n in graph.nodes}
    assert "GET /api/v1/books/{book_id}" in labels
    assert "require_api_key" in labels
    assert "get_db" in labels
    assert "fetch_book" in labels
    assert "format_book" in labels
    assert "normalize_isbn" in labels
    assert "HTTPException" in labels
    assert "open_session" in labels
    assert "db.execute" in labels

    # Check resolved vs unresolved classification.
    assert labels["get_db"].resolved is True
    assert labels["get_db"].kind == "dependency"
    assert labels["fetch_book"].resolved is True
    assert labels["open_session"].resolved is False
    assert labels["open_session"].kind == "unresolved"
    assert labels["db.execute"].resolved is False
    assert labels["HTTPException"].resolved is False
    assert "External import" in (labels["HTTPException"].reason or "")

    # Verify edge line numbers match actual source lines in fixture files.
    for edge in graph.edges:
        src_lines = files[edge.file].splitlines()
        actual_line = src_lines[edge.line - 1].strip()
        assert edge.code == actual_line
        assert edge.snippet is not None
        assert edge.snippet.highlight_line == edge.line
        assert edge.github_url == (
            f"https://github.com/example/bookstore-api/blob/main/{edge.file}#L{edge.line}"
        )


def test_route_graph_tracks_local_class_instance_methods():
    analyzer = RepositoryAnalyzer(_load_fixture_files(), _github_meta())
    summary = analyzer.build_summary("test-id")
    create_book = next(
        r for r in summary.routes if r.method == "POST" and r.path == "/api/v1/books/"
    )
    graph = analyzer.build_route_graph(create_book.id)
    node_labels = {n.label for n in graph.nodes}
    assert "CatalogService" in node_labels
    assert "CatalogService.add_book" in node_labels
    assert "CatalogService._persist" in node_labels
    assert "normalize_isbn" in node_labels
    assert "self.db.execute" in node_labels


def test_syntax_error_and_recursion_cycle_and_bounds():
    files = {
        "broken.py": "def nope(:\n    pass\n",
        "main.py": """
from fastapi import FastAPI

app = FastAPI()

def ping(n: int):
    if n > 0:
        return pong(n - 1)
    return 0

def pong(n: int):
    return ping(n)

@app.get("/cycle")
def run_cycle():
    return ping(3)
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("cycle-id")

    assert summary.stats.files_total == 2
    assert summary.stats.files_parsed == 1
    assert summary.stats.files_skipped == 1
    assert any("syntax error" in w.lower() for w in summary.warnings)
    assert len(summary.routes) == 1

    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label for n in graph.nodes}
    assert {"GET /cycle", "ping", "pong"} <= labels
    # Cycle edge from pong -> ping must exist without infinite recursion.
    edge_pairs = {(e.source, e.target) for e in graph.edges}
    assert ("fn:main.pong", "fn:main.ping") in edge_pairs


def test_src_layout_relative_imports_and_chained_routers():
    files = {
        "src/svc/__init__.py": "",
        "src/svc/main.py": """
from fastapi import FastAPI
from .api.v1 import api_router

def create_app():
    app = FastAPI()
    app.include_router(api_router, prefix="/api")
    return app
""",
        "src/svc/api/__init__.py": "",
        "src/svc/api/v1.py": """
from fastapi import APIRouter
from .items import router as items_router

api_router = APIRouter(prefix="/v1")
api_router.include_router(items_router, prefix="/items")
""",
        "src/svc/api/items.py": """
from fastapi import APIRouter

router = APIRouter()

def helper():
    return external_call()

@router.get("/{item_id}")
async def read_item(item_id: str):
    return helper()
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("src-id")
    assert len(summary.routes) == 1
    route = summary.routes[0]
    assert route.path == "/api/v1/items/{item_id}"
    assert route.prefix_chain == ["/api", "/v1", "/items"]

    graph = analyzer.build_route_graph(route.id)
    assert {n.label for n in graph.nodes} == {
        "GET /api/v1/items/{item_id}",
        "helper",
        "external_call",
    }


def test_conditional_include_router_and_chained_call_reason():
    files = {
        "main.py": """
from fastapi import APIRouter, FastAPI

app = FastAPI()
api = APIRouter(prefix="/api")
dev_router = APIRouter(prefix="/dev")

@dev_router.get("/ping")
def dev_ping():
    return db.query().filter().all()

if True:
    api.include_router(dev_router)
app.include_router(api)
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("cond-id")
    assert len(summary.routes) == 1
    assert summary.routes[0].path == "/api/dev/ping"

    graph = analyzer.build_route_graph(summary.routes[0].id)
    reasons = [n.reason for n in graph.nodes if not n.resolved]
    assert any("Chained call on unresolved return value" in (r or "") for r in reasons)


def test_literal_string_and_container_methods_are_ignored():
    files = {
        "main.py": """
from fastapi import FastAPI

app = FastAPI()

class ArticleNotFound(Exception):
    pass

@app.delete("/articles/{slug}")
def delete_article(slug: str):
    msg = "article with slug {0} does not exist".format(slug)
    joined = ", ".join(["a", "b"]).strip()
    if not slug:
        raise ArticleNotFound(msg)
    return {"slug": joined, "ok": external_delete(slug)}
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("lit-id")
    assert len(summary.routes) == 1

    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label for n in graph.nodes}
    assert "ArticleNotFound" in labels
    assert "external_delete" in labels
    assert not any(".format" in lbl or ".join" in lbl or ".strip" in lbl for lbl in labels)
    assert not any(n.reason == "Dynamic call expression" for n in graph.nodes)


def test_dependency_factory_closure_and_ifexp_and_callable_class():
    files = {
        "main.py": """
from fastapi import Depends, FastAPI, Security
from fastapi.security import OAuth2PasswordBearer

app = FastAPI()


def get_conn():
    return open_conn()


def get_repo(repo_cls):
    def _get_repo(conn=Depends(get_conn)):
        return repo_cls(conn)

    return _get_repo


class CustomHeader:
    def __init__(self, name: str):
        self.name = name

    async def __call__(self):
        return read_header()


def _auth_req(hdr=Security(CustomHeader(name="X-Key"))):
    return hdr


def _auth_opt(token=Depends(OAuth2PasswordBearer(tokenUrl="/token"))):
    return token


def get_auth(required: bool = True):
    return _auth_req if required else _auth_opt


class BookRepo:
    pass


@app.get("/items")
def list_items(
    repo=Depends(get_repo(BookRepo)),
    user=Depends(get_auth(required=False)),
):
    return {"ok": True}
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("dep-factory-id")
    assert len(summary.routes) == 1

    graph = analyzer.build_route_graph(summary.routes[0].id)
    nodes_by_label = {n.label: n for n in graph.nodes}

    assert "get_repo" in nodes_by_label
    assert "_get_repo" in nodes_by_label
    assert "get_conn" in nodes_by_label
    assert "get_auth" in nodes_by_label
    assert "_auth_req" in nodes_by_label
    assert "_auth_opt" in nodes_by_label
    assert "CustomHeader.__call__" in nodes_by_label
    assert "OAuth2PasswordBearer(tokenUrl='/token')" in nodes_by_label

    assert nodes_by_label["get_repo"].kind == "dependency"
    assert nodes_by_label["_get_repo"].kind == "dependency"
    assert nodes_by_label["CustomHeader.__call__"].resolved is True
    assert nodes_by_label["CustomHeader.__call__"].kind == "dependency"

    ext_oauth = nodes_by_label["OAuth2PasswordBearer(tokenUrl='/token')"]
    assert ext_oauth.resolved is False
    assert "External import" in (ext_oauth.reason or "")

    assert not any(n.reason == "Dynamic dependency expression" for n in graph.nodes)

    edge_lines = {(e.target, e.line) for e in graph.edges}
    assert ("fn:main.get_repo", 45) in edge_lines
    assert ("fn:main.get_repo._get_repo", 16) in edge_lines
    assert ("fn:main.get_conn", 13) in edge_lines
    assert ("fn:main.get_auth", 46) in edge_lines
    assert ("fn:main._auth_req", 36) in edge_lines
    assert ("fn:main._auth_opt", 36) in edge_lines


def test_settings_class_attributes_and_imported_const_router_prefixes():
    files = {
        "app/__init__.py": "",
        "app/config.py": """
SHARED_PREFIX = "/v2"


class BaseSettings:
    api_prefix: str = "/api"


class AppSettings(BaseSettings):
    API_V1_STR: str = "/api/v1"


settings = AppSettings()


def get_app_settings() -> AppSettings:
    return settings
""",
        "app/routers.py": """
from fastapi import APIRouter
from app.config import SHARED_PREFIX

items_router = APIRouter(prefix=SHARED_PREFIX)


@items_router.get("/items")
def list_items():
    return []
""",
        "app/main.py": """
from fastapi import FastAPI
from app.config import get_app_settings, settings
from app.routers import items_router

app = FastAPI()
app.include_router(items_router, prefix=settings.API_V1_STR)


def create_alt_app():
    cfg = get_app_settings()
    alt = FastAPI()
    alt.include_router(items_router, prefix=cfg.api_prefix)
    return alt
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("settings-prefix-id")
    paths = {(r.method, r.path) for r in summary.routes}
    assert ("GET", "/api/v1/v2/items") in paths
    assert ("GET", "/api/v2/items") in paths


def test_imperative_add_api_route_across_modules_and_factory():
    files = {
        "app/__init__.py": "",
        "app/handlers.py": """
def status_handler():
    return read_status()
""",
        "app/main.py": """
from fastapi import APIRouter, FastAPI
from app.handlers import status_handler

app = FastAPI()
router = APIRouter(prefix="/v1")


def create_item():
    return save_item()


router.add_api_route("/items", create_item, methods=["POST", "PUT"], tags=["items"])
app.include_router(router)


def build_app():
    factory_app = FastAPI()

    def local_health():
        return {"ok": True}

    factory_app.add_api_route("/healthz", local_health)
    factory_app.add_api_route(path="/status", endpoint=status_handler, methods=["GET"])
    return factory_app
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("add-api-route-id")
    route_pairs = {(r.method, r.path, r.handler_name) for r in summary.routes}
    assert ("POST", "/v1/items", "create_item") in route_pairs
    assert ("PUT", "/v1/items", "create_item") in route_pairs
    assert ("GET", "/healthz", "local_health") in route_pairs
    assert ("GET", "/status", "status_handler") in route_pairs

    status_route = next(r for r in summary.routes if r.path == "/status")
    graph = analyzer.build_route_graph(status_route.id)
    assert "read_status" in {n.label for n in graph.nodes}


def test_websocket_routes_and_add_api_websocket_route():
    files = {
        "main.py": """
from fastapi import APIRouter, Depends, FastAPI

app = FastAPI()
ws_router = APIRouter(prefix="/ws")


def verify_ws_token():
    return check_jwt()


@app.websocket("/live")
async def live_socket(ws):
    await ws.accept()


@ws_router.websocket("/chat")
async def chat_socket(ws, user=Depends(verify_ws_token)):
    return handle_chat(ws, user)


async def stream_handler(ws):
    return stream_events(ws)


ws_router.add_api_websocket_route("/stream", stream_handler)
app.include_router(ws_router, prefix="/api")
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("ws-id")
    ws_routes = {(r.method, r.path, r.handler_name) for r in summary.routes}
    assert ("WS", "/live", "live_socket") in ws_routes
    assert ("WS", "/api/ws/chat", "chat_socket") in ws_routes
    assert ("WS", "/api/ws/stream", "stream_handler") in ws_routes

    chat_route = next(r for r in summary.routes if r.path == "/api/ws/chat")
    graph = analyzer.build_route_graph(chat_route.id)
    labels = {n.label for n in graph.nodes}
    assert {"WS /api/ws/chat", "verify_ws_token", "check_jwt", "handle_chat"} <= labels


def test_extracts_response_model_and_status_code():
    files = {
        "main.py": """
from fastapi import FastAPI, status

app = FastAPI()


class ItemOut:
    pass


@app.get("/items", response_model=list[ItemOut], status_code=200)
def list_items():
    return []


@app.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_item(item_id: str):
    return None


def enqueue_item():
    return {}


app.add_api_route("/queue", enqueue_item, methods=["POST"], response_model=ItemOut, status_code=202)
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("meta-id")
    by_path = {r.path: r for r in summary.routes}

    assert by_path["/items"].response_model == "list[ItemOut]"
    assert by_path["/items"].status_code == "200"
    assert by_path["/items/{item_id}"].response_model is None
    assert by_path["/items/{item_id}"].status_code == "status.HTTP_204_NO_CONTENT"
    assert by_path["/queue"].response_model == "ItemOut"
    assert by_path["/queue"].status_code == "202"


def test_infers_unannotated_param_class_from_depends_and_factory():
    files = {
        "main.py": """
from fastapi import Depends, FastAPI

app = FastAPI()


class BookRepo:
    def list_books(self):
        return query_books()


class BookService:
    def find(self):
        return lookup_book()


def get_repository(repo_cls):
    def _build():
        return repo_cls()

    return _build


@app.get("/books")
def get_books(
    repo=Depends(get_repository(BookRepo)),
    svc=Depends(BookService),
):
    items = repo.list_books()
    return svc.find()
"""
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("infer-param-id")
    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label for n in graph.nodes}
    assert "BookRepo.list_books" in labels
    assert "query_books" in labels
    assert "BookService.find" in labels
    assert "lookup_book" in labels


def test_resolves_inherited_methods_on_self_and_typed_repo():
    files = {
        "base.py": """
class BaseRepository:
    def get_by_id(self, item_id: int):
        return fetch_row(item_id)


class BaseGuard:
    def __call__(self):
        return check_session()
""",
        "main.py": """
from fastapi import Depends, FastAPI
from base import BaseGuard, BaseRepository

app = FastAPI()


class ArticleRepository(BaseRepository):
    def load_article(self, article_id: int):
        return self.get_by_id(article_id)


class ArticleGuard(BaseGuard):
    pass


def check_session():
    return True


def fetch_row(item_id: int):
    return {"id": item_id}


@app.get("/articles/{article_id}")
def read_article(
    article_id: int,
    repo: ArticleRepository = Depends(ArticleRepository),
    guard=Depends(ArticleGuard()),
):
    direct = repo.get_by_id(article_id)
    return direct, repo.load_article(article_id)
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("inherited-id")
    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label for n in graph.nodes}
    assert "BaseRepository.get_by_id" in labels
    assert "ArticleRepository.load_article" in labels
    assert "fetch_row" in labels
    assert "BaseGuard.__call__" in labels
    assert "check_session" in labels


def test_resolves_background_tasks_add_task_callbacks():
    files = {
        "tasks.py": """
from external_mailer import send_external_mail


def write_audit_log(order_id: int):
    return persist_entry(order_id)


def persist_entry(order_id: int):
    return order_id


def send_receipt(email: str, order_id: int):
    write_audit_log(order_id)
    send_external_mail(email)
""",
        "main.py": """
from fastapi import BackgroundTasks, FastAPI
from tasks import send_receipt
from external_worker import notify_webhook

app = FastAPI()


@app.post("/orders")
def create_order(email: str, background_tasks: BackgroundTasks):
    background_tasks.add_task(send_receipt, email, 42)
    background_tasks.add_task(notify_webhook, 42)
    return {"ok": True}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("bg-id")
    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label: n for n in graph.nodes}

    assert "background_tasks.add_task" not in labels
    assert "send_receipt" in labels
    assert labels["send_receipt"].resolved is True
    assert "write_audit_log" in labels
    assert "persist_entry" in labels
    assert "notify_webhook" in labels
    assert labels["notify_webhook"].resolved is False


def test_resolves_mounted_sub_app_prefixes():
    files = {
        "billing.py": """
from fastapi import APIRouter, FastAPI

billing_app = FastAPI()
invoices_router = APIRouter(prefix="/invoices")


@invoices_router.get("/summary")
def invoice_summary():
    return {"total": 0}


billing_app.include_router(invoices_router)
""",
        "main.py": """
from fastapi import FastAPI
from billing import billing_app

app = FastAPI()
admin_app = FastAPI()


@app.get("/health")
def health():
    return {"status": "ok"}


@admin_app.get("/stats")
def stats():
    return {"users": 10}


app.mount("/admin", admin_app)
app.mount("/billing", billing_app)
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("mount-id")
    paths = [r.path for r in summary.routes]
    assert "/health" in paths
    assert "/admin/stats" in paths
    assert "/billing/invoices/summary" in paths
    assert "/stats" not in paths
    assert "/invoices/summary" not in paths


def test_inherits_app_level_dependencies_across_routes():
    files = {
        "deps.py": """
def check_hmac():
    return True


def verify_api_key():
    return check_hmac()
""",
        "items.py": """
from fastapi import APIRouter

router = APIRouter(prefix="/items")


@router.get("")
def list_items():
    return []
""",
        "main.py": """
from fastapi import Depends, FastAPI
from deps import verify_api_key
from items import router as items_router

app = FastAPI(dependencies=[Depends(verify_api_key)])
app.include_router(items_router)


@app.get("/ping")
def ping():
    return {"ok": True}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("app-deps-id")
    by_path = {r.path: r for r in summary.routes}

    for path in ("/ping", "/items"):
        graph = analyzer.build_route_graph(by_path[path].id)
        labels = {n.label for n in graph.nodes}
        assert "verify_api_key" in labels
        assert "check_hmac" in labels


def test_tags_async_handlers_and_yield_dependencies():
    files = {
        "main.py": """
from fastapi import Depends, FastAPI

app = FastAPI()


async def get_session():
    yield open_conn()


def open_conn():
    return object()


def build_greeting(name: str):
    return f"hi {name}"


@app.get("/greet")
async def greet(name: str, session=Depends(get_session)):
    return {"msg": build_greeting(name)}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("async-yield-id")
    route = summary.routes[0]
    assert route.is_async is True

    graph = analyzer.build_route_graph(route.id)
    by_label = {n.label: n for n in graph.nodes}
    assert by_label["GET /greet"].is_async is True
    assert by_label["GET /greet"].is_generator is False
    assert by_label["get_session"].is_async is True
    assert by_label["get_session"].is_generator is True
    assert by_label["build_greeting"].is_async is False
    assert by_label["build_greeting"].is_generator is False


def test_evaluates_static_fstrings_in_paths_and_prefixes():
    files = {
        "config.py": """
API_VERSION = "v2"


class Settings:
    BASE_PREFIX = "/api"


settings = Settings()
""",
        "routes.py": """
from fastapi import APIRouter
from config import API_VERSION

RESOURCE = "widgets"
router = APIRouter(prefix=f"/{API_VERSION}")


@router.get(f"/{RESOURCE}/{{widget_id}}")
def get_widget(widget_id: int):
    return {"id": widget_id}
""",
        "main.py": """
from fastapi import FastAPI
from config import settings
from routes import router

app = FastAPI()
app.include_router(router, prefix=f"{settings.BASE_PREFIX}/public")


@app.get(f"{settings.BASE_PREFIX}/status")
def status():
    return {"ok": True}


@app.get(f"/{get_segment()}")
def skipped():
    return {"ok": False}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("fstring-id")
    paths = [r.path for r in summary.routes]
    assert "/api/public/v2/widgets/{widget_id}" in paths
    assert "/api/status" in paths
    assert any("dynamic route path" in w.lower() for w in summary.warnings)


def test_extracts_explicit_summary_and_deprecated_flag():
    files = {
        "main.py": """
from fastapi import FastAPI

app = FastAPI()


@app.get("/old-items", summary="List legacy items", deprecated=True)
def old_items():
    \"\"\"Docstring fallback should be overridden.\"\"\"
    return []


@app.get("/new-items")
def new_items():
    \"\"\"List active items.\"\"\"
    return []


def legacy_queue():
    return {}


app.add_api_route(
    "/legacy-queue",
    legacy_queue,
    methods=["POST"],
    summary="Push to legacy queue",
    deprecated=True,
)
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("summary-dep-id")
    by_path = {r.path: r for r in summary.routes}

    assert by_path["/old-items"].summary == "List legacy items"
    assert by_path["/old-items"].deprecated is True
    assert by_path["/new-items"].summary == "List active items."
    assert by_path["/new-items"].deprecated is False
    assert by_path["/legacy-queue"].summary == "Push to legacy queue"
    assert by_path["/legacy-queue"].deprecated is True


def test_detects_middleware_exception_handlers_and_lifespan():
    files = {
        "main.py": """
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"])


@app.middleware("http")
async def add_timing(request, call_next):
    return await call_next(request)


@app.exception_handler(HTTPException)
async def http_error_handler(request, exc):
    return {}


def fallback_error(request, exc):
    return {}


app.add_exception_handler(ValueError, fallback_error)


@app.get("/ok")
def ok():
    return {"ok": True}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("hooks-id")
    hooks = {(h.kind, h.name, h.target) for h in summary.hooks}
    assert ("lifespan", "lifespan", None) in hooks
    assert ("middleware", "CORSMiddleware", None) in hooks
    assert ("middleware", "add_timing", "http") in hooks
    assert ("exception_handler", "http_error_handler", "HTTPException") in hooks
    assert ("exception_handler", "fallback_error", "ValueError") in hooks


def test_unwraps_optional_and_union_param_types_and_nested_annotated():
    files = {
        "deps.py": """
from typing import Annotated, Optional, Union
from fastapi import Depends


class UserService:
    def load_profile(self):
        return query_profile()


def query_profile():
    return {"ok": True}


def get_user_service() -> Optional[UserService]:
    return UserService()


BaseSvcDep = Annotated[UserService | None, Depends(get_user_service)]
SvcDep = BaseSvcDep
""",
        "main.py": """
from typing import Optional, Union
from fastapi import FastAPI
from deps import SvcDep, UserService

app = FastAPI()


@app.get("/me")
def read_me(
    svc: SvcDep,
    backup: Union[UserService, None] = None,
    alt: UserService | None = None,
):
    return svc.load_profile(), backup.load_profile(), alt.load_profile()
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("opt-union-id")
    graph = analyzer.build_route_graph(summary.routes[0].id)
    labels = {n.label for n in graph.nodes}
    assert "get_user_service" in labels
    assert "UserService.load_profile" in labels
    assert "query_profile" in labels


def test_extracts_route_params_by_source():
    files = {
        "main.py": """
from typing import Annotated
from fastapi import Depends, FastAPI

app = FastAPI()


def get_db():
    return object()


DbDep = Annotated[object, Depends(get_db)]


@app.put("/orgs/{org_id}/items/{item_id}")
def update_item(
    org_id: int,
    item_id: str,
    db: DbDep,
    auth=Depends(get_db),
    dry_run: bool = False,
):
    return {}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("params-id")
    params = analyzer.extract_route_params(summary.routes[0].id)
    by_name = {p.name: p for p in params}

    assert by_name["org_id"].source == "path"
    assert by_name["org_id"].annotation == "int"
    assert by_name["item_id"].source == "path"
    assert by_name["db"].source == "depends"
    assert by_name["auth"].source == "depends"
    assert by_name["dry_run"].source == "body_or_query"
    assert by_name["dry_run"].default == "False"


def test_resolves_bare_depends_class_annotation_shortcut():
    files = {
        "services.py": """
def load_config():
    return {"mode": "strict"}


class AuthService:
    def __init__(self):
        self.cfg = load_config()

    def verify(self):
        return check_token()


def check_token():
    return True
""",
        "main.py": """
from typing import Annotated, Optional
from fastapi import Depends, FastAPI
from services import AuthService

app = FastAPI()

AuthDep = Annotated[Optional[AuthService], Depends()]


@app.get("/secure")
def secure_route(
    svc: AuthService = Depends(),
    opt_svc: Optional[AuthService] = Depends(),
    ann_svc: AuthDep = None,
):
    return svc.verify()
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("bare-depends-id")
    graph = analyzer.build_route_graph(summary.routes[0].id)
    nodes_by_label = {n.label: n for n in graph.nodes}

    assert "AuthService" in nodes_by_label
    assert nodes_by_label["AuthService"].resolved is True
    assert nodes_by_label["AuthService"].kind == "dependency"
    assert "load_config" in nodes_by_label
    assert "AuthService.verify" in nodes_by_label
    assert "check_token" in nodes_by_label
    assert all("Dynamic dependency" not in (n.reason or "") for n in graph.nodes)


def test_detects_on_event_and_add_event_handler_hooks():
    files = {
        "main.py": """
from fastapi import FastAPI

app = FastAPI()


def connect_cache():
    return None


def close_cache():
    return None


@app.on_event("startup")
async def init_db():
    return None


@app.on_event(event_type="shutdown")
def stop_workers():
    return None


app.add_event_handler("startup", connect_cache)
app.add_event_handler(event_type="shutdown", func=close_cache)


@app.get("/health")
def health():
    return {"ok": True}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("event-hooks-id")
    hooks = {(h.kind, h.name, h.target) for h in summary.hooks}
    assert ("lifespan", "init_db", "startup") in hooks
    assert ("lifespan", "stop_workers", "shutdown") in hooks
    assert ("lifespan", "connect_cache", "startup") in hooks
    assert ("lifespan", "close_cache", "shutdown") in hooks


def test_extracts_raised_http_and_websocket_exceptions():
    files = {
        "errors.py": """
NOT_FOUND_MSG = "Article missing"
""",
        "deps.py": """
from fastapi import HTTPException, status


def require_admin(is_admin: bool = False):
    if not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin only",
        )
    return True
""",
        "main.py": """
from fastapi import Depends, FastAPI, HTTPException, WebSocketException
from deps import require_admin
from errors import NOT_FOUND_MSG

app = FastAPI()


@app.delete("/articles/{slug}")
def delete_article(slug: str, _admin=Depends(require_admin)):
    if not slug:
        raise HTTPException(404, detail=NOT_FOUND_MSG)
    return {"deleted": slug}


@app.websocket("/ws/chat")
async def chat_ws():
    raise WebSocketException(code=1008, reason="Unauthorized socket")
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("errors-id")
    del_route = next(r for r in summary.routes if r.method == "DELETE")
    del_graph = analyzer.build_route_graph(del_route.id)
    del_errors = analyzer.extract_route_errors(del_route.id, del_graph)

    assert len(del_errors) == 2
    by_code = {e.status_code: e for e in del_errors}
    assert by_code["404"].detail == "Article missing"
    assert by_code["404"].in_symbol == "DELETE /articles/{slug}"
    assert by_code["404"].snippet is not None
    assert by_code["status.HTTP_403_FORBIDDEN"].detail == "Admin only"
    assert by_code["status.HTTP_403_FORBIDDEN"].in_symbol == "require_admin"

    ws_route = next(r for r in summary.routes if r.method == "WS")
    ws_graph = analyzer.build_route_graph(ws_route.id)
    ws_errors = analyzer.extract_route_errors(ws_route.id, ws_graph)
    assert len(ws_errors) == 1
    assert ws_errors[0].status_code == "1008"
    assert ws_errors[0].detail == "Unauthorized socket"


def test_indexes_pydantic_sqlmodel_typeddict_and_dataclass_schemas():
    files = {
        "schemas.py": """
from dataclasses import dataclass
from typing import TypedDict
from pydantic import BaseModel, Field
from sqlmodel import SQLModel


class BaseItem(BaseModel):
    id: int


class BookSchema(BaseItem):
    title: str = Field(...)
    notes: str = Field(default="none")
    published: bool = True


class AuthorRow(SQLModel, table=True):
    name: str
    bio: str | None = None


class TagPayload(TypedDict):
    slug: str


@dataclass
class FilterOpts:
    limit: int = 20
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    by_name = {s.name: s for s in analyzer.schemas_by_qualname.values()}

    assert set(by_name.keys()) == {
        "BaseItem",
        "BookSchema",
        "AuthorRow",
        "TagPayload",
        "FilterOpts",
    }
    book = by_name["BookSchema"]
    assert book.kind == "pydantic"
    book_fields = {f.name: f for f in book.fields}
    assert set(book_fields.keys()) == {"id", "title", "notes", "published"}
    assert book_fields["id"].required is True
    assert book_fields["title"].required is True
    assert book_fields["notes"].required is False
    assert book_fields["published"].default == "True"
    assert book_fields["published"].required is False

    assert by_name["AuthorRow"].kind == "sqlmodel"
    assert by_name["TagPayload"].kind == "typeddict"
    assert by_name["FilterOpts"].kind == "dataclass"


def test_refines_fastapi_param_sources_and_infers_schema_body():
    files = {
        "schemas.py": """
from pydantic import BaseModel


class ItemPayload(BaseModel):
    name: str
""",
        "main.py": """
from typing import Annotated
from fastapi import Body, Cookie, FastAPI, Form, Header, Path, Query, UploadFile
from schemas import ItemPayload

app = FastAPI()


@app.post("/items/{item_id}")
def upload_item(
    item_id: Annotated[int, Path(gt=0)],
    q: str = Query(default=""),
    x_token: Annotated[str, Header()] = "",
    session: str | None = Cookie(default=None),
    payload: ItemPayload | None = None,
    note: str = Form(...),
    raw: dict = Body(...),
    attachment: UploadFile | None = None,
):
    return {}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("param-sources-id")
    params = analyzer.extract_route_params(summary.routes[0].id)
    by_name = {p.name: p.source for p in params}

    assert by_name == {
        "item_id": "path",
        "q": "query",
        "x_token": "header",
        "session": "cookie",
        "payload": "body",
        "note": "form",
        "raw": "body",
        "attachment": "file",
    }


def test_extracts_response_class_from_decorator_and_return():
    files = {
        "main.py": """
from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse

app = FastAPI()


@app.get("/page", response_class=HTMLResponse)
def page():
    return "<h1>Hi</h1>"


@app.get("/download")
def download():
    return FileResponse("report.pdf")


@app.get("/stream")
def stream():
    return StreamingResponse(iter([b"chunk"]))


@app.get("/old")
def old():
    return RedirectResponse("/page")
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("resp-class-id")
    by_path = {r.path: r.response_class for r in summary.routes}
    assert by_path == {
        "/page": "HTMLResponse",
        "/download": "FileResponse",
        "/stream": "StreamingResponse",
        "/old": "RedirectResponse",
    }


def test_summary_reports_detected_fastapi_framework():
    analyzer = RepositoryAnalyzer(_load_fixture_files(), _github_meta())
    summary = analyzer.build_summary("fw-meta-id")
    assert summary.frameworks == ["fastapi"]
    assert all(r.framework == "fastapi" for r in summary.routes)


def test_discovers_flask_app_route_and_verb_decorators():
    files = {
        "app.py": """
from flask import Blueprint, Flask

app = Flask(__name__)
bp = Blueprint("items", __name__, url_prefix="/items")


@app.route("/ping")
def ping():
    return "pong"


@app.route("/info", methods=["GET", "HEAD"])
def info():
    return "info"


@app.post("/submit")
def submit():
    return "ok"


@bp.get("/all")
def list_items():
    return []
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("flask-basic-id")
    assert summary.frameworks == ["flask"]
    pairs = {(r.method, r.path) for r in summary.routes}
    assert ("GET", "/ping") in pairs
    assert ("GET", "/info") in pairs
    assert ("HEAD", "/info") in pairs
    assert ("POST", "/submit") in pairs


def test_resolves_flask_fixture_blueprints_nested_and_add_url_rule():
    flask_dir = Path(__file__).parent / "fixtures" / "flask_notes_api"
    fixture_files = {
        p.relative_to(flask_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(flask_dir.rglob("*.py"))
    }
    analyzer = RepositoryAnalyzer(fixture_files, _github_meta())
    summary = analyzer.build_summary("flask-fixture-id")
    assert summary.frameworks == ["flask"]
    pairs = {(r.method, r.path) for r in summary.routes}
    assert pairs == {
        ("GET", "/health"),
        ("GET", "/info"),
        ("HEAD", "/info"),
        ("GET", "/api/notes"),
        ("POST", "/api/notes/"),
        ("GET", "/api/notes/<int:note_id>"),
        ("DELETE", "/api/notes/<int:note_id>"),
    }
    post_note = next(r for r in summary.routes if (r.method, r.path) == ("POST", "/api/notes/"))
    assert post_note.prefix_chain == ["/api/notes"]
    graph = analyzer.build_route_graph(post_note.id)
    labels = {n.label for n in graph.nodes}
    assert "create_note_record" in labels
    assert "normalize_title" in labels

    # Nested blueprint + add_url_rule check
    nested_files = {
        "app.py": """
from flask import Blueprint, Flask

app = Flask(__name__)
parent_bp = Blueprint("parent", __name__, url_prefix="/v2")
child_bp = Blueprint("child", __name__, url_prefix="/admin")


def metrics():
    return {"ok": True}


@child_bp.get("/stats")
def stats():
    return {"count": 1}


parent_bp.register_blueprint(child_bp)
app.register_blueprint(parent_bp)
app.add_url_rule("/metrics", "metrics_ep", metrics, methods=["GET"])
""",
    }
    nested_summary = RepositoryAnalyzer(nested_files, _github_meta()).build_summary("nested-bp")
    nested_pairs = {(r.method, r.path) for r in nested_summary.routes}
    assert ("GET", "/v2/admin/stats") in nested_pairs
    assert ("GET", "/metrics") in nested_pairs


def test_detects_flask_hooks_abort_errors_and_path_converters():
    flask_dir = Path(__file__).parent / "fixtures" / "flask_notes_api"
    fixture_files = {
        p.relative_to(flask_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(flask_dir.rglob("*.py"))
    }
    analyzer = RepositoryAnalyzer(fixture_files, _github_meta())
    summary = analyzer.build_summary("flask-enrich-id")

    hooks = {(h.kind, h.name, h.target) for h in summary.hooks}
    assert ("middleware", "track_request", "before_request") in hooks
    assert ("exception_handler", "handle_missing", "404") in hooks

    get_note = next(
        r for r in summary.routes if (r.method, r.path) == ("GET", "/api/notes/<int:note_id>")
    )
    graph = analyzer.build_route_graph(get_note.id)
    errors = analyzer.extract_route_errors(get_note.id, graph)
    assert len(errors) == 1
    assert errors[0].status_code == "404"
    assert errors[0].detail == "Note not found"

    # Unannotated Flask converter param picks up `int` converter type.
    unann_files = {
        "app.py": """
from flask import Flask
app = Flask(__name__)


@app.get("/users/<int:user_id>/<slug>")
def user_page(user_id, slug):
    return {}
""",
    }
    unann_analyzer = RepositoryAnalyzer(unann_files, _github_meta())
    unann_summary = unann_analyzer.build_summary("flask-conv-id")
    params = {p.name: p for p in unann_analyzer.extract_route_params(unann_summary.routes[0].id)}
    assert params["user_id"].source == "path"
    assert params["user_id"].annotation == "int"
    assert params["slug"].source == "path"
    assert params["slug"].annotation == "string"


def test_detects_curried_errorhandler_and_register_error_handler():
    files = {
        "app.py": """
from flask import Flask


class InvalidUsage(Exception):
    pass


def handle_404(err):
    return {"error": "missing"}, 404


def register_errorhandlers(app):
    def handle_invalid(error):
        return {"error": "invalid"}, 400

    app.errorhandler(InvalidUsage)(handle_invalid)
    app.register_error_handler(404, handle_404)


def create_app():
    app = Flask(__name__)
    register_errorhandlers(app)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    return app
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("curried-err-id")
    hooks = {(h.kind, h.name, h.target) for h in summary.hooks}
    assert ("exception_handler", "handle_invalid", "InvalidUsage") in hooks
    assert ("exception_handler", "handle_404", "404") in hooks


def test_discovers_django_urlpatterns_fbvs():
    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    files = {
        p.relative_to(django_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in django_dir.rglob("*.py")
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-fbv-id")

    assert summary.frameworks == ["django"]
    paths = {r.path for r in summary.routes}
    assert "/health/" in paths
    assert "/api/v1/tasks/" in paths
    assert any("slug" in p and p.startswith("/api/v1/reports/") for p in paths)

    task_methods = {r.method for r in summary.routes if r.path == "/api/v1/tasks/"}
    assert task_methods == {"GET", "POST"}
    task_route = next(r for r in summary.routes if r.path == "/api/v1/tasks/")
    assert task_route.prefix_chain == ["/api/v1/"]

    report_route = next(r for r in summary.routes if r.handler_name == "task_report")
    assert report_route.framework == "django"
    params = analyzer.extract_route_params(report_route.id)
    assert any(p.name == "slug" and p.source == "path" for p in params)


def test_django_include_chains_converters_and_fbv_methods():
    files = {
        "root_urls.py": """
from django.urls import include, path
urlpatterns = [path("v2/", include(("nested.urls", "nested")))]
""",
        "nested/__init__.py": "",
        "nested/urls.py": """
from django.urls import path
from nested import views
urlpatterns = [
    path("items/<uuid:item_id>/", views.item_detail),
    path("ping/", views.ping),
]
""",
        "nested/views.py": """
from django.views.decorators.http import require_GET, require_http_methods

@require_http_methods(["GET", "DELETE"])
def item_detail(request, item_id):
    return None

@require_GET
def ping(request):
    return None
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-nested-id")
    by_pair = {(r.method, r.path): r for r in summary.routes}
    assert ("GET", "/v2/items/<uuid:item_id>/") in by_pair
    assert ("DELETE", "/v2/items/<uuid:item_id>/") in by_pair
    assert ("GET", "/v2/ping/") in by_pair
    params = analyzer.extract_route_params(by_pair[("GET", "/v2/items/<uuid:item_id>/")].id)
    assert any(p.name == "item_id" and p.source == "path" and p.annotation == "uuid" for p in params)


def test_django_cbv_and_drf_router_viewset_and_action():
    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    files = {
        p.relative_to(django_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in django_dir.rglob("*.py")
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-cbv-id")
    by_pair = {(r.method, r.path): r for r in summary.routes}

    assert ("GET", "/api/v1/tasks/<int:pk>/") in by_pair
    assert ("DELETE", "/api/v1/tasks/<int:pk>/") in by_pair
    assert by_pair[("GET", "/api/v1/tasks/<int:pk>/")].handler_name == "TaskDetailView.get"
    detail_params = analyzer.extract_route_params(
        by_pair[("GET", "/api/v1/tasks/<int:pk>/")].id
    )
    assert all(p.name not in ("self", "cls") for p in detail_params)

    assert ("GET", "/api/v1/boards/") in by_pair
    assert ("GET", "/api/v1/boards/<pk>/") in by_pair
    assert ("POST", "/api/v1/boards/<pk>/archive/") in by_pair
    assert by_pair[("POST", "/api/v1/boards/<pk>/archive/")].handler_name == "BoardViewSet.archive"


def test_indexes_drf_serializers_and_attaches_to_routes():
    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    files = {
        p.relative_to(django_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in django_dir.rglob("*.py")
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-ser-id")

    by_name = {s.name: s for s in analyzer.schemas_by_qualname.values()}
    assert "TaskSerializer" in by_name
    assert by_name["TaskSerializer"].kind == "drf"
    t_fields = {f.name: f for f in by_name["TaskSerializer"].fields}
    assert t_fields["title"].annotation == "CharField"
    assert t_fields["title"].required is True
    assert t_fields["done"].required is False
    assert t_fields["priority"].required is False
    assert "id" in t_fields  # picked up from Meta.fields

    assert "BoardSerializer" in by_name
    assert by_name["BoardSerializer"].kind == "drf"

    detail_route = next(
        r for r in summary.routes if r.handler_name == "TaskDetailView.get"
    )
    attached = analyzer.extract_route_schemas(detail_route.id)
    assert [s.name for s in attached] == ["TaskSerializer"]

    archive_route = next(
        r for r in summary.routes if r.handler_name == "BoardViewSet.archive"
    )
    assert [s.name for s in analyzer.extract_route_schemas(archive_route.id)] == [
        "BoardSerializer"
    ]


def test_django_permissions_errors_and_middleware_hooks():
    django_dir = Path(__file__).parent / "fixtures" / "django_tasks_api"
    files = {
        p.relative_to(django_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in django_dir.rglob("*.py")
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-hooks-id")

    hooks = {(h.kind, h.name) for h in summary.hooks}
    assert ("middleware", "SecurityMiddleware") in hooks
    assert ("middleware", "CommonMiddleware") in hooks
    assert ("middleware", "AuthenticationMiddleware") in hooks

    detail_route = next(
        r for r in summary.routes if r.handler_name == "TaskDetailView.get"
    )
    detail_graph = analyzer.build_route_graph(detail_route.id)
    assert any(
        n.label == "IsTaskOwner" and n.kind == "dependency" and n.resolved
        for n in detail_graph.nodes
    )
    detail_errors = analyzer.extract_route_errors(detail_route.id, detail_graph)
    assert any(e.status_code == "404" for e in detail_errors)

    tasks_route = next(r for r in summary.routes if r.path == "/api/v1/tasks/" and r.method == "GET")
    tasks_graph = analyzer.build_route_graph(tasks_route.id)
    assert any(n.label == "login_required" and not n.resolved for n in tasks_graph.nodes)

    report_route = next(r for r in summary.routes if r.handler_name == "task_report")
    report_graph = analyzer.build_route_graph(report_route.id)
    report_errors = analyzer.extract_route_errors(report_route.id, report_graph)
    assert any(e.status_code == "404" and e.detail == "Report not found" for e in report_errors)


def test_django_drf_generic_views_and_optional_regex_slash():
    files = {
        "urls.py": """
from django.conf.urls import url
from views import ArticleListCreateView, ArticleRetrieveUpdateView

urlpatterns = [
    url(r'^articles/?$', ArticleListCreateView.as_view()),
    url(r'^articles/(?P<slug>[-\\w]+)/?$', ArticleRetrieveUpdateView.as_view()),
]
""",
        "views.py": """
from rest_framework import generics
from rest_framework.generics import RetrieveUpdateAPIView

class ArticleListCreateView(generics.ListCreateAPIView):
    def list(self, request):
        return None

    def create(self, request):
        return None

class ArticleRetrieveUpdateView(RetrieveUpdateAPIView):
    def retrieve(self, request, slug):
        return None

    def update(self, request, slug):
        return None
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("django-generics-id")
    by_pair = {(r.method, r.path): r.handler_name for r in summary.routes}
    assert by_pair[("GET", "/articles/")] == "ArticleListCreateView.list"
    assert by_pair[("POST", "/articles/")] == "ArticleListCreateView.create"
    assert (
        by_pair[("GET", "/articles/(?P<slug>[-\\w]+)/")]
        == "ArticleRetrieveUpdateView.retrieve"
    )
    assert (
        by_pair[("PUT", "/articles/(?P<slug>[-\\w]+)/")]
        == "ArticleRetrieveUpdateView.update"
    )


def test_discovers_starlette_routes_mount_websocket_and_hooks():
    st_dir = Path(__file__).parent / "fixtures" / "starlette_api"
    files = {
        p.relative_to(st_dir).as_posix(): p.read_text(encoding="utf-8")
        for p in st_dir.rglob("*.py")
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("starlette-id")

    assert summary.frameworks == ["starlette"]
    by_pair = {(r.method, r.path): r for r in summary.routes}
    assert ("GET", "/health") in by_pair
    assert ("GET", "/status") in by_pair
    assert ("GET", "/api/v1/items") in by_pair
    assert ("POST", "/api/v1/items") in by_pair
    assert ("GET", "/api/v1/items/{item_id:int}") in by_pair
    assert ("WS", "/api/v1/ws/events") in by_pair
    assert by_pair[("GET", "/api/v1/items/{item_id:int}")].prefix_chain == ["/api/v1"]

    hooks = {(h.kind, h.name) for h in summary.hooks}
    assert ("middleware", "TrustedHostMiddleware") in hooks
    assert ("exception_handler", "handle_404") in hooks
    assert ("lifespan", "app_lifespan") in hooks

    item_route = by_pair[("GET", "/api/v1/items/{item_id:int}")]
    graph = analyzer.build_route_graph(item_route.id)
    assert any(n.label == "find_item" and n.resolved for n in graph.nodes)
    errors = analyzer.extract_route_errors(item_route.id, graph)
    assert any(e.status_code == "404" and e.detail == "Item missing" for e in errors)


def test_discovers_mixed_fastapi_and_starlette_frameworks():
    files = {
        "legacy.py": """
from starlette.responses import JSONResponse
from starlette.routing import Route

async def ping(request):
    return JSONResponse({"ok": True})

routes = [Route("/legacy/ping", endpoint=ping, methods=["GET"])]
""",
        "main.py": """
from fastapi import FastAPI
from starlette.applications import Starlette
from legacy import routes as legacy_routes

api = FastAPI()
legacy = Starlette(routes=legacy_routes)

@api.get("/v2/health")
def health():
    return {"status": "ok"}
""",
    }
    analyzer = RepositoryAnalyzer(files, _github_meta())
    summary = analyzer.build_summary("mixed-fa-st")

    assert "fastapi" in summary.frameworks
    assert "starlette" in summary.frameworks
    by_pair = {(r.method, r.path): r for r in summary.routes}
    assert ("GET", "/v2/health") in by_pair
    assert ("GET", "/legacy/ping") in by_pair


















