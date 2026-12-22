"""Starlette application entrypoint with Mount, Middleware, and lifespan."""

from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Mount, Route, WebSocketRoute

from app import endpoints


@asynccontextmanager
async def app_lifespan(app):
    yield


def handle_404(request, exc):
    return None


api_routes = [
    Route("/items", endpoints.list_items, methods=["GET", "POST"]),
    Route("/items/{item_id:int}", endpoints.get_item),
    WebSocketRoute("/ws/events", endpoints.events_ws),
]

app = Starlette(
    routes=[
        Route("/health", endpoints.health),
        Mount("/api/v1", routes=api_routes),
    ],
    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["*"])],
    exception_handlers={404: handle_404},
    lifespan=app_lifespan,
)

app.add_route("/status", endpoints.status_endpoint, methods=["GET"])
