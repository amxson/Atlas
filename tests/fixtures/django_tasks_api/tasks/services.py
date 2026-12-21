"""Domain helpers called by Django views and viewsets."""


def fetch_tasks(user):
    """Return active tasks for a user."""
    return [{"id": 1, "title": "Review PR", "owner": str(user)}]


def format_summary(slug):
    """Build a summary dict for a report slug or board key."""
    if not slug:
        return None
    return {"slug": slug, "count": 3}


def archive_board(board_id):
    """Mark a board as archived."""
    return {"board_id": board_id, "archived": True}
