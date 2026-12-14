"""Bookstore API entrypoint fixture."""

from fastapi import Depends, FastAPI

from app.deps import require_api_key
from app.routers import books

app = FastAPI(title="Bookstore Fixture")


@app.get("/health")
def health_check():
    """Return service health status."""
    return {"status": "ok"}


app.include_router(
    books.router,
    prefix="/api/v1",
    dependencies=[Depends(require_api_key)],
)
