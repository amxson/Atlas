"""Formatting helpers."""

from app.services.catalog import normalize_isbn


def format_book(record: dict) -> dict:
    """Format a book dictionary with a normalized ISBN."""
    isbn = normalize_isbn(record.get("isbn", ""))
    return {"isbn": isbn, "title": record.get("title", "")}
