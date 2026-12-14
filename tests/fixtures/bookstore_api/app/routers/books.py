"""Book routes for the bookstore fixture."""

from fastapi import APIRouter, Depends, HTTPException

from app.deps import DbDep, require_api_key
from app.helpers import format_book
from app.services import catalog

DYNAMIC_PATH = "/dynamic-ignored"
router = APIRouter(prefix="/books", tags=["books"])


@router.get("/")
async def list_books(db: DbDep, query: str = ""):
    """Search books in the catalog."""
    items = catalog.search_books(db, query)
    return {"items": items}


@router.get("/{book_id}")
def get_book(book_id: str, db: DbDep, key: str = Depends(require_api_key)):
    """Fetch and format a single book."""
    record = catalog.fetch_book(db, book_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return format_book(record)


@router.post("/")
def create_book(isbn: str, title: str, db: DbDep):
    """Create a new book via CatalogService."""
    service = catalog.CatalogService(db)
    return service.add_book(isbn, title)


@router.api_route("/stats", methods=["GET", "HEAD"])
def catalog_stats():
    """Return simple catalog stats."""
    return {"count": 0}


@router.get("/" + "nested" + "/literal")
def literal_concat_route():
    """Route with literal string concatenation."""
    return {"ok": True}


@router.get(f"/{DYNAMIC_PATH}")
def dynamic_skipped_route():
    """Route with dynamic path expression that should produce a warning."""
    return {"skipped": True}
