"""Main Flask application entrypoint for the notes fixture."""

from flask import Flask, jsonify

from app.blueprints.notes import notes_bp

app = Flask(__name__)


@app.before_request
def track_request():
    return None


@app.errorhandler(404)
def handle_missing(err):
    return jsonify({"error": "not found"}), 404


@app.get("/health")
def health():
    """Simple health probe."""
    return jsonify({"status": "ok"})


@app.route("/info", methods=["GET", "HEAD"])
def info():
    """Service info endpoint."""
    return jsonify({"service": "flask-notes"})


app.register_blueprint(notes_bp, url_prefix="/api/notes")
