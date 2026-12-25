"""Route registration patterns taken from real projects that Atlas used to get wrong."""

from textwrap import dedent

from atlas.analyzer import RepositoryAnalyzer
from atlas.models import RepoMetadata
from atlas.service import AnalysisService

META = RepoMetadata(
    owner="example",
    repo="example",
    ref="main",
    html_url="https://github.com/example/example",
    source_type="github",
)


def analyze(files: dict[str, str]) -> RepositoryAnalyzer:
    analyzer = RepositoryAnalyzer({k: dedent(v) for k, v in files.items()}, META)
    analyzer.summary = analyzer.build_summary("t")
    return analyzer


def pairs(files: dict[str, str]) -> set[tuple[str, str]]:
    return {(r.method, r.path) for r in analyze(files).summary.routes}


def diagnostics(tmp_path, files: dict[str, str]) -> set[tuple[str, str]]:
    for name, source in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(source))
    service = AnalysisService()
    summary = service.analyze_local_directory(tmp_path)
    return {
        (item.code, item.path) for item in service.get_diagnostics(summary.analysis_id).items
    }


# Flask


def test_blueprint_imported_and_registered_inside_the_app_factory():
    assert pairs(
        {
            "app/__init__.py": """
                from flask import Flask

                def create_app():
                    app = Flask(__name__)
                    from .auth import auth as auth_blueprint
                    app.register_blueprint(auth_blueprint, url_prefix="/auth")
                    return app
                """,
            "app/auth/__init__.py": """
                from flask import Blueprint
                auth = Blueprint("auth", __name__)
                from . import views
                """,
            "app/auth/views.py": """
                from . import auth

                @auth.route("/login", methods=["GET", "POST"])
                def login():
                    return ""
                """,
        }
    ) == {("GET", "/auth/login"), ("POST", "/auth/login")}


def test_registration_prefix_replaces_the_blueprints_own_prefix():
    files = {
        "app.py": """
            from flask import Blueprint, Flask
            app = Flask(__name__)
            bp = Blueprint("notes", __name__, url_prefix="/own")

            @bp.route("/list")
            def notes():
                return ""

            app.register_blueprint(bp, url_prefix="/given")
            """
    }
    assert pairs(files) == {("GET", "/given/list")}


# FastAPI


def test_routes_declared_on_a_controller_class():
    assert pairs(
        {
            "app.py": """
                from fastapi import APIRouter, FastAPI
                router = APIRouter(prefix="/recipes")

                class RecipeController:
                    @router.get("/{slug}")
                    def get_one(self, slug: str):
                        return slug

                app = FastAPI()
                app.include_router(router, prefix="/api")
                """
        }
    ) == {("GET", "/api/recipes/{slug}")}


def test_custom_router_subclass_keeps_its_prefix():
    assert pairs(
        {
            "routing.py": """
                from fastapi import APIRouter

                class AdminRouter(APIRouter):
                    def __init__(self, **kwargs):
                        super().__init__(prefix="/admin", **kwargs)
                """,
            "app.py": """
                from fastapi import FastAPI
                from routing import AdminRouter
                router = AdminRouter()

                @router.get("/users")
                def users():
                    return []

                app = FastAPI()
                app.include_router(router)
                """,
        }
    ) == {("GET", "/admin/users")}


def test_app_passed_to_a_setup_function_is_a_root():
    assert pairs(
        {
            "app.py": """
                from fastapi import FastAPI
                from routes import router

                def mount(app: FastAPI):
                    app.include_router(router, prefix="/v1")
                """,
            "routes.py": """
                from fastapi import APIRouter
                router = APIRouter()

                @router.get("/items/")
                def items():
                    return []
                """,
        }
    ) == {("GET", "/v1/items/")}


def test_trailing_slash_is_kept_exactly():
    assert pairs(
        {
            "app.py": """
                from fastapi import FastAPI
                app = FastAPI()

                @app.get("/a/")
                def a(): ...

                @app.get("/b")
                def b(): ...
                """
        }
    ) == {("GET", "/a/"), ("GET", "/b")}


