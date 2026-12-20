"""In-memory note storage helpers."""

NOTES: dict[int, dict[str, object]] = {1: {"id": 1, "title": "First note"}}


def normalize_title(raw: str) -> str:
    return raw.strip()


def list_all_notes() -> list[dict[str, object]]:
    return list(NOTES.values())


def fetch_note(note_id: int) -> dict[str, object] | None:
    return NOTES.get(note_id)


def create_note_record(title: str) -> dict[str, object]:
    next_id = max(NOTES.keys(), default=0) + 1
    item: dict[str, object] = {"id": next_id, "title": normalize_title(title)}
    NOTES[next_id] = item
    return item


def remove_note(note_id: int) -> bool:
    return NOTES.pop(note_id, None) is not None
