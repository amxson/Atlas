"""Notes CRUD blueprint."""

from flask import Blueprint, abort, jsonify, request

from app.services.store import (
    create_note_record,
    fetch_note,
    list_all_notes,
    remove_note,
)

notes_bp = Blueprint("notes", __name__, url_prefix="/notes")


@notes_bp.route("", methods=["GET"])
def list_notes():
    """Return every stored note."""
    return jsonify(list_all_notes())


@notes_bp.post("/")
def add_note():
    """Create a new note from JSON."""
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", ""))
    if not title:
        abort(400, description="Title is required")
    return jsonify(create_note_record(title)), 201


@notes_bp.get("/<int:note_id>")
def get_note(note_id: int):
    """Fetch a single note by numeric ID."""
    note = fetch_note(note_id)
    if note is None:
        abort(404, description="Note not found")
    return jsonify(note)


@notes_bp.delete("/<int:note_id>")
def delete_note(note_id: int):
    """Delete a note by numeric ID."""
    if not remove_note(note_id):
        abort(404, description="Note not found")
    return "", 204
