"""Catalog service functions and class."""


def normalize_isbn(raw_isbn: str) -> str:
    """Strip dashes and whitespace from an ISBN string."""
    return raw_isbn.replace("-", "").strip().upper()


def search_books(db, query: str):
    """Search for matching books."""
    cleaned = query.strip()
    return db.execute("SELECT * FROM books", cleaned)


def fetch_book(db, book_id: str):
    """Look up a single book by id."""
    isbn = normalize_isbn(book_id)
    return db.execute("SELECT * FROM books WHERE isbn = :isbn", isbn)


class CatalogService:
    """Manages catalog mutations."""

    def __init__(self, db):
        self.db = db

    def add_book(self, isbn: str, title: str):
        normalized = normalize_isbn(isbn)
        return self._persist(normalized, title.strip())

    def _persist(self, isbn: str, title: str):
        return self.db.execute("INSERT INTO books", isbn, title)
