"""Unit tests for the static API diff engine."""

from pathlib import Path

from atlas.diff import diff_analyses, format_diff_text
from atlas.service import AnalysisService


def test_diff_analyses_detects_added_removed_changed_routes_and_schemas(tmp_path: Path):
    before_dir = tmp_path / "before"
    after_dir = tmp_path / "after"
    before_dir.mkdir()
    after_dir.mkdir()

    (before_dir / "main.py").write_text(
        """
from fastapi import Depends, FastAPI
from pydantic import BaseModel

app = FastAPI()

class ItemOut(BaseModel):
    id: int
    name: str

def get_db():
    return None

@app.get("/items", response_model=ItemOut)
def list_items(db=Depends(get_db)):
    return []

@app.delete("/old")
def remove_old():
    return {"ok": True}
""",
        encoding="utf-8",
    )

    (after_dir / "main.py").write_text(
        """
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()

class ItemOut(BaseModel):
    id: int
    name: str
    active: bool = True

class AuditOut(BaseModel):
    action: str

def get_db():
    return None

def require_auth():
    return True

@app.get("/items", response_model=ItemOut, deprecated=True)
def list_items(limit: int = 10, db=Depends(get_db), _u=Depends(require_auth)):
    if limit <= 0:
        raise HTTPException(400, "bad")
    return []

@app.post("/items")
def create_item():
    return {"ok": True}
""",
        encoding="utf-8",
    )

    svc = AnalysisService()
    b_sum = svc.analyze_local_directory(before_dir)
    a_sum = svc.analyze_local_directory(after_dir)
    diff = diff_analyses(svc, b_sum.analysis_id, svc, a_sum.analysis_id)

    assert diff.added_routes == ["POST /items"]
    assert diff.removed_routes == ["DELETE /old"]
    assert len(diff.changed_routes) == 1
    ch = diff.changed_routes[0]
    assert ch.key == "GET /items"
    assert "require_auth" in ch.added_deps
    assert "400" in ch.added_errors
    assert ch.deprecated_changed == "False -> True"
    assert diff.added_schemas == ["AuditOut"]
    assert diff.changed_schemas[0].name == "ItemOut"
    assert diff.changed_schemas[0].added_fields == ["active"]

    text = format_diff_text(diff)
    assert "+ POST /items" in text
    assert "- DELETE /old" in text
    assert "~ GET /items" in text


def test_cli_diff_text_and_json_output(tmp_path: Path, capsys):
    import json
    from atlas.__main__ import main

    b_dir = tmp_path / "v1"
    a_dir = tmp_path / "v2"
    b_dir.mkdir()
    a_dir.mkdir()
    (b_dir / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/a')\ndef a(): return 1\n",
        encoding="utf-8",
    )
    (a_dir / "app.py").write_text(
        "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/a')\ndef a(): return 1\n@app.post('/b')\ndef b(): return 2\n",
        encoding="utf-8",
    )

    main(["--dir", str(b_dir), "--diff", str(a_dir)])
    txt = capsys.readouterr().out
    assert "Added routes:" in txt
    assert "+ POST /b" in txt

    out_json = tmp_path / "diff.json"
    main(["--dir", str(b_dir), "--diff", str(a_dir), "--diff-json", "--out", str(out_json)])
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed["added_routes"] == ["POST /b"]