def test_unparenthesised_except_from_newer_python_does_not_skip_the_file():
    assert pairs(
        {
            "app.py": """
                from fastapi import FastAPI
                app = FastAPI()

                @app.get("/x")
                def x():
                    try:
                        return 1
                    except ValueError, TypeError:
                        return 2
                """
        }
    ) == {("GET", "/x")}


# Django


def test_include_of_a_url_list_in_the_same_file():
    assert pairs(
        {
            "proj/urls.py": """
                from django.urls import include, path
                from proj import views

                check_urls = [path("pause/", views.pause), path("", views.detail)]
                urlpatterns = [path("checks/<uuid:code>/", include(check_urls))]
                """,
            "proj/views.py": """
                from django.views.decorators.http import require_GET, require_POST

                @require_POST
                def pause(request, code): ...

                @require_GET
                def detail(request, code): ...
                """,
        }
    ) == {("POST", "/checks/<uuid:code>/pause/"), ("GET", "/checks/<uuid:code>/")}


DRF_VIEWS = """
    from rest_framework import viewsets
    from rest_framework.decorators import action

    class BookViewSet(viewsets.ModelViewSet):
        @action(detail=True, methods=["post"])
        def publish(self, request, pk=None): ...
    """


def test_drf_router_included_by_attribute_lists_inherited_actions():
    found = pairs(
        {
            "proj/urls.py": """
                from django.urls import include, path
                from rest_framework.routers import DefaultRouter
                from proj.views import BookViewSet

                router = DefaultRouter()
                router.register("books", BookViewSet)
                urlpatterns = [path("api/", include(router.urls))]
                """,
            "proj/views.py": DRF_VIEWS,
        }
    )
    assert found == {
        ("GET", "/api/books/"),
        ("POST", "/api/books/"),
        ("GET", "/api/books/<pk>/"),
        ("PUT", "/api/books/<pk>/"),
        ("PATCH", "/api/books/<pk>/"),
        ("DELETE", "/api/books/<pk>/"),
        ("POST", "/api/books/<pk>/publish/"),
    }


def test_drf_router_without_trailing_slash():
    found = pairs(
        {
            "proj/urls.py": """
                from django.urls import include, path
                from rest_framework.routers import DefaultRouter
                from proj.views import BookViewSet

                router = DefaultRouter(trailing_slash=False)
                router.register("books", BookViewSet)
                urlpatterns = [path("api/", include(router.urls))]
                """,
            "proj/views.py": DRF_VIEWS,
        }
    )
    assert ("GET", "/api/books") in found
    assert ("POST", "/api/books/<pk>/publish") in found
    assert not any(path.endswith("/") for _, path in found)


# False alarms


def test_guard_decorator_counts_as_protection(tmp_path):
    items = diagnostics(
        tmp_path,
        {
            "app.py": """
                from flask import Flask
                from flask_jwt_extended import jwt_required
                app = Flask(__name__)

                @app.route("/open", methods=["POST"])
                def open_write():
                    return ""

                @app.route("/closed", methods=["POST"])
                @jwt_required()
                def closed_write():
                    return ""
                """
        },
    )
    flagged = {path for code, path in items if code == "unprotected_write"}
    assert flagged == {"/open"}


def test_path_parameter_read_by_a_dependency_is_not_missing(tmp_path):
    items = diagnostics(
        tmp_path,
        {
            "app.py": """
                from fastapi import Depends, FastAPI
                app = FastAPI()

                def get_article(slug: str):
                    return slug

                @app.get("/articles/{slug}")
                def read(article=Depends(get_article)):
                    return article

                @app.get("/lost/{thing}")
                def lost():
                    return None
                """
        },
    )
    mismatched = {path for code, path in items if "param" in code}
    assert mismatched == {"/lost/{thing}"}
