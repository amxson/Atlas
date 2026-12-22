"""Domain helpers called by Starlette route handlers."""


def fetch_items():
    """Return all catalog items."""
    return [{"id": 1, "name": "Compass"}, {"id": 2, "name": "Sextant"}]


def find_item(item_id: int):
    """Look up a single item by integer ID."""
    for item in fetch_items():
        if item["id"] == item_id:
            return item
    return None
